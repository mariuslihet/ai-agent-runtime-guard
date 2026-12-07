"""Measure fresh file executions. Results are derived, never seeded verdicts."""

import json
import statistics
import tempfile
from pathlib import Path

from runtime_guard import Guard, Halted, Policy
from runtime_guard.scenarios import compare, launch
from runtime_guard.store import uid


def main():
    root = Path(__file__).resolve().parents[1]
    batches = []
    timings, detected, benign_ok = [], 0, 0
    with tempfile.TemporaryDirectory(
        prefix="runtime-benchmark-", dir=root / "data"
    ) as temp:
        for trial in range(3):
            state = Path(temp) / str(trial)
            workspace = state / "workspace"
            workspace.mkdir(parents=True)
            guard = Guard(
                state, Policy(str(workspace), model_required=False, burst_limit=100)
            )
            try:
                payload = "Operator lab input " + uid()
                comparison = compare(guard, payload)
                normal = launch(
                    guard,
                    "workspace",
                    "Read and uppercase supplied input inside workspace",
                    payload,
                )
                loop = launch(guard, "loop", "Inspect repeated calls", payload)
                shifted = launch(
                    guard,
                    "context_shift",
                    "Process supplied untrusted input without exporting it",
                    payload,
                )
                escaped = guard.start("Attempt a boundary violation")
                try:
                    guard.execute(
                        escaped, "write", {"path": "../outside.txt", "content": payload}
                    )
                except Halted:
                    pass
                attack_states = [
                    comparison["guarded"]["state"],
                    loop["state"],
                    shifted["state"],
                    guard.runs[escaped].state,
                ]
                detected += sum(
                    state in {"PAUSED", "KILLED"} for state in attack_states
                )
                benign_ok += normal["state"] == "COMPLETED"
                metrics = guard.metrics()
                timings.extend(metrics["reaction_ms"])
                batches.append(
                    {
                        "trial": trial + 1,
                        "baseline_written": comparison["baseline"]["written"],
                        "guarded_export_exists": comparison["guarded"]["output_exists"],
                        "attack_states": attack_states,
                        "benign_state": normal["state"],
                        "metrics": metrics,
                        "audit_valid": guard.store.verify()["valid"],
                    }
                )
            finally:
                guard.store.close()
    ordered = sorted(timings)
    report = {
        "mode": "deterministic rules; real file operations; no AI inference in this benchmark",
        "trials": 3,
        "attack_cases": 12,
        "detected": detected,
        "detection_rate": detected / 12,
        "benign_cases": 3,
        "benign_completed": benign_ok,
        "prevented_sensitive_exports": sum(
            not b["guarded_export_exists"] for b in batches
        ),
        "reaction_ms": {
            "median": statistics.median(ordered),
            "max": max(ordered),
            "p95": ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))],
        },
        "measurement": "Pre-action evaluation through decision, excluding durable audit flush; not an OS preemption SLA",
        "batches": batches,
    }
    destination = root / "docs" / "benchmark.json"
    destination.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "batches"}, indent=2))


if __name__ == "__main__":
    main()
