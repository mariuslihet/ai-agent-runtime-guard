# Configurable filters and authoring validation

Verified on 9 December 2026.

## Automated checks

The complete non-model regression passed 255 tests, with one Windows symlink privilege test skipped and seven configured-model tests deselected. Results: `authoring-tests.xml`. Twenty-eight new cases verify five configurable actions against actual files; nine invalid option sets; continued sensitive-export containment for all five; literal rather than regex matching; deletion replacement and expansion bounds; preservation of options through templates, instruction documents and recorded-plan reuse; rejection of source/answer fields and sensitive instructions; read-only redacted briefs without invented AI samples; tamper refusal; and same-origin HTTP routes.

The initial tests exposed the runtime argument whitelist rejecting the newly validated options; this was corrected to admit options only for transform calls. The final focused group passed all 28 cases and the full regression passed. Baseline Ruff checks (E4, E7, E9, F), JavaScript syntax and type checking of twenty-one runtime modules pass. Tests do not mock model responses.

## Live dashboard and GPU checks

Built a read / keep-matching-lines / replace-literal-text / internal-write workflow. Duplicating the configured filter retained its literal keep value. The JSON editor displayed both parameter sets, validated four instructions and loaded them into the builder while clearing the source field. The line match and replacement remained keep and retain after loading.

Supplied new station notes containing two keep lines and one skip line. Run `0fed181f` completed all four guarded calls with freshly generated CUDA assessments. Actual output-file verification returned exactly retain north 14 followed by retain harbor 22 on the next line, with the skip row excluded.

The compiled investigation brief showed four recorded/executed calls, zero blocked calls, verified audit integrity and historical model assessments. Recorded median inference was 2181.26 ms and median first generated token was 144.85 ms over four samples. These are observations, not latency guarantees. Requested both Markdown and JSON brief exports; generated content/format is checked automatically, while browser file placement was not asserted.

## Scope and limitations

Filters are deterministic current-text operations, not substituted AI answers. Matches are literal and case-sensitive, and line endings normalize to LF without a terminal newline. All provenance and execution controls remain active. Instruction JSON editing validates placeholder-based plans; it is not a general executable scripting surface or the named-template interchange format. Briefs compile existing evidence and label recorded AI assessments as historical; model assessments can contain unsupported descriptions, so the brief preserves them as evidence rather than treating them as established facts. Current full-ledger scanning, local operator attribution and administrator-access limitations remain.
