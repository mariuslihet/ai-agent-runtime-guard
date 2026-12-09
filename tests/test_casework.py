import copy
import json
import urllib.error

import pytest
from test_library import actions, stopped_run
from test_web_cli import request

from runtime_guard import Guard
from runtime_guard.casework import (
    batch_review,
    case_markdown,
    case_report,
    cases,
    health,
    organize_template,
    save_case,
    template_diff,
)
from runtime_guard.library import incidents, save_template, selected_template, templates
from runtime_guard.reports import incident_report


def document(run_ids=None):
    return {
        "title": "Investigate local export",
        "summary": "Inspect actual evidence",
        "owner": "analyst",
        "priority": "high",
        "status": "open",
        "run_ids": run_ids or [],
        "tasks": [{"title": "Inspect source labels", "done": False}],
    }


def template(guard):
    return save_template(
        guard, "Text processing", "Process current source", actions(), "author"
    )


def test_case_lifecycle_links_tasks_history_and_restart(guard):
    run = stopped_run(guard)
    before = copy.deepcopy(guard.runs[run].public())
    first = save_case(guard, document([run]), "investigator")
    revised = document([run])
    revised["status"] = "resolved"
    revised["tasks"][0]["done"] = True
    second = save_case(guard, revised, "other investigator", first["id"], 1)
    assert second["revision"] == 2 and cases(guard)[0]["status"] == "resolved"
    report = case_report(guard, first["id"])
    assert report["summary"] == {
        "linked_runs": 1,
        "calls": 2,
        "blocked_calls": 1,
        "completed_tasks": 1,
        "total_tasks": 1,
    }
    assert len(report["case_history"]) == 2 and report["incidents"][0]["run_id"] == run
    assert report["runs"][0]["record"]["state"] == "KILLED"
    assert guard.runs[run].public() == before
    restarted = Guard(guard.store.root, guard.policy)
    try:
        assert cases(restarted)[0]["revision"] == 2
        assert restarted.runs[run].state == "KILLED"
    finally:
        restarted.store.close()


@pytest.mark.parametrize(
    "field,value",
    [
        ("title", ""),
        ("status", "executing"),
        ("priority", []),
        ("run_ids", ["missing"]),
        ("run_ids", [None]),
        ("tasks", [{"title": "Task", "done": "true"}]),
        ("tasks", [{"title": "Task", "done": False, "execute": True}]),
        ("tasks", [{"title": "Task", "done": False}] * 31),
    ],
)
def test_invalid_cases_append_nothing(guard, field, value):
    data = document()
    data[field] = value
    count = len(guard.store.events())
    with pytest.raises(ValueError):
        save_case(guard, data, "investigator")
    assert len(guard.store.events()) == count


def test_stale_case_update_and_unlink_preserve_history(guard):
    run = stopped_run(guard)
    first = save_case(guard, document([run]), "analyst")
    save_case(guard, document(), "analyst", first["id"], 1)
    before = len(guard.store.events())
    with pytest.raises(ValueError, match="changed"):
        save_case(guard, document(), "analyst", first["id"], 1)
    assert len(guard.store.events()) == before
    report = case_report(guard, first["id"])
    assert not report["runs"] and report["case_history"][0]["body"]["case"][
        "run_ids"
    ] == [run]


def test_case_report_is_read_only_redacted_and_markdown_does_not_render_html(guard):
    run = stopped_run(guard)
    data = document([run])
    data["summary"] = (
        "<script>alert(1)</script> confidential-73104 password=do-not-retain"
    )
    saved = save_case(guard, data, "analyst")
    ledger = guard.store.audit.read_bytes()
    report = case_report(guard, saved["id"])
    serialized = json.dumps(report)
    assert "confidential-73104" not in serialized and "do-not-retain" not in serialized
    markdown = case_markdown(report)
    assert "# Investigation case report" in markdown
    assert not any(line.startswith("<script") for line in markdown.splitlines())
    assert guard.store.audit.read_bytes() == ledger


def test_case_redaction_preserves_ids_and_control_enums(guard):
    run = guard.start("Inspect local evidence")
    guard.runs[run].secrets.update({run, "open", "high"})
    saved = save_case(guard, document([run]), "analyst")
    assert (
        saved["run_ids"] == [run]
        and saved["status"] == "open"
        and saved["priority"] == "high"
    )
    assert case_report(guard, saved["id"])["summary"]["linked_runs"] == 1


def test_template_organization_persists_and_archived_launch_is_rejected(guard):
    saved = template(guard)
    organize_template(
        guard, saved["id"], "organizer", "Internal", ["Text", "text"], True, True, 0
    )
    current = templates(guard)[0]
    assert current["organization"]["tags"] == ["text"]
    assert (
        current["organization"]["favorite"]
        and current["organization"]["folder"] == "Internal"
    )
    with pytest.raises(ValueError, match="archived"):
        selected_template(guard, saved["id"], 1)
    save_template(
        guard,
        saved["name"],
        saved["objective"],
        actions("lower"),
        "author",
        saved["id"],
        1,
    )
    assert templates(guard)[0]["organization"]["archived"]
    restarted = Guard(guard.store.root, guard.policy)
    try:
        assert templates(restarted)[0]["organization"]["archived"]
        organize_template(
            restarted, saved["id"], "organizer", "Internal", ["text"], True, False, 1
        )
        assert selected_template(restarted, saved["id"], 2)["version"] == 2
    finally:
        restarted.store.close()


def test_invalid_organization_and_stale_edits_do_not_append(guard):
    saved = template(guard)
    organize_template(guard, saved["id"], "organizer", "Internal", [], False, False, 0)
    count = len(guard.store.events())
    for folder, favorite, revision in [
        ("Later", True, 0),
        ("password=private-value", True, 1),
        ("Internal", "true", 1),
        ("Internal", True, True),
    ]:
        with pytest.raises(ValueError):
            organize_template(
                guard, saved["id"], "organizer", folder, [], favorite, False, revision
            )
    assert len(guard.store.events()) == count


def test_template_diff_uses_actual_versions_without_execution(guard):
    saved = template(guard)
    save_template(
        guard,
        saved["name"],
        "Lowercase current input",
        actions("lower"),
        "author",
        saved["id"],
        1,
    )
    ledger = guard.store.audit.read_bytes()
    compared = template_diff(guard, saved["id"], 1, 2)
    assert compared["changed_fields"] == ["objective", "steps"]
    assert '-        "operation": "upper"' in compared["diff"]
    assert '+        "operation": "lower"' in compared["diff"]
    assert guard.store.audit.read_bytes() == ledger and not guard.runs
    for left, right in [(1, 1), (True, 2), (1, 99)]:
        with pytest.raises(ValueError):
            template_diff(guard, saved["id"], left, right)


def test_batch_review_is_one_event_and_never_clearance(guard):
    first, second = stopped_run(guard), stopped_run(guard)
    rows = incidents(guard)
    before = {run: copy.deepcopy(guard.runs[run].public()) for run in (first, second)}
    count = len(guard.store.events())
    result = batch_review(
        guard,
        [row["trigger_id"] for row in rows],
        "reviewer",
        "Inspected confidential-73104",
    )
    assert result["reviewed"] == 2 and len(guard.store.events()) == count + 1
    assert all(row["reviewed"] for row in incidents(guard))
    assert "confidential-73104" not in json.dumps(incidents(guard))
    assert {run: guard.runs[run].public() for run in before} == before
    assert any(
        e["kind"] == "incident_batch_reviewed"
        for e in incident_report(guard, first)["events"]
    )
    saved = save_case(guard, document([first]), "analyst")
    assert any(
        e["kind"] == "incident_batch_reviewed"
        for e in case_report(guard, saved["id"])["chronology"]
    )


def test_batch_validation_is_all_or_nothing(guard):
    stopped_run(guard)
    trigger = incidents(guard)[0]["trigger_id"]
    count = len(guard.store.events())
    for ids in [
        [],
        [trigger, "missing"],
        [trigger, trigger],
        [None],
        [str(i) for i in range(26)],
    ]:
        with pytest.raises(ValueError):
            batch_review(guard, ids, "reviewer", "note")
    assert len(guard.store.events()) == count and not incidents(guard)[0]["reviewed"]


def test_health_reports_observed_configuration_and_tamper_failure(guard):
    stopped_run(guard)
    ledger = guard.store.audit.read_bytes()
    result = health(guard)
    assert result["evidence_available"] and result["run_states"]["KILLED"] == 1
    assert not result["model_enabled"] and result["model"] == {}
    assert result["event_counts"]["step"] == 2
    assert guard.store.audit.read_bytes() == ledger
    guard.store.audit.write_text("{}\n")
    result = health(guard)
    assert not result["evidence_available"] and "run_states" not in result


def test_casework_fails_closed_after_tampering(guard):
    saved = template(guard)
    case = save_case(guard, document(), "analyst")
    guard.store.audit.write_text("{}\n")
    for action in [
        lambda: cases(guard),
        lambda: save_case(guard, document(), "analyst"),
        lambda: case_report(guard, case["id"]),
        lambda: template_diff(guard, saved["id"], 1, 2),
        lambda: organize_template(
            guard, saved["id"], "analyst", "", [], False, False, 0
        ),
        lambda: batch_review(guard, ["missing"], "analyst", "note"),
    ]:
        with pytest.raises(ValueError):
            action()


def test_casework_routes(web, guard):
    run = stopped_run(guard)
    saved = template(guard)
    status, case = request(
        web, "/api/case-save", {"document": document([run]), "operator": "analyst"}
    )
    assert status == 201
    _, listed = request(web, "/api/cases", {})
    assert listed["cases"][0]["id"] == case["id"]
    _, report = request(web, "/api/case-report", {"case_id": case["id"]})
    assert report["report"]["summary"]["linked_runs"] == 1
    _, markdown = request(
        web, "/api/case-report", {"case_id": case["id"], "format": "markdown"}
    )
    assert markdown["markdown"].startswith("# Investigation case report")
    _, organized = request(
        web,
        "/api/template-organize",
        {
            "template_id": saved["id"],
            "operator": "organizer",
            "folder": "Internal",
            "tags": ["text"],
            "favorite": True,
            "archived": False,
            "expected_revision": 0,
        },
    )
    assert organized["favorite"]
    save_template(
        guard,
        saved["name"],
        saved["objective"],
        actions("lower"),
        "author",
        saved["id"],
        1,
    )
    _, diff = request(
        web, "/api/template-diff", {"template_id": saved["id"], "left": 1, "right": 2}
    )
    assert diff["changed_fields"] == ["steps"]
    _, reviewed = request(
        web,
        "/api/batch-review",
        {
            "trigger_ids": [incidents(guard)[0]["trigger_id"]],
            "operator": "reviewer",
            "note": "HTTP case review",
        },
    )
    assert reviewed["reviewed"] == 1 and guard.runs[run].state == "KILLED"
    _, diagnostics = request(web, "/api/health", {})
    assert diagnostics["integrity"]["valid"]
    with pytest.raises(urllib.error.HTTPError) as error:
        request(
            web,
            "/api/case-save",
            {"document": document(), "operator": "analyst"},
            {"Origin": "http://attacker.example"},
        )
    assert error.value.code == 403
