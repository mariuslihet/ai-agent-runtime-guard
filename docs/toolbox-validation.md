# Text toolbox and run navigator validation

Verified on 9 December 2026.

## Automated checks

The complete non-model regression passed 286 tests, with one Windows symlink privilege test skipped and seven configured-model tests deselected. Results: `toolbox-tests.xml`. Thirty-one new cases cover six actions against actual source/output files; seven malformed structured-data cases; CSV formula neutralization and scalar representation; sensitive-export containment for all six actions; exact catalog coverage of supported operations; combined latest-tag/agent/state filtering; actual creation/call-count sorting and pagination; six invalid filter combinations; tamper refusal; and same-origin HTTP routes.

Baseline Ruff checks (E4, E7, E9, F), JavaScript syntax and type checking of twenty-two runtime modules pass. Model responses are not mocked. Rules-only tests and actual CUDA verification are reported separately.

## Live dashboard and GPU checks

Created a custom read/write plan, opened the searchable toolbox, found JSON-to-CSV and added it. Observed the inserted transform become action 2 and the existing write become action 3. Supplied new north/harbor station records and launched run `4bc18431`.

The run completed all three calls with fresh CUDA-generated assessments. Guard evaluations were 2298.0, 2177.3 and 2068.2 ms. The displayed conversion assessment described the current JSON-to-CSV action. A direct read of the saved report verified the exact CSV header station,count followed by north,12 and harbor,17. These timing observations are not latency guarantees.

Opened Run navigator and set ten rows per page. Next runs displayed records 11 through 13 of 13. Combined the actual dashboard agent, greenhouse tag and COMPLETED state to select the earlier tagged workflow. Cleared the tag, searched spreadsheet-safe and sorted by creation to find the newly completed run. Requested the visible metadata export, then Open selected run returned to its actual timeline. Export content/filter consistency is validated automatically; browser file placement was not asserted.

## Scope and limitations

The toolbox describes deterministic actions, not AI answers. All supported transformations are catalogued; adding instructions does not execute them. JSON-to-CSV permits scalar cells and consistent object keys, neutralizes formula-like strings, and is intentionally not lossless for null or protected spreadsheet strings. Source labels and byte limits persist.

Run navigator searches verified metadata and current tags, not raw source or model assessments. Recorded-call counts come from step events; tool errors without a step record are outside that count. Its pages are live snapshots rather than an immutable paginated query. Existing full-ledger scanning, single-controller operation, local attribution and administrator-access limitations remain.
