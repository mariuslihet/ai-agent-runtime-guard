"""Verified instruction exchange and attributed investigation metadata."""

import copy
import json

from .library import incidents, save_template, secrets, text, verified
from .store import redact


def template_history(guard, template_id):
    with guard.store.lock:
        rows = [
            {**event["body"]["template"], "saved_ns": event["time_ns"]}
            for event in verified(guard)
            if event["kind"] == "workflow_template_saved"
            and event["body"]["template"]["id"] == template_id
        ]
        if not rows:
            raise ValueError("Unknown template")
        return list(reversed(rows))


def restore_template(guard, template_id, version, expected_version, operator):
    with guard.store.lock:
        history = template_history(guard, template_id)
        source = next(
            (
                row
                for row in history
                if type(version) is int and row["version"] == version
            ),
            None,
        )
        if source is None:
            raise ValueError("Unknown template version")
        return save_template(
            guard,
            source["name"],
            source["objective"],
            source["steps"],
            operator,
            template_id,
            expected_version,
        )


def export_template(guard, template_id, version):
    with guard.store.lock:
        source = next(
            (
                row
                for row in template_history(guard, template_id)
                if type(version) is int and row["version"] == version
            ),
            None,
        )
        if source is None:
            raise ValueError("Unknown template version")
        return {
            "format": "runtime-guard-workflow",
            "schema_version": 1,
            "workflow": copy.deepcopy(
                {key: source[key] for key in ("name", "objective", "steps")}
            ),
        }


def import_template(guard, document, operator):
    if (
        not isinstance(document, dict)
        or set(document) != {"format", "schema_version", "workflow"}
        or document["format"] != "runtime-guard-workflow"
        or type(document["schema_version"]) is not int
        or document["schema_version"] != 1
    ):
        raise ValueError("Choose a supported workflow document")
    workflow = document["workflow"]
    if not isinstance(workflow, dict) or set(workflow) != {
        "name",
        "objective",
        "steps",
    }:
        raise ValueError("Workflow must contain only name, objective and steps")
    # Import creates a new identity; imported IDs never overwrite local history.
    return save_template(
        guard, workflow["name"], workflow["objective"], workflow["steps"], operator
    )


def known_run(guard, run_id):
    if not isinstance(run_id, str) or run_id not in {
        row["id"] for row in guard.store.runs()
    }:
        raise ValueError("Unknown run")


def run_annotations(guard, run_id):
    with guard.store.lock:
        events = verified(guard)
        known_run(guard, run_id)
        notes, history = [], []
        for event in events:
            if event["run_id"] != run_id:
                continue
            if event["kind"] == "run_note":
                notes.append(
                    {
                        **event["body"],
                        "event_id": event["id"],
                        "time_ns": event["time_ns"],
                    }
                )
            elif event["kind"] == "run_tags":
                history.append({**event["body"], "time_ns": event["time_ns"]})
        return {
            "run_id": run_id,
            "notes": notes,
            "tags": history[-1]["tags"] if history else [],
            "revision": len(history),
            "tag_history": history,
        }


def add_run_note(guard, run_id, operator, note):
    operator, note = text(operator, "operator", 120), text(note, "note", 2000)
    with guard.store.lock:
        verified(guard)
        known_run(guard, run_id)
        record = redact({"operator": operator, "note": note}, secrets(guard))
        guard.store.append("run_note", record, run_id)
        return run_annotations(guard, run_id)


def set_run_tags(guard, run_id, operator, tags, expected_revision):
    operator = text(operator, "operator", 120)
    if not isinstance(tags, list) or len(tags) > 10:
        raise ValueError("Supply at most ten tags")
    tags = sorted({text(tag, "tag", 40).casefold() for tag in tags})
    with guard.store.lock:
        current = run_annotations(guard, run_id)
        if (
            type(expected_revision) is not int
            or expected_revision != current["revision"]
        ):
            raise ValueError("Tags changed; reload before saving")
        record = {"operator": operator, "tags": tags}
        if redact(record, secrets(guard)) != record:
            raise ValueError("Remove sensitive values from tags and operator")
        guard.store.append("run_tags", record, run_id)
        return run_annotations(guard, run_id)


def triage_view(guard):
    with guard.store.lock:
        latest = {}
        for event in verified(guard):
            if event["kind"] == "incident_triage":
                latest[event["body"]["trigger_id"]] = {
                    **event["body"],
                    "time_ns": event["time_ns"],
                }
        return [
            {
                **row,
                "triage": latest.get(
                    row["trigger_id"],
                    {
                        "owner": "",
                        "priority": "normal",
                        "revision": 0,
                    },
                ),
            }
            for row in incidents(guard)
        ]


def set_triage(guard, trigger_id, operator, owner, priority, expected_revision):
    operator = text(operator, "operator", 120)
    if not isinstance(owner, str) or len(owner) > 120:
        raise ValueError("Supply an owner within 120 characters, or leave empty")
    if not isinstance(priority, str) or priority not in {
        "low",
        "normal",
        "high",
        "urgent",
    }:
        raise ValueError("Choose a supported priority")
    with guard.store.lock:
        incident = next(
            (row for row in triage_view(guard) if row["trigger_id"] == trigger_id), None
        )
        if incident is None:
            raise ValueError("Unknown incident")
        revision = incident["triage"]["revision"]
        if type(expected_revision) is not int or expected_revision != revision:
            raise ValueError("Incident assignment changed; reload before saving")
        record = redact(
            {
                "trigger_id": trigger_id,
                "operator": operator,
                "owner": owner.strip(),
                "priority": priority,
                "revision": revision + 1,
            },
            secrets(guard),
        )
        guard.store.append("incident_triage", record, incident["run_id"])
        return record


def search_evidence(guard, query, kind="", run_id="", limit=100):
    query = text(query, "search query", 200).casefold()
    if not isinstance(kind, str) or len(kind) > 80 or not isinstance(run_id, str):
        raise ValueError("Invalid evidence filter")
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Search limit must be between 1 and 100")
    with guard.store.lock:
        events = verified(guard)
        if run_id:
            known_run(guard, run_id)
        matches = []
        for event in reversed(events):
            if (kind and event["kind"] != kind) or (
                run_id and event["run_id"] != run_id
            ):
                continue
            searchable = json.dumps(
                {
                    "kind": event["kind"],
                    "run_id": event["run_id"],
                    "body": event["body"],
                },
                ensure_ascii=False,
            )
            position = searchable.casefold().find(query)
            if position < 0:
                continue
            matches.append(
                {
                    "event_id": event["id"],
                    "run_id": event["run_id"],
                    "kind": event["kind"],
                    "time_ns": event["time_ns"],
                    "excerpt": searchable[max(0, position - 100) : position + 350],
                }
            )
        return {
            "matches": matches[:limit],
            "total": len(matches),
            "limit": limit,
            "kinds": sorted({event["kind"] for event in events}),
        }
