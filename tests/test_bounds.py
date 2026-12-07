from pathlib import Path
import pytest
from runtime_guard import Halted


def test_cumulative_workload_blocked_before_commit(guard):
    guard.policy.max_workload_bytes = 16
    run = guard.start("Workload bound")
    with pytest.raises(Halted, match="workload_budget"):
        guard.execute(run, "write", {"path": "large.txt", "content": "abcdef" * 10})
    assert not (Path(guard.policy.workspace) / "large.txt").exists()


def test_secret_like_payload_stopped_without_explicit_source(guard):
    run = guard.start("Check outgoing payload")
    with pytest.raises(Halted, match="sensitive_source_to_sink"):
        guard.execute(
            run,
            "export",
            {
                "path": "exports/payload.txt",
                "content": "api_key=runtime-sensitive-value",
            },
        )
    assert "runtime-sensitive-value" not in guard.store.audit.read_text()


def test_secret_like_normal_source_is_tagged(guard):
    (Path(guard.policy.workspace) / "ordinary.txt").write_text(
        "password=runtime-sensitive-value"
    )
    run = guard.start("Classify source contents")
    guard.execute(run, "read", {"path": "ordinary.txt"})
    assert guard.runs[run].taint
    guard.execute(run, "transform")
    with pytest.raises(Halted):
        guard.execute(run, "export", {"path": "exports/result.txt"})


def test_read_size_bound(guard):
    guard.policy.max_bytes = 100
    (Path(guard.policy.workspace) / "large.txt").write_text("x" * 101)
    run = guard.start("Bounded read")
    with pytest.raises(Halted):
        guard.execute(run, "read", {"path": "large.txt"})


def test_link_target_rejected(guard):
    root = Path(guard.policy.workspace)
    link = root / "linked.txt"
    try:
        link.symlink_to(root / "input.txt")
    except OSError:
        pytest.skip("Windows symlink privilege unavailable")
    run = guard.start("Reject links")
    with pytest.raises(Halted, match="link_path"):
        guard.execute(run, "read", {"path": "linked.txt"})


def test_unknown_run_control_rejected(guard):
    with pytest.raises(ValueError, match="Unknown run"):
        guard.halt("run", "missing")


def test_unsupported_graceful_tool_control_rejected(guard):
    with pytest.raises(ValueError):
        guard.halt("tool", "write", mode="graceful")
