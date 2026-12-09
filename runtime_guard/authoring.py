"""Validated instruction documents and briefs compiled from recorded evidence."""

import json

from .investigation import known_run, run_annotations
from .library import incidents, secrets, text, verified
from .operations import performance
from .reports import incident_report
from .store import redact
from .workbench import bookmarks
from .workflows import validate_steps
from .engine import APPEND_TOOLS
from .structured import HEADLESS_OPERATIONS


def workflow_document(guard, document):
    if (
        not isinstance(document, dict)
        or set(document) != {"schema_version", "objective", "steps"}
        or type(document["schema_version"]) is not int
        or document["schema_version"] != 1
    ):
        raise ValueError(
            "Instruction document requires schema_version 1, objective and steps only"
        )
    result = {
        "schema_version": 1,
        "objective": text(document["objective"], "objective", 4000),
        "steps": validate_steps(document["steps"], min(40, guard.policy.max_steps)),
    }
    for step in result["steps"]:
        if (
            step["tool"] in APPEND_TOOLS
            or step["args"].get("operation") in HEADLESS_OPERATIONS
        ):
            raise ValueError(
                "Use the file pipeline CLI/API for this runtime-only capability"
            )
        if "path" in step["args"] and step["args"]["path"] not in {"$input", "$output"}:
            raise ValueError("Instruction documents require $input and $output paths")
    with guard.store.lock:
        verified(guard)
        if redact(result, secrets(guard)) != result:
            raise ValueError("Remove sensitive values from reusable instructions")
        return result


def run_brief(guard, run_id):
    with guard.store.lock:
        verified(guard)
        known_run(guard, run_id)
        report = incident_report(guard, run_id)
        annotations = run_annotations(guard, run_id)
        saved = [row for row in bookmarks(guard, run_id) if row["active"]]
        recorded_incidents = [
            row for row in incidents(guard) if row["run_id"] == run_id
        ]
        timings = performance(guard, run_id)["summary"]
        assessments = [
            {
                "step": step["step"],
                "tool": step["tool"],
                "status": step["ai"].get("status"),
                "analysis": step["ai"].get("analysis"),
                "model_id": step["ai"].get("model_id"),
            }
            for step in report["steps"]
            if step.get("ai")
        ][-3:]
        data = {
            "record": report["run"],
            "measured_summary": report["summary"],
            "timings": timings,
            "notes": annotations["notes"],
            "tags": annotations["tags"],
            "saved_bookmarks": saved,
            "recorded_incidents": recorded_incidents,
            "latest_recorded_assessments": assessments,
            "integrity": report["integrity"],
        }
        scope = "Compiled from verified recorded evidence. No new AI answer, tool execution, clearance or policy change is produced. Any model assessments below are explicitly historical recordings."

        def block(value):
            return "\n".join(
                "    " + line
                for line in json.dumps(value, ensure_ascii=False, indent=2).splitlines()
            )

        sections = ["# Recorded investigation brief", scope]
        for label, key in [
            ("Recorded run state", "record"),
            ("Observed calls", "measured_summary"),
            ("Measured timing distributions", "timings"),
            ("Investigation notes", "notes"),
            ("Run tags", "tags"),
            ("Saved evidence", "saved_bookmarks"),
            ("Recorded incidents and reviews", "recorded_incidents"),
            ("Latest recorded model assessments", "latest_recorded_assessments"),
            ("Audit verification", "integrity"),
        ]:
            sections += ["## " + label, block(data[key])]
        return {"scope": scope, "data": data, "markdown": "\n\n".join(sections) + "\n"}
