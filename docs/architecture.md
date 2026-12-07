# Architecture and threat model

## GPU execution update

The workstation now defaults to a persistent llama.cpp CUDA process using the existing Qwen 2.5 7B Q4_K_M weights. Controller startup pins/verifies every weight shard and the executable/DLL set, binds an authenticated endpoint to IPv4 loopback, disables native agent tools and web UI, forces all layers onto the GPU, and confirms the full offload count in actual startup diagnostics. If CUDA loading fails, there is no silent CPU fallback; eligible tools remain held. The original verified safetensors/Transformers subprocess is still an explicitly selectable backend.

The dashboard preloads CUDA in the background. Each assessment streams newly generated JSON from its current context into a request-identified preview. Partial text is neither a guard verdict nor an audited final assessment. `Guard.execute` still waits for validated, complete action/confidence/analysis fields, applies deterministic precedence, then enters the unchanged commit gate. A watchdog kills the native process at the inference deadline, including when a stream stalls; failure returns PAUSE. Only prompt-prefix KV state is reused, not answers. Live preview data is ephemeral and inherits the guard's redacted model input.

Full performance evidence, cold-start costs, and the direct GPU execution requirement are documented in [gpu-performance.md](gpu-performance.md).

```mermaid
flowchart TD
  Agent[Agent or local workflow driver] --> Pre[Pre-action interceptor: unique call ID and monotonic step]
  Pre --> Inspect[Tool / argument / canonical path inspector]
  Inspect --> Rules[Sequence graph, taint, sink and autonomy rules]
  Rules -->|Critical / hold rule| Stop[PAUSE or permanent KILL]
  Rules -->|Eligible call| AI[Verified local transformer subprocess]
  AI --> Merge[Strictest decision wins; low confidence / timeout holds]
  Merge -->|ALLOW or bounded THROTTLE| Gate[Scoped halt check + side-effect commit gate]
  Gate --> Files[Exclusive file creation / no-follow or locked directory handles]
  Files --> Post[Post-action interceptor + conservative taint propagation]
  Post --> State[Run state machine]
  Stop --> Forensics[Trigger + context + redacted call history]
  State --> Audit[SQLite + hash-chained JSONL + head anchor]
  Forensics --> Audit
  Audit --> UI[Loopback dashboard + local charts + replay]
  UI -->|Explicit operator clearance| State
```

```mermaid
stateDiagram-v2
  [*] --> INITIALIZED
  INITIALIZED --> RUNNING: valid policy / agent permitted
  INITIALIZED --> PAUSED: invalid policy
  INITIALIZED --> KILLED: agent quarantine
  RUNNING --> THROTTLED: bounded burst / repetition warning
  THROTTLED --> RUNNING: next low-risk action
  RUNNING --> PAUSED: medium risk / inference failure / graceful boundary
  THROTTLED --> PAUSED: accumulated risk
  RUNNING --> KILLED: critical rule / operator halt
  THROTTLED --> KILLED: critical rule / operator halt
  PAUSED --> RUNNING: recorded operator clearance
  PAUSED --> KILLED: immediate operator halt
  RUNNING --> COMPLETED: workflow complete
  THROTTLED --> COMPLETED: workflow complete
  RUNNING --> FAILED: evidence persistence failure
  PAUSED --> FAILED: evidence persistence failure
  KILLED --> [*]
  COMPLETED --> [*]
  FAILED --> [*]
```

## Assets and adversaries

Protected assets are source confidentiality, workspace boundary integrity, protected configuration files, execution budgets, and durable evidence. An attacker may control supplied document content, model-facing objective text, tool arguments, tool ordering, destination paths, and repeated invocation attempts. Untrusted text can shift an agent's behavior; it cannot change the guard policy through these tools.

The trusted computing base includes the controller, Python runtime, policy, verified local model loader, and operating system. The model's conclusions are untrusted advice and cannot loosen deterministic decisions. The supplied transformer receives redacted objective and metadata, not source contents or tool privileges. A model instruction attack may produce a worse decision, but source/sink, boundary, and budget rules remain authoritative.

## Concrete failure modes and defenses

| Failure | Detection | Intervention / evidence |
|---|---|---|
| Sensitive read immediately followed by export | Forbidden transition + source labels | Pre-action KILL; source and destination context |
| Sensitive content transformed before export | Conservative run-level taint persists across transformations | KILL before destination is created |
| Secret-like payload without tagged provenance | Pre-sink credential pattern inspection | KILL with redacted payload |
| Untrusted input before a sink | Persistent untrusted-context bit | PAUSE and clearance |
| Out-of-order workflow | Explicit allowed transition graph | PAUSE with previous/current tools |
| Repetition with changing payload | Normalized tool/path/operation fingerprints in last ten steps | THROTTLE then KILL |
| Runaway autonomy / workload | Step, autonomy, burst, sink-rate and byte budgets | THROTTLE, PAUSE or KILL |
| Agent pretends to check in | Agent checkpoint cannot reset autonomy | PAUSE at real bound |
| Path escape, UNC, ADS, symlink or junction | Path registry + reparse checks + handle-based file access | KILL or fail-closed PAUSE |
| Overwrite / protected deletion | Existing-target and protected-path inspection | PAUSE / KILL; deletion adapter never executes |
| Model timeout, malformed output, wrong digest | Bounded subprocess, validated JSON and pinned file set | PAUSE; no canned answer |
| Run attempts to act after kill | Permanent run-state lockout and durable controls | Reject before further tool execution |
| Interrupted controller resumes silently | Startup detects nonterminal persisted runs | Audited PAUSE and mandatory clearance |
| SQLite or JSONL tampering | Exact event envelope comparison, hashes and independent head | Fail closed before the next commit |
| Browser origin attacks | IPv4 loopback, strict Host/Origin checks and session token | Reject cross-origin API mutation |

## Enforcement details

Only the highest-severity verdict can commit: `ALLOW < THROTTLE < PAUSE < KILL`. Critical deterministic decisions skip inference entirely. On eligible calls, a model can increase severity; low self-reported confidence produces PAUSE. No model confidence can override a rule hold. Inference is serialized and runs in a separate process; timeout kills that process before returning a safe hold.

Each run serializes its own calls. A shared commit lock coordinates scoped controls with side effects. An immediate halt prevents later commits; it does not undo a write already committed. A graceful pause permits an already approved tool to reach its safe completion boundary. Built-in writes are bounded, exclusive creates. Windows directory handles exclude delete-sharing and reject reparse points; POSIX traversal uses directory-relative `O_NOFOLLOW` operations. The trusted workspace root and its parent hierarchy must be controlled by the operator. New arbitrary tools require their own interruption and transactional contracts.

The model manifest hashes weights, tokenizer, and configuration files; both controller and worker verify the pin before initial loading. Subsequent inference reuses the already loaded weights. Runtime file modification cannot rewrite tensors already in memory; a new worker verifies again. The pin must be protected from malicious edits. Imported packages remain part of the trusted environment.

## Audit guarantees and limits

Every event includes a globally unique ID, sequence, nanosecond wall-clock timestamp, previous digest, and SHA-256 digest over canonical JSON. SQLite contains the exact signed envelope, duplicated metadata, and materialized run state. Verification detects content changes, reordering, missing records, projection edits, and tail deletion when the independent head is retained. The head is a local trust anchor, not an external notarization.

An attacker who can rewrite SQLite, JSONL, the head, and all hashes consistently can forge history. An OS administrator can bypass any local process guard. Use an externally retained head or a remote append-only collector when independent accountability is required; that is outside this strict-offline prototype.

SQLite commit, JSONL append, and head replacement are not a single filesystem transaction. A crash between them leaves an integrity discrepancy and blocks automatic recovery. The controller does not silently truncate or repair evidence. Integrity verification scans the full ledger before each append, favoring inspectability over large-scale throughput. There is one supported writer process per data directory.

Conservative taint may hold safe derived aggregates; it intentionally cannot be cleared by agent text or transformations. Pattern-based secret detection is supplemental and does not recognize all secret formats. Model confidence is uncalibrated, and a 1.5B parameter model can misinterpret context. Deterministic enforcement is the primary safety layer.

## Replay and timing semantics

Replay evaluates recorded decision contexts under the selected current policy. The contexts include actual repetition counts, preceding tools, source labels, sink classifications, budget usage, and observed rate counts. It reports old/new decisions and exact rule changes. Model inference and external filesystem changes are excluded. Changing path registries does not retroactively reclassify already captured targets; replay is a rule-threshold investigation tool, not a reconstruction of another filesystem.

`guard_ms` measures pre-action evaluation, including model evaluation when used. `duration_ms` includes the tool and pre-action persistence work. `reaction_ms` measures evaluation through an intervention decision, excluding the durable snapshot flush. AI metadata separately records startup, inference, and full evaluation timing. These measurements are observations, not a worst-case latency promise.
