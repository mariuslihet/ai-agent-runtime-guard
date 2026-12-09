# Expanded operations desk validation

Verified on 9 December 2026.

## Automated checks

The full non-model regression passed 197 tests, with one Windows symlink privilege test skipped and seven configured-model tests deselected. Results: `casework-tests.xml`. Twenty added cases exercise actual file/store/HTTP behavior: case ownership, status, linked runs, tasks, revisions and restart persistence; eight invalid case inputs; stale case edits and unlink history; redacted read-only reports and safe Markdown; preservation of identity/control fields during redaction; template folders/tags/favorites/archive persistence and launch rejection; invalid/stale organization edits; instruction version diffs; one-event batch review without clearance; all-or-nothing selection validation; observed health configuration and tamper failure; fail-closed casework operations; authenticated same-origin routes.

Baseline Ruff checks (E4, E7, E9, F), JavaScript syntax and type checking of eighteen runtime modules pass. Model responses are not mocked. Rules-only regression tests are separate from the actual GPU run below.

## Live dashboard checks

- Launched a saved template with new mountain-observatory text. Run `326fa90f` completed read, uppercase transform and internal write with fresh CUDA-generated assessments. Guard evaluations were 2762.9, 1704.1 and 1718.3 ms. This single run is not a latency guarantee.
- Created the Observatory workflow investigation case, linked the new completed run and the existing paused untrusted-context run, assigned a local owner/high priority and added a task. Saved revision 1 as investigating, then marked the task complete and saved revision 2 as resolved. The linked held run remained PAUSED.
- Inspected both case revisions and the linked chronology. The report showed two runs, five calls, one blocked call and one completed task. Requested JSON and Markdown exports. Content/format correctness is covered automatically; browser file placement was not asserted.
- Assigned a template to Internal reports, added local tags, marked it favorite and archived it. The archived view showed persisted metadata. Cleared archive, then verified favorite, folder and tag filters selected the restored active template.
- Compared actual versions 2 and 1 of another template. They had identical instructions, and the view correctly reported no changed fields. A genuine upper/lower action difference is covered automatically.
- Added a shared review note through Batch incident review. The operation recorded one batch event and retained the held run's state. Multi-incident atomicity and invalid-selection rejection are covered automatically.
- Runtime health displayed verified audit counts, eight completed runs and one paused run, model-required/enabled status, the llama-cuda backend and all 29 layers on GPU.

## Scope and limitations

Reports compile current case membership and full linked-run histories rather than inventing summaries or new AI conclusions. The UI previews the last 100 chronology events; exports retain all. Cases permit twenty runs and thirty tasks; template organization permits ten tags and revision-protected updates; batch review permits twenty-five different incident IDs. Archive affects launches by template ID and retains source instructions, while actual execution controls govern copied custom instructions. Shared batch envelopes may reference multiple runs when retained in a run export. Attribution remains local labels, and data remains accessible to the workstation administrator. Full-ledger verification/scanning and single-controller operation remain appropriate to this local prototype rather than a multi-user archival service.
