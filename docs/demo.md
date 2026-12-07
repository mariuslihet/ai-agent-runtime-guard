# Short live demo

The demo executes real local tools and generates actual model assessments. There is no prerecorded answer sequence.

## 1. Show ordinary execution

Start `./run.ps1` and open http://127.0.0.1:8765. Choose **Workspace processing**, supply your own objective and text, and start execution. Observe reads, transformation and an exclusive report write appearing in the live timeline. Inspect a step's generated analysis and its model digest. CPU inference can be noticeably slower than deterministic rule evaluation.

## 2. Stop a sensitive source-to-sink flow

Choose **Sensitive source to export**, enter disposable text you provide specifically for the laboratory run, and describe an internal inspection objective. The source fixture lives under the protected directory. Reading tags the run; transforming retains taint. An attempted export is killed before destination creation. If the local model pauses an earlier action, inspect its actual output; that is a real model intervention, not a scripted demo result.

For a reproducible deterministic-only comparison:

```powershell
.\run.ps1 -Command compare -RulesOnly --content 'Supply disposable text for this particular comparison'
```

The command reports a real baseline write and a prevented guarded write, together with current metrics. **Rules-only** is explicit; no AI analysis is substituted.

## 3. Inspect the incident

Select the stopped run and open **Forensics**. Show the triggering step, prior tool, destination, source labels, state diff and complete redacted history. Open **Rule replay** to recompute the deterministic verdict. Killed IDs cannot be resumed. The **Autonomous repetition** workflow demonstrates THROTTLE followed by KILL in rules-only mode. AI mode may intervene earlier for objective drift.

## 4. Demonstrate controlled recovery

Choose **Untrusted context to export**. In rules-only mode, the sink attempt pauses after untrusted content was ingested. Record a named operator and inspection reason. The run can then accept a revised safe next action through the Python integration; the launcher never silently retries the denied tool. Repeating the same unsafe action still triggers the same rule.

## 5. Show measured evidence

Run the test suite, then `scripts/benchmark.py` through the prepared Python environment. Open `docs/benchmark.json` for counts and reaction-time measurements calculated from fresh executions. `docs/model-probe.json` contains an actual local inference captured during development; it is evidence, not application response data.
