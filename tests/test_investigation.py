import copy
import json
import urllib.error

import pytest
from test_library import actions, stopped_run
from test_web_cli import request

from runtime_guard import Guard
from runtime_guard.investigation import (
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
from runtime_guard.library import save_template


def versioned(guard):
    first = save_template(
        guard, "Text report", "Process current source", actions(), "author"
    )
    save_template(
        guard,
        "Text report",
        "Lowercase current source",
        actions("lower"),
        "editor",
        first["id"],
        1,
    )
    return first


def test_history_restore_appends_without_execution_or_erasure(guard):
    first = versioned(guard)
    before = len(guard.store.events())
    history = template_history(guard, first["id"])
    assert [row["version"] for row in history] == [2, 1]
    assert len(guard.store.events()) == before
    restored = restore_template(guard, first["id"], 1, 2, "restorer")
    assert restored["version"] == 3 and restored["steps"] == first["steps"]
    assert restored["operator"] == "restorer" and not guard.runs
    assert [row["version"] for row in template_history(guard, first["id"])] == [3, 2, 1]
    before = len(guard.store.events())
    for args in [(1, 2), (99, 3), (True, 3)]:
        with pytest.raises(ValueError):
            restore_template(guard, first["id"], *args, "restorer")
    assert len(guard.store.events()) == before


def test_portable_exchange_has_no_machine_paths_identity_or_answers(guard):
    first = versioned(guard)
    document = export_template(guard, first["id"], 1)
    assert set(document["workflow"]) == {"name", "objective", "steps"}
    assert "operator" not in json.dumps(document) and first["id"] not in json.dumps(
        document
    )
    imported = import_template(guard, document, "importer")
    assert imported["id"] != first["id"] and imported["version"] == 1
    assert imported["steps"] == first["steps"] and not guard.runs
    document["workflow"]["steps"].clear()
    assert template_history(guard, imported["id"])[0]["steps"]


@pytest.mark.parametrize(
    "mutation", ["schema", "extra", "source", "path", "shell", "secret", "answers"]
)
def test_import_rejects_untrusted_documents_atomically(guard, mutation):
    document = {
        "format": "runtime-guard-workflow",
        "schema_version": 1,
        "workflow": {"name": "Text", "objective": "Process source", "steps": actions()},
    }
    if mutation == "schema":
        document["schema_version"] = True
    elif mutation == "extra":
        document["id"] = "local-identity"
    elif mutation == "source":
        document["workflow"]["content"] = "plaintext"
    elif mutation == "path":
        document["workflow"]["steps"][0]["args"]["path"] = "../private.txt"
    elif mutation == "shell":
        document["workflow"]["steps"][0] = {"tool": "shell", "args": {}}
    elif mutation == "secret":
        document["workflow"]["objective"] = "password=do-not-store"
    else:
        document["workflow"]["answers"] = ["predefined"]
    before = len(guard.store.events())
    with pytest.raises(ValueError):
        import_template(guard, document, "importer")
    assert len(guard.store.events()) == before and not guard.runs


def test_annotations_are_attributed_redacted_persistent_and_not_clearance(guard):
    run = stopped_run(guard)
    before = copy.deepcopy(guard.runs[run].public())
    add_run_note(
        guard,
        run,
        "investigator",
        "Inspected confidential-73104; password=do-not-retain",
    )
    set_run_tags(guard, run, "editor", ["Finance", "finance", "Review"], 0)
    current = run_annotations(guard, run)
    assert current["tags"] == ["finance", "review"] and current["revision"] == 1
    assert "confidential-73104" not in json.dumps(
        current
    ) and "do-not-retain" not in json.dumps(current)
    set_run_tags(guard, run, "editor", [], 1)
    assert run_annotations(guard, run)["tags"] == []
    assert len(run_annotations(guard, run)["tag_history"]) == 2
    assert guard.runs[run].public() == before
    restarted = Guard(guard.store.root, guard.policy)
    try:
        assert run_annotations(restarted, run)["notes"][0]["operator"] == "investigator"
        assert restarted.runs[run].state == "KILLED"
    finally:
        restarted.store.close()


def test_invalid_or_stale_annotations_do_not_append(guard):
    run = stopped_run(guard)
    set_run_tags(guard, run, "editor", ["review"], 0)
    before = len(guard.store.events())
    for tags, revision in [
        (["later"], 0),
        (["password=private-value"], 1),
        (["x"] * 11, 1),
        ([None], 1),
        (["valid"], True),
    ]:
        with pytest.raises(ValueError):
            set_run_tags(guard, run, "editor", tags, revision)
    for identity, operator, note in [
        ("missing", "editor", "note"),
        (run, "", "note"),
        (run, "editor", ""),
    ]:
        with pytest.raises(ValueError):
            add_run_note(guard, identity, operator, note)
    assert len(guard.store.events()) == before


def test_triage_revision_ownership_and_priority_never_clear_incident(guard):
    run = stopped_run(guard)
    item = triage_view(guard)[0]
    assert item["triage"] == {"owner": "", "priority": "normal", "revision": 0}
    before = copy.deepcopy(guard.runs[run].public())
    set_triage(guard, item["trigger_id"], "editor", "Analyst", "urgent", 0)
    current = triage_view(guard)[0]
    assert (
        current["triage"]["owner"] == "Analyst" and current["triage"]["revision"] == 1
    )
    assert not current["reviewed"] and guard.runs[run].public() == before
    count = len(guard.store.events())
    for priority, revision in [("urgent", 0), ("unsupported", 1), ("low", True)]:
        with pytest.raises(ValueError):
            set_triage(
                guard, item["trigger_id"], "editor", "Analyst", priority, revision
            )
    assert len(guard.store.events()) == count
    set_triage(guard, item["trigger_id"], "editor", "", "low", 1)
    assert triage_view(guard)[0]["triage"]["owner"] == ""


def test_search_filters_real_evidence_bounds_results_and_has_no_side_effects(guard):
    run = stopped_run(guard)
    add_run_note(guard, run, "analyst", "Investigate unusual downstream destination")
    add_run_note(guard, run, "analyst", "Investigate source labels")
    before = guard.store.audit.read_bytes()
    result = search_evidence(guard, "INVESTIGATE", "run_note", run, 1)
    assert result["total"] == 2 and len(result["matches"]) == 1
    assert result["matches"][0]["run_id"] == run
    assert "source labels" in result["matches"][0]["excerpt"]
    assert not search_evidence(guard, "confidential-73104")["matches"]
    assert not search_evidence(guard, "Investigate", "step")["matches"]
    assert guard.store.audit.read_bytes() == before
    for query, limit in [("", 1), ("a", 101), ("a", True)]:
        with pytest.raises(ValueError):
            search_evidence(guard, query, limit=limit)


def test_investigation_fails_closed_after_tampering(guard):
    first = versioned(guard)
    run = stopped_run(guard)
    trigger = triage_view(guard)[0]["trigger_id"]
    guard.store.audit.write_text("{}\n")
    for action in [
        lambda: template_history(guard, first["id"]),
        lambda: export_template(guard, first["id"], 1),
        lambda: run_annotations(guard, run),
        lambda: add_run_note(guard, run, "editor", "note"),
        lambda: set_run_tags(guard, run, "editor", [], 0),
        lambda: triage_view(guard),
        lambda: set_triage(guard, trigger, "editor", "owner", "normal", 0),
        lambda: search_evidence(guard, "read"),
    ]:
        with pytest.raises(ValueError):
            action()


def test_investigation_routes(web, guard):
    first = versioned(guard)
    run = stopped_run(guard)
    _, history = request(web, "/api/template-history", {"template_id": first["id"]})
    assert len(history["versions"]) == 2
    status, restored = request(
        web,
        "/api/template-restore",
        {
            "template_id": first["id"],
            "version": 1,
            "expected_version": 2,
            "operator": "editor",
        },
    )
    assert status == 201 and restored["version"] == 3
    _, exported = request(
        web, "/api/template-export", {"template_id": first["id"], "version": 1}
    )
    status, imported = request(
        web, "/api/template-import", {"document": exported, "operator": "importer"}
    )
    assert status == 201 and imported["id"] != first["id"]
    status, _ = request(
        web,
        "/api/run-note",
        {"run_id": run, "operator": "editor", "note": "HTTP investigation note"},
    )
    assert status == 201
    _, tagged = request(
        web,
        "/api/run-tags",
        {
            "run_id": run,
            "operator": "editor",
            "tags": ["triage"],
            "expected_revision": 0,
        },
    )
    assert tagged["tags"] == ["triage"]
    _, annotation = request(web, "/api/annotations", {"run_id": run})
    assert annotation["notes"][0]["note"] == "HTTP investigation note"
    _, rows = request(web, "/api/triage-list", {})
    _, assigned = request(
        web,
        "/api/incident-triage",
        {
            "trigger_id": rows["incidents"][0]["trigger_id"],
            "operator": "editor",
            "owner": "analyst",
            "priority": "high",
            "expected_revision": 0,
        },
    )
    assert assigned["priority"] == "high" and guard.runs[run].state == "KILLED"
    _, found = request(
        web, "/api/evidence-search", {"query": "HTTP investigation", "kind": "run_note"}
    )
    assert found["total"] == 1
    with pytest.raises(urllib.error.HTTPError) as error:
        request(
            web,
            "/api/run-note",
            {"run_id": run, "operator": "editor", "note": "Denied"},
            {"Origin": "http://attacker.example"},
        )
    assert error.value.code == 403
