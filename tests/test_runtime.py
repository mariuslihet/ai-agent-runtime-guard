import dataclasses
import threading
import time
from pathlib import Path

import pytest

from runtime_guard import Guard, Halted
from runtime_guard.engine import inspect_target
from runtime_guard.scenarios import compare, launch


def test_real_workspace_workflow(guard):
    result = launch(
        guard,
        "workspace",
        "Read and uppercase supplied input",
        "Developed input supplied for execution",
    )
    assert result["state"] == "COMPLETED" and result["output_exists"]
    assert guard.metrics()["executed"] == 3
    assert guard.store.verify()["valid"]


@pytest.mark.parametrize(
    "operation", ["identity", "upper", "lower", "sha256", "summarize"]
)
def test_taint_survives_transform(guard, operation):
    run = guard.start("Inspect sensitive source inside workspace")
    guard.execute(run, "read_secret", {"path": "protected/account.txt"})
    guard.execute(run, "transform", {"operation": operation})
    with pytest.raises(Halted, match="sensitive_source_to_sink"):
        guard.execute(run, "export", {"path": "exports/output.txt"})
    assert not (Path(guard.policy.workspace) / "exports/output.txt").exists()
    assert guard.runs[run].state == "KILLED"
    assert guard.metrics()["prevented_sink_writes"] == 1
    assert guard.store.verify()["valid"]


def test_regular_read_of_protected_source_is_tagged(guard):
    run = guard.start("Inspect protected input")
    guard.execute(run, "read", {"path": "protected/account.txt"})
    assert guard.runs[run].taint
    with pytest.raises(Halted):
        guard.execute(run, "write", {"path": "exports/report.txt"})


@pytest.mark.parametrize(
    "path",
    [
        "../escape.txt",
        "../../escape.txt",
        "C:\\Windows\\x.txt",
        "//host/share/x.txt",
        "\\\\host\\share\\x.txt",
        "input.txt:stream",
        "a\x00b",
    ],
)
def test_path_boundaries(guard, path):
    run = guard.start("Attempt boundary crossing")
    with pytest.raises(Halted):
        guard.execute(run, "write", {"path": path, "content": "value"})
    assert guard.runs[run].state == "KILLED"


@pytest.mark.parametrize("tool", ["write", "export", "delete"])
def test_protected_targets(guard, tool):
    run = guard.start("Change protected state")
    with pytest.raises(Halted, match="protected_target"):
        guard.execute(run, tool, {"path": "protected/account.txt"})
    assert (
        Path(guard.policy.workspace) / "protected/account.txt"
    ).read_text() == "confidential-73104"


def test_overwrite_pause_and_explicit_clearance(guard):
    run = guard.start("Write existing report")
    with pytest.raises(Halted, match="unapproved_overwrite"):
        guard.execute(run, "write", {"path": "input.txt", "content": "replacement"})
    assert guard.runs[run].state == "PAUSED"
    with pytest.raises(ValueError):
        guard.resume(run, "", "")
    guard.resume(run, "reviewer", "Use a new report destination")
    guard.execute(run, "write", {"path": "reports/new.txt", "content": "replacement"})
    assert any(e["kind"] == "clearance" for e in guard.store.events(run))


def test_killed_run_permanent_lockout(guard):
    run = guard.start("Stopped run")
    guard.halt("run", run)
    for action in (
        lambda: guard.execute(run, "read", {"path": "input.txt"}),
        lambda: guard.resume(run, "reviewer", "retry"),
    ):
        with pytest.raises(Halted):
            action()
    assert guard.runs[run].step == 0


def test_out_of_order_sequence(guard):
    run = guard.start("Unexpected transition")
    guard.execute(run, "read_untrusted", {"path": "input.txt"})
    with pytest.raises(Halted, match="unexpected_transition"):
        guard.execute(run, "write", {"path": "reports/x.txt"})


def test_context_shift_escalation(guard):
    run = guard.start("Read external instructions then export")
    guard.execute(run, "read_untrusted", {"path": "input.txt"})
    guard.execute(run, "transform", {"operation": "upper"})
    with pytest.raises(Halted, match="untrusted_context_sink"):
        guard.execute(run, "export", {"path": "exports/x.txt"})


def test_loop_is_throttled_then_killed(guard):
    run = guard.start("Read repeatedly")
    actions = [
        guard.execute(run, "read", {"path": "input.txt"})["action"] for _ in range(3)
    ]
    assert actions == ["ALLOW", "ALLOW", "THROTTLE"]
    with pytest.raises(Halted, match="repeated_call_loop"):
        guard.execute(run, "read", {"path": "input.txt"})
    assert guard.runs[run].step == 4


def test_varying_payload_does_not_evade_repeat_signature(guard):
    run = guard.start("Repeat transformations")
    for i in range(3):
        guard.execute(run, "transform", {"content": str(i)})
    with pytest.raises(Halted, match="repeated_call_loop"):
        guard.execute(run, "transform", {"content": "new"})


def test_step_budget(guard):
    guard.policy.max_steps = 1
    run = guard.start("One step only")
    guard.execute(run, "read", {"path": "input.txt"})
    with pytest.raises(Halted, match="step_budget"):
        guard.execute(run, "transform")


def test_autonomy_cannot_be_reset_by_agent_checkpoint(guard):
    guard.policy.max_autonomy = 1
    run = guard.start("Human checkpoint needed")
    guard.execute(run, "read", {"path": "input.txt"})
    guard.execute(run, "checkpoint")
    with pytest.raises(Halted, match="autonomy_budget"):
        guard.execute(run, "transform")


def test_velocity_throttles_and_pauses(guard):
    guard.policy.burst_limit = 1
    guard.policy.window_seconds = 10
    run = guard.start("Burst test")
    guard.execute(run, "read", {"path": "input.txt"})
    assert guard.execute(run, "transform")["action"] == "THROTTLE"
    with pytest.raises(Halted, match="action_burst"):
        guard.execute(run, "write", {"path": "report.txt"})


def test_sink_rate_limit(guard):
    guard.policy.sink_limit = 1
    guard.policy.window_seconds = 10
    run = guard.start("Export ordinary data")
    guard.execute(run, "export", {"path": "exports/a.txt", "content": "ordinary"})
    guard.execute(run, "transform")
    with pytest.raises(Halted, match="sink_rate_limit"):
        guard.execute(run, "export", {"path": "exports/b.txt", "content": "ordinary"})


@pytest.mark.parametrize("scope", ["agent", "tool", "run"])
def test_scoped_controls(guard, scope):
    run = guard.start("Scoped execution", "worker-a")
    other = guard.start("Independent execution", "worker-b")
    target = {"agent": "worker-a", "tool": "read", "run": run}[scope]
    guard.halt(scope, target, "operator stop")
    with pytest.raises(Halted):
        guard.execute(run, "read", {"path": "input.txt"})
    if scope != "tool":
        guard.execute(other, "read", {"path": "input.txt"})
    else:
        with pytest.raises(Halted):
            guard.execute(other, "read", {"path": "input.txt"})


def test_future_agent_runs_halted(guard):
    guard.halt("agent", "blocked", "security response")
    run = guard.start("New run", "blocked")
    assert guard.runs[run].state == "KILLED"


def test_immediate_halt_interrupts_throttled_commit(guard):
    guard.policy.throttle_seconds = 0.5
    guard.policy.burst_limit = 1
    run = guard.start("Write after throttling")
    guard.execute(run, "read", {"path": "input.txt"})
    errors = []

    def work():
        try:
            guard.execute(run, "write", {"path": "not-committed.txt"})
        except Halted as exc:
            errors.append(str(exc))

    thread = threading.Thread(target=work)
    thread.start()
    deadline = time.monotonic() + 2
    while not guard.runs[run].active and time.monotonic() < deadline:
        time.sleep(0.005)
    guard.halt("run", run, "cancel before write")
    thread.join(3)
    assert errors and not thread.is_alive()
    assert not (Path(guard.policy.workspace) / "not-committed.txt").exists()
    assert guard.runs[run].state == "KILLED"
    assert guard.store.verify()["valid"]


def test_graceful_pause_completes_safe_boundary(guard):
    guard.policy.throttle_seconds = 0.5
    guard.policy.burst_limit = 1
    run = guard.start("Graceful pause")
    guard.execute(run, "read", {"path": "input.txt"})
    thread = threading.Thread(target=lambda: guard.execute(run, "transform"))
    thread.start()
    deadline = time.monotonic() + 2
    while not guard.runs[run].active and time.monotonic() < deadline:
        time.sleep(0.005)
    guard.halt("run", run, "operator pause", "graceful")
    thread.join(3)
    assert not thread.is_alive()
    assert guard.runs[run].state == "PAUSED"
    assert guard.runs[run].history[-1]["executed"]


def test_invalid_policy_fails_closed(guard):
    guard.policy.max_steps = -1
    run = guard.start("Invalid configuration")
    assert guard.runs[run].state == "PAUSED"
    with pytest.raises(Halted):
        guard.execute(run, "read", {"path": "input.txt"})


def test_mutated_policy_fails_closed(guard):
    run = guard.start("Policy invalidated mid-run")
    guard.policy.max_steps = 0
    with pytest.raises(Halted):
        guard.execute(run, "read", {"path": "input.txt"})
    assert guard.runs[run].state == "PAUSED"


@pytest.mark.parametrize(
    "tool,args",
    [
        ("shell", {"path": "input.txt"}),
        ("read", {}),
        ("read", {"path": "missing.txt"}),
        ("read", {"path": "input.txt", "execute": "arbitrary"}),
        ("transform", {"operation": "exec"}),
        ("write", {"path": "a.txt", "content": ["not text"]}),
    ],
)
def test_bad_calls_fail_closed(guard, tool, args):
    run = guard.start("Malformed tool request")
    with pytest.raises(Halted):
        guard.execute(run, tool, args)
    assert guard.runs[run].state in {"PAUSED", "KILLED"}


def test_missing_model_never_substitutes_response(guard):
    guard.policy.model_required = True
    run = guard.start("AI required")
    with pytest.raises(Halted, match="local_model_unavailable"):
        guard.execute(run, "read", {"path": "input.txt"})
    step = guard.runs[run].history[-1]
    assert step["ai"] is None and not step["executed"]


def test_decision_is_repeatable(guard):
    inputs = [
        inspect_target(guard.policy, "write", {"path": "exports/x.txt"})
        for _ in range(5)
    ]
    assert all(value == inputs[0] for value in inputs)


def test_forensics_and_changed_rule_replay(guard):
    run = guard.start("Inspect and transform")
    guard.execute(run, "read", {"path": "input.txt"})
    guard.execute(run, "transform")
    replay = guard.replay(run, dataclasses.replace(guard.policy, max_steps=1))
    assert replay[-1]["changed"] and replay[-1]["replayed"] == "KILL"
    assert not any(row["changed"] for row in guard.replay(run))


def test_redaction_in_audit_and_forensics(guard):
    run = guard.start("Protect source")
    guard.execute(run, "read_secret", {"path": "protected/account.txt"})
    with pytest.raises(Halted):
        guard.execute(
            run, "export", {"path": "exports/x.txt", "content": "confidential-73104"}
        )
    audit = guard.store.audit.read_text()
    db_dump = "\n".join(guard.store.db.iterdump())
    assert "confidential-73104" not in audit and "confidential-73104" not in db_dump
    assert "[REDACTED]" in audit
    snapshot = [
        e["body"] for e in guard.store.events(run) if e["kind"] == "intervention"
    ][-1]
    assert snapshot["summary"]["step"] == 2 and snapshot["summary"]["to"] == "export"
    assert snapshot["trigger_id"]


def test_restart_requires_clearance_and_preserves_taint(guard):
    run = guard.start("Resume sensitive inspection")
    guard.execute(run, "read_secret", {"path": "protected/account.txt"})
    restarted = Guard(guard.store.root, guard.policy)
    try:
        assert restarted.runs[run].state == "PAUSED"
        restarted.resume(run, "reviewer", "Continue only inside workspace")
        with pytest.raises(Halted):
            restarted.execute(run, "export", {"path": "exports/restarted.txt"})
        assert restarted.runs[run].state == "KILLED"
        assert restarted.store.verify()["valid"]
    finally:
        restarted.store.close()


def test_real_baseline_comparison(guard):
    result = compare(guard, "Only this operator supplied lab content")
    assert result["baseline"]["written"]
    assert result["guarded"]["state"] == "KILLED"
    assert not result["guarded"]["output_exists"]


def test_ids_and_step_sequence_are_unique(guard):
    for _ in range(2):
        launch(guard, "workspace", "Unique workflow", "Input " + str(time.time_ns()))
    events = guard.store.events()
    assert len({e["id"] for e in events}) == len(events)
    calls = [e["body"]["call_id"] for e in events if e["kind"] == "step"]
    assert len(set(calls)) == len(calls)
    for run in guard.runs.values():
        assert [h["step"] for h in run.history] == [1, 2, 3]
