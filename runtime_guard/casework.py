"""Audited investigation cases, workflow organization and evidence reports."""

import collections
import difflib
import json

from .investigation import run_annotations, template_history
from .library import incidents, secrets, templates, text, verified
from .store import redact, uid
from .workbench import bookmarks


def revision_matches(expected, actual):
    if type(expected) is not int or expected != actual:
        raise ValueError("Record changed; refresh before saving")


def identifiers(values, minimum, maximum, field):
    if (
        not isinstance(values, list)
        or not minimum <= len(values) <= maximum
        or any(not isinstance(value, str) for value in values)
        or len(set(values)) != len(values)
    ):
        raise ValueError(f"Supply {minimum} to {maximum} different {field}")
    return values


def cases(guard):
    with guard.store.lock:
        latest = {}
        for event in verified(guard):
            if event["kind"] == "investigation_case":
                record = event["body"]["case"]
                latest[record["id"]] = {**record, "saved_ns": event["time_ns"]}
        return sorted(latest.values(), key=lambda row: row["saved_ns"], reverse=True)


def save_case(guard, document, operator, case_id=None, expected_revision=0):
    operator = text(operator, "operator", 120)
    fields = {"title", "summary", "owner", "priority", "status", "run_ids", "tasks"}
    if not isinstance(document, dict) or set(document) != fields:
        raise ValueError("Supply only the supported case fields")
    title = text(document["title"], "case title", 120)
    for key, bound in (("summary", 3000), ("owner", 120)):
        if not isinstance(document[key], str) or len(document[key]) > bound:
            raise ValueError("Invalid case " + key)
    if not isinstance(document["priority"], str) or document["priority"] not in {
        "low",
        "normal",
        "high",
        "urgent",
    }:
        raise ValueError("Choose a case priority")
    if not isinstance(document["status"], str) or document["status"] not in {
        "open",
        "investigating",
        "resolved",
        "archived",
    }:
        raise ValueError("Choose a case status")
    run_ids = identifiers(document["run_ids"], 0, 20, "run IDs")
    if not isinstance(document["tasks"], list) or len(document["tasks"]) > 30:
        raise ValueError("Supply at most thirty case tasks")
    tasks = []
    for task in document["tasks"]:
        if (
            not isinstance(task, dict)
            or set(task) != {"title", "done"}
            or type(task["done"]) is not bool
        ):
            raise ValueError("Tasks require title and boolean done fields")
        tasks.append(
            {"title": text(task["title"], "task title", 200), "done": task["done"]}
        )
    with guard.store.lock:
        latest = {row["id"]: row for row in cases(guard)}
        if case_id is not None and (
            not isinstance(case_id, str) or case_id not in latest
        ):
            raise ValueError("Unknown investigation case")
        current = latest.get(case_id) if case_id else None
        revision_matches(expected_revision, current["revision"] if current else 0)
        known = {row["id"] for row in guard.store.runs()}
        if any(value not in known for value in run_ids):
            raise ValueError("Case references an unknown run")
        safe = redact(
            {
                "title": title,
                "summary": document["summary"],
                "owner": document["owner"],
                "tasks": tasks,
                "operator": operator,
            },
            secrets(guard),
        )
        record = {
            **document,
            **safe,
            "id": case_id or uid(),
            "revision": (current["revision"] if current else 0) + 1,
            "operator": operator,
        }
        record["operator"] = safe["operator"]
        guard.store.append("investigation_case", {"case": record})
        return record


def case_report(guard, case_id):
    with guard.store.lock:
        events = verified(guard)
        case = next((row for row in cases(guard) if row["id"] == case_id), None)
        if case is None:
            raise ValueError("Unknown investigation case")
        runs = {row["id"]: row for row in guard.store.runs()}
        selected = set(case["run_ids"])
        related = [
            e
            for e in events
            if e["run_id"] in selected
            or e["kind"] == "investigation_case"
            and e["body"]["case"]["id"] == case_id
            or e["kind"] == "incident_batch_reviewed"
            and any(r["run_id"] in selected for r in e["body"]["reviews"])
        ]
        steps = [e["body"] for e in related if e["kind"] == "step"]
        return {
            "case": case,
            "integrity": guard.store.verify(),
            "scope": "Compiled from current case membership and verified recorded evidence. Includes the full history of linked runs. No new AI assessment or execution is performed.",
            "summary": {
                "linked_runs": len(selected),
                "calls": len(steps),
                "blocked_calls": sum(not s["executed"] for s in steps),
                "completed_tasks": sum(t["done"] for t in case["tasks"]),
                "total_tasks": len(case["tasks"]),
            },
            "runs": [
                {
                    "record": runs[value],
                    "annotations": run_annotations(guard, value),
                    "bookmarks": bookmarks(guard, value),
                }
                for value in case["run_ids"]
            ],
            "incidents": [row for row in incidents(guard) if row["run_id"] in selected],
            "case_history": [e for e in related if e["kind"] == "investigation_case"],
            "chronology": [
                {
                    "event_id": e["id"],
                    "seq": e["seq"],
                    "kind": e["kind"],
                    "time_ns": e["time_ns"],
                    "run_id": e["run_id"],
                }
                for e in related
            ],
        }


def case_markdown(report):
    # Untrusted prose stays in an indented code block, including HTML and links.
    def quoted(value):
        return (
            "\n".join("    " + line for line in str(value).splitlines())
            or "    (empty)"
        )

    record = report["case"]
    parts = [
        "# Investigation case report",
        quoted(record["title"]),
        report["scope"],
        "## Case details",
        quoted(
            json.dumps(
                {
                    key: record[key]
                    for key in (
                        "id",
                        "revision",
                        "status",
                        "priority",
                        "owner",
                        "summary",
                    )
                },
                indent=2,
            )
        ),
        "## Measured summary",
        quoted(json.dumps(report["summary"], indent=2)),
        "## Tasks",
        quoted(json.dumps(record["tasks"], indent=2)),
        "## Linked run evidence",
        quoted(json.dumps(report["runs"], indent=2)),
        "## Recorded incidents",
        quoted(json.dumps(report["incidents"], indent=2)),
        "## Audit chronology",
        quoted(json.dumps(report["chronology"], indent=2)),
        "## Case revision history",
        quoted(json.dumps(report["case_history"], indent=2)),
    ]
    return "\n\n".join(parts) + "\n"


def organize_template(
    guard, template_id, operator, folder, tags, favorite, archived, expected_revision
):
    operator = text(operator, "operator", 120)
    if not isinstance(folder, str) or len(folder) > 80:
        raise ValueError("Supply a folder label within eighty characters")
    if (
        not isinstance(tags, list)
        or len(tags) > 10
        or type(favorite) is not bool
        or type(archived) is not bool
    ):
        raise ValueError("Supply at most ten tags and boolean favorite/archive fields")
    tags = sorted({text(tag, "tag", 40).casefold() for tag in tags})
    with guard.store.lock:
        current = next(
            (row for row in templates(guard) if row["id"] == template_id), None
        )
        if current is None:
            raise ValueError("Unknown template")
        revision_matches(expected_revision, current["organization"]["revision"])
        record = {
            "template_id": template_id,
            "operator": operator,
            "folder": folder.strip(),
            "tags": tags,
            "favorite": favorite,
            "archived": archived,
            "revision": expected_revision + 1,
        }
        if redact(record, secrets(guard)) != record:
            raise ValueError("Remove sensitive values from template organization")
        guard.store.append("template_organized", record)
        return record


def template_diff(guard, template_id, left, right):
    if type(left) is not int or type(right) is not int or left == right:
        raise ValueError("Choose two different template versions")
    with guard.store.lock:
        history = {row["version"]: row for row in template_history(guard, template_id)}
        if left not in history or right not in history:
            raise ValueError("Unknown template version")
        fields = ("name", "objective", "steps")
        a = {key: history[left][key] for key in fields}
        b = {key: history[right][key] for key in fields}
        return {
            "changed_fields": [key for key in fields if a[key] != b[key]],
            "diff": "\n".join(
                difflib.unified_diff(
                    json.dumps(a, indent=2).splitlines(),
                    json.dumps(b, indent=2).splitlines(),
                    fromfile=f"version {left}",
                    tofile=f"version {right}",
                    lineterm="",
                )
            ),
            "left": a,
            "right": b,
        }


def batch_review(guard, trigger_ids, operator, note):
    trigger_ids = identifiers(trigger_ids, 1, 25, "incident IDs")
    operator, note = text(operator, "operator", 120), text(note, "review note", 2000)
    with guard.store.lock:
        known = {row["trigger_id"]: row for row in incidents(guard)}
        if any(value not in known for value in trigger_ids):
            raise ValueError("Unknown incident; no reviews were recorded")
        safe = redact({"operator": operator, "note": note}, secrets(guard))
        reviews = [
            {"trigger_id": value, "run_id": known[value]["run_id"], **safe}
            for value in trigger_ids
        ]
        guard.store.append("incident_batch_reviewed", {"reviews": reviews})
        return {
            "reviewed": len(reviews),
            "effect": "Review notes recorded together. Run states, labels, quarantine and clearance requirements are unchanged.",
        }


def health(guard):
    with guard.store.lock:
        integrity = guard.store.verify()
        if not integrity["valid"]:
            return {"integrity": integrity, "evidence_available": False}
        events = guard.store.events()
        metadata = dict(guard.model.metadata) if guard.model else {}
        progress = (
            guard.model.snapshot_progress()
            if guard.model and hasattr(guard.model, "snapshot_progress")
            else None
        )
        return {
            "integrity": integrity,
            "evidence_available": True,
            "run_states": dict(
                collections.Counter(row["state"] for row in guard.store.runs())
            ),
            "event_counts": dict(collections.Counter(e["kind"] for e in events)),
            "templates": len(templates(guard)),
            "cases": len(cases(guard)),
            "model_enabled": bool(guard.model),
            "model_required": guard.policy.model_required,
            "model": {
                key: metadata[key]
                for key in ("model_id", "backend", "device", "gpu_layers")
                if key in metadata
            },
            "generation_state": progress.get("state", progress.get("status"))
            if isinstance(progress, dict)
            else None,
            "note": "Current local configuration and verified record counts. This check does not load a model, generate text, benchmark hardware or change runtime controls.",
        }
