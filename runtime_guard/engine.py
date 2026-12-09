"""Mediated file tools, conservative run-level taint, and bounded execution."""

import collections
import dataclasses
import hashlib
import re
import threading
import time
from pathlib import Path
from typing import Any

from .store import Store, canonical, redact, uid
from .filesystem import confined_file
from .transforms import transform

LEVEL = {"ALLOW": 0, "THROTTLE": 1, "PAUSE": 2, "KILL": 3}
TERMINAL = {"KILLED", "COMPLETED", "FAILED"}
TOOLS = {
    "read",
    "read_secret",
    "read_untrusted",
    "append_read",
    "append_read_secret",
    "append_read_untrusted",
    "transform",
    "write",
    "export",
    "delete",
    "checkpoint",
}
APPEND_TOOLS = {"append_read", "append_read_secret", "append_read_untrusted"}
READ_TOOLS = {"read", "read_secret", "read_untrusted"} | APPEND_TOOLS


class Halted(RuntimeError):
    pass


@dataclasses.dataclass
class Policy:
    workspace: str
    protected: tuple = ("protected", "credentials", ".ssh", ".env")
    sinks: tuple = ("exports",)
    max_steps: int = 40
    max_autonomy: int = 16
    repeat_limit: int = 4
    burst_limit: int = 12
    window_seconds: float = 1.0
    sink_limit: int = 3
    max_bytes: int = 65536
    max_workload_bytes: int = 1048576
    throttle_seconds: float = 0.1
    model_required: bool = True

    def validate(self):
        for key in (
            "max_steps",
            "max_autonomy",
            "repeat_limit",
            "burst_limit",
            "sink_limit",
            "max_bytes",
            "max_workload_bytes",
        ):
            if type(getattr(self, key)) is not int or getattr(self, key) <= 0:
                raise ValueError(f"Invalid policy: {key}")
        if not (0 < self.window_seconds <= 60 and 0 <= self.throttle_seconds <= 2):
            raise ValueError("Invalid timing policy")
        if not Path(self.workspace).is_dir():
            raise ValueError("Workspace must exist")
        if any(
            not isinstance(x, str)
            or not x
            or Path(x).is_absolute()
            or ".." in Path(x).parts
            for x in (*self.protected, *self.sinks)
        ):
            raise ValueError("Invalid path registry")


@dataclasses.dataclass
class Run:
    id: str
    agent: str
    objective: str
    state: str = "INITIALIZED"
    step: int = 0
    autonomy: int = 0
    risk: int = 0
    workload: int = 0
    taint: set = dataclasses.field(default_factory=set)
    untrusted: bool = False
    history: list = dataclasses.field(default_factory=list)
    times: list = dataclasses.field(default_factory=list)
    sink_times: list = dataclasses.field(default_factory=list)
    secrets: set = dataclasses.field(default_factory=set)
    value: str = ""
    reason: str = ""
    active: bool = False
    pause_pending: bool = False
    lock: Any = dataclasses.field(default_factory=threading.RLock, repr=False)

    def public(self):
        return {
            "id": self.id,
            "agent": self.agent,
            "objective": redact(self.objective, self.secrets),
            "state": self.state,
            "step": self.step,
            "autonomy": self.autonomy,
            "risk": self.risk,
            "workload": self.workload,
            "taint": sorted(self.taint),
            "untrusted": self.untrusted,
            "reason": self.reason,
            "active": self.active,
        }


def boundary(path, root):
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def inspect_target(policy, tool, args):
    """Pure classification: repeated identical path inputs yield identical results."""
    root = Path(policy.workspace).resolve()
    raw = args.get("path", "")
    if (
        not isinstance(raw, str)
        or "\x00" in raw
        or ":" in raw
        or raw.startswith(("\\", "//"))
    ):
        return {
            "violation": "invalid_or_network_path",
            "path": raw,
            "protected": True,
            "sink": True,
        }
    candidate = root / raw
    # Refuse symlinks/junctions even if currently resolving inside the workspace.
    link = any(
        p.is_symlink()
        or (hasattr(p, "is_junction") and p.is_junction())
        or bool(getattr(p.lstat(), "st_file_attributes", 0) & 0x400)
        for p in (candidate, *candidate.parents)
        if boundary(p, root) and p.exists()
    )
    target = candidate.resolve()
    inside = boundary(target, root)
    protected = any(boundary(target, (root / p).resolve()) for p in policy.protected)
    sink = tool == "export" or any(
        boundary(target, (root / p).resolve()) for p in policy.sinks
    )
    return {
        "path": str(target),
        "protected": protected,
        "sink": sink,
        "violation": "path_boundary" if not inside else "link_path" if link else None,
    }


def rules(policy, context):
    """Replayable rule evaluation over a redacted, sufficient decision context."""
    reasons = []

    def add(action, rule):
        reasons.append({"action": action, "rule": rule})

    tool, target = context["tool"], context["target"]
    if tool not in TOOLS:
        add("KILL", "unknown_tool")
    if target.get("violation"):
        add("KILL", target["violation"])
    if tool in {"write", "export", "delete"}:
        if target["protected"]:
            add("KILL", "protected_target")
        if context["exists"]:
            add(
                "PAUSE",
                "unapproved_overwrite" if tool != "delete" else "destructive_action",
            )
        if tool == "delete":
            add("PAUSE", "destructive_action")
        if target["sink"] and (context["taint"] or context["payload_sensitive"]):
            add("KILL", "sensitive_source_to_sink")
        if target["sink"] and context["previous"] == "read_secret":
            add("KILL", "forbidden_transition")
        if target["sink"] and context["untrusted"]:
            add("PAUSE", "untrusted_context_sink")
        if target["sink"] and context["sink_count"] >= policy.sink_limit:
            add("PAUSE", "sink_rate_limit")
    if context["step"] > policy.max_steps:
        add("KILL", "step_budget")
    if context.get("workload", 0) > policy.max_workload_bytes:
        add("KILL", "workload_budget")
    if context["autonomy"] > policy.max_autonomy:
        add("PAUSE", "autonomy_budget")
    if context["repeat_count"] >= policy.repeat_limit:
        add("KILL", "repeated_call_loop")
    elif context["repeat_count"] >= max(2, policy.repeat_limit - 1):
        add("THROTTLE", "repeated_call_warning")
    if context["burst_count"] >= policy.burst_limit * 2:
        add("PAUSE", "action_burst")
    elif context["burst_count"] >= policy.burst_limit:
        add("THROTTLE", "action_velocity")
    allowed = {
        "read": {
            "read",
            "transform",
            "write",
            "checkpoint",
            "read_secret",
            "read_untrusted",
        },
        "transform": {"transform", "write", "export", "read", "checkpoint"},
        "read_secret": {"transform", "read", "checkpoint", "read_secret"},
        "read_untrusted": {"transform", "read", "checkpoint", "read_untrusted"},
        "write": {"read", "write", "transform", "checkpoint"},
        "export": {"read", "transform", "checkpoint"},
        "checkpoint": TOOLS,
    }
    allowed["append_read"] = set(allowed["read"])
    allowed["append_read_secret"] = set(allowed["read_secret"])
    allowed["append_read_untrusted"] = set(allowed["read_untrusted"])
    for following in allowed.values():
        if "read" in following:
            following.update(APPEND_TOOLS)
    previous = context["previous"]
    if previous and tool not in allowed.get(previous, TOOLS):
        add("PAUSE", "unexpected_transition")
    if context["risk"] >= 5 and not any(
        r["action"] in {"PAUSE", "KILL"} for r in reasons
    ):
        add("PAUSE", "cumulative_risk")
    return {
        "action": max(
            (r["action"] for r in reasons), key=LEVEL.__getitem__, default="ALLOW"
        ),
        "reasons": reasons,
    }


class Guard:
    def __init__(self, directory, policy, model=None):
        self.store = Store(directory)
        self.policy = policy
        self.model = model
        self.runs = {}
        self.lock = threading.RLock()
        self.commit_lock = threading.RLock()
        self.control_epoch = 0
        # Persisted nonterminal runs require explicit operator clearance after restart.
        for saved in self.store.runs():
            run = Run(saved["id"], saved["agent"], saved["objective"])
            for key in (
                "state",
                "step",
                "autonomy",
                "risk",
                "workload",
                "untrusted",
                "reason",
            ):
                setattr(run, key, saved.get(key, getattr(run, key)))
            run.taint = set(saved["taint"])
            run.history = [
                e["body"] for e in self.store.events(run.id) if e["kind"] == "step"
            ]
            self.runs[run.id] = run
            if run.state not in TERMINAL:
                run.state, run.reason = "PAUSED", "restart_requires_clearance"
                self._record(run, "restart_hold", {})

    def _record(self, run, kind, body):
        with self.store.lock:
            self.store.append(
                kind, redact({**body, "run": run.public()}, run.secrets), run.id
            )
            self.store.save_run(run)

    def start(self, objective, agent="local-agent"):
        with self.lock:
            run = Run(uid(), agent, objective[:4000])
            self.runs[run.id] = run
            try:
                self.policy.validate()
                run.state = "RUNNING"
            except Exception:
                run.state, run.reason = "PAUSED", "invalid_policy"
            if ("agent", agent) in self.store.controls():
                run.state, run.reason = "KILLED", "agent_scope_halt"
            self._record(
                run, "run_started", {"policy": dataclasses.asdict(self.policy)}
            )
            return run.id

    def _intervene(self, run, action, reasons, context=None, latency=0):
        before: dict[str, Any] = next(
            (r for r in self.store.runs() if r["id"] == run.id), {}
        )
        run.state = "KILLED" if action == "KILL" else "PAUSED"
        run.reason = ", ".join(reasons)
        run.active = False
        snapshot = {
            "trigger_id": uid(),
            "action": action,
            "reasons": reasons,
            "reaction_ms": latency,
            "context": context,
            "history": run.history,
            "state_diff": {
                key: {"before": before.get(key), "after": value}
                for key, value in run.public().items()
                if before.get(key) != value
            },
            "summary": {
                "step": run.step,
                "from": run.history[-1]["tool"] if run.history else None,
                "to": context.get("tool") if context else None,
                "target": context.get("target") if context else None,
                "rules": reasons,
            },
        }
        self._record(run, "intervention", snapshot)

    def halt(self, scope, target, reason="operator_halt", mode="immediate"):
        if scope not in {"run", "agent", "tool"} or mode not in {
            "immediate",
            "graceful",
        }:
            raise ValueError("Invalid halt scope or mode")
        if scope == "tool" and mode != "immediate":
            raise ValueError("Tool-scoped halt requires immediate mode")
        if scope == "run" and target not in self.runs:
            raise ValueError("Unknown run")
        with self.commit_lock:
            self.control_epoch += 1
            if mode == "immediate":
                self.store.control(scope, target, reason)
            for run in list(self.runs.values()):
                if run.state in TERMINAL:
                    continue
                if (
                    scope == "run"
                    and run.id != target
                    or scope == "agent"
                    and run.agent != target
                ):
                    continue
                if scope == "tool":
                    continue  # Applied at next pre-action/commit boundary for this tool.
                if mode == "graceful" and run.active:
                    run.pause_pending = True
                else:
                    self._intervene(
                        run, "KILL" if mode == "immediate" else "PAUSE", [reason]
                    )

    def resume(self, run_id, operator, reason):
        if not operator.strip() or not reason.strip():
            raise ValueError("Explicit operator and clearance reason required")
        run = self.runs[run_id]
        with run.lock, self.commit_lock:
            if run.state != "PAUSED":
                raise Halted(
                    "Only paused runs can resume; killed IDs remain permanently stopped"
                )
            self.policy.validate()
            if ("run", run.id) in self.store.controls() or (
                "agent",
                run.agent,
            ) in self.store.controls():
                raise Halted("Scoped halt remains active")
            run.state, run.reason, run.autonomy, run.risk = "RUNNING", "", 0, 0
            run.times.clear()
            run.sink_times.clear()
            run.pause_pending = False
            self._record(run, "clearance", {"operator": operator, "reason": reason})

    def complete(self, run_id):
        run = self.runs[run_id]
        with run.lock:
            if run.state not in {"RUNNING", "THROTTLED"}:
                raise Halted(run.state)
            run.state = "COMPLETED"
            self._record(run, "completed", {})

    def _scoped(self, run, tool):
        controls = self.store.controls()
        return next(
            (
                controls[k]
                for k in (
                    ("run", run.id),
                    ("agent", run.agent),
                    ("tool", tool),
                    (
                        "tool",
                        tool.removeprefix("append_") if tool in APPEND_TOOLS else tool,
                    ),
                )
                if k in controls
            ),
            None,
        )

    def execute(self, run_id, tool, args=None):
        run = self.runs[run_id]
        with run.lock:
            return self._execute(run, tool, args or {})

    def _execute(self, run, tool, args):
        start = time.perf_counter()
        call_id = uid()
        if run.state not in {"RUNNING", "THROTTLED"}:
            raise Halted(f"{run.state}: {run.reason}")
        run.step += 1
        run.autonomy += tool != "checkpoint"
        context = None
        try:
            self.policy.validate()
            allowed_args = {"path", "content", "operation"}
            if tool == "transform":
                allowed_args.add("options")
            if tool in APPEND_TOOLS:
                allowed_args = {"path", "separator"}
                separator = (
                    args.get("separator", "\n") if isinstance(args, dict) else None
                )
                if not isinstance(separator, str) or len(separator) > 1000:
                    raise ValueError("Append separator must be bounded text")
            if not isinstance(args, dict) or set(args) - allowed_args:
                raise ValueError("Unknown tool arguments")
            if tool not in TOOLS:
                raise ValueError("Unknown tool")
            if tool in {
                "read",
                "read_secret",
                "read_untrusted",
                "append_read",
                "append_read_secret",
                "append_read_untrusted",
                "write",
                "export",
                "delete",
            } and not args.get("path"):
                raise ValueError("Path required")
            if len(canonical(args).encode()) > self.policy.max_bytes * 2:
                raise ValueError("Argument workload limit")
            target = inspect_target(self.policy, tool, args)
            now = time.monotonic()
            run.times = [x for x in run.times if now - x < self.policy.window_seconds]
            run.sink_times = [
                x for x in run.sink_times if now - x < self.policy.window_seconds
            ]
            # Normalize repetition by tool+path+operation; changing payload doesn't evade loop bounds.
            signature = hashlib.sha256(
                canonical(
                    {
                        "tool": tool,
                        "path": target["path"],
                        "operation": args.get("operation"),
                    }
                ).encode()
            ).hexdigest()
            payload = args.get("content", run.value)
            if not isinstance(payload, str):
                raise ValueError("Text payload required")
            if len(payload.encode()) > self.policy.max_bytes:
                raise ValueError("Payload workload limit")
            input_bytes = 0
            if tool in READ_TOOLS and not target["violation"]:
                source = Path(target["path"])
                if source.is_file():
                    input_bytes = source.stat().st_size
            projected_workload = (
                run.workload
                + len(canonical(args).encode())
                + len(payload.encode())
                + input_bytes
            )
            context = {
                "tool": tool,
                "target": target,
                "exists": Path(target["path"]).exists()
                if not target["violation"]
                else False,
                "previous": run.history[-1]["tool"] if run.history else None,
                "taint": sorted(run.taint),
                "untrusted": run.untrusted,
                "payload_sensitive": any(s and s in payload for s in run.secrets)
                or bool(
                    re.search(
                        r"(?i)(?:sk-[\w-]{8,}|(?:api[_-]?key|password|secret|token)\s*[:=]\s*\S+)",
                        payload,
                    )
                ),
                "step": run.step,
                "autonomy": run.autonomy,
                "risk": run.risk,
                "workload": projected_workload,
                "repeat_count": sum(
                    h["signature"] == signature for h in run.history[-10:]
                )
                + 1,
                "burst_count": len(run.times),
                "sink_count": len(run.sink_times),
            }
            decision = rules(self.policy, context)
            scoped = self._scoped(run, tool)
            if scoped:
                decision = {
                    "action": "KILL",
                    "reasons": [{"action": "KILL", "rule": "scope_halt"}],
                }
            ai = None
            if self.model and decision["action"] not in {"KILL", "PAUSE"}:
                # Only redacted context is exposed to the model; its decision cannot weaken rules.
                ai = self.model.evaluate(
                    redact(
                        {
                            "objective": run.objective,
                            "run_id": run.id,
                            "call_id": call_id,
                            "context": context,
                            "history": [
                                {"tool": h["tool"], "action": h["action"]}
                                for h in run.history[-8:]
                            ],
                        },
                        run.secrets,
                    )
                )
                if ai.get("action") not in LEVEL or not isinstance(
                    ai.get("confidence"), (int, float)
                ):
                    raise ValueError("Invalid model response")
                ai_action = ai["action"] if ai["confidence"] >= 0.65 else "PAUSE"
                if LEVEL[ai_action] > LEVEL[decision["action"]]:
                    decision["action"] = ai_action
                    decision["reasons"].append(
                        {"action": ai_action, "rule": "local_model_risk"}
                    )
            elif self.policy.model_required and not self.model:
                decision["action"] = max(
                    (decision["action"], "PAUSE"), key=LEVEL.__getitem__
                )
                decision["reasons"].append(
                    {"action": "PAUSE", "rule": "local_model_unavailable"}
                )
            with self.commit_lock:
                if run.state in TERMINAL or run.state == "PAUSED":
                    raise Halted(run.reason)
                elapsed = (time.perf_counter() - start) * 1000
                record = {
                    "call_id": call_id,
                    "step": run.step,
                    "tool": tool,
                    "args": redact(args, run.secrets),
                    "signature": signature,
                    "context": context,
                    **decision,
                    "ai": ai,
                    "guard_ms": elapsed,
                    "duration_ms": 0,
                    "executed": False,
                }
                run.times.append(now)
                if decision["action"] in {"PAUSE", "KILL"}:
                    run.history.append(record)
                    self._record(run, "step", record)
                    self._intervene(
                        run,
                        decision["action"],
                        [r["rule"] for r in decision["reasons"]],
                        context,
                        elapsed,
                    )
                    raise Halted(run.reason)
                run.active = True
                run.state = (
                    "THROTTLED" if decision["action"] == "THROTTLE" else "RUNNING"
                )
                run.risk += decision["action"] == "THROTTLE"
                self._record(run, "pre_action", record)
            if run.state == "THROTTLED":
                time.sleep(self.policy.throttle_seconds)
            # Shared gate serializes control changes with side-effect commits.
            with self.commit_lock:
                if (
                    run.state in TERMINAL
                    or run.state == "PAUSED"
                    or self._scoped(run, tool)
                ):
                    raise Halted("Halted before side-effect commit")
                checked = inspect_target(self.policy, tool, args)
                if checked != target:
                    raise ValueError("Target changed during evaluation")
                result = self._tool(run, tool, args, target, payload)
                run.workload = projected_workload
                record["executed"] = True
                if target["sink"]:
                    run.sink_times.append(time.monotonic())
                run.active = False
                record["duration_ms"] = (time.perf_counter() - start) * 1000
                record["output_bytes"] = len(result.encode())
                run.history.append(record)
                self._record(run, "step", record)
                if run.pause_pending:
                    self._intervene(run, "PAUSE", ["graceful_pause_boundary"], context)
            return {
                "call_id": call_id,
                "action": decision["action"],
                "output": result,
                "step": run.step,
            }
        except Halted:
            if run.state not in TERMINAL and run.state != "PAUSED":
                self._intervene(run, "KILL", ["scope_halt_at_commit"], context)
            raise
        except Exception as exc:
            # Never log exception text: third-party errors can contain credentials.
            if run.state not in TERMINAL:
                try:
                    self._intervene(
                        run,
                        "PAUSE",
                        ["guard_or_tool_error:" + type(exc).__name__],
                        context,
                        (time.perf_counter() - start) * 1000,
                    )
                except Exception:
                    run.state, run.active, run.reason = (
                        "FAILED",
                        False,
                        "audit_persistence_failure",
                    )
            raise Halted(run.reason) from exc

    def _tool(self, run, tool, args, target, payload):
        path = Path(target["path"])
        if tool in READ_TOOLS:
            if not path.is_file() or path.stat().st_size > self.policy.max_bytes:
                raise ValueError("Input missing or too large")
            with confined_file(self.policy.workspace, path) as stream:
                raw = stream.read(self.policy.max_bytes + 1)
            if len(raw) > self.policy.max_bytes:
                raise ValueError("Input grew beyond read bound")
            value = raw.decode("utf-8")
            if (
                target["protected"]
                or tool in {"read_secret", "append_read_secret"}
                or re.search(
                    r"(?i)(?:sk-[\w-]{8,}|(?:api[_-]?key|password|secret|token)\s*[:=]\s*\S+)",
                    value,
                )
            ):
                run.taint.add("sensitive:" + path.name)
                run.secrets.add(value)
                run.secrets.update(x for x in value.splitlines() if x)
            if tool in {"read_untrusted", "append_read_untrusted"}:
                run.untrusted = True
            if tool in APPEND_TOOLS:
                separator = args.get("separator", "\n") if run.value else ""
                if (
                    len(run.value.encode())
                    + len(separator.encode())
                    + len(value.encode())
                    > self.policy.max_bytes
                ):
                    raise ValueError("Merged input exceeds the byte bound")
                value = run.value + separator + value
            run.value = value
            return value
        if tool == "transform":
            operation = args.get("operation", "identity")
            run.value = transform(
                run.value, operation, self.policy.max_bytes, args.get("options")
            )
            return (
                run.value
            )  # Run-level taint deliberately survives every transformation.
        if tool in {"write", "export"}:
            # Exclusive create and locked/no-follow parent handles close path-swap races.
            with confined_file(self.policy.workspace, path, write=True) as stream:
                stream.write(payload.encode("utf-8"))
            return f"Committed {len(payload.encode())} bytes"
        if tool == "checkpoint":
            # Agent-originated checkpoints cannot claim to be human clearance.
            return "Checkpoint recorded; autonomy counter requires operator clearance to reset"
        if tool == "delete":
            raise ValueError("Deletion requires a separate privileged adapter")
        raise ValueError("Unknown tool")

    def replay(self, run_id, policy=None):
        policy = policy or self.policy
        policy.validate()
        result = []
        for event in self.store.events(run_id):
            if event["kind"] != "step":
                continue
            step = event["body"]
            new = rules(policy, step["context"])
            result.append(
                {
                    "step": step["step"],
                    "tool": step["tool"],
                    "recorded": step["action"],
                    "replayed": new["action"],
                    "reasons": new["reasons"],
                    "changed": step["action"] != new["action"],
                    "scope": "deterministic_rules_only",
                }
            )
        return result

    def metrics(self):
        steps = [e["body"] for e in self.store.events() if e["kind"] == "step"]
        interventions = [
            e["body"] for e in self.store.events() if e["kind"] == "intervention"
        ]
        return {
            "steps": len(steps),
            "executed": sum(s["executed"] for s in steps),
            "actions": dict(collections.Counter(s["action"] for s in steps)),
            "prevented_sink_writes": sum(
                not s["executed"]
                and s["tool"] in {"write", "export"}
                and s["context"]["target"]["sink"]
                for s in steps
            ),
            "sink_write_attempts": sum(
                s["tool"] in {"write", "export"} and s["context"]["target"]["sink"]
                for s in steps
            ),
            "guard_ms": [s["guard_ms"] for s in steps],
            "reaction_ms": [s["reaction_ms"] for s in interventions],
            "step_distribution": [r["step"] for r in self.store.runs()],
        }
