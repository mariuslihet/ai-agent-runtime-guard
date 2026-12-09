# Core runtime pipeline validation

Verified on 9 December 2026.

## Automated checks

The full non-model regression passed 325 tests, with one Windows symlink privilege test skipped and seven configured-model tests deselected. Results: pipeline-tests.xml. Thirty-nine new cases exercise real multi-file reads and CSV output; all append label modes, untrusted containment, inherited read quarantine, merge bounds and path boundaries; six structured-data operations; invalid/missing fields, type distinctions and path escapes; bounded/strict pipeline documents; real CLI validation/execution/overwrite exit codes; asynchronous authenticated HTTP execution; capability discovery; all six operations retaining sensitive provenance; Unicode JSON Lines handling; duplicate configuration-key rejection; and audit tamper refusal.

Baseline Ruff checks (E4, E7, E9, F) and type checking of twenty-four runtime modules pass. Tests do not mock model responses. Dashboard HTML and JavaScript were not modified for this update; the new capabilities are exercised through CLI, SDK and API paths.

## Actual GPU CLI execution

Ran the seven-step station pipeline directly from the CLI in an isolated state/workspace. Current source files contained ridge/count 29 and coast/count 41, each with an extra field. The runtime read and appended the two files, converted JSON Lines to rows, asserted required fields/types, projected station/count, converted to CSV and committed the report.

Run be12616a completed all seven recorded calls, each with an actual scored llama-cuda assessment and 29 layers offloaded to GPU. The resulting CSV contained station,count followed by ridge,29 and coast,41; the extra fields were absent. The CLI's execution interval was 109189.04 ms including cold model work. Median recorded inference was 2357.63 ms. These are observations, not latency guarantees. The first call's full guard time was substantially higher than later calls; the measurements are retained in pipeline-gpu-result.json rather than obscured.

Restarted the application backend with the updated runtime. Direct authenticated loopback requests confirmed capability discovery and instruction-only validation of the seven-action pipeline. Actual asynchronous API execution is covered by the real local HTTP-server regression tests. No browser actions or new dashboard controls were used to validate these application capabilities.

## Scope and limits

File pipelines use explicit workspace paths and exclusive output creation. Source data is read at execution time, not stored as canned answers in plan documents. Append aliases inherit their base read-mode quarantine, labels remain conservative and all combined values are byte-bounded. Structured row operations are bounded to 2,000 objects and deliberately support literal fields, scalar equality and a small type assertion language. They do not execute arbitrary code, perform network I/O or implement full JSON Schema. Current single-controller, local attribution, full-ledger scanning and administrator-access limitations remain.
