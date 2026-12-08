# Investigation workspace validation

Verified on 8 December 2026.

## Automated checks

The complete non-model regression passed 177 tests, with one Windows symlink privilege test skipped and seven configured-model tests deselected. Results: `workbench-tests.xml`. Fifteen added cases exercise bookmarks with redaction, revision conflicts, cross-run rejection and restart persistence; snapshot-stable timeline pagination and invalid-page bounds; actual group comparison counts; rule frequencies without duplicated intervention counts; instruction checks for source/sink flow, order, path boundary and autonomy; tamper refusal; and authenticated same-origin HTTP routes.

Baseline Ruff checks (E4, E7, E9, F), JavaScript syntax and type checking of seventeen runtime modules pass. Tests use actual files, SQLite and the local HTTP server. Model responses are not mocked. The empty-store instruction check verifies that it creates neither a run nor an audit file.

## Live dashboard checks

- Built read-sensitive/export instructions and observed the sensitive-provenance warning before launch. The check explicitly stated that no execution approval was granted.
- Revised the workflow to read/write internally and supplied new coastal survey text. Run `147f99d3` completed both guarded calls using actual CUDA-generated assessments. Guard evaluations were 2056.6 and 1854.1 ms; the second assessment recorded 1849.69 ms inference, 127.50 ms to first generated text and all 29 layers on GPU. These observations are not latency guarantees.
- Compared three existing runs, including one paused run; the table showed actual executed/blocked counts, timing medians and recorded rule reasons.
- Generated an all-run frequency report showing one recorded local-model-risk call out of 21 calls, with one blocked call and one affected run.
- Opened the completed run's investigation workspace, filtered to step events, saved an attributed bookmark on the generated write decision and found its original event directly. Inspection displayed the actual generated model analysis and GPU telemetry.
- Inspected the paused run's nine-event history with ten events per page; page navigation was correctly disabled for the single-page result. Multi-page ordering and stable snapshots were verified automatically with smaller API pages.

## Limits

Instruction checks are structural findings, not an AI answer or an authorization decision. They do not predict model judgments, content-based labels, timing-dependent rate rules or future filesystem changes. Metadata inspection can observe current concrete-path classification. Timeline search and reports scan verified local evidence; they are bounded in displayed results but are not an indexed archival service. Group comparisons do not control for different inputs or policies. Bookmarks use shared local operator labels; they do not implement separate authenticated accounts. The existing single-controller and administrator-access audit limitations remain.
