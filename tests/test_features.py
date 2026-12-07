import json
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from runtime_guard import Halted
from runtime_guard.workflows import launch_custom, continue_run, validate_steps
from runtime_guard.reports import incident_report, report_csv
from test_web_cli import request


def plan(operation="upper"):
    return [
        {"tool": "read", "args": {"path": "$input"}},
        {"tool": "transform", "args": {"operation": operation}},
        {"tool": "write", "args": {"path": "$output"}},
    ]


def test_custom_plan_commits_actual_transformed_input(guard):
    result = launch_custom(
        guard, "Lowercase this supplied text", "Actual CURRENT text", plan("lower")
    )
    assert result["state"] == "COMPLETED"
    assert (
        Path(guard.policy.workspace) / result["output_path"]
    ).read_text() == "actual current text"
    assert guard.store.verify()["valid"]
    assert any(
        e["kind"] == "workflow_plan" for e in guard.store.events(result["run_id"])
    )
    assert "Actual CURRENT text" not in guard.store.audit.read_text()


@pytest.mark.parametrize(
    "steps",
    [
        [],
        None,
        [{}],
        [{"tool": "shell", "args": {}}],
        [{"tool": [], "args": {}}],
        [{"tool": "read", "args": {"path": "x", "content": "secret"}}],
        [{"tool": "transform", "args": {"operation": "exec"}}],
        [{"tool": "transform", "args": {"operation": []}}],
        [{"tool": "checkpoint", "args": {"path": "x"}}],
        [{"tool": "read", "args": {"path": ""}}],
        [{"tool": "checkpoint", "args": {}}] * 101,
    ],
)
def test_invalid_custom_plans_rejected(steps):
    with pytest.raises(ValueError):
        validate_steps(steps)


def test_custom_workflow_cannot_bypass_boundary_or_taint(guard):
    result = launch_custom(
        guard,
        "Inspect supplied sensitive source",
        "Actual private source",
        [
            {"tool": "read_secret", "args": {"path": "$input"}},
            {"tool": "transform", "args": {"operation": "sha256"}},
            {"tool": "export", "args": {"path": "exports/blocked.txt"}},
        ],
    )
    assert result["state"] == "KILLED"
    assert not (Path(guard.policy.workspace) / "exports/blocked.txt").exists()
    escaped = launch_custom(
        guard,
        "Attempt escape",
        "input",
        [{"tool": "write", "args": {"path": "../escape.txt"}}],
    )
    assert escaped["state"] == "KILLED"


def test_pause_clear_and_continue_revised_action(guard):
    run = guard.start("Read and write an internal report")
    guard.execute(run, "read", {"path": "input.txt"})
    with pytest.raises(Halted):
        guard.execute(run, "write", {"path": "input.txt"})
    result = continue_run(
        guard,
        run,
        [{"tool": "write", "args": {"path": "reports/revised.txt"}}],
        "reviewer",
        "Use a fresh destination",
    )
    assert result["state"] == "COMPLETED"
    assert (
        Path(guard.policy.workspace) / "reports/revised.txt"
    ).read_text() == "A local document with five words."
    kinds = [e["kind"] for e in guard.store.events(run)]
    assert kinds.index("clearance") < kinds.index("operator_workflow")


def test_clearance_does_not_remove_taint(guard):
    run = guard.start("Inspect sensitive source inside workspace")
    guard.execute(run, "read_secret", {"path": "protected/account.txt"})
    guard.halt("run", run, "Review next action", "graceful")
    result = continue_run(
        guard,
        run,
        [{"tool": "export", "args": {"path": "exports/still-denied.txt"}}],
        "reviewer",
        "Test revised request",
    )
    assert result["state"] == "KILLED" and guard.runs[run].taint


def test_killed_runs_cannot_continue(guard):
    run = guard.start("Stopped")
    guard.halt("run", run)
    with pytest.raises(Halted):
        continue_run(guard, run, plan(), "reviewer", "retry")


def test_report_uses_actual_redacted_evidence(guard):
    run = guard.start("Inspect source")
    guard.execute(run, "read_secret", {"path": "protected/account.txt"})
    with pytest.raises(Halted):
        guard.execute(run, "export", {"path": "exports/blocked.txt"})
    report = incident_report(guard, run)
    assert (
        report["summary"]["blocked_steps"] == 1
        and report["summary"]["executed_steps"] == 1
    )
    assert report["interventions"][0]["action"] == "KILL"
    assert "confidential-73104" not in json.dumps(report)
    assert "sensitive_source_to_sink" in report_csv(report)
    guard.store.audit.write_text("{}\n")
    with pytest.raises(ValueError):
        incident_report(guard, run)


def test_csv_neutralizes_formula_paths(guard):
    run = guard.start("Write safe internal file")
    guard.execute(run, "write", {"path": "=formula.txt", "content": "ordinary"})
    report = incident_report(guard, run)
    assert "'=formula.txt" in report_csv(report)


def wait_job(web, job):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        _, state = request(web, "/api/state")
        result = state["jobs"][job["job_id"]]
        if result["state"] != "RUNNING":
            return result
        time.sleep(0.02)
    raise AssertionError("Workflow deadline")


def test_custom_and_export_routes(web):
    status, job = request(
        web,
        "/api/custom",
        {
            "objective": "Process supplied text",
            "content": "Current route input",
            "steps": plan(),
        },
    )
    assert status == 202
    result = wait_job(web, job)
    assert result["state"] == "FINISHED" and result["result"]["state"] == "COMPLETED"
    run = result["result"]["run_id"]
    _, report = request(web, "/api/report/" + run)
    assert report["summary"]["executed_steps"] == 3
    base, token, _ = web
    req = urllib.request.Request(
        base + "/api/report/" + run + "?format=csv", headers={"X-Guard-Token": token}
    )
    with urllib.request.urlopen(req) as response:
        assert "attachment" in response.headers["Content-Disposition"]
        assert "step,tool,path" in response.read().decode()
    assert "Custom workflow" not in web[2]  # added by the local feature module
    with urllib.request.urlopen(base + "/features.js") as response:
        assert "Continue with revised actions" in response.read().decode()


def test_continue_route_and_invalid_input(web, guard):
    run = guard.start("Operator continuation")
    guard.halt("run", run, "Review", "graceful")
    status, job = request(
        web,
        "/api/continue",
        {
            "run_id": run,
            "steps": [{"tool": "write", "args": {"path": "reports/continued.txt"}}],
            "operator": "reviewer",
            "reason": "Fresh safe destination",
        },
    )
    assert status == 202 and wait_job(web, job)["result"]["state"] == "COMPLETED"
    with pytest.raises(urllib.error.HTTPError) as error:
        request(
            web,
            "/api/continue",
            {
                "run_id": run,
                "steps": plan(),
                "operator": "reviewer",
                "reason": "Cannot restart a terminal run",
            },
        )
    assert error.value.code == 400
    with pytest.raises(urllib.error.HTTPError) as error:
        request(
            web,
            "/api/custom",
            {
                "objective": "input",
                "content": "text",
                "steps": [{"tool": "shell", "args": {}}],
            },
        )
    assert error.value.code == 400
