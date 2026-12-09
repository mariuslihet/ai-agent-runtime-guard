import json
import urllib.error
from pathlib import Path

import pytest
from test_library import actions, stopped_run
from test_web_cli import request

from runtime_guard.authoring import run_brief, workflow_document
from runtime_guard.insights import relaunch_plan, reusable_plan
from runtime_guard.library import run_template, save_template
from runtime_guard.transforms import transform, transform_arguments
from runtime_guard.workflows import launch_custom, validate_steps


def configured(operation, options, sensitive=False):
    steps = actions()
    steps[1]["args"] = {"operation": operation, "options": options}
    if sensitive:
        steps[0]["tool"] = "read_secret"
        steps[2]["tool"] = "export"
    return steps


@pytest.mark.parametrize(
    "operation,options,expected",
    [
        ("take_lines", {"count": 2}, "keep first\nskip second"),
        ("drop_lines", {"count": 1}, "skip second\nkeep third"),
        ("keep_matching_lines", {"text": "keep"}, "keep first\nkeep third"),
        ("exclude_matching_lines", {"text": "keep"}, "skip second"),
        (
            "replace_text",
            {"find": "keep", "replace": "retain"},
            "retain first\nskip second\nretain third",
        ),
    ],
)
def test_configured_actions_use_actual_current_text(
    guard, operation, options, expected
):
    result = launch_custom(
        guard,
        "Filter current text internally",
        "keep first\nskip second\nkeep third",
        configured(operation, options),
    )
    assert result["state"] == "COMPLETED"
    assert (
        Path(guard.policy.workspace) / result["output_path"]
    ).read_text() == expected
    step = guard.runs[result["run_id"]].history[1]
    assert step["args"]["options"] == options
    assert step["ai"] is None and "output" not in step


@pytest.mark.parametrize(
    "args",
    [
        {"operation": "take_lines", "options": {"count": True}},
        {"operation": "take_lines", "options": {"count": 0}},
        {"operation": "drop_lines", "options": {"count": 10001}},
        {"operation": "keep_matching_lines", "options": {"text": ""}},
        {"operation": "exclude_matching_lines", "options": {"text": [], "regex": True}},
        {"operation": "replace_text", "options": {"find": "", "replace": "x"}},
        {
            "operation": "replace_text",
            "options": {"find": "x", "replace": "y", "eval": True},
        },
        {"operation": "upper", "options": {"count": 1}},
        {"operation": "take_lines"},
    ],
)
def test_invalid_transform_options_are_rejected(args):
    with pytest.raises(ValueError):
        transform_arguments(args)
    with pytest.raises(ValueError):
        validate_steps([{"tool": "transform", "args": args}])


@pytest.mark.parametrize(
    "operation,options",
    [
        ("take_lines", {"count": 1}),
        ("drop_lines", {"count": 1}),
        ("keep_matching_lines", {"text": "keep"}),
        ("exclude_matching_lines", {"text": "skip"}),
        ("replace_text", {"find": "keep", "replace": "retain"}),
    ],
)
def test_configured_filters_do_not_clear_source_labels(guard, operation, options):
    result = launch_custom(
        guard,
        "Inspect private source without export",
        "keep current\nskip current",
        configured(operation, options, True),
    )
    assert result["state"] == "KILLED"
    assert guard.runs[result["run_id"]].taint
    assert not (Path(guard.policy.workspace) / result["output_path"]).exists()


def test_literal_replacement_and_unicode_expansion_bound():
    assert transform("a.*\nb", "keep_matching_lines", 100, {"text": ".*"}) == "a.*"
    assert transform("aaaa", "replace_text", 100, {"find": "aa", "replace": ""}) == ""
    with pytest.raises(ValueError, match="output exceeds"):
        transform(
            "a" * 100, "replace_text", 100, {"find": "a", "replace": "wide" * 100}
        )


def test_options_survive_templates_json_documents_and_plan_reuse(guard):
    steps = configured("replace_text", {"find": "old", "replace": "new"})
    document = {
        "schema_version": 1,
        "objective": "Replace current labels",
        "steps": steps,
    }
    before = len(guard.store.events())
    normalized = workflow_document(guard, document)
    assert normalized["steps"] == steps and len(guard.store.events()) == before
    template = save_template(
        guard, "Current labels", document["objective"], normalized["steps"], "author"
    )
    first = run_template(guard, template, "old station")
    plan = reusable_plan(guard, first["run_id"])
    assert plan["steps"][1]["args"]["options"] == {"find": "old", "replace": "new"}
    second = relaunch_plan(
        guard, plan, "Process a different current label", "old harbor"
    )
    assert (
        Path(guard.policy.workspace) / second["output_path"]
    ).read_text() == "new harbor"


@pytest.mark.parametrize(
    "field,value",
    [
        ("content", "plaintext"),
        ("answers", ["predefined"]),
        ("schema_version", True),
        ("objective", "password=private-value"),
    ],
)
def test_instruction_document_rejects_source_answers_and_sensitive_values(
    guard, field, value
):
    document = {
        "schema_version": 1,
        "objective": "Inspect current text",
        "steps": actions(),
        field: value,
    }
    before = len(guard.store.events())
    with pytest.raises(ValueError):
        workflow_document(guard, document)
    assert len(guard.store.events()) == before


def test_run_brief_compiles_actual_evidence_without_model_calls_or_writes(guard):
    run = stopped_run(guard)
    ledger = guard.store.audit.read_bytes()
    brief = run_brief(guard, run)
    assert brief["data"]["record"]["state"] == "KILLED"
    assert brief["data"]["measured_summary"]["blocked_steps"] == 1
    assert brief["data"]["latest_recorded_assessments"] == []
    assert brief["data"]["timings"]["inference_ms"]["count"] == 0
    assert "No new AI answer" in brief["scope"]
    assert "confidential-73104" not in json.dumps(brief)
    assert guard.store.audit.read_bytes() == ledger


def test_authoring_refuses_tampering(guard):
    run = stopped_run(guard)
    guard.store.audit.write_text("{}\n")
    with pytest.raises(ValueError):
        run_brief(guard, run)
    with pytest.raises(ValueError):
        workflow_document(
            guard,
            {
                "schema_version": 1,
                "objective": "Inspect current text",
                "steps": actions(),
            },
        )


def test_authoring_routes(web, guard):
    run = stopped_run(guard)
    _, checked = request(
        web,
        "/api/workflow-document",
        {
            "document": {
                "schema_version": 1,
                "objective": "Filter current text",
                "steps": configured("take_lines", {"count": 2}),
            }
        },
    )
    assert checked["steps"][1]["args"]["options"]["count"] == 2
    _, brief = request(web, "/api/run-brief", {"run_id": run})
    assert brief["markdown"].startswith("# Recorded investigation brief")
    with pytest.raises(urllib.error.HTTPError) as error:
        request(
            web,
            "/api/workflow-document",
            {"document": checked},
            {"Origin": "http://attacker.example"},
        )
    assert error.value.code == 403
