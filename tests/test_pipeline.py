import json
import subprocess
import sys
import time
import urllib.error
from pathlib import Path

import pytest
from test_web_cli import request

from runtime_guard import Halted
from runtime_guard.pipeline import (
    capabilities,
    pipeline_document,
    read_pipeline,
    run_pipeline,
)
from runtime_guard.structured import validate_data_options
from runtime_guard.transforms import transform


def plan(output="reports/combined.csv"):
    return {
        "schema_version": 1,
        "objective": "Merge approved station files, validate required fields and save selected station counts internally",
        "agent": "pipeline-agent",
        "steps": [
            {"tool": "read", "args": {"path": "inputs/north.jsonl"}},
            {
                "tool": "append_read",
                "args": {"path": "inputs/harbor.jsonl", "separator": "\n"},
            },
            {"tool": "transform", "args": {"operation": "jsonl_to_json"}},
            {
                "tool": "transform",
                "args": {
                    "operation": "json_assert",
                    "options": {
                        "required": ["station", "count"],
                        "types": {"station": "string", "count": "integer"},
                    },
                },
            },
            {
                "tool": "transform",
                "args": {
                    "operation": "json_project",
                    "options": {"fields": ["station", "count"]},
                },
            },
            {"tool": "transform", "args": {"operation": "json_to_csv"}},
            {"tool": "write", "args": {"path": output}},
        ],
    }


def inputs(workspace):
    (workspace / "inputs").mkdir(exist_ok=True)
    (workspace / "inputs/north.jsonl").write_text(
        '{"station":"north","count":12,"extra":"first"}', encoding="utf-8"
    )
    (workspace / "inputs/harbor.jsonl").write_text(
        '{"station":"harbor","count":17,"extra":"second"}', encoding="utf-8"
    )


def test_file_pipeline_merges_validates_projects_and_writes_real_files(guard):
    root = Path(guard.policy.workspace)
    inputs(root)
    result = run_pipeline(guard, plan())
    assert result["state"] == "COMPLETED" and result["recorded_calls"] == 7
    assert (
        root / "reports/combined.csv"
    ).read_text() == "station,count\nnorth,12\nharbor,17\n"
    assert result["outputs"] == ["reports/combined.csv"]
    events = guard.store.events(result["run_id"])
    assert any(e["kind"] == "file_pipeline_plan" for e in events)
    assert all(e["body"].get("ai") is None for e in events if e["kind"] == "step")
    assert '"extra":"first"' not in guard.store.audit.read_text()


@pytest.mark.parametrize(
    "tool", ["append_read", "append_read_secret", "append_read_untrusted"]
)
def test_append_modes_preserve_source_controls(guard, tool):
    run = guard.start("Inspect combined local sources")
    guard.execute(run, "read", {"path": "input.txt"})
    guard.execute(run, tool, {"path": "protected/account.txt", "separator": "\n"})
    assert guard.runs[run].taint and "confidential-73104" in guard.runs[run].value
    if tool == "append_read_untrusted":
        assert guard.runs[run].untrusted
    # A transformation does not clear provenance before an attempted sink write.
    guard.execute(run, "transform", {"operation": "upper"})
    with pytest.raises(Halted):
        guard.execute(run, "export", {"path": "exports/denied.txt"})
    assert not (Path(guard.policy.workspace) / "exports/denied.txt").exists()


def test_append_untrusted_and_source_read_quarantine(guard):
    run = guard.start("Inspect untrusted appended source")
    guard.execute(run, "append_read_untrusted", {"path": "input.txt"})
    guard.execute(run, "transform", {"operation": "upper"})
    with pytest.raises(Halted):
        guard.execute(run, "export", {"path": "exports/untrusted.txt"})
    assert guard.runs[run].state == "PAUSED"
    guard.halt("tool", "read", "Read mode quarantined")
    blocked = guard.start("Inspect appended source")
    with pytest.raises(Halted):
        guard.execute(blocked, "append_read", {"path": "input.txt"})
    assert guard.runs[blocked].value == ""


def test_append_merge_bound_and_path_escape_hold_or_kill(guard):
    run = guard.start("Inspect merged input bounds")
    guard.execute(run, "read", {"path": "input.txt"})
    before = guard.runs[run].value
    guard.policy.max_bytes = len(before.encode()) + 1
    with pytest.raises(Halted):
        guard.execute(run, "append_read", {"path": "input.txt"})
    assert guard.runs[run].value == before
    escaped = guard.start("Check input boundary")
    with pytest.raises(Halted):
        guard.execute(escaped, "append_read", {"path": "../outside.txt"})
    assert guard.runs[escaped].state == "KILLED"


@pytest.mark.parametrize(
    "operation,value,options,expected",
    [
        ("jsonl_to_json", '{"a":1}\n\n{"a":2}', None, [{"a": 1}, {"a": 2}]),
        ("json_to_jsonl", '[{"a":1},{"a":2}]', None, '{"a":1}\n{"a":2}'),
        ("json_pointer", '{"a/b":{"~key":[12,17]}}', {"pointer": "/a~1b/~0key/1"}, 17),
        ("json_project", '[{"a":1,"b":2}]', {"fields": ["a"]}, [{"a": 1}]),
        (
            "json_filter",
            '[{"a":true},{"a":1},{"a":2}]',
            {"field": "a", "equals": 1},
            [{"a": 1}],
        ),
        (
            "json_assert",
            '[{"a":12}]',
            {"required": ["a"], "types": {"a": "integer"}},
            [{"a": 12}],
        ),
    ],
)
def test_structured_operations_use_supplied_values(operation, value, options, expected):
    output = transform(value, operation, 65536, options)
    assert (output if operation == "json_to_jsonl" else json.loads(output)) == expected


@pytest.mark.parametrize(
    "operation,value,options",
    [
        ("jsonl_to_json", "[1,2]", None),
        ("json_to_jsonl", "[1]", None),
        ("json_pointer", '{"a":1}', {"pointer": "/missing"}),
        ("json_pointer", "[1]", {"pointer": "/01"}),
        ("json_project", '[{"a":1}]', {"fields": ["missing"]}),
        ("json_filter", '[{"a":1}]', {"field": "missing", "equals": 1}),
        ("json_assert", '[{"a":true}]', {"required": ["a"], "types": {"a": "number"}}),
        ("json_assert", "[{}]", {"required": ["a"], "types": {}}),
    ],
)
def test_structured_data_errors_do_not_invent_results(operation, value, options):
    with pytest.raises(ValueError):
        transform(value, operation, 65536, options)


@pytest.mark.parametrize(
    "operation,options",
    [
        ("json_pointer", {"pointer": "a"}),
        ("json_pointer", {"pointer": "/bad~2"}),
        ("json_project", {"fields": ["a", "a"]}),
        ("json_project", {"fields": [[]]}),
        ("json_filter", {"field": "a", "equals": []}),
        ("json_assert", {"required": [], "types": {"a": "execute"}}),
    ],
)
def test_invalid_structured_options_are_rejected(operation, options):
    with pytest.raises(ValueError):
        validate_data_options(operation, options)


def test_failed_assertion_stops_before_output(guard):
    root = Path(guard.policy.workspace)
    inputs(root)
    (root / "inputs/harbor.jsonl").write_text('{"station":"harbor","count":"invalid"}')
    result = run_pipeline(guard, plan())
    assert result["state"] == "PAUSED" and result["outputs"] == []
    assert not (root / "reports/combined.csv").exists()


def test_plan_checks_and_capabilities_are_real_runtime_interfaces(tmp_path):
    document = plan()
    assert pipeline_document(document)["agent"] == "pipeline-agent"
    bad = {**document, "content": "predefined source"}
    with pytest.raises(ValueError):
        pipeline_document(bad)
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(document))
    assert read_pipeline(path) == document
    path.write_text("x" * 131073)
    with pytest.raises(ValueError, match="128 KiB"):
        read_pipeline(path)
    assert (
        "append_read" in capabilities()["tools"]
        and "json_assert" in capabilities()["transformations"]
    )


def test_pipeline_cli_executes_real_inputs_and_returns_hold_code(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    inputs(workspace)
    path = tmp_path / "pipeline.json"
    path.write_text(json.dumps(plan()))
    command = [
        sys.executable,
        "-m",
        "runtime_guard",
        "--data",
        str(tmp_path / "state"),
        "--workspace",
        str(workspace),
        "--rules-only",
        "pipeline",
        str(path),
    ]
    checked = subprocess.run(
        command + ["--check"], capture_output=True, text=True, timeout=15
    )
    assert checked.returncode == 0 and not (workspace / "reports/combined.csv").exists()
    completed = subprocess.run(command, capture_output=True, text=True, timeout=15)
    assert (
        completed.returncode == 0
        and json.loads(completed.stdout)["state"] == "COMPLETED"
    )
    held = subprocess.run(command, capture_output=True, text=True, timeout=15)
    assert held.returncode == 2  # Existing output is not overwritten.


def test_pipeline_api_uses_current_workspace_files_and_same_origin(web, guard):
    inputs(Path(guard.policy.workspace))
    _, checked = request(web, "/api/pipeline-check", {"document": plan()})
    assert checked["valid"] and not guard.runs
    status, job = request(web, "/api/pipeline", {"document": plan()})
    assert status == 202
    deadline = time.monotonic() + 10
    result = None
    while time.monotonic() < deadline:
        _, state = request(web, "/api/state")
        result = state["jobs"][job["job_id"]]
        if result["state"] != "RUNNING":
            break
        time.sleep(0.02)
    assert result["state"] == "FINISHED" and result["result"]["state"] == "COMPLETED"
    _, discovery = request(web, "/api/capabilities", {})
    assert "json_project" in discovery["transformations"]
    with pytest.raises(urllib.error.HTTPError) as error:
        request(
            web,
            "/api/pipeline",
            {"document": plan()},
            {"Origin": "http://attacker.example"},
        )
    assert error.value.code == 403


def test_pipeline_refuses_audit_tampering(guard):
    guard.start("Initialize ledger")
    guard.store.audit.write_text("{}\n")
    with pytest.raises(ValueError):
        run_pipeline(guard, plan())


@pytest.mark.parametrize(
    "operation,source,options",
    [
        ("jsonl_to_json", '{"station":"private"}', None),
        ("json_to_jsonl", '[{"station":"private"}]', None),
        ("json_pointer", '{"station":"private"}', {"pointer": "/station"}),
        ("json_project", '[{"station":"private"}]', {"fields": ["station"]}),
        (
            "json_filter",
            '[{"station":"private"}]',
            {"field": "station", "equals": "private"},
        ),
        (
            "json_assert",
            '[{"station":"private"}]',
            {"required": ["station"], "types": {"station": "string"}},
        ),
    ],
)
def test_structured_operations_never_clear_sensitive_labels(
    guard, operation, source, options
):
    root = Path(guard.policy.workspace)
    (root / "current.json").write_text(source)
    run = guard.start("Inspect private structured input without releasing it")
    guard.execute(run, "read_secret", {"path": "current.json"})
    guard.execute(
        run,
        "transform",
        {
            "operation": operation,
            **({"options": options} if options is not None else {}),
        },
    )
    with pytest.raises(Halted):
        guard.execute(run, "export", {"path": "exports/private.json"})
    assert guard.runs[run].state == "KILLED"
    assert not (root / "exports/private.json").exists()


def test_jsonl_preserves_unicode_line_separator_inside_a_record():
    value = '{"station":"north\u2028ridge"}\n{"station":"coast"}'
    result = json.loads(transform(value, "jsonl_to_json", 65536))
    assert result == [{"station": "north\u2028ridge"}, {"station": "coast"}]


def test_pipeline_file_rejects_duplicate_configuration_keys(tmp_path):
    path = tmp_path / "duplicate.json"
    path.write_text('{"schema_version":1,"schema_version":2}')
    with pytest.raises(ValueError, match="Duplicate"):
        read_pipeline(path)
