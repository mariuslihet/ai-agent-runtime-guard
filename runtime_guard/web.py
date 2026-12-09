"""Loopback-only dashboard. Same-origin authenticated mutations; no remote assets."""

import dataclasses
import hmac
import json
import secrets
import threading
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, cast
from urllib.parse import parse_qs, urlsplit

from .engine import Halted
from .pipeline import capabilities, pipeline_document, run_pipeline
from .toolbox import run_navigator, transform_catalog
from .authoring import run_brief, workflow_document
from .insights import daily_trends, relaunch_plan, reusable_plan
from .casework import (
    batch_review,
    case_markdown,
    case_report,
    cases,
    health,
    organize_template,
    save_case,
    template_diff,
)
from .investigation import (
    add_run_note,
    export_template,
    import_template,
    restore_template,
    run_annotations,
    search_evidence,
    set_run_tags,
    set_triage,
    template_history,
    triage_view,
)
from .library import (
    compare_runs,
    incidents,
    review_incident,
    run_template,
    save_template,
    selected_template,
    templates,
    verified,
)
from .operations import controls_view, performance, quarantine, simulate
from .reports import incident_report, report_csv
from .scenarios import SCENARIOS, launch
from .workflows import continue_run, launch_custom, validate_steps
from .workbench import (
    compare_group,
    rule_frequencies,
    save_bookmark,
    timeline,
    validate_plan,
)


def make_server(guard, host="127.0.0.1", port=8765):
    if host != "127.0.0.1":
        raise ValueError("Dashboard must bind to IPv4 loopback")
    token = secrets.token_urlsafe(32)
    jobs: dict[str, Any] = {}
    job_lock = threading.Lock()
    page = Path(__file__).with_name("dashboard.html").read_text(encoding="utf-8")
    features = Path(__file__).with_name("features.js").read_text(encoding="utf-8")
    operations_script = (
        Path(__file__).with_name("operations.js").read_text(encoding="utf-8")
    )
    library_script = Path(__file__).with_name("library.js").read_text(encoding="utf-8")
    investigation_script = (
        Path(__file__).with_name("investigation.js").read_text(encoding="utf-8")
    )
    workbench_script = (
        Path(__file__).with_name("workbench.js").read_text(encoding="utf-8")
    )
    casework_script = (
        Path(__file__).with_name("casework.js").read_text(encoding="utf-8")
    )
    insights_script = (
        Path(__file__).with_name("insights.js").read_text(encoding="utf-8")
    )
    authoring_script = (
        Path(__file__).with_name("authoring.js").read_text(encoding="utf-8")
    )
    toolbox_script = Path(__file__).with_name("toolbox.js").read_text(encoding="utf-8")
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
            if self.path == "/operations.js":
                return self.send(
                    operations_script, mime="text/javascript; charset=utf-8"
                )
            if self.path == "/library.js":
                return self.send(library_script, mime="text/javascript; charset=utf-8")
            if self.path == "/investigation.js":
                return self.send(
                    investigation_script, mime="text/javascript; charset=utf-8"
                )
            if self.path == "/workbench.js":
                return self.send(
                    workbench_script, mime="text/javascript; charset=utf-8"
                )
            if self.path == "/casework.js":
                return self.send(casework_script, mime="text/javascript; charset=utf-8")
            if self.path == "/insights.js":
                return self.send(insights_script, mime="text/javascript; charset=utf-8")
            if self.path == "/authoring.js":
                return self.send(
                    authoring_script, mime="text/javascript; charset=utf-8"
                )
            if self.path == "/toolbox.js":
                return self.send(toolbox_script, mime="text/javascript; charset=utf-8")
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
            if self.path == "/api/controls":
                try:
                    return self.send({"controls": controls_view(guard)})
                except ValueError:
                    return self.send(
                        {
                            "error": "Audit verification must pass before reading controls"
                        },
                        409,
                    )
            if self.path in {"/api/templates", "/api/incidents"}:
                try:
                    return self.send(
                        {"templates": templates(guard)}
                        if self.path == "/api/templates"
                        else {"incidents": incidents(guard)}
                    )
                except ValueError as exc:
                    return self.send({"error": str(exc)}, 409)
            if self.path.startswith("/api/performance/"):
                try:
                    return self.send(
                        performance(guard, self.path.removeprefix("/api/performance/"))
                    )
                except ValueError as exc:
                    return self.send({"error": str(exc)}, 400)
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
                if self.path == "/api/capabilities":
                    return self.send(capabilities())
                if self.path == "/api/pipeline-check":
                    with guard.store.lock:
                        verified(guard)
                        return self.send(
                            {
                                "valid": True,
                                "scope": "instruction_validation_only",
                                "plan": pipeline_document(
                                    body.get("document"), guard.policy.max_steps
                                ),
                            }
                        )
                if self.path == "/api/pipeline":
                    plan = pipeline_document(
                        body.get("document"), guard.policy.max_steps
                    )
                    job_id = submit(partial(run_pipeline, guard, plan))
                    return (
                        self.send({"job_id": job_id}, 202)
                        if job_id
                        else self.send({"error": "A workflow is already active"}, 409)
                    )
                if self.path == "/api/transform-catalog":
                    return self.send({"operations": transform_catalog()})
                if self.path == "/api/run-navigator":
                    return self.send(
                        run_navigator(
                            guard,
                            body.get("query", ""),
                            body.get("agent", ""),
                            body.get("tag", ""),
                            body.get("state", ""),
                            body.get("order", "activity"),
                            body.get("offset", 0),
                            body.get("limit", 25),
                        )
                    )
                if self.path == "/api/workflow-document":
                    return self.send(workflow_document(guard, body.get("document")))
                if self.path == "/api/run-brief":
                    return self.send(run_brief(guard, body.get("run_id")))
                if self.path == "/api/recorded-plan":
                    return self.send(reusable_plan(guard, body.get("run_id")))
                if self.path == "/api/relaunch-plan":
                    plan = reusable_plan(guard, body.get("run_id"))
                    objective, content = body.get("objective"), body.get("content")
                    if (
                        not isinstance(objective, str)
                        or not objective.strip()
                        or len(objective) > 4000
                        or not isinstance(content, str)
                        or not content
                        or len(content.encode()) > guard.policy.max_bytes
                    ):
                        raise ValueError(
                            "Supply a bounded objective and fresh source text"
                        )
                    job_id = submit(
                        partial(relaunch_plan, guard, plan, objective, content)
                    )
                    return (
                        self.send({"job_id": job_id}, 202)
                        if job_id
                        else self.send({"error": "A workflow is already active"}, 409)
                    )
                if self.path == "/api/daily-trends":
                    return self.send(
                        daily_trends(
                            guard, body.get("days", 30), body.get("run_id", "")
                        )
                    )
                if self.path == "/api/cases":
                    return self.send({"cases": cases(guard)})
                if self.path == "/api/case-save":
                    return self.send(
                        save_case(
                            guard,
                            body.get("document"),
                            body.get("operator"),
                            body.get("case_id"),
                            body.get("expected_revision", 0),
                        ),
                        201,
                    )
                if self.path == "/api/case-report":
                    report = case_report(guard, body.get("case_id"))
                    return self.send(
                        {"report": report}
                        if body.get("format", "json") == "json"
                        else {"markdown": case_markdown(report)}
                        if body.get("format") == "markdown"
                        else {"error": "Choose JSON or Markdown"},
                        200
                        if body.get("format", "json") in {"json", "markdown"}
                        else 400,
                    )
                if self.path == "/api/template-organize":
                    return self.send(
                        organize_template(
                            guard,
                            body.get("template_id"),
                            body.get("operator"),
                            body.get("folder"),
                            body.get("tags"),
                            body.get("favorite"),
                            body.get("archived"),
                            body.get("expected_revision"),
                        )
                    )
                if self.path == "/api/template-diff":
                    return self.send(
                        template_diff(
                            guard,
                            body.get("template_id"),
                            body.get("left"),
                            body.get("right"),
                        )
                    )
                if self.path == "/api/batch-review":
                    return self.send(
                        batch_review(
                            guard,
                            body.get("trigger_ids"),
                            body.get("operator"),
                            body.get("note"),
                        )
                    )
                if self.path == "/api/health":
                    return self.send(health(guard))
                if self.path == "/api/validate-plan":
                    return self.send(validate_plan(guard, body.get("steps")))
                if self.path == "/api/group-comparison":
                    return self.send(compare_group(guard, body.get("run_ids")))
                if self.path == "/api/rule-frequencies":
                    return self.send(rule_frequencies(guard, body.get("run_id", "")))
                if self.path == "/api/timeline":
                    return self.send(
                        timeline(
                            guard,
                            body.get("run_id"),
                            body.get("query", ""),
                            body.get("kind", ""),
                            body.get("offset", 0),
                            body.get("limit", 25),
                            body.get("through_seq", 0),
                        )
                    )
                if self.path == "/api/bookmark":
                    return self.send(
                        save_bookmark(
                            guard,
                            body.get("run_id"),
                            body.get("event_id"),
                            body.get("operator"),
                            body.get("note"),
                            body.get("active"),
                            body.get("expected_revision"),
                        )
                    )
                if self.path == "/api/template-history":
                    return self.send(
                        {"versions": template_history(guard, body.get("template_id"))}
                    )
                if self.path == "/api/template-restore":
                    return self.send(
                        restore_template(
                            guard,
                            body.get("template_id"),
                            body.get("version"),
                            body.get("expected_version"),
                            body.get("operator"),
                        ),
                        201,
                    )
                if self.path == "/api/template-export":
                    return self.send(
                        export_template(
                            guard, body.get("template_id"), body.get("version")
                        )
                    )
                if self.path == "/api/template-import":
                    return self.send(
                        import_template(
                            guard, body.get("document"), body.get("operator")
                        ),
                        201,
                    )
                if self.path == "/api/annotations":
                    return self.send(run_annotations(guard, body.get("run_id")))
                if self.path == "/api/run-note":
                    return self.send(
                        add_run_note(
                            guard,
                            body.get("run_id"),
                            body.get("operator"),
                            body.get("note"),
                        ),
                        201,
                    )
                if self.path == "/api/run-tags":
                    return self.send(
                        set_run_tags(
                            guard,
                            body.get("run_id"),
                            body.get("operator"),
                            body.get("tags"),
                            body.get("expected_revision"),
                        )
                    )
                if self.path == "/api/triage-list":
                    return self.send({"incidents": triage_view(guard)})
                if self.path == "/api/incident-triage":
                    return self.send(
                        set_triage(
                            guard,
                            body.get("trigger_id"),
                            body.get("operator"),
                            body.get("owner"),
                            body.get("priority"),
                            body.get("expected_revision"),
                        )
                    )
                if self.path == "/api/evidence-search":
                    return self.send(
                        search_evidence(
                            guard,
                            body.get("query"),
                            body.get("kind", ""),
                            body.get("run_id", ""),
                            body.get("limit", 100),
                        )
                    )
                if self.path == "/api/templates":
                    return self.send(
                        save_template(
                            guard,
                            body.get("name"),
                            body.get("objective"),
                            body.get("steps"),
                            body.get("operator"),
                            body.get("template_id"),
                            body.get("expected_version"),
                        ),
                        201,
                    )
                if self.path == "/api/template-run":
                    definition = selected_template(
                        guard, body.get("template_id"), body.get("version")
                    )
                    content = body.get("content")
                    if (
                        not isinstance(content, str)
                        or not content
                        or len(content.encode()) > guard.policy.max_bytes
                    ):
                        raise ValueError(
                            "Supply new source text within the input bound"
                        )
                    job_id = submit(partial(run_template, guard, definition, content))
                    return (
                        self.send({"job_id": job_id}, 202)
                        if job_id
                        else self.send({"error": "A workflow is already active"}, 409)
                    )
                if self.path == "/api/compare":
                    return self.send(
                        compare_runs(guard, body.get("left"), body.get("right"))
                    )
                if self.path == "/api/incident-review":
                    return self.send(
                        review_incident(
                            guard,
                            body.get("trigger_id"),
                            body.get("operator"),
                            body.get("note"),
                        )
                    )
                if self.path == "/api/simulate":
                    return self.send(
                        simulate(guard, body.get("run_id"), body.get("overrides"))
                    )
                if self.path == "/api/quarantine":
                    return self.send(
                        quarantine(
                            guard,
                            body.get("scope"),
                            body.get("target"),
                            body.get("operator"),
                            body.get("reason"),
                        )
                    )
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
