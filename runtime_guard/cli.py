import argparse
import dataclasses
import json
import threading
from pathlib import Path

from .engine import Guard, Policy
from .model import pin_model
from .gpu_model import load_model, pin_gpu_model
from .scenarios import SCENARIOS, compare, launch
from .pipeline import capabilities, pipeline_document, read_pipeline, run_pipeline


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Offline AI agent runtime circuit breaker"
    )
    parser.add_argument("--data", default="data")
    parser.add_argument("--workspace")
    parser.add_argument("--manifest", help="Pinned local model manifest")
    parser.add_argument(
        "--policy", help="Local JSON policy overrides (workspace is set by --workspace)"
    )
    parser.add_argument(
        "--rules-only",
        action="store_true",
        help="Explicitly disable AI scoring; recorded in policy",
    )
    parser.add_argument("--timeout", type=float, default=30)
    commands = parser.add_subparsers(dest="command", required=True)
    pin = commands.add_parser("pin-model")
    pin.add_argument("directory")
    pin.add_argument("output")
    gpu_pin = commands.add_parser("pin-gpu-model")
    gpu_pin.add_argument("model")
    gpu_pin.add_argument("runtime")
    gpu_pin.add_argument("output")
    demo = commands.add_parser("run")
    demo.add_argument("scenario", choices=SCENARIOS)
    demo.add_argument("--objective", required=True)
    demo.add_argument("--content", required=True)
    demo.add_argument("--agent", default="cli-agent")
    comparison = commands.add_parser("compare")
    comparison.add_argument("--content", required=True)
    commands.add_parser("list")
    commands.add_parser("verify")
    commands.add_parser("metrics")
    commands.add_parser("capabilities")
    pipeline = commands.add_parser(
        "pipeline", help="Execute a file-backed mediated pipeline"
    )
    pipeline.add_argument("plan", help="Pipeline JSON document")
    pipeline.add_argument(
        "--check",
        action="store_true",
        help="Validate instructions without reading source files or executing tools",
    )
    replay = commands.add_parser("replay")
    replay.add_argument("run_id")
    replay.add_argument("--max-steps", type=int)
    inspect = commands.add_parser("inspect")
    inspect.add_argument("run_id")
    halt = commands.add_parser("halt")
    halt.add_argument("scope", choices=["run", "agent", "tool"])
    halt.add_argument("target")
    halt.add_argument("--reason", required=True)
    halt.add_argument("--mode", choices=["immediate", "graceful"], default="immediate")
    resume = commands.add_parser("resume")
    resume.add_argument("run_id")
    resume.add_argument("--operator", required=True)
    resume.add_argument("--reason", required=True)
    serve = commands.add_parser("serve")
    serve.add_argument("--port", type=int, default=8765)
    args = parser.parse_args(argv)
    model = None
    guard = None
    try:
        if args.command == "pin-model":
            result = pin_model(args.directory, args.output)
        elif args.command == "pin-gpu-model":
            result = pin_gpu_model(args.model, args.runtime, args.output)
        elif args.command == "capabilities":
            result = capabilities()
        else:
            workspace = Path(
                args.workspace or str(Path(args.data) / "workspace")
            ).resolve()
            workspace.mkdir(parents=True, exist_ok=True)
            policy = Policy(str(workspace), model_required=not args.rules_only)
            if args.policy:
                overrides = json.loads(Path(args.policy).read_text(encoding="utf-8"))
                if "workspace" in overrides or "model_required" in overrides:
                    raise ValueError(
                        "Use explicit CLI options for workspace and AI mode"
                    )
                policy = dataclasses.replace(policy, **overrides)
            if args.manifest and not args.rules_only:
                model = load_model(args.manifest, timeout=args.timeout)
            guard = Guard(args.data, policy, model)
            if args.command == "serve":
                from .web import make_server

                server = make_server(guard, port=args.port)
                if model and hasattr(model, "snapshot_progress"):

                    def preload():
                        try:
                            model.warmup()
                        except Exception:
                            pass  # Model records its failure; tool calls continue to fail closed.

                    threading.Thread(target=preload, daemon=True).start()
                print(
                    json.dumps(
                        {
                            "url": f"http://127.0.0.1:{server.server_port}",
                            "model": bool(model),
                            "rules_only": args.rules_only,
                        }
                    ),
                    flush=True,
                )
                try:
                    server.serve_forever()
                finally:
                    server.server_close()
                return 0
            if args.command == "run":
                result = launch(
                    guard, args.scenario, args.objective, args.content, args.agent
                )
            elif args.command == "pipeline":
                document = read_pipeline(args.plan)
                result = (
                    {
                        "valid": True,
                        "plan": pipeline_document(document, policy.max_steps),
                        "scope": "Instruction validation only; source files, filesystem permissions, model decisions and runtime controls are evaluated during execution.",
                    }
                    if args.check
                    else run_pipeline(guard, document)
                )
            elif args.command == "compare":
                result = compare(guard, args.content)
            elif args.command == "verify":
                result = guard.store.verify()
            elif args.command == "metrics":
                result = guard.metrics()
            elif args.command == "list":
                result = guard.store.runs()
            elif args.command == "inspect":
                result = guard.store.events(args.run_id)
            elif args.command == "replay":
                changed = (
                    dataclasses.replace(policy, max_steps=args.max_steps)
                    if args.max_steps
                    else policy
                )
                result = guard.replay(args.run_id, changed)
            elif args.command == "halt":
                guard.halt(args.scope, args.target, args.reason, args.mode)
                result = {"accepted": True}
            elif args.command == "resume":
                guard.resume(args.run_id, args.operator, args.reason)
                result = guard.runs[args.run_id].public()
        print(json.dumps(result, indent=2, ensure_ascii=True))
        return (
            2
            if isinstance(result, dict)
            and (
                result.get("state") in {"KILLED", "PAUSED", "FAILED"}
                or result.get("valid") is False
            )
            else 0
        )
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        print(
            json.dumps(
                {
                    "error_type": type(exc).__name__,
                    "error": "Command failed; check configuration and audit integrity",
                }
            )
        )
        return 1
    finally:
        if model:
            model.close()
        if guard:
            guard.store.close()


if __name__ == "__main__":
    raise SystemExit(main())
