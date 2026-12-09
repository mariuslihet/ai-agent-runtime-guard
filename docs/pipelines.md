# Runtime pipeline reference

File pipelines process current files through `Guard.execute`. They use the existing path confinement, source labels, workload/rate/autonomy budgets, control checks, local evaluator and audit store. These are CLI/API/SDK capabilities; they add no dashboard controls.

## Pipeline documents and execution

A document contains `schema_version: 1`, a nonempty objective, optional agent (default pipeline-agent), and one to forty actions within the active policy's step limit. Read/write paths are explicit workspace paths. The generated-text `$input` and `$output` placeholders are not used in file pipelines. Extra top-level fields, inline source-content fields, unknown tools/options and duplicate JSON file keys are rejected. The plan file is bounded to 128 KiB; the HTTP body limit also includes its enclosing request object.

[The executable station plan](../examples/station-pipeline.json) expects two current JSON Lines source files, merges their records, asserts required station/count fields and types, projects columns, converts to CSV and creates an internal report. Supply your own files in the chosen workspace. No answer or output fixtures are included in the plan.

```sh
python -m runtime_guard --data pipeline-state --workspace workspace --rules-only pipeline examples/station-pipeline.json --check
python -m runtime_guard --data pipeline-state --workspace workspace --manifest models/local-gpu.json pipeline examples/station-pipeline.json
python -m runtime_guard capabilities
```

`--check` performs instruction validation without reading the data sources or executing tools. File existence, path classification, permissions, overwrite protection, actual data validity and model judgments are enforced during execution. Normal success returns exit code 0; paused/killed/failed runs return 2; configuration or command errors return 1. Output lists contain only successfully committed paths. The controller never silently switches to rules-only inference; that mode is explicit.

## Multiple current input files

Start with read, read_secret or read_untrusted. Append additional sources with append_read, append_read_secret or append_read_untrusted:

```json
{"tool":"append_read","args":{"path":"inputs/part-b.jsonl","separator":"\n"}}
```

Append reads use the same confined file adapter as ordinary reads. A separator defaults to LF, is at most 1,000 characters, and is omitted when the current working value is empty. The combined UTF-8 result must fit the current byte limit. A failed merge leaves the previous working text intact; labels from an inspected sensitive/untrusted source remain conservative. Protected paths and credential-pattern input are marked sensitive automatically. Explicit secret/untrusted variants mark their inputs accordingly.

A quarantine on read, read_secret or read_untrusted also blocks its corresponding append variant. Explicit append-tool quarantine remains available. Each file read consumes a separate guarded action, so multi-file work still respects the autonomy and step budgets. Inputs and outputs are local files only; this introduces no arbitrary shell, network or deletion adapter.

## Structured operations

Use `tool: "transform"` with the following operation and options. All parse strict JSON: duplicate object keys and non-finite numeric values are rejected. Arrays of rows are bounded to 2,000 objects, and all input/output byte limits remain active.

| Operation | Arguments and semantics |
|---|---|
| jsonl_to_json | No options. Parse LF-delimited JSON object records into an array, skipping blank lines. Unicode line separators inside strings are preserved. Empty input yields an empty array. |
| json_to_jsonl | No options. Convert an array of objects to compact LF-separated object records. An empty array yields empty text. |
| json_pointer | `options: {"pointer":"/items/0/station"}` extracts one value from a JSON document. Empty pointer selects the root; ~1 escapes slash and ~0 escapes tilde. Missing paths, invalid escapes, negative indexes and leading-zero array indexes are rejected. Output is serialized JSON, including quotes around extracted strings. |
| json_project | `options: {"fields":["station","count"]}` selects those literal fields from every object row. One to thirty distinct field names are supported, each at most 100 characters. Missing fields hold the run. Field order follows the supplied list. |
| json_filter | `options: {"field":"station","equals":"north"}` keeps object rows whose literal field equals the configured scalar. Missing fields hold the run. Booleans are distinct from numeric 0/1; ordinary JSON numbers compare numerically. String comparison is case-sensitive. |
| json_assert | `options: {"required":["station"],"types":{"station":"string","count":"integer"}}` checks every object row, then emits normalized JSON. Supported types are string, number, integer, boolean, null, array and object. Integer means a parsed integer, so 1.0 is a number but not an integer. Boolean is not a number. This is a bounded row assertion language, not a complete JSON Schema implementation. |

Required/type field lists are limited to thirty entries; at least one assertion is required. Type assertions also require the named field to exist. Projection/filter/assertion over an empty array yields an empty array. These operations preserve sensitivity and untrusted provenance even when filtering removes every row. Source text stays in local input/output files rather than audit payload fields. A malformed record, missing field, failed assertion or oversized output holds the run before subsequent writes.

## Python application integration

```python
import json
from pathlib import Path
from runtime_guard import Guard, Policy
from runtime_guard.gpu_model import load_model
from runtime_guard.pipeline import run_pipeline

workspace = Path('workspace').resolve()
model = load_model('models/local-gpu.json', timeout=30)
guard = Guard('pipeline-state', Policy(str(workspace)), model)
try:
    plan = json.loads(Path('examples/station-pipeline.json').read_text())
    result = run_pipeline(guard, plan)
    print(result)
finally:
    model.close()
    guard.store.close()
```

Create the workspace/current source files before running this example. Do not concurrently open another controller that mutates the same state directory. To integrate with an existing application, reuse its Guard instance or submit through its local API.

## Local application API

The existing same-origin session authentication applies: send the current loopback session token in X-Guard-Token, the matching loopback Origin and Content-Type application/json. Do not embed session credentials in pipeline documents.

| Endpoint | JSON request | Behavior |
|---|---|---|
| POST /api/capabilities | `{}` | Discover available runtime tools/transformations and document bounds without loading a model or generating text. |
| POST /api/pipeline-check | `{"document": plan}` | Verify audit integrity and validate instructions; returns scope instruction_validation_only. |
| POST /api/pipeline | `{"document": plan}` | Queue one file pipeline and return HTTP 202 plus job_id, or 409 when another workflow is active. |
| GET /api/state | Session header | Inspect the existing jobs map for FINISHED/FAILED and the pipeline result. |

The API executes current files inside the running controller's configured workspace. Source/AI-response fields are not accepted as precomputed substitutes. AI-required execution without a working configured evaluator fails closed. Critical deterministic violations may bypass model inference and stop immediately. Source labels, quarantine and overwrite protection remain in force across all operations.
