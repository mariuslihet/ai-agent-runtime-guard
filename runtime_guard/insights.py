"""Verified plan reuse and measured daily incident trends."""

import datetime

from .investigation import known_run
from .library import verified
from .workflows import launch_custom, validate_steps


def reusable_plan(guard, run_id):
    with guard.store.lock:
        events = verified(guard)
        known_run(guard, run_id)
        plan = next(
            (
                e["body"]
                for e in events
                if e["run_id"] == run_id and e["kind"] == "workflow_plan"
            ),
            None,
        )
        if not plan or not plan.get("input_path") or not plan.get("output_path"):
            raise ValueError("This run has no reusable recorded custom/template plan")
        steps = validate_steps(plan["steps"], min(40, guard.policy.max_steps))
        for step in steps:
            if "path" not in step["args"]:
                continue
            path = step["args"]["path"]
            if path == plan["input_path"]:
                step["args"]["path"] = "$input"
            elif path == plan["output_path"]:
                step["args"]["path"] = "$output"
            else:
                raise ValueError(
                    "Recorded plan includes other concrete paths; revise it manually before reuse"
                )
        run = next(row for row in guard.store.runs() if row["id"] == run_id)
        return {
            "source_run_id": run_id,
            "objective": run["objective"],
            "agent": run["agent"],
            "steps": steps,
            "scope": "Only recorded instructions are copied. Source text and prior AI responses are not reused. A launch creates a new run under the original agent identity and current controls; the source run stays unchanged.",
        }


def relaunch_plan(guard, plan, objective, content):
    return launch_custom(
        guard,
        objective,
        content,
        plan["steps"],
        agent=plan["agent"],
        source_run_id=plan["source_run_id"],
    )


def daily_trends(guard, days=30, run_id=""):
    if type(days) is not int or not 1 <= days <= 90 or not isinstance(run_id, str):
        raise ValueError("Choose a one-to-ninety-day UTC window and valid run scope")
    with guard.store.lock:
        events = verified(guard)
        if run_id:
            known_run(guard, run_id)
        today = datetime.datetime.now(datetime.timezone.utc).date()
        start = today - datetime.timedelta(days=days - 1)
        rows: dict[str, dict] = {
            str(start + datetime.timedelta(days=index)): {
                "date": str(start + datetime.timedelta(days=index)),
                "calls": 0,
                "blocked_calls": 0,
                "pauses": 0,
                "kills": 0,
                "model_errors": 0,
            }
            for index in range(days)
        }
        for event in events:
            if run_id and event["run_id"] != run_id:
                continue
            date = str(
                datetime.datetime.fromtimestamp(
                    event["time_ns"] / 1e9, datetime.timezone.utc
                ).date()
            )
            if date not in rows:
                continue
            body, row = event["body"], rows[date]
            if event["kind"] == "step":
                row["calls"] += 1
                row["blocked_calls"] += not body["executed"]
                ai = body.get("ai")
                row["model_errors"] += bool(ai and ai.get("status") != "scored")
            elif event["kind"] == "intervention":
                row["pauses"] += body["action"] == "PAUSE"
                row["kills"] += body["action"] == "KILL"
        return {
            "timezone": "UTC",
            "days": days,
            "rows": list(rows.values()),
            "totals": {
                key: sum(row[key] for row in rows.values())
                for key in ("calls", "blocked_calls", "pauses", "kills", "model_errors")
            },
            "note": "Counts come from verified step/intervention events grouped by their UTC date. Empty dates have zero recorded events. Interventions and blocked calls are different measures; model errors count recorded non-scored AI outcomes. No inference or policy change is performed.",
        }
