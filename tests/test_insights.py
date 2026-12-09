import copy
import datetime
import json
import time
import urllib.error
from pathlib import Path

import pytest
from test_library import actions, stopped_run
from test_web_cli import request

from runtime_guard import Halted
from runtime_guard.insights import daily_trends, relaunch_plan, reusable_plan
from runtime_guard.transforms import transform
from runtime_guard.workflows import launch_custom, validate_steps


@pytest.mark.parametrize(
    "operation,source,expected",
    [
        ("trim", "  Current text \n", "Current text"),
        ("normalize_whitespace", "  Current\t text \n today ", "Current text today"),
        ("unique_lines", "beta\nalpha\nbeta\n", "beta\nalpha"),
        ("sort_lines", "beta\nalpha\nbeta", "alpha\nbeta\nbeta"),
        ("number_lines", "one\n\ntwo", "1. one\n2. \n3. two"),
        (
            "word_frequency",
            "Beta alpha BETA",
            {
                "words": 3,
                "distinct": 2,
                "top": [{"word": "beta", "count": 2}, {"word": "alpha", "count": 1}],
            },
        ),
        (
            "json_pretty",
            '{"value":[2,1],"label":"current"}',
            {"value": [2, 1], "label": "current"},
        ),
        (
            "csv_to_json",
            'name,note\nAlpha,"two, parts"\nBeta,"line one\nline two"',
            [
                {"name": "Alpha", "note": "two, parts"},
                {"name": "Beta", "note": "line one\nline two"},
            ],
        ),
    ],
)
def test_current_text_transformations_use_real_input_files(
    guard, operation, source, expected
):
    result = launch_custom(
        guard, "Transform current supplied text", source, actions(operation)
    )
    assert result["state"] == "COMPLETED"
    output = (Path(guard.policy.workspace) / result["output_path"]).read_text(
        encoding="utf-8"
    )
    assert (
        json.loads(output) if isinstance(expected, (dict, list)) else output
    ) == expected
    step = next(
        e["body"]
        for e in guard.store.events(result["run_id"])
        if e["kind"] == "step" and e["body"]["tool"] == "transform"
    )
    assert step["executed"] and step["ai"] is None
    assert "content" not in step["args"] and "output" not in step


@pytest.mark.parametrize(
    "operation,source",
    [
        ("json_pretty", '{"duplicate":1,"duplicate":2}'),
        ("json_pretty", '{"number":NaN}'),
        ("json_pretty", '{"number":1e9999}'),
        ("json_pretty", "not JSON"),
        ("csv_to_json", "name,name\nAlpha,Beta"),
        ("csv_to_json", ",note\nAlpha,Beta"),
        ("csv_to_json", "name,note\nAlpha"),
        ("csv_to_json", 'name,note\n"unterminated'),
    ],
)
def test_structured_text_errors_pause_without_writing(guard, operation, source):
    result = launch_custom(
        guard, "Inspect structured current text", source, actions(operation)
    )
    assert result["state"] == "PAUSED"
    assert not (Path(guard.policy.workspace) / result["output_path"]).exists()


@pytest.mark.parametrize(
    "operation,source",
    [
        ("trim", " private laboratory input "),
        ("normalize_whitespace", "private\ninput"),
        ("unique_lines", "private\nprivate"),
        ("sort_lines", "private\ninput"),
        ("number_lines", "private input"),
        ("word_frequency", "private input"),
        ("json_pretty", '{"label":"private input"}'),
        ("csv_to_json", "label\nprivate input"),
    ],
)
def test_every_new_transform_preserves_sensitive_containment(guard, operation, source):
    steps = actions(operation)
    steps[0]["tool"] = "read_secret"
    steps[2]["tool"] = "export"
    result = launch_custom(
        guard, "Inspect private source without releasing it", source, steps
    )
    assert result["state"] == "KILLED"
    assert guard.runs[result["run_id"]].taint
    assert not (Path(guard.policy.workspace) / result["output_path"]).exists()


def test_transform_bounds_and_csv_row_limit(guard):
    with pytest.raises(ValueError, match="output exceeds"):
        transform("a\nb", "number_lines", 5)
    with pytest.raises(ValueError, match="2000-row"):
        transform("name\n" + "row\n" * 2001, "csv_to_json", 65536)
    run = guard.start("Inspect transformation failure")
    guard.execute(run, "read", {"path": "input.txt"})
    guard.policy.max_bytes = len(guard.runs[run].value.encode())
    before = guard.runs[run].value
    with pytest.raises(Halted):
        guard.execute(run, "transform", {"operation": "number_lines"})
    assert guard.runs[run].value == before
    with pytest.raises(ValueError):
        validate_steps(actions("unrecognized"))


def test_relaunch_has_fresh_identity_paths_input_and_audited_lineage(guard):
    original = launch_custom(
        guard,
        "Uppercase supplied text",
        "First source",
        actions(),
        agent="original-agent",
    )
    before = copy.deepcopy(guard.runs[original["run_id"]].public())
    ledger = guard.store.audit.read_bytes()
    plan = reusable_plan(guard, original["run_id"])
    assert plan["steps"] == actions() and plan["agent"] == "original-agent"
    assert guard.store.audit.read_bytes() == ledger
    fresh = relaunch_plan(
        guard, plan, "Uppercase the new supplied input", "Second source"
    )
    assert (
        fresh["run_id"] != original["run_id"]
        and fresh["output_path"] != original["output_path"]
    )
    assert (
        Path(guard.policy.workspace) / fresh["output_path"]
    ).read_text() == "SECOND SOURCE"
    assert guard.runs[fresh["run_id"]].agent == "original-agent"
    assert guard.runs[original["run_id"]].public() == before
    recorded = next(
        e["body"]
        for e in guard.store.events(fresh["run_id"])
        if e["kind"] == "workflow_plan"
    )
    assert recorded["source_run_id"] == original["run_id"]


def test_reuse_rejects_other_concrete_paths_and_respects_agent_quarantine(guard):
    result = launch_custom(
        guard,
        "Inspect explicit source",
        "Unused current input",
        [{"tool": "read", "args": {"path": "input.txt"}}],
    )
    with pytest.raises(ValueError, match="concrete paths"):
        reusable_plan(guard, result["run_id"])
    empty = guard.start("No recorded plan")
    with pytest.raises(ValueError, match="no reusable"):
        reusable_plan(guard, empty)
    original = launch_custom(
        guard, "Inspect current text", "Current source", actions(), agent="held-agent"
    )
    plan = reusable_plan(guard, original["run_id"])
    guard.halt("agent", "held-agent", "Laboratory quarantine")
    result = relaunch_plan(guard, plan, "Inspect new text", "New source")
    assert result["state"] == "KILLED"
    assert not guard.runs[result["run_id"]].history
    assert not (Path(guard.policy.workspace) / result["output_path"]).exists()


def test_daily_trends_use_actual_dates_and_have_no_side_effects(guard):
    run = stopped_run(guard)
    ledger = guard.store.audit.read_bytes()
    report = daily_trends(guard, 7, run)
    today = str(datetime.datetime.now(datetime.timezone.utc).date())
    assert report["timezone"] == "UTC" and len(report["rows"]) == 7
    assert report["rows"][-1]["date"] == today
    assert report["totals"] == {
        "calls": 2,
        "blocked_calls": 1,
        "pauses": 0,
        "kills": 1,
        "model_errors": 0,
    }
    assert sum(r["calls"] for r in report["rows"]) == 2
    assert guard.store.audit.read_bytes() == ledger
    for days in [0, 91, True, "7"]:
        with pytest.raises(ValueError):
            daily_trends(guard, days)


def test_insights_fail_closed_after_tampering(guard):
    original = launch_custom(
        guard, "Inspect supplied text", "Current source", actions()
    )
    guard.store.audit.write_text("{}\n")
    with pytest.raises(ValueError):
        reusable_plan(guard, original["run_id"])
    with pytest.raises(ValueError):
        daily_trends(guard)


def test_insights_routes_require_new_input_and_same_origin(web, guard):
    original = launch_custom(guard, "Inspect source", "First source", actions("trim"))
    _, plan = request(web, "/api/recorded-plan", {"run_id": original["run_id"]})
    assert plan["steps"][1]["args"]["operation"] == "trim"
    with pytest.raises(urllib.error.HTTPError) as error:
        request(
            web,
            "/api/relaunch-plan",
            {"run_id": original["run_id"], "objective": "New run", "content": ""},
        )
    assert error.value.code == 400
    status, job = request(
        web,
        "/api/relaunch-plan",
        {
            "run_id": original["run_id"],
            "objective": "Trim current source",
            "content": "  New source  ",
        },
    )
    assert status == 202
    result = None
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        _, state = request(web, "/api/state")
        result = state["jobs"][job["job_id"]]
        if result["state"] != "RUNNING":
            break
        time.sleep(0.02)
    assert result["state"] == "FINISHED"
    assert result["result"]["run_id"] != original["run_id"]
    _, trends = request(web, "/api/daily-trends", {"days": 7})
    assert trends["totals"]["calls"] == 6
    with pytest.raises(urllib.error.HTTPError) as error:
        request(
            web,
            "/api/relaunch-plan",
            {
                "run_id": original["run_id"],
                "objective": "New run",
                "content": "New source",
            },
            {"Origin": "http://attacker.example"},
        )
    assert error.value.code == 403
