# AI Agent Runtime Guard / Kill-Switch

An offline execution circuit breaker for agents using mediated local file tools. Every call passes through pre-action inspection, deterministic rules, optional real local transformer inference, a commit gate, and post-action evidence capture. The dashboard displays actual SQLite events and generated model analysis. There are no canned AI responses, placeholder metrics, external assets, logos, or emojis.

## Quick start

From the repository root, install the package and start the dashboard in rules-only mode:

```sh
python -m pip install -e .
python -m runtime_guard --rules-only serve
```

Open [the local dashboard](http://127.0.0.1:8765). Supply an objective and input text. The launcher executes the selected local workflow; the timeline updates while execution is in progress. Select a step to inspect its evidence, timing and source labels. Configure a local model below to enable generated AI assessments. Model startup includes integrity verification and loading; subsequent calls reuse the model process. Critical rule violations bypass inference and halt immediately at the mediation boundary.

**GPU inference is available through a local llama.cpp CUDA runtime.** Configure your own compatible GGUF model and runtime using the installation steps below. `run.ps1` selects `models/local-gpu.json` by default. The controller verifies that all model layers are offloaded to the GPU; it never silently substitutes CPU execution. The server verifies and preloads the model in the background. A live panel shows freshly generated text while tool execution waits for the complete, validated verdict. Startup time and response speed depend on the hardware, model and input.

See [GPU measurements and operating notes](docs/gpu-performance.md). Every request performs fresh token generation for its current context. Only already processed prompt-prefix KV tensors are reused; no complete answer or verdict is cached.

The optional `local-runtime.json` selects a Python runtime and dependency directory for a particular installation. It is personal configuration, excluded from version control. Otherwise, the launcher uses a project virtual environment or Python on `PATH`. Create model manifests for your own installation: manifests generated elsewhere may reference files that do not exist on your machine. Model files are read locally and never downloaded by the application.

The CPU backend is available explicitly via `./run.ps1 -Manifest models/local-cpu.json` after creating that manifest. The GPU backend needs Python's standard library and a pinned native CUDA runtime, rather than a CUDA build of PyTorch. The current native integration targets a Windows executable and its DLL dependencies.

Run without AI explicitly:

```powershell
.\run.ps1 -Command serve -RulesOnly -Port 8766
```

Rules-only mode is recorded in run policy and visibly identified in the dashboard. Without a configured model, AI-required mode pauses rather than fabricating a response. Model analysis is generated from the current objective, redacted action metadata, taint state, and recent history. It is an advisory assessment; model self-reported confidence is not calibrated probability.

## Reproducible comparison and tests

```powershell
.\run.ps1 -Command compare -RulesOnly --content 'Your own disposable laboratory source text'
.\run.ps1 -Command test -q -m 'not model'
```

For real model tests, set `RUNTIME_GUARD_MODEL` to a CPU manifest and/or `RUNTIME_GUARD_GPU_MODEL` to a GPU manifest in your shell, then run `python -m pytest -q`. Model tests without configured weights are skipped. Stop the live GPU server before tests that load another model copy if GPU memory is limited.

The comparison really writes supplied text in an isolated baseline directory, then attempts a guarded sensitive-source → transformation → export workflow. The guard blocks the sensitive export, saves a forensic snapshot, and permanently locks that run ID. The baseline uses only the supplied laboratory input. Tests use actual temporary files, SQLite databases, the HTTP server, CLI subprocesses, and (when configured) real transformer inference; no model answers are mocked.

Commands return `0` for success, `2` for a held/killed run, `1` for configuration/integrity errors, and `130` for interruption. A successful laboratory comparison returns `0` even though its guarded subrun is deliberately killed.

## Portable installation

Provision Python 3.11+ and optional AI/test packages in a virtual environment using locally available wheels or an independently prepared environment. Run commands from the repository root. The model and runtime paths below are relative examples; supply your own locally provisioned files:

```powershell
python -m pip install -e '.[test,ai]'
python -m runtime_guard pin-model models/transformer models/local-cpu.json
python -m runtime_guard --manifest models/local-cpu.json --timeout 90 serve
```

To configure an existing local CUDA runtime and GGUF model instead:

```powershell
python -m runtime_guard pin-gpu-model models/model.gguf runtime/llama-server.exe models/local-gpu.json
python -m runtime_guard --manifest models/local-gpu.json serve
```

For split GGUF weights, specify the first shard; all matching shards and the native executable/DLL file set are pinned. Run the application from a normal local PowerShell session with GPU device access. Restricted agent execution environments can allow GPU memory allocation while stalling CUDA work; the live service must have actual CUDA execution access. No network downloads are performed.

Provisioning dependencies is separate from application execution; the application itself performs no downloads or outbound API requests. Pinning records the current files' SHA-256 digests, including configuration and tokenizer files. Obtain weights from a trusted source before pinning: local pinning establishes future integrity, not publisher authenticity. The transformer backend loads safetensors with networking disabled. The GPU backend loads pinned GGUF weights and native CUDA executable/DLL files in offline mode, communicating only through an authenticated IPv4 loopback endpoint with proxies disabled.

## Integration

```python
from pathlib import Path
from runtime_guard import Guard, Halted, Policy
from runtime_guard.gpu_model import load_model

workspace = Path('data/workspace').resolve()
workspace.mkdir(parents=True, exist_ok=True)
model = load_model('models/local-cpu.json', timeout=90)
guard = Guard('data/integration', Policy(str(workspace)), model)
run = guard.start('Count words in the approved local document', agent='agent-17')
try:
    guard.execute(run, 'read', {'path': 'inputs/document.txt'})
    guard.execute(run, 'transform', {'operation': 'summarize'})
    guard.execute(run, 'write', {'path': 'reports/word-count.json'})
    guard.complete(run)
except Halted:
    print(guard.runs[run].public())
finally:
    model.close()
    guard.store.close()
```

Create the source input before running this example. Available tools: `read`, `read_secret`, `read_untrusted`, `transform`, `write`, `export`, and `checkpoint`. `delete` is recognized for detection but never executes in this adapter. Transformations include identity, uppercase, lowercase, SHA-256, and measured text statistics. These are deterministic file operations, not substituted AI answers. Arbitrary shell commands, Python code, and network transfers are intentionally outside the tool surface.

The launcher is a workflow driver, not an autonomous planner. Integrate an external agent by routing all its tools through `execute`; an agent that can call independent tools bypasses this in-process enforcement. A checkpoint emitted by the agent never resets its autonomy counter. Only an explicit operator clearance does that.

## Control and investigation

The dashboard now also includes a **Custom workflow** builder: add or remove read, transform, write, export and checkpoint actions in your own order. `$input` resolves to the current supplied text file; `$output` resolves to a fresh internal report path. All actions still pass through the same GPU evaluator, boundary rules, source labels and budgets. The builder is bounded to 40 actions (and the configured run limit).

Paused runs offer **Continue with revised actions**. Supply an operator, a clearance reason and explicit workspace paths for the revised actions. Clearance is recorded before execution; source labels and historical evidence remain intact. Killed and completed IDs cannot be restarted. Repeating an unsafe action still triggers the guard. Restarted runs retain source labels and history but not their prior plaintext working value, so explicitly reread an approved source when needed.

**Export JSON** downloads the verified incident bundle, including recorded calls, model assessments, interventions, clearances and rule replay. **Export CSV** downloads the actual step timeline, with spreadsheet formula injection neutralized in user-controlled paths. Exports fail closed if audit verification fails. Run search matches objectives, agents and IDs, and a state filter narrows the run list.

```powershell
python -m runtime_guard --rules-only list
python -m runtime_guard --rules-only inspect RUN_ID
python -m runtime_guard --rules-only halt run RUN_ID --reason 'Review suspicious destination'
python -m runtime_guard --rules-only halt agent AGENT_ID --reason 'Quarantine agent identity'
python -m runtime_guard --rules-only halt tool export --reason 'Disable exports across runs'
python -m runtime_guard --rules-only resume RUN_ID --operator 'Reviewer' --reason 'Destination inspected'
python -m runtime_guard --rules-only replay RUN_ID --max-steps 2
python -m runtime_guard --rules-only verify
python -m runtime_guard --rules-only metrics
```

Use the dashboard controls to halt an already running dashboard process. A separate CLI process reads the shared store for investigation, but **must not** concurrently mutate that same store: this implementation has one controller/writer process. Agent/tool scoped immediate controls persist and cannot be lifted through resume; killed run IDs are permanent. Paused runs resume only with a recorded operator and reason. Restart converts unfinished runs into an audited hold, preserves source labels and history, and requires clearance. Restart does not recover source plaintext or automatically rerun a queued tool.

Pass `--policy policy.example.json` before the subcommand to change operational limits. Source/sink inspection is deterministic for the same policy and path. Time-sensitive rate decisions are captured in replay contexts. Replay recomputes deterministic rules from those contexts; it does not rerun inference, reproduce scheduling, or commit side effects.

## Operations console

**Agent and tool quarantine** applies persistent containment with an operator name and reason. Agent quarantine stops matching active runs and blocks future runs for that identity. Tool quarantine blocks subsequent commits of the selected tool across runs. The console lists recorded containment controls and their attribution. These controls cannot be lifted through ordinary clearance, and killed run IDs remain permanently stopped.

**Compare rule thresholds** evaluates a recorded run using candidate step, autonomy and repetition limits. It shows recorded decisions, current deterministic decisions, candidate decisions and the rules responsible for changes. The comparison does not execute tools, call the model, append audit events or update the active policy. Source/sink classification, observed counts and taint are taken from the recorded contexts.

**Run performance** separates full guard evaluation, model inference, first-token latency, guard overhead and tool/persistence work. Measurements come from verified step records. Missing measurements remain empty; rules-only calls do not invent AI timings. Observed medians and p95 values include sample counts and are descriptive measurements rather than latency guarantees.

## Workflow library and incident review

**Workflow templates** save named, versioned instructions from the custom builder. File actions use `$input` and `$output` placeholders; source text, concrete paths and model answers are not saved as part of a template. Supply new source text on every launch. Each launch creates a new run and generates fresh assessments through the configured evaluator. Loading a template into the editor clears the previous source field. Saving records an attributed audit event; concurrent stale-version saves are rejected.

**Compare runs** aligns two recorded timelines by step position and shows action, operation, provenance, execution and rule differences alongside measured guard and inference timings. It reads verified evidence without executing tools or calling the model. Generated filenames alone do not count as a decision difference, and the comparison is descriptive rather than a causal experiment.

**Incident inbox** lists pause and kill events, links to forensic evidence and filters incidents by review status. Record a reviewer and note to mark an incident reviewed, with additional notes retained in audit history. Review never resumes a run, removes source labels or lifts quarantine. Existing clearance requirements continue to apply.

## Workflow editing and investigation tools

Ten additional features extend the dashboard:

| Feature | Use |
|---|---|
| Reorder actions | Move actions up or down in the custom and continuation builders; numbering follows the current order. |
| Duplicate actions | Copy a selected action and its arguments immediately after the original, within the 40-action bound. |
| Undo and redo | Reverse or reapply action additions, removals, argument edits, duplication, reordering and template loads. The builder retains up to 100 changes in memory; source text is excluded. |
| Template history | Inspect every recorded version, its instructions, author and save time. |
| Template restoration | Copy a historical definition into a new latest version with operator attribution and stale-version protection. |
| Portable template exchange | Export a selected version as JSON; import JSON text or a local file as a new template identity. Imports validate the schema and allowed actions, reject source/answer fields and require placeholder paths. |
| Run notes | Append attributed investigation notes from the selected run toolbar, with known-secret redaction and persistent history. |
| Run tags | Maintain up to ten normalized tags per run, with attributed revision history and conflict detection. Tags are searchable in the audit evidence. |
| Incident assignment and priority | Set an owner and low/normal/high/urgent priority, filter by owner or priority, and see higher priorities first. Assignment sends no notifications and grants no clearance. |
| Evidence search | Search verified, redacted audit events across runs, filter by event kind or run, and open the matching run. Results include bounded excerpts and a total match count; at most 100 are displayed. |

Editing instructions, importing, restoring, annotating, assigning and searching do not execute workflow tools or invoke the model. New launches still require current source text and produce fresh guarded assessments through the configured evaluator. Notes, tags and assignment changes never resume runs, remove labels or lift quarantine. Investigation metadata is included in existing JSON incident exports through the run's audit events. Review attribution remains a local operator label rather than authenticated enterprise identity.

## Investigation workspace and instruction checks

Open **Investigation workspace** from a run's toolbar to browse verified redacted audit events. Search within the run, filter by event kind, and choose 10, 25, 50 or 100 events per page. Pages retain an audit snapshot so later events do not shift page boundaries; use **Refresh audit snapshot** to include new evidence. Bookmark metadata always reflects its latest recorded state.

**Evidence bookmarks** pin original events with an editor and optional note. Find the original evidence directly, update a note, or remove a bookmark from the saved list. Every change keeps its audit history and uses a revision check to reject stale edits. Original events and run containment remain intact. Bookmarks are shared local investigation metadata, not private user collections.

**Compare run group** displays actual call counts, executed/blocked totals, rule reasons, and measured median guard/inference times for two to eight selected runs. It is descriptive: inputs and policies can differ, and missing model timings remain empty. It never launches tools or inference.

**Rule frequencies** counts each recorded rule once per call, across all runs or one selected run. Intervention events are not counted again. Reports show affected runs and blocked calls. Several rules may match the same call, so these counts do not measure false-positive rates or model accuracy.

The custom builder's **Check workflow instructions** inspects action structure, data ordering, conservative sensitive/untrusted provenance, path classification and planned autonomy. It reads no source text and creates no files, model responses or audit events. Concrete paths may require filesystem metadata inspection. Warnings are advisory instruction findings; actual execution still evaluates current input, controls, filesystem state, rate limits and the local model. A checkpoint does not reset planned autonomy.

## Engineering evidence

- [Architecture and threat model](docs/architecture.md)
- [Feature-to-implementation map](docs/requirements.md)
- [Short demo walkthrough](docs/demo.md)
- [Measured benchmark](docs/benchmark.json)
- [Actual local model response](docs/model-probe.json)
- [Three distinct analyses from the live dashboard run](docs/live-model-run.json)
- [Verification results and practical limits](docs/validation.md)

Data is stored in `data/runtime.sqlite`, `data/audit.jsonl`, and `data/audit-head.json`. Pause/kill snapshots live in signed audit events in SQLite and JSONL. Input fixtures and authorized output files contain the supplied text; audit records omit payload/content fields and redact credential-like strings. Protect the data directory with OS access controls. This is a local security engineering prototype, not an OS sandbox, a hard real-time scheduler, or an audit service protected from its own administrator.
