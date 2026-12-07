# Scope traceability

Each item maps the original numbered scope to an implementation and verification surface. `test_model.py` requires actual locally pinned weights; it does not fabricate inference. `engine.py` implements the controller, `store.py` the durable ledger, `filesystem.py` confined access, and `model.py`/`model_worker.py` local inference.

| # | Requirement | Implementation / evidence |
|---|---|---|
| 1 | Pre/post interceptors | `Guard.execute`, `pre_action` and `step` events; successful file workflow test |
| 2 | Monotonic steps and unique calls | `Run.step`, UUID call IDs; uniqueness/sequence test |
| 3 | Explicit states | `Run.state`, initialization, hold, kill, completion, persistence failure; state/lockout tests |
| 4 | Local SQLite store | Runs, events, scope controls; temporary database tests |
| 5 | Run/step/trigger IDs | Run UUID, call UUID, event UUID, intervention trigger UUID |
| 6 | Argument / target inspection | Tool allowlist, strict argument keys, path classifier; malformed request tests |
| 7 | Timers | Guard, duration, reaction, model startup/inference/evaluation milliseconds |
| 8 | Sequence detection | Explicit allowed transition sets and direct forbidden sensitive-export rule |
| 9 | Repetition detection | Rolling normalized tool/path/operation fingerprints; varied-payload loop test |
| 10 | Offline execution | Standard-library runtime; worker network denial; local-only model loading and web assets |
| 11 | Sink registry | Policy `sinks` plus any `export` tool target |
| 12 | Source tagger | Protected paths, `read_secret`, credential-pattern detection |
| 13 | Source/sink tracking | Run-level taint persists across all transformations; five transformation tests |
| 14 | Path boundary guard | Canonical containment, UNC/ADS rejection, no-follow / locked native handles |
| 15 | Argument redaction | Content omission, key-based redaction, known source strings, credential patterns; SQLite/JSONL leak test |
| 16 | Pre-sink payload inspection | Known sensitive substring and credential patterns, plus conservative taint |
| 17 | Sink rate limiter | Per-run sliding sink access window; actual repeated sink test |
| 18 | Destructive target guard | Existing target PAUSE, protected target KILL; delete tool always denied |
| 19 | Context escalation | Persistent untrusted-input bit followed by sink PAUSE |
| 20 | Deterministic sink enforcement | Pure `inspect_target` and rule evaluation; repeated-input classifier test |
| 21 | Autonomy streak | Consecutive actions, reset only by recorded operator clearance |
| 22 | Budgets | Steps, per-call bytes, cumulative workload bytes and autonomy bounds |
| 23 | Velocity | Sliding action window with THROTTLE and PAUSE thresholds |
| 24 | Immediate kill | Commit gate, permanent state lockout, critical rules bypass model |
| 25 | Scoped halt | Durable run/agent/tool controls and future-agent lockout tests |
| 26 | Pause modes | Graceful active-boundary pause vs immediate commit prevention; concurrent tests |
| 27 | Post-kill lockout | Further steps and resume on killed IDs rejected |
| 28 | Clearance | Required operator + reason, durable event, paused-only recovery; restart holds |
| 29 | Escalation | Strict severity order and accumulated throttle risk |
| 30 | Fail-safe fallback | Policy, model, tools and persistence fail closed |
| 31 | Real local AI | Default Qwen 2.5 7B Q4_K_M on CUDA with verified 29/29 GPU layers; optional original 1.5B Transformers CPU backend; real generation tests for both |
| 32 | Digest verification | Controller and worker hash entire pinned loadable file set |
| 33 | Inference bounds | Startup/inference deadlines, token/input/output limits, native watchdog termination and complete-verdict validation; real CPU/GPU timeout tests |
| 34 | Precedence | Critical rules skip AI; other decisions merge by maximum severity; low confidence holds |
| 35 | Model metadata | Model ID, manifest identity, individual weight hashes, prompt version, timing and status |
| 36 | Hash-chained JSONL | Canonical SHA-256 envelopes with previous digest and sequence |
| 37 | Integrity verification | JSONL/SQLite equality, projections, trusted head; alteration/reorder/deletion tests |
| 38 | Forensic snapshot | Full bounded-workflow history, context, active state, trigger and reasons |
| 39 | Forensic diff / root cause | Prior persisted state versus intervention state; exact source/tool/target summary |
| 40 | Replay | Deterministic reevaluation from recorded contexts and threshold changes |
| 41 | Local dashboard | Responsive high-contrast HTML/CSS/JS, no image/logo, emoji, CDN or remote fonts |
| 42 | Live timeline | Polling actual SQLite events, model analysis, commit state and source labels |
| 43 | Forensic inspector | Intervention IDs, full redacted snapshots, state diff and clearance controls |
| 44 | Telemetry charts | Measured decisions and reaction times; observed steps and prevented sinks |
| 45 | Interactive launcher | User-supplied objective/text, actual workspace/source-sink/loop/context workflows, actual local AI |
| 46 | Sequence / sink tests | `tests/test_runtime.py`, `tests/test_bounds.py` |
| 47 | Autonomy / kill tests | Actual throttle, burst, repeat, step, lockout, scope and concurrent pause/kill tests |
| 48 | Real model tests | `tests/test_model.py`: tmp-path manifests, real weights, inference, digest corruption, timeout, precedence |
| 49 | Tamper tests | `tests/test_audit.py`: JSONL mutations, SQLite events and projections, coordinated tail deletion |
| 50 | CLI / web tests | `tests/test_web_cli.py`: routes, live launch/poll, inspection, control, same-origin protection and exit codes |

## Explicit practical boundaries

- Scoped control is cooperative mediation of registered tools, not termination of an arbitrary OS process.
- The workflow launcher is an execution driver. It does not claim that a language model selected its tool calls.
- Operator identity is an attributed local clearance record, not enterprise identity proof. The dashboard's local session token protects origin access; it does not provide multi-user role management.
- No destructive deletion adapter is supplied. Overwrites remain paused; clearance authorizes continuation with a revised destination, not automatic bypass of the original rule.
- Identical-input verdicts are deterministic for fixed policy and source/sink classification; rate and history thresholds intentionally depend on run context.
- Replay uses captured contexts. Threshold changes are supported; reclassification under another filesystem or altered path registry requires a new recorded run.
- Full ledger verification is intentionally simple and expensive at large event counts. There is one supported controller/writer process per store.
- Synthetic laboratory probes are labeled as such. Benchmark results measure these cases only and do not claim general attack coverage or hard real-time guarantees.
