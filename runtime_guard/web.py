"""Loopback-only dashboard. Same-origin authenticated mutations; no remote assets."""

import hmac
import dataclasses
from functools import partial
import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, cast
from urllib.parse import urlsplit, parse_qs

from .engine import Halted
from .scenarios import SCENARIOS, launch
from .workflows import launch_custom, continue_run, validate_steps
from .reports import incident_report, report_csv


def make_server(guard, host="127.0.0.1", port=8765):
    if host != "127.0.0.1":
        raise ValueError("Dashboard must bind to IPv4 loopback")
    token = secrets.token_urlsafe(32)
    jobs: dict[str, Any] = {}
    job_lock = threading.Lock()
    page = Path(__file__).with_name("dashboard.html").read_text(encoding="utf-8")
    features = Path(__file__).with_name("features.js").read_text(encoding="utf-8")
    # One launcher at a time bounds local inference and mutable fixture work.
    launch_lock = threading.Lock()

    def submit(action):
        if not launch_lock.acquire(blocking=False):
            return None
        from .store import uid

        job_id = uid()
        with job_lock:
            jobs[job_id] = {"state": "RUNNING"}

        def work():
            try:
                result = action()
                with job_lock:
                    jobs[job_id] = {"state": "FINISHED", "result": result}
            except Exception as exc:
                with job_lock:
                    jobs[job_id] = {"state": "FAILED", "error_type": type(exc).__name__}
            finally:
                launch_lock.release()

        threading.Thread(target=work, daemon=True).start()
        return job_id

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, value, status=200, html=False, mime=None, filename=None):
            payload = (
                value if html or mime else json.dumps(value, ensure_ascii=True)
            ).encode("utf-8")
            self.send_response(status)
            self.send_header(
                "Content-Type",
                mime or ("text/html; charset=utf-8" if html else "application/json"),
            )
            if filename:
                self.send_header(
                    "Content-Disposition", f'attachment; filename="{filename}"'
                )
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
            )
            self.end_headers()
            self.wfile.write(payload)

        def valid_host(self):
            return (
                self.headers.get("Host")
                == f"127.0.0.1:{cast(ThreadingHTTPServer, self.server).server_port}"
            )

        def do_GET(self):
            if not self.valid_host():
                return self.send({"error": "Host rejected"}, 403)
            if self.path == "/":
                return self.send(page.replace("__SESSION_TOKEN__", token), html=True)
            if self.path == "/features.js":
                return self.send(features, mime="text/javascript; charset=utf-8")
            if self.headers.get("X-Guard-Token") != token:
                return self.send({"error": "Session token required"}, 403)
            if self.path == "/api/state":
                with job_lock:
                    tasks = dict(jobs)
                return self.send(
                    {
                        "runs": guard.store.runs(),
                        "metrics": guard.metrics(),
                        "integrity": guard.store.verify(),
                        "scenarios": SCENARIOS,
                        "policy": dataclasses.asdict(guard.policy),
                        "jobs": tasks,
                        "model": {
                            "enabled": bool(guard.model),
                            "required": guard.policy.model_required,
                            "metadata": dict(guard.model.metadata)
                            if guard.model
                            else None,
                            "progress": guard.model.snapshot_progress()
                            if guard.model and hasattr(guard.model, "snapshot_progress")
                            else None,
                        },
                    }
                )
            if self.path.startswith("/api/report/"):
                parsed = urlsplit(self.path)
                run_id = parsed.path.removeprefix("/api/report/")
                if run_id not in guard.runs:
                    return self.send({"error": "Unknown run"}, 404)
                format = parse_qs(parsed.query).get("format", ["json"])[0]
                if format not in {"json", "csv"}:
                    return self.send({"error": "Choose JSON or CSV"}, 400)
                try:
                    report = incident_report(guard, run_id)
                except ValueError:
                    return self.send(
                        {"error": "Audit integrity must pass before export"}, 409
                    )
                return self.send(
                    report_csv(report)
                    if format == "csv"
                    else json.dumps(report, indent=2),
                    mime="text/csv; charset=utf-8"
                    if format == "csv"
                    else "application/json",
                    filename=f"runtime-incident-{run_id}.{format}",
                )
            if self.path.startswith("/api/run/"):
                run_id = self.path.removeprefix("/api/run/")
                if run_id not in guard.runs:
                    return self.send({"error": "Unknown run"}, 404)
                return self.send(
                    {
                        "run": guard.runs[run_id].public(),
                        "events": guard.store.events(run_id),
                        "replay": guard.replay(run_id),
                    }
                )
            return self.send({"error": "Not found"}, 404)

        def do_POST(self):
            origin = (
                f"http://127.0.0.1:{cast(ThreadingHTTPServer, self.server).server_port}"
            )
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if (
                    not 0 < length <= 131072
                    or self.headers.get("Content-Type") != "application/json"
                ):
                    return self.send({"error": "Bounded JSON body required"}, 400)
                # Consume the bounded body before rejection so Windows does not
                # reset a connection with unread request bytes and lose the 403.
                self.connection.settimeout(3)
                raw = self.rfile.read(length)
                if (
                    not self.valid_host()
                    or self.headers.get("Origin") != origin
                    or not hmac.compare_digest(
                        self.headers.get("X-Guard-Token", ""), token
                    )
                ):
                    return self.send({"error": "Same-origin session required"}, 403)
                body = json.loads(raw)
                if not isinstance(body, dict):
                    raise ValueError("JSON object required")
                if self.path in {"/api/custom", "/api/continue"}:
                    steps = validate_steps(body.get("steps"), guard.policy.max_steps)
                    if self.path == "/api/custom":
                        if (
                            not isinstance(body.get("objective"), str)
                            or not body["objective"].strip()
                            or len(body["objective"]) > 4000
                            or not isinstance(body.get("content"), str)
                            or not body["content"]
                            or len(body["content"].encode()) > guard.policy.max_bytes
                        ):
                            raise ValueError(
                                "Supply a bounded objective and source text"
                            )
                        action = partial(
                            launch_custom,
                            guard,
                            body["objective"],
                            body["content"],
                            steps,
                        )
                    else:
                        if body.get("run_id") not in guard.runs or guard.runs[
                            body["run_id"]
                        ].state not in {"PAUSED", "RUNNING", "THROTTLED"}:
                            raise ValueError("Choose a paused or running run")
                        if (
                            not isinstance(body.get("operator"), str)
                            or not body["operator"].strip()
                            or len(body["operator"]) > 120
                            or not isinstance(body.get("reason"), str)
                            or not body["reason"].strip()
                            or len(body["reason"]) > 1000
                        ):
                            raise ValueError("Operator and reason are required")
                        action = partial(
                            continue_run,
                            guard,
                            body["run_id"],
                            steps,
                            body["operator"],
                            body["reason"],
                        )
                    job_id = submit(action)
                    return (
                        self.send({"job_id": job_id}, 202)
                        if job_id
                        else self.send({"error": "A workflow is already active"}, 409)
                    )
                if self.path == "/api/launch":
                    if (
                        body.get("scenario") not in SCENARIOS
                        or not body.get("objective", "").strip()
                        or not body.get("content")
                    ):
                        raise ValueError(
                            "Choose a workflow and supply an objective and source text"
                        )
                    job_id = submit(
                        lambda: launch(
                            guard,
                            body["scenario"],
                            body["objective"],
                            body["content"],
                            body.get("agent", "dashboard-agent"),
                        )
                    )
                    return (
                        self.send({"job_id": job_id}, 202)
                        if job_id
                        else self.send({"error": "A workflow is already active"}, 409)
                    )
                if self.path == "/api/halt":
                    guard.halt(
                        body["scope"],
                        body["target"],
                        body.get("reason", "operator_halt"),
                        body.get("mode", "immediate"),
                    )
                    return self.send({"accepted": True})
                if self.path == "/api/resume":
                    guard.resume(body["run_id"], body["operator"], body["reason"])
                    return self.send({"accepted": True})
                return self.send({"error": "Not found"}, 404)
            except (ValueError, KeyError, TypeError, Halted) as exc:
                return self.send({"error": str(exc)[:400]}, 400)
            except Exception:
                return self.send(
                    {
                        "error": "Operation failed; inspect local integrity and configuration"
                    },
                    500,
                )

    return ThreadingHTTPServer((host, port), Handler)
