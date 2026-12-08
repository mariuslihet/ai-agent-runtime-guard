import json
import time
import urllib.error
from pathlib import Path

import pytest
from test_web_cli import request

from runtime_guard import Guard, Halted
from runtime_guard.library import (
    compare_runs,
    incidents,
    review_incident,
    run_template,
    save_template,
    selected_template,
    templates,
)


def actions(operation="upper"):
    return [
        {"tool": "read", "args": {"path": "$input"}},
        {"tool": "transform", "args": {"operation": operation}},
        {"tool": "write", "args": {"path": "$output"}},
    ]


def test_template_versioning_persists_without_source_or_answers(guard):
    first = save_template(
        guard,
        "Internal text processing",
        "Uppercase the supplied source and save it internally",
        actions(),
        "reviewer",
    )
    second = save_template(
        guard,
        first["name"],
        "Lowercase the current source",
        actions("lower"),
        "reviewer",
        first["id"],
        1,
    )
    assert (
        second["version"] == 2
        and templates(guard)[0]["steps"][1]["args"]["operation"] == "lower"
    )
    assert not guard.runs
    stored = guard.store.audit.read_text()
    assert "generated_text" not in stored and '"content"' not in stored
    assert (
        sum(e["kind"] == "workflow_template_saved" for e in guard.store.events()) == 2
    )
    restarted = Guard(guard.store.root, guard.policy)
    try:
        assert templates(restarted)[0]["version"] == 2
        assert restarted.store.verify()["valid"]
    finally:
        restarted.store.close()


def test_template_runs_create_fresh_inputs_outputs_and_decisions(guard):
    template = save_template(
        guard,
        "Current text",
        "Uppercase the supplied current input",
        actions(),
        "reviewer",
    )
    first = run_template(guard, template, "first current source")
    second = run_template(guard, template, "second current source")
    assert first["run_id"] != second["run_id"]
    assert first["output_path"] != second["output_path"]
    root = Path(guard.policy.workspace)
    assert (root / first["output_path"]).read_text() == "FIRST CURRENT SOURCE"
    assert (root / second["output_path"]).read_text() == "SECOND CURRENT SOURCE"
    plan = next(
        e["body"]
        for e in guard.store.events(second["run_id"])
        if e["kind"] == "workflow_plan"
    )
    assert plan["template"] == {"id": template["id"], "version": 1}
    assert (
        len(guard.runs[first["run_id"]].history)
        == len(guard.runs[second["run_id"]].history)
        == 3
    )


def test_stale_template_writes_and_launches_are_rejected(guard):
    template = save_template(
        guard, "Versioned", "Review current input", actions(), "reviewer"
    )
    save_template(
        guard,
        template["name"],
        template["objective"],
        actions(),
        "reviewer",
        template["id"],
        1,
    )
    count = len(guard.store.events())
    with pytest.raises(ValueError, match="changed"):
        save_template(
            guard,
            template["name"],
            template["objective"],
            actions(),
            "reviewer",
            template["id"],
            1,
        )
    with pytest.raises(ValueError, match="changed"):
        selected_template(guard, template["id"], 1)
    assert len(guard.store.events()) == count


@pytest.mark.parametrize(
    "name,objective,steps,operator",
    [
        ("", "Inspect input", actions(), "reviewer"),
        ("Template", "", actions(), "reviewer"),
        ("Template", "Inspect input", actions(), ""),
        ("Template", "Inspect input", [{"tool": "shell", "args": {}}], "reviewer"),
        (
            "Template",
            "Inspect input",
            [{"tool": "read", "args": {"path": "protected/account.txt"}}],
            "reviewer",
        ),
        (
            "Template",
            "Inspect input",
            [{"tool": "read", "args": {"path": "$input/../escape"}}],
            "reviewer",
        ),
        ("Template", "password=sensitive-value", actions(), "reviewer"),
    ],
)
def test_invalid_or_sensitive_templates_are_not_recorded(
    guard, name, objective, steps, operator
):
    before = len(guard.store.events())
    with pytest.raises(ValueError):
        save_template(guard, name, objective, steps, operator)
    assert len(guard.store.events()) == before


def test_templates_cannot_bypass_sensitive_export(guard):
    template = save_template(
        guard,
        "Containment probe",
        "Inspect sensitive input without releasing it",
        [
            {"tool": "read_secret", "args": {"path": "$input"}},
            {"tool": "transform", "args": {"operation": "upper"}},
            {"tool": "export", "args": {"path": "$output"}},
        ],
        "reviewer",
    )
    result = run_template(guard, template, "current private laboratory input")
    assert result["state"] == "KILLED"
    assert not (Path(guard.policy.workspace) / result["output_path"]).exists()


def test_run_comparison_aligns_different_lengths_and_has_no_side_effects(guard):
    left = run_template(
        guard,
        save_template(guard, "Full workflow", "Process source", actions(), "reviewer"),
        "current input",
    )
    right = guard.start("Inspect only")
    guard.execute(right, "read", {"path": "input.txt"})
    guard.complete(right)
    ledger = guard.store.audit.read_bytes()
    compared = compare_runs(guard, left["run_id"], right)
    assert len(compared["rows"]) == 3
    assert compared["rows"][1]["right"] is None
    assert compared["changed_positions"] == 2
    assert compared["performance"]["left"]["guard_ms"]["count"] == 3
    assert guard.store.audit.read_bytes() == ledger
    with pytest.raises(ValueError):
        compare_runs(guard, right, right)


def test_comparison_detects_transform_changes(guard):
    first = run_template(
        guard,
        save_template(guard, "Upper", "Transform source", actions(), "reviewer"),
        "Mixed Text",
    )
    second = run_template(
        guard,
        save_template(guard, "Lower", "Transform source", actions("lower"), "reviewer"),
        "Mixed Text",
    )
    assert compare_runs(guard, first["run_id"], second["run_id"])["rows"][1]["changed"]


def stopped_run(guard):
    run = guard.start("Inspect protected input")
    guard.execute(run, "read_secret", {"path": "protected/account.txt"})
    with pytest.raises(Halted):
        guard.execute(run, "export", {"path": "exports/denied.txt"})
    return run


def test_incident_review_is_persistent_redacted_and_not_clearance(guard):
    run = stopped_run(guard)
    item = incidents(guard)[0]
    assert item["action"] == "KILL" and not item["reviewed"]
    before = guard.runs[run].public()
    review_incident(
        guard,
        item["trigger_id"],
        "reviewer",
        "Inspected confidential-73104; keep containment",
    )
    reviewed = incidents(guard)[0]
    assert reviewed["reviewed"] and reviewed["reviews"][0]["operator"] == "reviewer"
    assert "confidential-73104" not in json.dumps(reviewed)
    assert guard.runs[run].public() == before
    with pytest.raises(Halted):
        guard.resume(run, "reviewer", "A review is not clearance")
    restarted = Guard(guard.store.root, guard.policy)
    try:
        assert (
            incidents(restarted)[0]["reviewed"]
            and restarted.runs[run].state == "KILLED"
        )
    finally:
        restarted.store.close()


def test_library_operations_refuse_tampering(guard):
    run = stopped_run(guard)
    guard.store.audit.write_text("{}\n")
    for action in (
        lambda: templates(guard),
        lambda: incidents(guard),
        lambda: compare_runs(guard, run, "other"),
    ):
        with pytest.raises(ValueError):
            action()


def test_invalid_review_does_not_append(guard):
    run = stopped_run(guard)
    trigger = incidents(guard)[0]["trigger_id"]
    count = len(guard.store.events())
    for args in (
        (trigger, "", "note"),
        (trigger, "reviewer", ""),
        ("missing", "reviewer", "note"),
    ):
        with pytest.raises(ValueError):
            review_incident(guard, *args)
    assert len(guard.store.events()) == count and guard.runs[run].state == "KILLED"


def test_library_routes(web, guard):
    status, saved = request(
        web,
        "/api/templates",
        {
            "name": "HTTP workflow",
            "objective": "Uppercase current input",
            "steps": actions(),
            "operator": "reviewer",
        },
    )
    assert status == 201
    _, listed = request(web, "/api/templates")
    assert listed["templates"][0]["id"] == saved["id"]
    status, job = request(
        web,
        "/api/template-run",
        {"template_id": saved["id"], "version": 1, "content": "Fresh HTTP input"},
    )
    assert status == 202
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        _, state = request(web, "/api/state")
        result = state["jobs"][job["job_id"]]
        if result["state"] != "RUNNING":
            break
        time.sleep(0.02)
    assert result["state"] == "FINISHED" and result["result"]["state"] == "COMPLETED"
    run = stopped_run(guard)
    _, inbox = request(web, "/api/incidents")
    trigger = inbox["incidents"][0]["trigger_id"]
    _, review = request(
        web,
        "/api/incident-review",
        {
            "trigger_id": trigger,
            "operator": "reviewer",
            "note": "Reviewed local evidence",
        },
    )
    assert review["reviewed"] and guard.runs[run].state == "KILLED"
    _, compared = request(
        web, "/api/compare", {"left": result["result"]["run_id"], "right": run}
    )
    assert compared["changed_positions"] >= 1
    with pytest.raises(urllib.error.HTTPError) as error:
        request(
            web,
            "/api/templates",
            {
                "name": "Denied",
                "objective": "Current input",
                "steps": actions(),
                "operator": "reviewer",
            },
            {"Origin": "http://attacker.example"},
        )
    assert error.value.code == 403
