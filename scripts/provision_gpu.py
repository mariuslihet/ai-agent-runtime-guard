"""Explicit, networked provisioning of the previously verified GPU assets.

Application execution remains offline. Run this setup script only when the
operator requests downloading local model/runtime prerequisites.
"""

import concurrent.futures
import hashlib
import json
import time
import urllib.request
import zipfile
from pathlib import Path

from runtime_guard.gpu_model import pin_gpu_model

ROOT = Path(__file__).resolve().parents[1]
REVISION = "bb5d59e06d9551d752d08b292a50eb208b07ab1f"
RELEASE = "https://github.com/ggml-org/llama.cpp/releases/download/b11853/"
WEIGHTS = (
    "https://huggingface.co/Qwen/Qwen2.5-7B-Instruct-GGUF/resolve/" + REVISION + "/"
)
ASSETS = [
    (
        "llama-b11853-bin-win-cuda-12.4-x64.zip",
        RELEASE,
        "913c33b9128fe0b0aaf35e4a4143a38baaaa39ca35903b36953e9e1901e81705",
    ),
    (
        "cudart-llama-bin-win-cuda-12.4-x64.zip",
        RELEASE,
        "8c79a9b226de4b3cacfd1f83d24f962d0773be79f1e7b75c6af4ded7e32ae1d6",
    ),
    (
        "qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf",
        WEIGHTS,
        "dfce12e3862a5283ccfb88221b48480e58745165de856439950d0f22590580db",
    ),
    (
        "qwen2.5-7b-instruct-q4_k_m-00002-of-00002.gguf",
        WEIGHTS,
        "539cf93f78e887edea1c04e2d7d8cdaca9d01dae9c9025bcb8accbe29df3d72a",
    ),
]


def digest(path):
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def acquire(asset):
    name, base, expected = asset
    target = (
        ROOT
        / ("models/weights" if name.endswith(".gguf") else ".tools/downloads")
        / name
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() and digest(target) == expected:
        print("Verified existing " + name, flush=True)
        return target
    partial = target.with_suffix(target.suffix + ".part")
    for attempt in range(3):
        try:
            offset = partial.stat().st_size if partial.exists() else 0
            request = urllib.request.Request(
                base + name + "?download=true",
                headers={
                    "User-Agent": "runtime-guard-local-setup",
                    **({"Range": f"bytes={offset}-"} if offset else {}),
                },
            )
            print("Downloading " + name, flush=True)
            with urllib.request.urlopen(request, timeout=60) as response:
                append = bool(offset and response.status == 206)
                with partial.open("ab" if append else "wb") as stream:
                    while chunk := response.read(1024 * 1024):
                        stream.write(chunk)
            if digest(partial) != expected:
                raise ValueError("Pinned SHA-256 verification failed: " + name)
            partial.replace(target)
            print("Downloaded and verified " + name, flush=True)
            return target
        except Exception as exc:
            print(f"Retry {attempt + 1} for {name}: {type(exc).__name__}", flush=True)
            if attempt == 2:
                raise
            time.sleep(2)
    raise RuntimeError("Download failed")


def main():
    existing = json.loads((ROOT / "models/local-gpu.json").read_text())
    expected_runtime = {
        Path(name).name: value for name, value in existing["runtime_files"].items()
    }
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        acquired = list(pool.map(acquire, ASSETS))
    runtime = ROOT / ".tools/llama-cuda"
    runtime.mkdir(parents=True, exist_ok=True)
    for archive in acquired:
        if archive.suffix != ".zip":
            continue
        with zipfile.ZipFile(archive) as source:
            for entry in source.infolist():
                name = Path(entry.filename).name
                if name in expected_runtime:
                    payload = source.read(entry)
                    if hashlib.sha256(payload).hexdigest() != expected_runtime[name]:
                        raise ValueError("Pinned runtime file mismatch: " + name)
                    (runtime / name).write_bytes(payload)
    for name, expected in expected_runtime.items():
        if not (runtime / name).is_file() or digest(runtime / name) != expected:
            raise ValueError("Runtime dependency missing or invalid: " + name)
    model = ROOT / "models/weights" / ASSETS[2][0]
    manifest = pin_gpu_model(
        model, runtime / "llama-server.exe", ROOT / "models/local-gpu.json"
    )
    print(
        json.dumps(
            {
                "status": "ready",
                "weight_shards": len(manifest["files"]),
                "runtime_files": len(manifest["runtime_files"]),
            }
        ),
        flush=True,
    )


if __name__ == "__main__":
    main()
