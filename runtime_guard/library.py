"""Audited workflow instructions, recorded comparisons, and incident review."""

import copy
from itertools import zip_longest

from .operations import performance
from .store import redact, uid
from .workflows import launch_custom, validate_steps


def verified(guard):
    if not guard.store.verify()["valid"]:
        raise ValueError("Audit verification must pass before this operation")
    return guard.store.events()


def text(value, field, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"Supply a nonempty {field} within {limit} characters")
    return value.strip()


def secrets(guard):
    return set().union(*(run.secrets for run in guard.runs.values()))


def templates(guard):
    with guard.store.lock:
        records = {}
        organization = {}
        for event in verified(guard):
            if event["kind"] == "workflow_template_saved":
                template = event["body"]["template"]
                records[template["id"]] = {
                    **template,
                    "saved_ns": event["time_ns"],
                    "event_id": event["id"],
                }
            elif event["kind"] == "template_organized":
                organization[event["body"]["template_id"]] = event["body"]
        for identifier, record in records.items():
            record["organization"] = organization.get(
                identifier,
                {
                    "folder": "",
                    "tags": [],
                    "favorite": False,
                    "archived": False,
                    "revision": 0,
                },
            )
        return sorted(records.values(), key=lambda row: row["saved_ns"], reverse=True)


def save_template(
    guard, name, objective, steps, operator, template_id=None, expected_version=None
):
    name, objective, operator = (
        text(name, "template name", 120),
        text(objective, "objective", 4000),
        text(operator, "operator", 120),
    )
    steps = validate_steps(steps, min(40, guard.policy.max_steps))
    for step in steps:
        if "path" in step["args"] and step["args"]["path"] not in {"$input", "$output"}:
            raise ValueError(
                "Reusable file actions must use $input or $output; source text and concrete paths are not saved"
            )
    with guard.store.lock:
        existing = {row["id"]: row for row in templates(guard)}
        if template_id is not None:
            if not isinstance(template_id, str) or template_id not in existing:
                raise ValueError("Unknown template")
            if (
                type(expected_version) is not int
                or expected_version != existing[template_id]["version"]
            ):
                raise ValueError(
                    "Template changed; reload before saving another version"
                )
            version = expected_version + 1
        else:
            template_id, version = uid(), 1
        record = {
            "id": template_id,
            "version": version,
            "name": name,
            "objective": objective,
            "steps": steps,
            "operator": operator,
        }
        if redact(record, secrets(guard)) != record:
            raise ValueError(
                "Remove sensitive values before saving reusable instructions"
            )
        guard.store.append("workflow_template_saved", {"template": record})
        return record


def selected_template(guard, template_id, version):
    if not isinstance(template_id, str):
        raise ValueError("Choose a template")
    candidate = next(
        (row for row in templates(guard) if row["id"] == template_id), None
    )
    if candidate is None or type(version) is not int or candidate["version"] != version:
        raise ValueError("Template changed or does not exist; reload before launching")
    if candidate["organization"]["archived"]:
        raise ValueError(
            "Restore the archived template in the catalog before launching"
        )
    return copy.deepcopy(candidate)


def run_template(guard, definition, content):
    # Each launch gets a new source, output, run ID and fresh guarded/model decisions.
    return launch_custom(
        guard,
        definition["objective"],
        content,
        definition["steps"],
        template_ref={"id": definition["id"], "version": definition["version"]},
    )


def compare_runs(guard, left_id, right_id):
    if (
        not isinstance(left_id, str)
        or not isinstance(right_id, str)
        or left_id == right_id
    ):
        raise ValueError("Choose two different recorded runs")
    with guard.store.lock:
        events = verified(guard)
        runs = {run["id"]: run for run in guard.store.runs()}
        if left_id not in runs or right_id not in runs:
            raise ValueError("Unknown run")

        def steps(run_id):
            rows = []
            for event in events:
                if event["run_id"] == run_id and event["kind"] == "step":
                    step = event["body"]
                    context = step["context"]
                    rows.append(
                        {
                            "step": step["step"],
                            "tool": step["tool"],
                            "args": step["args"],
                            "action": step["action"],
                            "executed": step["executed"],
                            "operation": step["args"].get("operation"),
                            "labels": context["taint"],
                            "untrusted": context["untrusted"],
                            "sink": context["target"]["sink"],
                            "rules": [reason["rule"] for reason in step["reasons"]],
                        }
                    )
            return rows

        rows = []
        for index, (left, right) in enumerate(
            zip_longest(steps(left_id), steps(right_id)), 1
        ):
            changed = (
                left is None
                or right is None
                or any(
                    left[key] != right[key]
                    for key in (
                        "tool",
                        "operation",
                        "action",
                        "executed",
                        "labels",
                        "untrusted",
                        "sink",
                        "rules",
                    )
                )
            )
            rows.append(
                {"position": index, "left": left, "right": right, "changed": changed}
            )
        return {
            "left": runs[left_id],
            "right": runs[right_id],
            "rows": rows,
            "changed_positions": sum(row["changed"] for row in rows),
            "performance": {
                "left": performance(guard, left_id)["summary"],
                "right": performance(guard, right_id)["summary"],
            },
            "scope": "Recorded evidence aligned by step position; not a causal test. Path arguments are shown but generated filenames alone do not mark a decision difference. No tools or inference are executed.",
        }


def incidents(guard):
    with guard.store.lock:
        events = verified(guard)
        reviews: dict[str, list[dict]] = {}
        for event in events:
            batch = (
                [event["body"]]
                if event["kind"] == "incident_reviewed"
                else event["body"]["reviews"]
                if event["kind"] == "incident_batch_reviewed"
                else []
            )
            for review in batch:
                reviews.setdefault(review["trigger_id"], []).append(
                    {**review, "time_ns": event["time_ns"]}
                )
        states = {run["id"]: run["state"] for run in guard.store.runs()}
        rows = []
        for event in reversed(events):
            if event["kind"] != "intervention":
                continue
            body = event["body"]
            context = body.get("context") or {}
            history = reviews.get(body["trigger_id"], [])
            rows.append(
                {
                    "trigger_id": body["trigger_id"],
                    "run_id": event["run_id"],
                    "time_ns": event["time_ns"],
                    "action": body["action"],
                    "reasons": body["reasons"],
                    "step": body["run"]["step"],
                    "tool": context.get("tool"),
                    "state": states.get(event["run_id"]),
                    "reviewed": bool(history),
                    "reviews": history,
                }
            )
        return rows


def review_incident(guard, trigger_id, operator, note):
    operator, note = text(operator, "operator", 120), text(note, "review note", 2000)
    with guard.store.lock:
        incident = next(
            (row for row in incidents(guard) if row["trigger_id"] == trigger_id), None
        )
        if incident is None:
            raise ValueError("Unknown incident")
        record = redact(
            {"trigger_id": trigger_id, "operator": operator, "note": note},
            secrets(guard),
        )
        guard.store.append("incident_reviewed", record, incident["run_id"])
        return {
            "reviewed": True,
            "trigger_id": trigger_id,
            "effect": "Review recorded. Run state, quarantine, taint and clearance requirements are unchanged.",
        }
