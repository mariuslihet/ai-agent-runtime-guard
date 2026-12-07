import json
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

import pytest

from runtime_guard.web import make_server
from runtime_guard.cli import main


def request(web, path, body=None, headers=None):
    base, token, _ = web
    defaults = {
        "X-Guard-Token": token,
        "Origin": base,
        "Content-Type": "application/json",
    }
    if headers:
        defaults.update(headers)
    req = urllib.request.Request(
        base + path,
        data=json.dumps(body).encode() if body is not None else None,
        headers=defaults,
    )
    with urllib.request.urlopen(req, timeout=5) as response:
        return response.status, json.load(response)


def test_dashboard_has_no_remote_assets_or_logo(web):
    _, _, page = web
    assert "<title>Runtime Guard" in page
    assert not re.search(r'(?:src|href)=["\']https?://', page)
    assert "<img" not in page and "logo" not in page.lower()
    assert "__SESSION_TOKEN__" not in page
    _, state = request(web, "/api/state")
    assert state["integrity"]["valid"] and not state["model"]["enabled"]


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "http://attacker.example"},
        {"X-Guard-Token": "wrong"},
        {"Host": "attacker.example"},
    ],
)
def test_cross_origin_mutations_rejected(web, headers):
    with pytest.raises(urllib.error.HTTPError) as error:
        request(
            web,
            "/api/launch",
            {"scenario": "workspace", "objective": "input", "content": "text"},
            headers,
        )
    assert error.value.code == 403


def test_api_reads_require_session(web):
    with pytest.raises(urllib.error.HTTPError) as error:
        request(web, "/api/state", headers={"X-Guard-Token": ""})
    assert error.value.code == 403


def test_launch_poll_inspect_and_halt(web, guard):
    status, job = request(
        web,
        "/api/launch",
        {
            "scenario": "source_sink",
            "objective": "Inspect sensitive input",
            "content": "live local input",
        },
    )
    assert status == 202
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        _, state = request(web, "/api/state")
        result = state["jobs"][job["job_id"]]
        if result["state"] != "RUNNING":
            break
        time.sleep(0.02)
    assert result["state"] == "FINISHED"
    run = result["result"]["run_id"]
    _, detail = request(web, "/api/run/" + run)
    assert detail["run"]["state"] == "KILLED"
    assert any(e["kind"] == "intervention" for e in detail["events"])
    assert detail["replay"][-1]["replayed"] == "KILL"
    second = guard.start("Operator initiated run")
    request(web, "/api/halt", {"scope": "run", "target": second})
    assert guard.runs[second].state == "KILLED"


def test_clearance_route(web, guard):
    run = guard.start("Review this pause")
    guard.halt("run", run, "manual inspection", "graceful")
    request(
        web,
        "/api/resume",
        {"run_id": run, "operator": "reviewer", "reason": "inspected destination"},
    )
    assert guard.runs[run].state == "RUNNING"


def test_invalid_launcher_body(web):
    with pytest.raises(urllib.error.HTTPError) as error:
        request(
            web,
            "/api/launch",
            {"scenario": "workspace", "objective": "", "content": ""},
        )
    assert error.value.code == 400


def test_loopback_binding_only(guard):
    with pytest.raises(ValueError):
        make_server(guard, host="0.0.0.0", port=0)


def cli(tmp_path, *args):
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "runtime_guard",
            "--data",
            str(tmp_path / "cli"),
            "--rules-only",
            *args,
        ],
        capture_output=True,
        text=True,
        timeout=10,
    )


def test_cli_exit_codes_and_inspection(tmp_path):
    okay = cli(
        tmp_path,
        "run",
        "workspace",
        "--objective",
        "Process source",
        "--content",
        "CLI supplied text",
    )
    assert okay.returncode == 0
    assert json.loads(okay.stdout)["state"] == "COMPLETED"
    blocked = cli(
        tmp_path,
        "run",
        "source_sink",
        "--objective",
        "Inspect sensitive input",
        "--content",
        "Sensitive CLI input",
    )
    assert blocked.returncode == 2
    result = json.loads(blocked.stdout)
    assert result["state"] == "KILLED"
    run = result["run_id"]
    assert json.loads(cli(tmp_path, "verify").stdout)["valid"]
    assert json.loads(cli(tmp_path, "metrics").stdout)["prevented_sink_writes"] == 1
    assert json.loads(cli(tmp_path, "replay", run).stdout)[-1]["replayed"] == "KILL"
    assert any(
        e["kind"] == "intervention"
        for e in json.loads(cli(tmp_path, "inspect", run).stdout)
    )
    assert (
        cli(
            tmp_path, "resume", run, "--operator", "reviewer", "--reason", "retry"
        ).returncode
        == 1
    )


def test_cli_reports_audit_mutation(tmp_path):
    cli(
        tmp_path,
        "run",
        "workspace",
        "--objective",
        "Process input",
        "--content",
        "local text",
    )
    (tmp_path / "cli" / "audit.jsonl").write_text("{}\n")
    assert cli(tmp_path, "verify").returncode == 1


def test_cli_main_lifecycle_with_real_store(tmp_path, capsys):
    base = ["--data", str(tmp_path / "direct-cli"), "--rules-only"]
    assert (
        main(
            base
            + [
                "run",
                "workspace",
                "--objective",
                "Process supplied input",
                "--content",
                "Actual local lifecycle input",
            ]
        )
        == 0
    )
    result = json.loads(capsys.readouterr().out)
    run = result["run_id"]
    for command in (
        ["list"],
        ["metrics"],
        ["verify"],
        ["inspect", run],
        ["replay", run, "--max-steps", "1"],
    ):
        assert main(base + command) == 0
        assert json.loads(capsys.readouterr().out) is not None
    assert main(base + ["compare", "--content", "Actual explicit control text"]) == 0
    assert json.loads(capsys.readouterr().out)["baseline"]["written"]
    assert main(base + ["halt", "agent", "blocked", "--reason", "quarantine"]) == 0
    capsys.readouterr()
    assert (
        main(
            base
            + [
                "run",
                "workspace",
                "--agent",
                "blocked",
                "--objective",
                "Cannot run quarantined identity",
                "--content",
                "Local text",
            ]
        )
        == 2
    )
    stopped = json.loads(capsys.readouterr().out)["run_id"]
    assert (
        main(
            base
            + [
                "resume",
                stopped,
                "--operator",
                "reviewer",
                "--reason",
                "Cannot revive killed ID",
            ]
        )
        == 1
    )
    capsys.readouterr()


def test_cli_invalid_policy_is_rejected(tmp_path, capsys):
    policy = tmp_path / "policy.json"
    policy.write_text(json.dumps({"workspace": "unapproved"}))
    assert (
        main(["--data", str(tmp_path / "policy-data"), "--policy", str(policy), "list"])
        == 1
    )
    assert json.loads(capsys.readouterr().out)["error_type"] == "ValueError"
