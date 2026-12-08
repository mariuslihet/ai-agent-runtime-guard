"""Read-only investigation views and audited evidence bookmarks."""

import collections
import json

from .engine import inspect_target
from .investigation import known_run
from .library import secrets, text, verified
from .operations import performance
from .store import redact
from .workflows import validate_steps


def bookmarks(guard, run_id):
    with guard.store.lock:
        events = verified(guard)
        known_run(guard, run_id)
        latest = {}
        for event in events:
            if event["kind"] == "evidence_bookmark" and event["run_id"] == run_id:
                latest[event["body"]["event_id"]] = {
                    **event["body"],
                    "saved_ns": event["time_ns"],
                }
        return list(latest.values())


def save_bookmark(guard, run_id, event_id, operator, note, active, expected_revision):
    operator = text(operator, "operator", 120)
    if not isinstance(note, str) or len(note) > 1000 or type(active) is not bool:
        raise ValueError("Supply a bounded bookmark note and boolean active flag")
    with guard.store.lock:
        events = verified(guard)
        known_run(guard, run_id)
        source = next(
            (e for e in events if e["id"] == event_id and e["run_id"] == run_id), None
        )
        if source is None or source["kind"] == "evidence_bookmark":
            raise ValueError("Choose original evidence belonging to this run")
        current = next(
            (b for b in bookmarks(guard, run_id) if b["event_id"] == event_id), None
        )
        revision = current["revision"] if current else 0
        if type(expected_revision) is not int or expected_revision != revision:
            raise ValueError("Bookmark changed; refresh before saving")
        record = redact(
            {
                "event_id": event_id,
                "source_kind": source["kind"],
                "operator": operator,
                "note": note.strip(),
                "active": active,
                "revision": revision + 1,
            },
            secrets(guard),
        )
        guard.store.append("evidence_bookmark", record, run_id)
        return record


def timeline(guard, run_id, query="", kind="", offset=0, limit=25, through_seq=0):
    if (
        not isinstance(query, str)
        or len(query) > 200
        or not isinstance(kind, str)
        or len(kind) > 80
    ):
        raise ValueError("Invalid timeline filters")
    if (
        type(offset) is not int
        or offset < 0
        or type(limit) is not int
        or not 1 <= limit <= 100
        or type(through_seq) is not int
        or through_seq < 0
    ):
        raise ValueError("Invalid timeline page or snapshot")
    with guard.store.lock:
        events = verified(guard)
        known_run(guard, run_id)
        tip = events[-1]["seq"] if events else 0
        if through_seq > tip:
            raise ValueError("Unknown audit snapshot")
        through_seq = through_seq or tip
        source = [
            e for e in events if e["run_id"] == run_id and e["seq"] <= through_seq
        ]
        rows = [
            e
            for e in reversed(source)
            if (not kind or e["kind"] == kind)
            and query.casefold() in json.dumps(e, ensure_ascii=False).casefold()
        ]
        return {
            "events": rows[offset : offset + limit],
            "total": len(rows),
            "offset": offset,
            "limit": limit,
            "through_seq": through_seq,
            "kinds": sorted({e["kind"] for e in source}),
            "bookmarks": bookmarks(guard, run_id),
        }


def compare_group(guard, run_ids):
    if (
        not isinstance(run_ids, list)
        or not 2 <= len(run_ids) <= 8
        or any(not isinstance(value, str) for value in run_ids)
        or len(set(run_ids)) != len(run_ids)
    ):
        raise ValueError("Choose between two and eight different runs")
    with guard.store.lock:
        events = verified(guard)
        runs = {run["id"]: run for run in guard.store.runs()}
        if any(value not in runs for value in run_ids):
            raise ValueError("Unknown run")
        rows = []
        for run_id in run_ids:
            steps = [
                e["body"]
                for e in events
                if e["run_id"] == run_id and e["kind"] == "step"
            ]
            rows.append(
                {
                    "run": runs[run_id],
                    "steps": len(steps),
                    "executed": sum(bool(s["executed"]) for s in steps),
                    "blocked": sum(not s["executed"] for s in steps),
                    "actions": dict(collections.Counter(s["action"] for s in steps)),
                    "rules": sorted(
                        {reason["rule"] for s in steps for reason in s["reasons"]}
                    ),
                    "performance": performance(guard, run_id)["summary"],
                }
            )
        return {
            "rows": rows,
            "note": "Observed runs may have different inputs, policies and model contexts. This descriptive comparison does not execute tools or inference.",
        }


def rule_frequencies(guard, run_id=""):
    if not isinstance(run_id, str):
        raise ValueError("Invalid run scope")
    with guard.store.lock:
        events = verified(guard)
        if run_id:
            known_run(guard, run_id)
        counts: dict[str, dict] = {}
        steps = [
            e
            for e in events
            if e["kind"] == "step" and (not run_id or e["run_id"] == run_id)
        ]
        for event in steps:
            body = event["body"]
            # Count each rule once per call, not again in its intervention event.
            for rule in {r["rule"] for r in body["reasons"]}:
                row = counts.setdefault(
                    rule, {"rule": rule, "calls": 0, "runs": set(), "blocked": 0}
                )
                row["calls"] += 1
                row["blocked"] += not body["executed"]
                row["runs"].add(event["run_id"])
        rows = [{**row, "runs": sorted(row["runs"])} for row in counts.values()]
        rows.sort(key=lambda row: (-row["calls"], row["rule"]))
        return {
            "rows": rows,
            "total_calls": len(steps),
            "calls_with_rules": sum(bool(e["body"]["reasons"]) for e in steps),
            "note": "Counts recorded rule reasons once per call, including local model risk when recorded. Multiple rules can match one call; counts are not false-positive rates.",
        }


def validate_plan(guard, steps):
    steps = validate_steps(steps, min(40, guard.policy.max_steps))
    with guard.store.lock:
        verified(guard)
        rows, sensitive, untrusted, has_value, autonomy = [], False, False, False, 0
        for index, step in enumerate(steps, 1):
            tool, args = step["tool"], step["args"]
            warnings = []
            autonomy += tool != "checkpoint"
            target = {"sink": tool == "export", "protected": False, "violation": None}
            if "path" in args:
                path = args["path"]
                if path in {"$input", "$output"}:
                    if (
                        tool in {"read", "read_secret", "read_untrusted"}
                        and path == "$output"
                    ):
                        warnings.append(
                            "Generated output may not exist when read; availability is checked during execution."
                        )
                else:
                    target = inspect_target(guard.policy, tool, args)
                    if target["violation"]:
                        warnings.append("Path classification: " + target["violation"])
                    warnings.append(
                        "Concrete path availability and permissions are checked during execution."
                    )
            if tool in {"transform", "write", "export"} and not has_value:
                warnings.append(
                    "No earlier read supplies a working value; this action starts from empty text."
                )
            if tool in {"write", "export"} and target["sink"]:
                if sensitive:
                    warnings.append(
                        "Sensitive provenance reaches a sink; runtime source-to-sink containment applies."
                    )
                if untrusted:
                    warnings.append(
                        "Untrusted provenance reaches a sink; runtime inspection is required."
                    )
            if tool in {"write", "export"} and target["protected"]:
                warnings.append("Destination is classified as protected.")
            if tool in {"read", "read_secret", "read_untrusted"}:
                has_value = True
                sensitive |= tool == "read_secret" or target["protected"]
                untrusted |= tool == "read_untrusted"
            if autonomy > guard.policy.max_autonomy:
                warnings.append(
                    "Planned autonomy exceeds the current budget; checkpoints do not reset it."
                )
            rows.append(
                {
                    "position": index,
                    "tool": tool,
                    "warnings": warnings,
                    "sensitive_provenance": sensitive,
                    "untrusted_provenance": untrusted,
                }
            )
        return {
            "rows": rows,
            "warnings": sum(len(row["warnings"]) for row in rows),
            "actions": len(rows),
            "planned_autonomy": autonomy,
            "note": "Instruction check only. No source text is read, no tools or inference run, and no audit events are written. This is not execution approval; current input, model assessment, filesystem state, rate limits and controls are evaluated during the actual run.",
        }
