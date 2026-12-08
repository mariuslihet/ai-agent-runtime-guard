import dataclasses
import json
import urllib.error

import pytest
from test_web_cli import request

from runtime_guard import Guard, Halted
from runtime_guard.operations import (
    controls_view,
    distribution,
    performance,
    quarantine,
    simulate,
)
from runtime_guard.store import redact


def recorded_run(guard):
    run = guard.start(
        "Inspect local document and compute text statistics", "analysis-agent"
    )
    guard.execute(run, "read", {"path": "input.txt"})
    guard.execute(run, "transform", {"operation": "summarize"})
    guard.complete(run)
    return run


def test_simulation_changes_rules_without_side_effects(guard):
    run = recorded_run(guard)
    original_policy = dataclasses.asdict(guard.policy)
    ledger = guard.store.audit.read_bytes()
    run_before = guard.runs[run].public()
    result = simulate(guard, run, {"max_steps": 1})
    assert result["changed_steps"] == 1
    assert result["rows"][1]["current_rules"] == "ALLOW"
    assert result["rows"][1]["candidate_rules"] == "KILL"
    assert result["rows"][1]["candidate_reasons"] == [
        {"action": "KILL", "rule": "step_budget"}
    ]
    assert dataclasses.asdict(guard.policy) == original_policy
    assert guard.runs[run].public() == run_before
    assert guard.store.audit.read_bytes() == ledger
    assert guard.store.verify()["valid"]


@pytest.mark.parametrize(
    "overrides",
    [
        None,
        [],
        {},
        {"workspace": "elsewhere"},
        {"model_required": False},
        {"sinks": []},
        {"max_steps": True},
        {"max_steps": 1.5},
        {"max_steps": 0},
        {"max_steps": -1},
        {"max_steps": 10**400},
        {"window_seconds": float("nan")},
        {"window_seconds": float("inf")},
        {"window_seconds": 61},
        {"throttle_seconds": 3},
    ],
)
def test_simulation_rejects_unsafe_or_invalid_configuration(guard, overrides):
    run = recorded_run(guard)
    ledger = guard.store.audit.read_bytes()
    with pytest.raises(ValueError):
        simulate(guard, run, overrides)
    assert guard.store.audit.read_bytes() == ledger


def test_rules_only_performance_has_no_invented_model_samples(guard):
    run = recorded_run(guard)
    data = performance(guard, run)
    assert len(data["rows"]) == 2
    assert data["summary"]["guard_ms"]["count"] == 2
    assert data["summary"]["inference_ms"]["count"] == 0
    assert data["summary"]["inference_ms"]["median_ms"] is None
    for row in data["rows"]:
        assert row["backend"] is None and row["inference_ms"] is None
        assert row["guard_overhead_ms"] == row["guard_ms"]
        assert row["tool_and_persistence_ms"] >= 0


def test_distribution_empty_and_nearest_rank_p95():
    assert distribution([])["p95_ms"] is None
    assert distribution([1, 2, 3, 4])["median_ms"] == 2.5
    assert distribution([1, 2, 3, 4])["p95_ms"] == 4
    assert (
        distribution(["[REDACTED]", None, float("nan"), float("inf"), 4])["count"] == 1
    )


def test_only_numeric_first_token_telemetry_survives_redaction():
    assert redact({"first_token_ms": 12.5})["first_token_ms"] == 12.5
    assert (
        redact({"first_token_ms": "sensitive-value"})["first_token_ms"] == "[REDACTED]"
    )
    assert redact({"password": 12.5})["password"] == "[REDACTED]"
    assert redact({"access_token": "secret-value"})["access_token"] == "[REDACTED]"


def test_agent_quarantine_is_attributed_and_applies_to_future_runs(guard):
    run = guard.start("Internal document review", "isolated-agent")
    other = guard.start("Other worker", "unrelated-agent")
    quarantine(
        guard, "agent", "isolated-agent", "reviewer", "Contain suspicious behavior"
    )
    assert guard.runs[run].state == "KILLED"
    assert guard.runs[other].state == "RUNNING"
    new = guard.start("Future attempt", "isolated-agent")
    assert guard.runs[new].state == "KILLED"
    control = controls_view(guard)[0]
    assert control["operator"] == "reviewer" and control["target"] == "isolated-agent"
    assert guard.store.verify()["valid"]
    with pytest.raises(Halted):
        guard.resume(run, "reviewer", "Quarantine does not authorize recovery")


def test_tool_quarantine_blocks_all_runs_and_survives_restart(guard):
    first = guard.start("First identity", "first")
    second = guard.start("Second identity", "second")
    quarantine(guard, "tool", "read", "reviewer", "Contain tool access")
    for run in (first, second):
        with pytest.raises(Halted):
            guard.execute(run, "read", {"path": "input.txt"})
        assert guard.runs[run].state == "KILLED"
    restarted = Guard(guard.store.root, guard.policy)
    try:
        assert controls_view(restarted)[0]["operator"] == "reviewer"
        run = restarted.start("New run")
        with pytest.raises(Halted):
            restarted.execute(run, "read", {"path": "input.txt"})
    finally:
        restarted.store.close()


def test_quarantine_redacts_known_source_values(guard):
    run = guard.start("Inspect protected input", "safe-agent")
    guard.execute(run, "read_secret", {"path": "protected/account.txt"})
    quarantine(
        guard,
        "agent",
        "safe-agent",
        "reviewer",
        "Found confidential-73104 in a suspicious flow",
    )
    assert "confidential-73104" not in guard.store.audit.read_text()
    assert "[REDACTED]" in json.dumps(controls_view(guard))


@pytest.mark.parametrize(
    "scope,target,operator,reason",
    [
        ("run", "x", "reviewer", "why"),
        ([], "x", "reviewer", "why"),
        ("agent", "../bad", "reviewer", "why"),
        ("agent", "a", "", "why"),
        ("agent", "a", "reviewer", ""),
        ("tool", "shell", "reviewer", "why"),
    ],
)
def test_invalid_quarantine_does_not_write_audit(
    guard, scope, target, operator, reason
):
    before = len(guard.store.events())
    with pytest.raises(ValueError):
        quarantine(guard, scope, target, operator, reason)
    assert len(guard.store.events()) == before


def test_unattributed_manual_halt_is_not_falsely_attributed(guard):
    quarantine(guard, "tool", "export", "reviewer", "Initial containment")
    guard.halt("tool", "export", "Later manual halt")
    control = controls_view(guard)[0]
    assert control["operator"] is None and control["reason"] == "Later manual halt"


def test_analysis_refuses_tampered_history(guard):
    run = recorded_run(guard)
    guard.store.audit.write_text("{}\n")
    for operation in (
        lambda: performance(guard, run),
        lambda: simulate(guard, run, {"max_steps": 1}),
        lambda: controls_view(guard),
    ):
        with pytest.raises(ValueError):
            operation()


def test_simulation_and_performance_routes(web, guard):
    run = recorded_run(guard)
    _, result = request(
        web, "/api/simulate", {"run_id": run, "overrides": {"max_steps": 1}}
    )
    assert result["changed_steps"] == 1 and guard.policy.max_steps == 40
    _, metrics = request(web, "/api/performance/" + run)
    assert metrics["summary"]["guard_ms"]["count"] == 2
    with pytest.raises(urllib.error.HTTPError) as error:
        request(web, "/api/simulate", {"run_id": run, "overrides": {"protected": []}})
    assert error.value.code == 400


def test_quarantine_route_authentication_and_enforcement(web, guard):
    run = guard.start("Pending identity", "api-quarantine-probe")
    payload = {
        "scope": "agent",
        "target": "api-quarantine-probe",
        "operator": "reviewer",
        "reason": "API containment",
    }
    with pytest.raises(urllib.error.HTTPError) as error:
        request(web, "/api/quarantine", payload, {"Origin": "http://attacker.example"})
    assert error.value.code == 403 and guard.runs[run].state == "RUNNING"
    _, accepted = request(web, "/api/quarantine", payload)
    assert accepted["accepted"] and guard.runs[run].state == "KILLED"
    _, controls = request(web, "/api/controls")
    assert controls["controls"][0]["operator"] == "reviewer"
