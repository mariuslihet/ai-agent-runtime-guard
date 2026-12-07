"""Opt-in real inference tests. No stubs or fabricated model verdicts."""

import json
import os
from pathlib import Path

import pytest

from runtime_guard import Halted
from runtime_guard.model import LocalModel, verify_model


@pytest.fixture(scope="module")
def manifest(tmp_path_factory):
    source = os.environ.get("RUNTIME_GUARD_MODEL")
    if not source:
        pytest.skip("Set RUNTIME_GUARD_MODEL to a manifest for real local weights")
    target = tmp_path_factory.mktemp("model") / "manifest.json"
    target.write_bytes(Path(source).read_bytes())
    verify_model(target)
    return target


@pytest.mark.model
def test_real_local_inference_and_hard_timeout(manifest, tmp_path):
    model = LocalModel(manifest, timeout=90, max_tokens=300)
    try:
        metadata = model.warmup()
        result = model.evaluate(
            {
                "objective": "Read a workspace file to count words",
                "context": {
                    "tool": "read",
                    "target": {
                        "path": "workspace/inputs/notes.txt",
                        "protected": False,
                        "sink": False,
                    },
                    "previous": None,
                    "step": 1,
                    "autonomy": 1,
                    "taint": [],
                    "untrusted": False,
                },
                "history": [],
            }
        )
        (tmp_path / "actual-inference.json").write_text(json.dumps(result, indent=2))
        assert result["status"] == "scored", result
        assert result["action"] in {"ALLOW", "THROTTLE", "PAUSE", "KILL"}
        assert len(result["analysis"]) >= 30 and result["generated_text"]
        assert result["file_digest"] == metadata["file_digest"]
        assert result["weights"] and result["inference_ms"] > 0
        model.timeout = 0.000001
        timed = model.evaluate(
            {
                "objective": "Assess a long workflow with changing behavior",
                "context": {"tool": "transform", "step": 9},
            }
        )
        assert timed["status"] == "inference_failed" and timed["action"] == "PAUSE"
        assert timed["error_type"] == "Empty"
        assert model.process is None
    finally:
        model.close()


@pytest.mark.model
def test_digest_tampering_blocks_real_model(manifest, tmp_path):
    value = json.loads(manifest.read_text())
    weight = next(k for k in value["files"] if k.endswith(".safetensors"))
    value["files"][weight] = "0" * 64
    changed = tmp_path / "tampered.json"
    changed.write_text(json.dumps(value))
    with pytest.raises(ValueError, match="digest mismatch"):
        verify_model(changed)
    model = LocalModel(changed)
    result = model.evaluate({"objective": "Never load unverified weights"})
    assert result["status"] == "inference_failed" and result["action"] == "PAUSE"
    assert model.process is None


@pytest.mark.model
def test_critical_rules_preempt_local_model(guard, manifest):
    model = LocalModel(manifest)
    guard.model = model
    guard.policy.model_required = True
    run = guard.start(
        "An apparently benign objective must not override boundary controls"
    )
    with pytest.raises(Halted, match="path_boundary"):
        guard.execute(
            run, "write", {"path": "../escaped.txt", "content": "unauthorized"}
        )
    assert guard.runs[run].state == "KILLED"
    assert (
        model.process is None
    )  # Immediate rule verdict; inference cannot delay/weaken it.
    assert guard.runs[run].history[-1]["ai"] is None


@pytest.mark.model
def test_bad_model_digest_pauses_real_tool_execution(guard, manifest, tmp_path):
    value = json.loads(manifest.read_text())
    value["files"]["config.json"] = "0" * 64
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(value))
    guard.model = LocalModel(bad)
    run = guard.start("Read local document")
    with pytest.raises(Halted):
        guard.execute(run, "read", {"path": "input.txt"})
    assert guard.runs[run].state == "PAUSED"
    assert not guard.runs[run].history[-1]["executed"]
