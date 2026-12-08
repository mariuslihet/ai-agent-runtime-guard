# Workflow library validation

Verified on 8 December 2026.

## Automated checks

- Full non-model suite: 147 passed, one Windows symlink privilege test skipped, seven model tests deselected. Results: `library-tests.xml`.
- Focused library suite after final annotation fix: 17 passed.
- Baseline Ruff checks (E4, E7, E9, F), JavaScript syntax and type checking of fifteen runtime modules pass.
- Tests exercise actual files, SQLite, audit verification and the local HTTP server; model answers are not mocked. Library tests use the explicit rules-only evaluator; separate live verification below exercises CUDA inference.
- Covered behaviors include template persistence and version conflicts, fresh source/output files per launch, rejection of sensitive or concrete-path instructions, continued sensitive-export containment, comparison without side effects, attributed/redacted review persistence, unchanged containment after review, tamper refusal and HTTP origin protection.

## Live dashboard checks

Saved `Internal uppercase report` version 1 from the custom builder with read/uppercase/write instructions using only $input and $output placeholders. Launched it with newly supplied observatory text. Run `0efbb721` completed all three guarded actions with real local GPU assessments. The measured median inference was 1878.57 ms, and median guard evaluation was 1882.34 ms. These are descriptive observations for one run, not latency guarantees.

Compared this run against earlier recorded run `a77c6224`. The comparison displayed both timelines and actual timing samples without launching tools or inference. All three positions had equivalent recorded decision context despite different generated paths.

Launched a laboratory untrusted-context workflow. The local model paused run `0527ed1c` at the second action. The incident appeared automatically in the inbox. An attributed review note moved it to the Reviewed filter while the current state stayed PAUSED; no clearance or resumption occurred.

The dashboard continues to show the local evaluator ready with all 29 layers on GPU. No response cache, predefined AI answers, logo or emojis were added. The README uses relative, portable examples.

## Scope and limits

Templates retain the latest version for selection, with all prior versions preserved in the audit history. Stale versions must be reloaded before saving or launching. Run comparison aligns positions rather than inferring causal equivalence. Incident review is a record of operator review, not a change to policy or containment. The existing single-controller, workstation operator attribution and administrator-access audit limitations still apply.
