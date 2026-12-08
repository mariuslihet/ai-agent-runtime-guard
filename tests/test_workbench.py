import copy
import urllib.error

import pytest
from test_library import actions, stopped_run
from test_web_cli import request

from runtime_guard import Guard
from runtime_guard.workbench import (
    bookmarks,
    compare_group,
    rule_frequencies,
    save_bookmark,
    timeline,
    validate_plan,
)
from runtime_guard.workflows import launch_custom


def test_bookmarks_preserve_evidence_state_history_and_restart(guard):
    run = stopped_run(guard)
    source = next(e for e in guard.store.events(run) if e["kind"] == "step")
    before = copy.deepcopy(guard.runs[run].public())
    saved = save_bookmark(
        guard, run, source["id"], "reviewer", "Inspect confidential-73104", True, 0
    )
    assert saved["revision"] == 1 and saved["source_kind"] == "step"
    assert "confidential-73104" not in saved["note"]
    save_bookmark(guard, run, source["id"], "reviewer", "No longer pinned", False, 1)
    assert not bookmarks(guard, run)[0]["active"]
    assert sum(e["kind"] == "evidence_bookmark" for e in guard.store.events(run)) == 2
    assert next(e for e in guard.store.events(run) if e["id"] == source["id"]) == source
    assert guard.runs[run].public() == before
    restarted = Guard(guard.store.root, guard.policy)
    try:
        assert bookmarks(restarted, run)[0]["revision"] == 2
        assert restarted.runs[run].state == "KILLED"
    finally:
        restarted.store.close()


def test_bookmarks_reject_cross_run_stale_or_invalid_changes(guard):
    run = stopped_run(guard)
    other = guard.start("Other investigation")
    event = guard.store.events(run)[0]
    save_bookmark(guard, run, event["id"], "reviewer", "note", True, 0)
    count = len(guard.store.events())
    for identity, source, operator, active, revision in [
        (other, event["id"], "reviewer", True, 0),
        (run, event["id"], "reviewer", True, 0),
        (run, event["id"], "", True, 1),
        (run, event["id"], "reviewer", "true", 1),
        (run, event["id"], "reviewer", True, True),
        (run, guard.store.events(run)[-1]["id"], "reviewer", True, 0),
    ]:
        with pytest.raises(ValueError):
            save_bookmark(guard, identity, source, operator, "note", active, revision)
    assert len(guard.store.events()) == count


def test_timeline_snapshot_paging_filters_and_bookmarks(guard):
    run = stopped_run(guard)
    ledger = guard.store.audit.read_bytes()
    first = timeline(guard, run, limit=2)
    second = timeline(guard, run, offset=2, limit=2, through_seq=first["through_seq"])
    assert {e["id"] for e in first["events"]}.isdisjoint(
        e["id"] for e in second["events"]
    )
    assert guard.store.audit.read_bytes() == ledger
    source = next(e for e in guard.store.events(run) if e["kind"] == "step")
    save_bookmark(guard, run, source["id"], "reviewer", "Pinned", True, 0)
    frozen = timeline(guard, run, through_seq=first["through_seq"])
    assert frozen["total"] == first["total"] and frozen["bookmarks"][0]["active"]
    assert timeline(guard, run)["total"] == first["total"] + 1
    found = timeline(guard, run, query=source["id"], kind="step")
    assert len(found["events"]) == 1 and found["events"][0]["id"] == source["id"]
    assert not timeline(guard, run, query="confidential-73104")["events"]


@pytest.mark.parametrize(
    "options",
    [
        {"offset": -1},
        {"limit": 101},
        {"limit": True},
        {"through_seq": 999999},
        {"through_seq": -1},
        {"query": []},
    ],
)
def test_timeline_invalid_pages_are_rejected(guard, options):
    run = guard.start("Timeline validation")
    with pytest.raises(ValueError):
        timeline(guard, run, **options)


def test_group_comparison_uses_actual_calls_without_inference(guard):
    completed = launch_custom(guard, "Uppercase text", "Current text", actions())[
        "run_id"
    ]
    killed = stopped_run(guard)
    ledger = guard.store.audit.read_bytes()
    result = compare_group(guard, [completed, killed])
    left, right = result["rows"]
    assert left["steps"] == left["executed"] == 3 and left["blocked"] == 0
    assert left["performance"]["inference_ms"]["median_ms"] is None
    assert right["run"]["state"] == "KILLED" and right["blocked"] == 1
    assert "sensitive_source_to_sink" in right["rules"]
    assert guard.store.audit.read_bytes() == ledger
    for values in [
        [completed],
        [completed, completed],
        [completed, "missing"],
        [None, killed],
        [str(i) for i in range(9)],
    ]:
        with pytest.raises(ValueError):
            compare_group(guard, values)


def test_frequency_report_counts_calls_without_intervention_duplication(guard):
    run = stopped_run(guard)
    ledger = guard.store.audit.read_bytes()
    result = rule_frequencies(guard, run)
    source = next(
        row for row in result["rows"] if row["rule"] == "sensitive_source_to_sink"
    )
    assert source["calls"] == source["blocked"] == 1 and source["runs"] == [run]
    assert result["total_calls"] == 2 and result["calls_with_rules"] == 1
    assert guard.store.audit.read_bytes() == ledger
    empty = guard.start("No calls yet")
    assert rule_frequencies(guard, empty)["rows"] == []


def test_instruction_check_does_not_read_input_write_or_grant_approval(guard):
    assert not guard.store.audit.exists()
    result = validate_plan(guard, actions())
    assert result["warnings"] == 0 and result["planned_autonomy"] == 3
    unsafe = [
        {"tool": "read_secret", "args": {"path": "$input"}},
        {"tool": "read", "args": {"path": "$input"}},
        {"tool": "transform", "args": {"operation": "sha256"}},
        {"tool": "export", "args": {"path": "$output"}},
    ]
    result = validate_plan(guard, unsafe)
    assert result["rows"][-1]["sensitive_provenance"]
    assert any("Sensitive provenance" in w for w in result["rows"][-1]["warnings"])
    assert "No source text is read" in result["note"]
    assert not guard.store.audit.exists() and not guard.runs


def test_instruction_check_flags_paths_order_and_autonomy(guard):
    result = validate_plan(
        guard, [{"tool": "write", "args": {"path": "../outside.txt"}}]
    )
    warnings = " ".join(result["rows"][0]["warnings"])
    assert "path_boundary" in warnings and "No earlier read" in warnings
    guard.policy.max_autonomy = 1
    result = validate_plan(
        guard, [actions()[0], {"tool": "checkpoint", "args": {}}, actions()[1]]
    )
    assert any("autonomy" in warning for warning in result["rows"][-1]["warnings"])
    with pytest.raises(ValueError):
        validate_plan(guard, [{"tool": "shell", "args": {}}])


def test_workbench_refuses_tampered_history(guard):
    run = stopped_run(guard)
    event = guard.store.events(run)[0]
    guard.store.audit.write_text("{}\n")
    for action in [
        lambda: timeline(guard, run),
        lambda: bookmarks(guard, run),
        lambda: save_bookmark(guard, run, event["id"], "reviewer", "note", True, 0),
        lambda: compare_group(guard, [run, "other"]),
        lambda: rule_frequencies(guard),
        lambda: validate_plan(guard, actions()),
    ]:
        with pytest.raises(ValueError):
            action()


def test_workbench_routes(web, guard):
    run = stopped_run(guard)
    other = launch_custom(guard, "Inspect current text", "Current source", actions())[
        "run_id"
    ]
    _, checked = request(web, "/api/validate-plan", {"steps": actions()})
    assert checked["actions"] == 3
    _, page = request(web, "/api/timeline", {"run_id": run, "limit": 2})
    _, saved = request(
        web,
        "/api/bookmark",
        {
            "run_id": run,
            "event_id": page["events"][0]["id"],
            "operator": "reviewer",
            "note": "HTTP bookmark",
            "active": True,
            "expected_revision": 0,
        },
    )
    assert saved["active"]
    _, compared = request(web, "/api/group-comparison", {"run_ids": [run, other]})
    assert len(compared["rows"]) == 2
    _, report = request(web, "/api/rule-frequencies", {"run_id": run})
    assert report["calls_with_rules"] == 1
    with pytest.raises(urllib.error.HTTPError) as error:
        request(
            web, "/api/bookmark", {"run_id": run}, {"Origin": "http://attacker.example"}
        )
    assert error.value.code == 403
