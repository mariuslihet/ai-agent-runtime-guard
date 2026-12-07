"""Summarize measured real generation; no timings or answers are synthesized."""

import json
import statistics
from pathlib import Path


def main():
    root = Path(__file__).resolve().parents[1]
    baseline = json.loads((root / "docs/speed-baseline.json").read_text())
    gpu = json.loads((root / "docs/speed-gpu.json").read_text())
    before = [r["inference_ms"] / 1000 for r in baseline["results"]]
    after = [r["inference_ms"] / 1000 for r in gpu["results"]]
    ttft = [r["first_token_ms"] for r in gpu["results"]]
    assert all(r["status"] == "scored" for r in baseline["results"] + gpu["results"])
    assert baseline["cases"] == gpu["cases"][: len(baseline["cases"])]
    summary = {
        "before_seconds": before,
        "after_seconds": after,
        "first_token_ms": ttft,
        "median_speedup": statistics.median(before) / statistics.median(after),
        "cold_start_seconds": gpu["cold_start_ms"] / 1000,
        "device": gpu["metadata"]["device"],
        "gpu_layers": gpu["metadata"]["gpu_layers"],
        "all_generated": True,
        "word_counts": [len(r["analysis"].split()) for r in gpu["results"]],
    }
    (root / "docs/speed-summary.json").write_text(json.dumps(summary, indent=2))
    text = f"""# Local GPU response performance

The default runtime now performs real token generation on the **{summary["device"]}**, with all **{summary["gpu_layers"]} model layers** confirmed on CUDA. It uses the existing Qwen 2.5 7B Q4_K_M model and pinned local llama.cpp runtime; nothing was downloaded.

## Measured results

| Metric | Original CPU path | New GPU path |
|---|---:|---:|
| Complete assessment | {min(before):.2f}–{max(before):.2f} s | {min(after):.2f}–{max(after):.2f} s |
| Median completion | {statistics.median(before):.2f} s | {statistics.median(after):.2f} s |
| First generated token | Not previously streamed | {min(ttft):.0f}–{max(ttft):.0f} ms |
| Cold verification/loading | {baseline["cold_start_ms"] / 1000:.2f} s | {summary["cold_start_seconds"]:.2f} s |

Median completion improved approximately **{summary["median_speedup"]:.1f}×** across the measured deployed paths. This is a small comparison: two original calls and four GPU calls using the same two current-context inputs twice. It is not a p95 service-level guarantee or a pure GPU-versus-CPU hardware benchmark: the backend, model size/precision, prompt, and structured-output constraints changed. The original CPU backend used the 1.5B float32 model; the new backend uses the larger 7B quantized model and a generated analysis constrained to at least 400 characters. Full analyses, token counts, native timing data, hashes and current-context inputs are retained in `speed-baseline.json` and `speed-gpu.json`.

The initial GPU process is verified and preloaded in the background when the dashboard starts. Cold startup is distinct from a warmed assessment. Browser polling during generation runs every 250 ms, so visible first text includes up to one polling interval plus local request/render overhead. Full tools wait for completed JSON validation and rule precedence; streaming never authorizes an unfinished verdict.

## Freshness and content

Every request generates tokens from the current objective, redacted tool/target context, counters, source labels and recent history. No output or verdict cache exists. Repeated identical inputs may produce identical generated answers because temperature is zero. Native timing evidence records newly predicted tokens on every call, including repetitions. The only reused model state is verified loaded weights and prompt-prefix KV tensors. Different read and transform contexts produced different explanations; additional real CUDA tests change a benign read into a sensitive export and check the changed assessment.

## Operation

Start `./run.ps1`; it selects `models/local-gpu.json`. The dashboard displays CUDA readiness, actual GPU name, and verified offloaded-layer count. During generation, its live panel displays the actual evolving output for the selected run. The temporary preview is separate from recorded final analysis and is not included in the hash ledger until complete.

Run from a normal local PowerShell session with CUDA device access. During diagnosis, the restricted agent process could allocate VRAM but stalled CUDA execution; running the same native runtime with direct GPU device access resolved the stall. The live service was restarted with that access. This change does not require disabling Windows protections, changing GPU power settings, installing a CUDA PyTorch build, or downloading model weights.

The native endpoint binds only to 127.0.0.1 on an ephemeral port with a random per-process API key. Proxy use is disabled; native web UI, agent tools and slot endpoints are disabled. The model and runtime executable/DLL set must match the pinned SHA-256 digests. CUDA failure or malformed/overdue generation pauses tools rather than falling back to a canned answer or a CPU response.

To reproduce the inference comparison, run `scripts/baseline_speed.py`, `scripts/gpu_speed.py` with direct CUDA access, and `scripts/gpu_report.py` in the prepared environment. GPU tests require `RUNTIME_GUARD_GPU_MODEL` pointing to the pinned manifest. Tests and benchmarks create their own GPU process; stop the live server first on an 8 GB card to avoid two model copies competing for VRAM.
"""
    (root / "docs/gpu-performance.md").write_text(text, encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
