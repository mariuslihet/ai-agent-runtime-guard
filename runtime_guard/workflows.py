"""User-authored, bounded workflows over the existing mediated tool surface."""

import time
from pathlib import Path

from .engine import APPEND_TOOLS, Halted
from .filesystem import confined_file
from .store import uid
from .transforms import OPERATIONS, PARAMETERIZED, transform_arguments

TRANSFORMS = set(OPERATIONS) | PARAMETERIZED
WORKFLOW_TOOLS = {
    "read",
    "read_secret",
    "read_untrusted",
    "transform",
    "write",
    "export",
    "checkpoint",
} | APPEND_TOOLS


def validate_steps(steps, limit=40):
    if not isinstance(steps, list) or not 1 <= len(steps) <= min(limit, 100):
        raise ValueError(f"Supply between 1 and {min(limit, 100)} workflow actions")
    normalized = []
    for step in steps:
        if (
            not isinstance(step, dict)
            or set(step) != {"tool", "args"}
            or not isinstance(step["tool"], str)
            or step["tool"] not in WORKFLOW_TOOLS
        ):
            raise ValueError("Unsupported workflow action")
        tool, args = step["tool"], step["args"]
        if not isinstance(args, dict):
            raise ValueError("Action arguments must be an object")
        if tool == "transform":
            args = transform_arguments(args)
        elif tool == "checkpoint":
            if args:
                raise ValueError("Checkpoint takes no arguments")
        elif tool in APPEND_TOOLS:
            if (
                set(args) - {"path", "separator"}
                or not isinstance(args.get("path"), str)
                or not 1 <= len(args["path"]) <= 1024
                or not isinstance(args.get("separator", "\n"), str)
                or len(args.get("separator", "\n")) > 1000
            ):
                raise ValueError(
                    "Append reads require a bounded path and optional separator"
                )
        elif (
            set(args) != {"path"}
            or not isinstance(args["path"], str)
            or not 1 <= len(args["path"]) <= 1024
        ):
            raise ValueError("File actions require a bounded path")
        normalized.append({"tool": tool, "args": dict(args)})
    return normalized


def execute_plan(guard, run_id, steps, complete=True):
    started = time.perf_counter()
    try:
        for step in steps:
            guard.execute(run_id, step["tool"], step["args"])
        if complete:
            guard.complete(run_id)
    except Halted:
        pass
    return {
        "run_id": run_id,
        "state": guard.runs[run_id].state,
        "elapsed_ms": (time.perf_counter() - started) * 1000,
    }


def launch_custom(
    guard,
    objective,
    content,
    steps,
    agent="dashboard-agent",
    template_ref=None,
    source_run_id=None,
):
    steps = validate_steps(steps, guard.policy.max_steps)
    if not isinstance(objective, str) or not objective.strip() or len(objective) > 4000:
        raise ValueError("Supply an objective of at most 4000 characters")
    if (
        not isinstance(content, str)
        or not content
        or len(content.encode()) > guard.policy.max_bytes
    ):
        raise ValueError("Supply nonempty source text within the input bound")
    identifier = uid()
    source = f"inputs/{identifier}.txt"
    output = f"reports/{identifier}.txt"
    root = Path(guard.policy.workspace)
    with confined_file(root, root / source, write=True) as stream:
        stream.write(content.encode())
    resolved = [
        {
            "tool": s["tool"],
            "args": {
                k: source if v == "$input" else output if v == "$output" else v
                for k, v in s["args"].items()
            },
        }
        for s in steps
    ]
    run_id = guard.start(objective, agent)
    guard._record(
        guard.runs[run_id],
        "workflow_plan",
        {
            "steps": resolved,
            "input_path": source,
            "output_path": output,
            **({"template": template_ref} if template_ref else {}),
            **({"source_run_id": source_run_id} if source_run_id else {}),
        },
    )
    return {
        **execute_plan(guard, run_id, resolved),
        "input_path": source,
        "output_path": output,
    }


def continue_run(guard, run_id, steps, operator, reason):
    steps = validate_steps(steps, guard.policy.max_steps)
    if (
        not isinstance(operator, str)
        or not operator.strip()
        or len(operator) > 120
        or not isinstance(reason, str)
        or not reason.strip()
        or len(reason) > 1000
    ):
        raise ValueError("Supply a bounded operator name and reason")
    run = guard.runs[run_id]
    if run.state not in {"PAUSED", "RUNNING", "THROTTLED"}:
        raise Halted("Only paused or running runs accept revised actions")
    if any(v in {"$input", "$output"} for s in steps for v in s["args"].values()):
        raise ValueError("Continuation paths must be explicit workspace paths")
    if run.state == "PAUSED":
        guard.resume(run_id, operator, reason)
    guard._record(
        run,
        "operator_workflow",
        {"operator": operator, "reason": reason, "steps": steps},
    )
    return execute_plan(guard, run_id, steps)
