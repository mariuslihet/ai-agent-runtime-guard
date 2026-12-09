import csv
import io
import json
import urllib.error
from pathlib import Path

import pytest
from test_library import actions, stopped_run
from test_web_cli import request

from runtime_guard.investigation import set_run_tags
from runtime_guard.toolbox import run_navigator, transform_catalog
from runtime_guard.transforms import OPERATIONS, PARAMETERIZED, transform
from runtime_guard.structured import HEADLESS_OPERATIONS
from runtime_guard.workflows import launch_custom


@pytest.mark.parametrize(
    "operation,source,expected",
    [
        ("remove_blank_lines", " north \n\t \n\nharbor\n", " north \nharbor"),
        ("trim_lines", " north \n \n harbor ", "north\n\nharbor"),
        ("reverse_lines", "north\nharbor\nridge", "ridge\nharbor\nnorth"),
        ("unicode_nfc", "Cafe\u0301", "Caf\u00e9"),
        ("json_keys", '{"z":1,"a":{"nested":true}}', ["a", "z"]),
        (
            "json_to_csv",
            '[{"name":"north","count":12},{"count":17,"name":"harbor"}]',
            "name,count\nnorth,12\nharbor,17\n",
        ),
    ],
)
def test_new_toolbox_operations_use_real_files(guard, operation, source, expected):
    result = launch_custom(
        guard, "Transform the current source internally", source, actions(operation)
    )
    assert result["state"] == "COMPLETED"
    output = (Path(guard.policy.workspace) / result["output_path"]).read_text(
        encoding="utf-8"
    )
    assert (json.loads(output) if isinstance(expected, list) else output) == expected


@pytest.mark.parametrize(
    "operation,source",
    [
        ("json_keys", "[]"),
        ("json_keys", '{"a":1,"a":2}'),
        ("json_to_csv", "[]"),
        ("json_to_csv", "[{}]"),
        ("json_to_csv", '[{"a":1},{"b":2}]'),
        ("json_to_csv", '[{"a":[1]}]'),
        ("json_to_csv", '[{"a":1e9999}]'),
    ],
)
def test_json_toolbox_validation_holds_before_write(guard, operation, source):
    result = launch_custom(
        guard, "Inspect structured source", source, actions(operation)
    )
    assert result["state"] == "PAUSED"
    assert not (Path(guard.policy.workspace) / result["output_path"]).exists()


def test_csv_export_neutralizes_formula_strings_but_preserves_scalar_types():
    value = json.dumps(
        [
            {
                "=header": " =SUM(1,2)",
                "number": -2,
                "flag": True,
                "empty": None,
                "note": "@remote",
            }
        ]
    )
    rows = list(csv.reader(io.StringIO(transform(value, "json_to_csv", 65536))))
    assert rows[0][0] == "'=header"
    assert rows[1] == ["' =SUM(1,2)", "-2", "true", "", "'@remote"]


@pytest.mark.parametrize(
    "operation,source",
    [
        ("remove_blank_lines", "private\n\nsource"),
        ("trim_lines", " private source "),
        ("reverse_lines", "private\nsource"),
        ("unicode_nfc", "private source"),
        ("json_keys", '{"private":"source"}'),
        ("json_to_csv", '[{"private":"source"}]'),
    ],
)
def test_toolbox_operations_retain_sensitive_containment(guard, operation, source):
    steps = actions(operation)
    steps[0]["tool"], steps[2]["tool"] = "read_secret", "export"
    result = launch_custom(
        guard, "Inspect private source without export", source, steps
    )
    assert result["state"] == "KILLED" and guard.runs[result["run_id"]].taint
    assert not (Path(guard.policy.workspace) / result["output_path"]).exists()


def test_transformation_catalog_matches_supported_actions():
    rows = transform_catalog()
    assert {row["operation"] for row in rows} == (
        set(OPERATIONS) | PARAMETERIZED
    ) - HEADLESS_OPERATIONS
    assert len({row["operation"] for row in rows}) == len(rows)
    assert all(row["label"] and row["description"] and row["category"] for row in rows)


def test_navigator_filters_latest_tags_agent_state_and_recorded_calls(guard):
    first = launch_custom(
        guard,
        "Inspect north station",
        "Current north source",
        actions(),
        agent="north-agent",
    )["run_id"]
    second = stopped_run(guard)
    set_run_tags(guard, first, "reviewer", ["station", "old-tag"], 0)
    set_run_tags(guard, first, "reviewer", ["station", "north"], 1)
    ledger = guard.store.audit.read_bytes()
    result = run_navigator(
        guard, query="north", agent="north-agent", tag="STATION", state="COMPLETED"
    )
    assert result["total"] == 1 and result["rows"][0]["record"]["id"] == first
    assert result["rows"][0]["recorded_calls"] == 3
    assert "old-tag" not in result["tags"]
    assert not run_navigator(guard, tag="old-tag")["rows"]
    killed = run_navigator(guard, state="KILLED")["rows"][0]
    assert killed["record"]["id"] == second and killed["blocked_calls"] == 1
    assert result["integrity"]["valid"] and guard.store.audit.read_bytes() == ledger


def test_navigator_sorting_and_pagination_use_actual_metadata(guard):
    first = guard.start("Older run", "agent-one")
    guard.execute(first, "read", {"path": "input.txt"})
    second = guard.start("Newer run", "agent-two")
    by_calls = run_navigator(guard, order="calls", limit=1)
    assert by_calls["rows"][0]["record"]["id"] == first
    by_creation = run_navigator(guard, order="created", limit=1)
    assert by_creation["rows"][0]["record"]["id"] == second
    next_page = run_navigator(guard, order="created", offset=1, limit=1)
    assert next_page["rows"][0]["record"]["id"] == first
    assert by_calls["filters"]["order"] == "calls"


@pytest.mark.parametrize(
    "filters",
    [
        {"limit": True},
        {"offset": -1},
        {"limit": 101},
        {"state": "unknown"},
        {"order": "random"},
        {"agent": []},
    ],
)
def test_navigator_rejects_invalid_filters(guard, filters):
    with pytest.raises(ValueError):
        run_navigator(guard, **filters)


def test_navigator_fails_closed_after_tampering(guard):
    stopped_run(guard)
    guard.store.audit.write_text("{}\n")
    with pytest.raises(ValueError):
        run_navigator(guard)


def test_toolbox_routes_require_session_and_same_origin(web, guard):
    stopped_run(guard)
    _, catalog = request(web, "/api/transform-catalog", {})
    assert any(row["operation"] == "json_to_csv" for row in catalog["operations"])
    _, rows = request(web, "/api/run-navigator", {"state": "KILLED", "limit": 10})
    assert rows["total"] == 1 and rows["rows"][0]["blocked_calls"] == 1
    with pytest.raises(urllib.error.HTTPError) as error:
        request(web, "/api/run-navigator", {}, {"Origin": "http://attacker.example"})
    assert error.value.code == 403
