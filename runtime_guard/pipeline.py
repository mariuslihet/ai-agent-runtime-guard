"""Headless file-backed pipelines over mediated runtime tools."""

from .engine import APPEND_TOOLS, TOOLS
from .library import text, verified
from .transforms import OPERATIONS, PARAMETERIZED
from .workflows import execute_plan, validate_steps
from .structured import strict_json


def pipeline_document(document, limit=40):
    if (
        not isinstance(document, dict)
        or set(document) - {"schema_version", "objective", "agent", "steps"}
        or type(document.get("schema_version")) is not int
        or document["schema_version"] != 1
    ):
        raise ValueError(
            "Pipeline requires schema_version 1, objective, optional agent and steps"
        )
    objective = text(document.get("objective"), "pipeline objective", 4000)
    agent = text(document.get("agent", "pipeline-agent"), "pipeline agent", 120)
    steps = validate_steps(document.get("steps"), min(40, limit))
    if any(step["args"].get("path") in {"$input", "$output"} for step in steps):
        raise ValueError(
            "File pipelines use explicit workspace paths rather than generated-input placeholders"
        )
    return {"schema_version": 1, "objective": objective, "agent": agent, "steps": steps}


def read_pipeline(path):
    with open(path, "rb") as stream:
        raw = stream.read(131073)
    if len(raw) > 131072:
        raise ValueError("Pipeline document exceeds 128 KiB")
    return strict_json(raw.decode("utf-8"))


def run_pipeline(guard, document):
    plan = pipeline_document(document, guard.policy.max_steps)
    with guard.store.lock:
        verified(guard)
    run_id = guard.start(plan["objective"], plan["agent"])
    guard._record(
        guard.runs[run_id],
        "file_pipeline_plan",
        {"steps": plan["steps"], "schema_version": 1},
    )
    result = execute_plan(guard, run_id, plan["steps"])
    result["outputs"] = [
        step["args"]["path"]
        for step in guard.runs[run_id].history
        if step["executed"] and step["tool"] in {"write", "export"}
    ]
    result["recorded_calls"] = len(guard.runs[run_id].history)
    return result


def capabilities():
    return {
        "pipeline_schema_version": 1,
        "tools": sorted(TOOLS - {"delete"}),
        "append_tools": sorted(APPEND_TOOLS),
        "transformations": sorted(set(OPERATIONS) | PARAMETERIZED),
        "limits": {
            "pipeline_document_bytes": 131072,
            "pipeline_actions": 40,
            "structured_rows": 2000,
        },
        "scope": "File pipelines use current workspace files and generate fresh assessments through the configured evaluator. No source text or predefined model responses are supplied by the plan.",
    }
