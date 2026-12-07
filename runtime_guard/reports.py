"""Incident reports computed exclusively from verified recorded evidence."""

import csv
import io


def incident_report(guard, run_id):
    with guard.store.lock:
        return _incident_report(guard, run_id)


def _incident_report(guard, run_id):
    integrity = guard.store.verify()
    if not integrity["valid"]:
        raise ValueError("Cannot export an unverified audit history")
    events = guard.store.events(run_id)
    if not events:
        raise KeyError("Unknown run")
    run = next(e["body"]["run"] for e in reversed(events) if "run" in e["body"])
    steps = [e["body"] for e in events if e["kind"] == "step"]
    interventions = [e["body"] for e in events if e["kind"] == "intervention"]
    return {
        "run": run,
        "integrity": integrity,
        "summary": {
            "recorded_steps": len(steps),
            "executed_steps": sum(s["executed"] for s in steps),
            "blocked_steps": sum(not s["executed"] for s in steps),
            "interventions": len(interventions),
            "guard_ms": [s["guard_ms"] for s in steps],
        },
        "steps": steps,
        "interventions": interventions,
        "clearances": [e["body"] for e in events if e["kind"] == "clearance"],
        "replay": guard.replay(run_id),
        "events": events,
    }


def report_csv(report):
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["step", "tool", "path", "action", "executed", "guard_ms", "rules"])
    for step in report["steps"]:
        row = [
            step["step"],
            step["tool"],
            step["args"].get("path", ""),
            step["action"],
            step["executed"],
            step["guard_ms"],
            "; ".join(r["rule"] for r in step["reasons"]),
        ]
        # Prevent spreadsheet formula execution for attacker-controlled paths.
        writer.writerow(
            [
                "'" + v
                if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@"))
                else v
                for v in row
            ]
        )
    return output.getvalue()
