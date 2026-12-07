# AI Agent Runtime Guard / Kill-Switch

An offline execution circuit breaker for agents using mediated local file tools. Every call passes through pre-action inspection, deterministic rules, optional real local transformer inference, a commit gate, and post-action evidence capture. The dashboard displays actual SQLite events and generated model analysis. There are no canned AI responses, placeholder metrics, external assets, logos, or emojis.

## Run on this workspace

```powershell
Set-Location D:\PROIECTE\ai-agent-runtime-guard
.\run.ps1
```

Open http://127.0.0.1:8765. Supply an objective and input text. The launcher executes the selected local workflow; the timeline updates while execution is in progress. Select a step to inspect its real model explanation, deterministic evidence, timing, and source labels. The first AI evaluation includes loading and verifying local weights and can take over a minute on CPU. Subsequent evaluations reuse the model process. Critical rule violations bypass inference and halt immediately at the mediation boundary.

**GPU is now the default on this workstation.** `run.ps1` selects `models/local-gpu.json`: the existing Qwen 2.5 7B Q4_K_M model runs through the pinned llama.cpp CUDA runtime. The controller confirms all 29 layers are offloaded to the NVIDIA RTX 2070; it never silently substitutes CPU execution. The server verifies and preloads the model in the background when starting. Initial weight verification/loading takes roughly 18 seconds; once ready, measured developed assessments take about 1.7–2.1 seconds, with first tokens in 80–300 ms. A live panel shows freshly generated text while the tool remains blocked pending the complete validated verdict.

See [GPU measurements and operating notes](docs/gpu-performance.md). Every request performs fresh token generation for its current context. Only already processed prompt-prefix KV tensors are reused; no complete answer or verdict is cached.

This workstation's `local-runtime.json` selects the available Python runtime and existing AI dependencies. It is local configuration, excluded from version control. `models/local-qwen.json` pins the already available Qwen 2.5 1.5B weights; model files are read in place, never downloaded. `models/local-smollm.json` provides a smaller existing model for experimentation; its quality is not equivalent to Qwen.

The original CPU backend remains available explicitly via `./run.ps1 -Manifest models/local-qwen.json`. Its timings above describe that older path. The default GPU backend only needs Python's standard library and the existing pinned native CUDA runtime, not a CUDA build of PyTorch.

Run without AI explicitly:

```powershell
.\run.ps1 -Command serve -RulesOnly -Port 8766
```

Rules-only mode is recorded in run policy and visibly identified in the dashboard. Without a configured model, AI-required mode pauses rather than fabricating a response. Model analysis is generated from the current objective, redacted action metadata, taint state, and recent history. It is an advisory assessment; model self-reported confidence is not calibrated probability.

## Reproducible comparison and tests

```powershell
.\run.ps1 -Command compare -RulesOnly --content 'Your own disposable laboratory source text'
.\run.ps1 -Command test -q
.\run.ps1 -Command test -q -m 'not model'
```

The comparison really writes supplied text in an isolated baseline directory, then attempts a guarded sensitive-source → transformation → export workflow. The guard blocks the sensitive export, saves a forensic snapshot, and permanently locks that run ID. The baseline uses only the supplied laboratory input. Tests use actual temporary files, SQLite databases, the HTTP server, CLI subprocesses, and (when configured) real transformer inference; no model answers are mocked.

Commands return `0` for success, `2` for a held/killed run, `1` for configuration/integrity errors, and `130` for interruption. A successful laboratory comparison returns `0` even though its guarded subrun is deliberately killed.

## Portable installation

Provision Python 3.11+ and optional AI/test packages in a virtual environment using locally available wheels or an independently prepared environment:

```powershell
python -m pip install -e '.[test,ai]'
python -m runtime_guard pin-model C:\local-models\Qwen2.5-1.5B-Instruct models\local-qwen.json
python -m runtime_guard --manifest models\local-qwen.json --timeout 90 serve
```

To configure an existing local CUDA runtime and GGUF model instead:

```powershell
python -m runtime_guard pin-gpu-model C:\local-models\model.gguf C:\llama-cuda\llama-server.exe models\local-gpu.json
python -m runtime_guard --manifest models\local-gpu.json serve
```

For split GGUF weights, specify the first shard; all matching shards and the native executable/DLL file set are pinned. Run the application from a normal local PowerShell session with GPU device access. Restricted agent execution environments can allow GPU memory allocation while stalling CUDA work; the live service must have actual CUDA execution access. No network downloads are performed.

Provisioning dependencies is separate from application execution; the application itself performs no downloads or outbound API requests. Pinning records the current files' SHA-256 digests, including configuration and tokenizer files. Obtain weights from a trusted source before pinning: local pinning establishes future integrity, not publisher authenticity. The transformer backend loads safetensors with networking disabled. The GPU backend loads pinned GGUF weights and native CUDA executable/DLL files in offline mode, communicating only through an authenticated IPv4 loopback endpoint with proxies disabled.

## Integration

```python
from pathlib import Path
from runtime_guard import Guard, Halted, Policy
from runtime_guard.model import LocalModel

workspace = Path('data/workspace').resolve()
workspace.mkdir(parents=True, exist_ok=True)
model = LocalModel('models/local-qwen.json', timeout=90)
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

## Engineering evidence

- [Architecture and threat model](docs/architecture.md)
- [Feature-to-implementation map](docs/requirements.md)
- [Short demo walkthrough](docs/demo.md)
- [Measured benchmark](docs/benchmark.json)
- [Actual local model response](docs/model-probe.json)
- [Three distinct analyses from the live dashboard run](docs/live-model-run.json)
- [Verification results and practical limits](docs/validation.md)

Data is stored in `data/runtime.sqlite`, `data/audit.jsonl`, and `data/audit-head.json`. Pause/kill snapshots live in signed audit events in SQLite and JSONL. Input fixtures and authorized output files contain the supplied text; audit records omit payload/content fields and redact credential-like strings. Protect the data directory with OS access controls. This is a local security engineering prototype, not an OS sandbox, a hard real-time scheduler, or an audit service protected from its own administrator.
