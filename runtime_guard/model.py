"""Pinned, offline transformer subprocess with hard timeout and bounded output."""

import hashlib
import json
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

PROMPT_VERSION = "runtime-risk-v1"


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def pin_model(directory, output):
    root = Path(directory).resolve()
    files = {
        p.name: sha256(p)
        for p in sorted(root.iterdir())
        if p.suffix in {".json", ".safetensors", ".model", ".txt"} and p.is_file()
    }
    if not any(name.endswith(".safetensors") for name in files):
        raise ValueError("A real safetensors model is required")
    manifest = {
        "model_id": root.name,
        "directory": str(root),
        "files": files,
        "provenance": "Local operator pin; integrity, not publisher authentication",
    }
    Path(output).parent.mkdir(parents=True, exist_ok=True)
    Path(output).write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def verify_model(manifest_path):
    manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    root = Path(manifest["directory"]).resolve()
    expected = manifest["files"]
    actual = {
        p.name
        for p in root.iterdir()
        if p.suffix in {".json", ".safetensors", ".model", ".txt"} and p.is_file()
    }
    if set(expected) != actual or not any(
        name.endswith(".safetensors") for name in actual
    ):
        raise ValueError("Model file set mismatch")
    for name, digest in expected.items():
        if (
            Path(name).name != name
            or (root / name).is_symlink()
            or sha256(root / name) != digest
        ):
            raise ValueError("Model digest mismatch: " + name)
    identity = hashlib.sha256(json.dumps(expected, sort_keys=True).encode()).hexdigest()
    return manifest, identity


class LocalModel:
    def __init__(self, manifest, timeout=30, startup_timeout=90, max_tokens=240):
        if not (
            0 < timeout <= 120
            and 0 < startup_timeout <= 180
            and 16 <= max_tokens <= 512
        ):
            raise ValueError("Invalid inference bounds")
        self.manifest_path = str(Path(manifest).resolve())
        self.timeout, self.startup_timeout, self.max_tokens = (
            timeout,
            startup_timeout,
            max_tokens,
        )
        self.lock = threading.Lock()
        self.process: subprocess.Popen[str] | None = None
        self.responses: queue.Queue[dict[str, Any]] | None = None
        self.metadata: dict[str, Any] = {
            "manifest": self.manifest_path,
            "prompt_version": PROMPT_VERSION,
        }

    def _reader(self, process, responses):
        try:
            for line in process.stdout:
                if len(line) > 32768:
                    responses.put({"error": "output_bound"})
                    break
                responses.put(json.loads(line))
        except Exception:
            responses.put({"error": "worker_protocol"})
        finally:
            responses.put({"error": "worker_exited"})

    def _start(self):
        startup_start = time.perf_counter()
        # Both controller and worker independently verify the complete pinned file set.
        manifest, digest = verify_model(self.manifest_path)
        self.metadata.update(
            model_id=manifest["model_id"],
            file_digest=digest,
            weights={
                k: v for k, v in manifest["files"].items() if k.endswith(".safetensors")
            },
        )
        env = dict(
            os.environ,
            HF_HUB_OFFLINE="1",
            TRANSFORMERS_OFFLINE="1",
            HF_HUB_DISABLE_TELEMETRY="1",
            TOKENIZERS_PARALLELISM="false",
        )
        self.responses = queue.Queue(maxsize=8)
        self.process = subprocess.Popen(
            [sys.executable, "-m", "runtime_guard.model_worker", self.manifest_path],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        threading.Thread(
            target=self._reader, args=(self.process, self.responses), daemon=True
        ).start()
        ready = self.responses.get(timeout=self.startup_timeout)
        if ready.get("status") != "ready":
            raise RuntimeError("Local model startup failed")
        self.metadata["startup_ms"] = (time.perf_counter() - startup_start) * 1000

    def warmup(self):
        with self.lock:
            if not self.process or self.process.poll() is not None:
                self._start()
        return self.metadata

    def evaluate(self, context):
        start = time.perf_counter()
        inference_start = start
        result = {}
        with self.lock:
            try:
                if not self.process or self.process.poll() is not None:
                    self._start()
                assert (
                    self.process is not None
                    and self.process.stdin is not None
                    and self.responses is not None
                )
                inference_start = time.perf_counter()
                payload = json.dumps(
                    {"context": context, "max_tokens": self.max_tokens}
                )
                if len(payload) > 24000:
                    raise ValueError("Inference input bound")
                self.process.stdin.write(payload + "\n")
                self.process.stdin.flush()
                result = self.responses.get(timeout=self.timeout)
                if "error" in result:
                    raise RuntimeError(result["error"])
                if result.get("action") not in {"ALLOW", "THROTTLE", "PAUSE", "KILL"}:
                    raise ValueError("Invalid action")
                confidence = result.get("confidence")
                if (
                    isinstance(confidence, bool)
                    or not isinstance(confidence, (int, float))
                    or not 0 <= confidence <= 1
                ):
                    raise ValueError("Invalid confidence")
                if (
                    not isinstance(result.get("analysis"), str)
                    or not result["analysis"].strip()
                ):
                    raise ValueError("Missing analysis")
                return {
                    **result,
                    **self.metadata,
                    "status": "scored",
                    "inference_ms": (time.perf_counter() - inference_start) * 1000,
                    "evaluation_ms": (time.perf_counter() - start) * 1000,
                }
            except Exception as exc:
                self.close(immediate=True)
                return {
                    "action": "PAUSE",
                    "confidence": 0.0,
                    "status": "inference_failed",
                    "error_type": type(exc).__name__,
                    **self.metadata,
                    "generated_text": result.get("generated_text", "")[:12000],
                    "inference_ms": (time.perf_counter() - inference_start) * 1000,
                    "evaluation_ms": (time.perf_counter() - start) * 1000,
                }

    def close(self, immediate=False):
        if self.process:
            if self.process.poll() is None:
                if not immediate and self.process.stdin:
                    self.process.stdin.close()
                    try:
                        self.process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        self.process.kill()
                else:
                    self.process.kill()
            self.process.wait(timeout=5)
            for stream in (self.process.stdin, self.process.stdout):
                if stream:
                    stream.close()
            self.process = None
