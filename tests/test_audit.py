import json
import pytest
from runtime_guard.store import Store
from runtime_guard import Halted


@pytest.mark.parametrize("mutation", ["content", "delete", "reorder", "truncate"])
def test_jsonl_tampering(guard, mutation):
    run = guard.start("Audit test")
    guard.execute(run, "read", {"path": "input.txt"})
    lines = guard.store.audit.read_text().splitlines()
    if mutation == "content":
        entry = json.loads(lines[0])
        entry["body"]["run"]["objective"] = "tampered"
        lines[0] = json.dumps(entry)
    elif mutation == "delete":
        lines.pop(0)
    elif mutation == "reorder":
        lines.reverse()
    else:
        lines.pop()
    guard.store.audit.write_text("\n".join(lines) + "\n")
    assert not guard.store.verify()["valid"]
    with pytest.raises(RuntimeError):
        Store(guard.store.root)
    with pytest.raises(Halted):
        guard.execute(run, "write", {"path": "blocked.txt", "content": "cannot commit"})
    assert not (guard.store.root.parent / "workspace" / "blocked.txt").exists()


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE events SET digest='bad' WHERE seq=1",
        "UPDATE events SET kind='forged' WHERE seq=1",
        "UPDATE runs SET state='KILLED'",
        "UPDATE runs SET body='{}'",
    ],
)
def test_sqlite_tampering(guard, statement):
    guard.start("Audit state")
    guard.store.db.execute(statement)
    guard.store.db.commit()
    assert not guard.store.verify()["valid"]


def test_coordinated_tail_deletion_detected_by_head(guard):
    guard.start("Audit tail")
    guard.store.db.execute("DELETE FROM events")
    guard.store.db.execute("DELETE FROM runs")
    guard.store.db.commit()
    guard.store.audit.write_text("")
    assert not guard.store.verify()["valid"]


def test_missing_run_projection_detected(guard):
    guard.start("Detect deleted projection")
    guard.store.db.execute("DELETE FROM runs")
    guard.store.db.commit()
    assert not guard.store.verify()["valid"]


def test_control_projection_tampering_detected(guard):
    guard.halt("tool", "export", "Contain writes")
    guard.store.db.execute("DELETE FROM controls")
    guard.store.db.commit()
    assert not guard.store.verify()["valid"]
