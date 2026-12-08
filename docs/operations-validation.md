# Operations additions — 8 December 2026

## Features

- Agent/tool quarantine with recorded operator attribution, persistent containment and inspection of active controls. Already killed runs cannot resume. Tool quarantine applies at the existing pre-action/commit boundaries.
- Numeric rule-threshold simulation against verified recorded contexts. It separates the recorded verdict from current deterministic rules and candidate deterministic rules. Simulation never executes tools, invokes a model, writes audit events or changes active policy.
- Per-run performance analysis of recorded guard time, model inference, first-token latency, guard overhead and tool/persistence work. Missing measurements remain empty. Medians and nearest-rank observed p95 values include sample counts and are not latency guarantees.

All UI operations use the existing loopback session and origin checks. Analysis refuses unverified history, and simulation cannot change workspace boundaries, source/sink registries or model requirements. Quarantine reasons redact known source values and credential patterns. Containment is applied under the same commit lock as side effects. An independently issued manual halt is not falsely attributed to an earlier operator action.

## Verification

The final non-model regression group completed with **130 passed, 1 skipped, 7 deselected**, including 32 new operations/redaction tests. The skip requires Windows symlink privilege. Tests exercise actual temporary SQLite stores, local file actions, restart persistence, HTTP authentication, redaction, invalid configuration, immutable simulation, real captured timing and tamper rejection.

Browser verification covered the quarantine console, a threshold comparison that changed a recorded write from ALLOW to candidate KILL without changing the active policy, and historical and freshly generated GPU performance views. Older redacted timing values are excluded from numeric statistics. A narrowly bounded numeric `first_token_ms` field is now retained in future audit records; strings under that key and ordinary credential-bearing fields remain redacted. A fresh three-step GPU run completed with a median inference time of approximately 1.95 seconds and median first-token time of 147 ms. `restored-gpu-performance.json` contains the measured rows and summaries.

Mypy checked all fourteen runtime modules. Baseline Ruff checks (`E4,E7,E9,F`) and JavaScript syntax checks passed. The wider global Ruff profile additionally flags pre-existing patterns such as deliberate fail-closed exception handlers; those unrelated handlers were preserved. The wheel build includes both new operations modules.

## Local prerequisite restoration

The previously configured Python/model/runtime directories had been deleted. A project-local Python test environment was provisioned, and the operator explicitly requested recreating the GPU assets. `scripts/provision_gpu.py` downloads the previously pinned model revision and native runtime from official Hugging Face and llama.cpp release URLs, verifies archive and model SHA-256 digests, verifies each extracted runtime file against the prior manifest, and repins the installation. Application execution remains offline; provisioning is an explicit setup action.

Model weights live under an ignored `models/weights` directory, while the interpreter, native CUDA runtime and download archives live under an ignored `.tools` directory. The private runtime configuration uses project-relative locations. The README contains no personal drive paths. Optional old CPU model manifests were retained but their deleted weights were not replaced; the launcher only auto-selects model tests when the required local paths exist.

The recreated GPU installation passed **three real CUDA tests**, covering inference, streaming, changed inputs, digest checks, timeout and rule precedence, with results recorded in `restored-gpu-tests.xml`. A fresh live browser workflow additionally confirmed restored generation and persistent numeric timing data. No model response is substituted when assets or inference are unavailable.
