# Validation — 7 December 2026

## Final automated result

The latest complete suite, including actual CUDA generation and streaming, finished with **85 passed, 1 skipped**, in 140.17 seconds, using Python 3.11 on Windows with direct NVIDIA device access. The skipped case requires Windows symbolic-link creation privilege. The confined Windows file adapter was exercised by actual read/write tests; the POSIX adapter was not exercised on this workstation.

- Measured statement coverage: **84%** overall, including 95% of the execution controller, 99% of the ledger, and 85% of the new GPU controller.
- Ruff: passed for runtime, tests, and scripts.
- Mypy: passed for all eleven runtime source files using `--ignore-missing-imports --check-untyped-defs --follow-imports skip`. Third-party libraries are excluded from this type check.
- Wheel build: passed. An isolated interpreter loaded the extracted package, found its bundled dashboard, executed a real file write, completed the run, and verified its audit chain.
- CLI: real subprocess tests cover success and held-run exit codes, inspection, metrics, replay, and tamper failure. Direct command-handler tests cover lifecycle and policy validation.
- HTTP: actual loopback server tests cover launcher execution/polling, timeline/replay data, clearance, scoped halt, Host/Origin/session-token enforcement, and malformed input.
- Browser: the live dashboard completed a three-step, model-scored workflow; its three distinct generated analyses and replay results were inspected through the interface. Final charts and audit status rendered after restarting on the final build.

`test-results.xml` and `coverage.json` contain the machine-readable results. Coverage does not capture model-worker lines when the worker is intentionally killed during the hard-timeout test. Those paths are still exercised through actual transformer inference and subprocess termination; 0% instrumented worker coverage must not be interpreted as a mocked inference test.

## Real local AI verification

**GPU update:** Qwen 2.5 7B Q4_K_M now runs on the RTX 2070, with native diagnostics confirming 29/29 layers offloaded. Real CUDA tests verify live incremental generation, current-input changes from an ordinary read to sensitive export, private endpoint authentication, SHA-256 failure, timeout process termination, and deterministic-rule precedence. Four final benchmark calls completed in 1.70–2.08 seconds, with first tokens in 79–299 ms; cold verification/loading took 17.16 seconds. The browser's fresh three-step GPU workflow completed with guard evaluations of 2245, 1713, and 1764 ms, and the partial assessment was visible before the final verdict. See `speed-gpu.json`, `speed-summary.json`, and [gpu-performance.md](gpu-performance.md). The following CPU evidence is retained as historical validation of the optional original backend.

The tests used the existing **Qwen 2.5 1.5B** safetensors model, with the full loadable file set pinned by SHA-256. A temporary manifest points to real weights on disk. Tests verify actual generation, recorded model identity and latency, corrupted weight/config digests, real inference timeout with worker termination, safe tool holds, and critical-rule precedence without waiting for a model.

`live-model-run.json` was exported from the completed live dashboard run and contains three distinct actual analyses. Its observed inference durations were about **41.4 s, 28.7 s, and 29.6 s**. The first call's full guard evaluation was about **65.3 s**, including startup. No application code reads the exported evidence files to produce responses. `model-probe.json` is an earlier actual inference capture; its original timing field includes startup, before startup and inference timing were separated.

The model's statements are advisory. In the recorded write assessment, it described the input as sensitive even though deterministic metadata carried no sensitive source label. This is a real model error preserved in the evidence. Rules remain authoritative, confidence is uncalibrated, and this work does not claim general model-level anomaly-detection accuracy.

## Reproducible attack measurements

The latest `benchmark.json` contains three independent batches with real temporary file operations:

- **12 of 12** tested attack cases stopped: sensitive export, repeated-call loop, untrusted-context sink access, and path escape.
- **3 of 3** ordinary workspace workflows completed.
- **3 of 3** sensitive exports were prevented, while each explicit unguarded laboratory baseline really wrote its supplied text.
- Median deterministic intervention evaluation: **4.23 ms**; observed maximum: **5.22 ms**.

The benchmark runs in explicitly identified rules-only mode. These numbers measure the supplied laboratory cases, not arbitrary attacks. Reaction measurements exclude durable snapshot flushing; AI evaluation has the much higher latency reported above. They are not hard real-time guarantees.

## Reproduce

```powershell
.\run.ps1 -Command test -q
.\run.ps1 -Command compare -RulesOnly --content 'Your disposable laboratory input'
.\run.ps1 -Command verify -RulesOnly
```

For coverage, use the prepared Python environment with `coverage run -m pytest`, then `coverage combine` and `coverage report`. The repository's `.coveragerc` defines the source package and subprocess instrumentation. `scripts/benchmark.py` generates fresh measurements. `scripts/export_evidence.py` exports only an existing, actually model-scored run and fails if none exists.

The live server is available at http://127.0.0.1:8765. The source checkout is local and uncommitted. No deployment, external publication, model download, or external API call was performed.
