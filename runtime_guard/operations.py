"""Verified run analytics, side-effect-free policy comparisons, and scoped containment."""

import dataclasses
import math
import re
import statistics

from .engine import TOOLS
from .store import redact

SIMULATION_FIELDS = {
    "max_steps",
    "max_autonomy",
    "repeat_limit",
    "burst_limit",
    "sink_limit",
    "max_bytes",
    "max_workload_bytes",
    "window_seconds",
    "throttle_seconds",
}


def verified_events(guard, run_id):
    if run_id not in guard.runs:
        raise ValueError("Unknown run")
    if not guard.store.verify()["valid"]:
        raise ValueError("Audit verification must pass before analysis")
    return guard.store.events(run_id)


def measured(value):
    return (
        value
        if type(value) in {int, float} and 0 <= value <= 1e12 and math.isfinite(value)
        else None
    )


def distribution(values):
    values = [value for value in values if measured(value) is not None]
    if not values:
        return {
            "count": 0,
            "min_ms": None,
            "median_ms": None,
            "p95_ms": None,
            "max_ms": None,
        }
    values = sorted(values)
    return {
        "count": len(values),
        "min_ms": values[0],
        "median_ms": statistics.median(values),
        "p95_ms": values[math.ceil(0.95 * len(values)) - 1],
        "max_ms": values[-1],
    }


def performance(guard, run_id):
    with guard.store.lock:
        events = verified_events(guard, run_id)
        rows = []
        for event in events:
            if event["kind"] != "step":
                continue
            step = event["body"]
            ai = step.get("ai")
            evaluation = measured(ai.get("evaluation_ms")) if ai else 0
            rows.append(
                {
                    "step": step["step"],
                    "tool": step["tool"],
                    "action": step["action"],
                    "executed": step["executed"],
                    "guard_ms": step["guard_ms"],
                    "guard_overhead_ms": max(0, step["guard_ms"] - evaluation)
                    if evaluation is not None
                    else None,
                    "inference_ms": measured(ai.get("inference_ms")) if ai else None,
                    "first_token_ms": measured(ai.get("first_token_ms"))
                    if ai
                    else None,
                    "evaluation_ms": evaluation if ai else None,
                    "backend": ai.get("backend", "transformers-cpu") if ai else None,
                    "model_status": ai.get("status") if ai else None,
                    "duration_ms": step["duration_ms"] if step["executed"] else None,
                    "tool_and_persistence_ms": max(
                        0, step["duration_ms"] - step["guard_ms"]
                    )
                    if step["executed"]
                    else None,
                }
            )
        summary = {
            field: distribution([row[field] for row in rows if row[field] is not None])
            for field in (
                "guard_ms",
                "inference_ms",
                "first_token_ms",
                "guard_overhead_ms",
                "tool_and_persistence_ms",
            )
        }
        return {
            "run_id": run_id,
            "rows": rows,
            "summary": summary,
            "note": "Observed samples; guard overhead excludes model evaluation. Tool/persistence time excludes the final audit flush. Small-sample p95 is not a service-level guarantee.",
        }


def simulate(guard, run_id, overrides):
    if (
        not isinstance(overrides, dict)
        or not overrides
        or set(overrides) - SIMULATION_FIELDS
    ):
        raise ValueError("Change only supported numeric policy thresholds")
    for key, value in overrides.items():
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not 0 <= value <= 100000000
            or not math.isfinite(value)
        ):
            raise ValueError("Policy thresholds must be bounded finite numbers")
        if key not in {"window_seconds", "throttle_seconds"} and type(value) is not int:
            raise ValueError("Count and byte thresholds require integers")
    with guard.store.lock:
        verified_events(guard, run_id)
        candidate = dataclasses.replace(guard.policy, **overrides)
        candidate.validate()
        before, after = guard.replay(run_id), guard.replay(run_id, candidate)
        rows = [
            {
                "step": a["step"],
                "tool": a["tool"],
                "recorded": a["recorded"],
                "current_rules": a["replayed"],
                "candidate_rules": b["replayed"],
                "changed": a["replayed"] != b["replayed"],
                "current_reasons": a["reasons"],
                "candidate_reasons": b["reasons"],
            }
            for a, b in zip(before, after)
        ]
        return {
            "run_id": run_id,
            "overrides": overrides,
            "active_values": {key: getattr(guard.policy, key) for key in overrides},
            "changed_steps": sum(row["changed"] for row in rows),
            "rows": rows,
            "scope": "Recorded contexts and deterministic rules only; no model inference, execution, audit writes, or active policy changes.",
        }


def quarantine(guard, scope, target, operator, reason):
    if not isinstance(scope, str) or scope not in {"agent", "tool"}:
        raise ValueError("Choose agent or tool quarantine")
    if not isinstance(target, str) or not re.fullmatch(
        r"[A-Za-z0-9_.:-]{1,120}", target
    ):
        raise ValueError("Use a bounded agent ID or registered tool name")
    if scope == "tool" and target not in TOOLS:
        raise ValueError("Unknown tool")
    if (
        not isinstance(operator, str)
        or not operator.strip()
        or len(operator) > 120
        or not isinstance(reason, str)
        or not reason.strip()
        or len(reason) > 1000
    ):
        raise ValueError("Operator and reason are required within their length bounds")
    with guard.commit_lock, guard.store.lock:
        sensitive = set().union(*(run.secrets for run in guard.runs.values()))
        clean = redact(
            {"scope": scope, "target": target, "operator": operator, "reason": reason},
            sensitive,
        )
        # Preserve the exact target ID for enforcement. Operator/reason are redacted.
        clean["target"] = target
        guard.store.append("operator_quarantine", clean)
        guard.halt(scope, target, clean["reason"])
    return {
        "accepted": True,
        "scope": scope,
        "target": target,
        "effect": "Persistent containment. Already killed runs cannot resume; tool controls block subsequent commits.",
    }


def controls_view(guard):
    with guard.store.lock:
        if not guard.store.verify()["valid"]:
            raise ValueError("Audit verification must pass before reading controls")
        events = guard.store.events()
        rows = {}
        previous = None
        for event in events:
            if event["kind"] == "scope_halt":
                body = event["body"]
                actor = (
                    previous["body"].get("operator")
                    if previous and previous["kind"] == "operator_quarantine"
                    else None
                )
                rows[(body["scope"], body["target"])] = {
                    **body,
                    "operator": actor,
                    "event_id": event["id"],
                    "time_ns": event["time_ns"],
                }
            previous = event
        return list(rows.values())
