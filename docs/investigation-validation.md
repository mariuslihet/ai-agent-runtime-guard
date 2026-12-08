# Ten additional features: validation

Verified on 8 December 2026.

## Automated checks

The full non-model regression passed 162 tests, with one Windows symlink privilege skip and seven model tests deselected. Results are in `investigation-tests.xml`. Fifteen new cases cover real file/store/HTTP behavior: complete template history; append-only restoration and stale-version rejection; portable export/import with new identities; seven invalid document variants; persistent redacted notes and tags; invalid and concurrent metadata updates; incident triage without clearance; bounded filtered search without side effects; fail-closed tamper handling; and authenticated same-origin routes.

Baseline Ruff checks (E4, E7, E9, F), JavaScript syntax and type checking of sixteen runtime modules pass. An initial asset encoding failure was caught by the HTTP regression tests and corrected to UTF-8 before the successful final run. Tests do not mock model responses. Rules-only tests and actual live GPU verification are reported separately.

## Live dashboard checks

1. Duplicated the read action, changed the duplicate to uppercase transformation, moved it before read, undid the move, redid it, then moved it after read. Observed the first tool change from transform to read to transform as expected. Added an internal write and launched the final read/uppercase/write order with newly supplied greenhouse text.
2. Run `53a4d204` completed all three actions with fresh local CUDA assessments. Recorded guard evaluation times were 2487.8, 2298.0 and 2043.0 ms. No latency guarantee is inferred from this single run.
3. Opened template history and restored version 1 as version 2; both versions remained selectable. Restoring did not create an execution job.
4. Exported the selected version and observed the export completion message. An attempted browser download-event wait stalled in the automation bridge before the export click; retrying the direct click succeeded. The automated test validates the exported document and round-trip semantics; browser file placement was not asserted.
5. Pasted the displayed instructions in portable format and imported them as a new template identity at version 1, without execution.
6. Appended an attributed run note and saved greenhouse/workflow-check tags at revision 1.
7. Assigned the existing model-paused laboratory incident to Local reviewer at high priority. Its displayed state remained PAUSED.
8. Searched for greenhouse and found the actual note and tag events. Open run evidence navigated to the completed run.
9. Inspected the final layout: the operations toolbar, run toolbar and dialogs render with local assets, no logo and no emojis.

## Practical limits

Undo history is in memory and limited to 100 action changes; it excludes source input and resets when the page is reloaded. Template restoration creates a new revision rather than deleting history. Tags and assignments use optimistic revision checks; close/reopen or refresh after a conflict. Evidence search scans the verified local ledger and caps displayed results at 100; it is intended for a local prototype rather than high-volume archival search. Notes are append-only and use the same known-secret and credential-pattern redaction as other audit records. Attribution is not a separate authenticated identity system. Existing single-controller and administrator-access limitations remain.
