# nc-tower-wp-u6-fold progress

STATUS: BLOCKED — gitleaks is not installed on this host (command not found, rc 127); everything else is done. Run `gitleaks git . --log-opts=main..HEAD --no-banner --redact=100` before landing.

Folded wp-u6's problem grouping into the TFS-16 DispatchBoard. No second Pipeline tab; Work.vue unchanged.

## Built
- src/services/dispatchProblems.js: CAUSE_ORDER, causeOf (explicit text only: alert kind/text, waiting kind/text, step name/label, else 'other'), buildProblems (24 h collapse by alert.ts, else free_rescue.at; no timestamp = never old; "superseded" in waiting kind/text = collapsed).
- dispatchBoard.js: model.problems { reported, groups[{cause,count,cards}], open, older, olderCount }; no dispatch block / no slices list = reported:false, no Problems section.
- DispatchBoard.vue: "Problems" section above the columns, one group per non-empty cause, show/hide button for "N older / superseded", alert text as text (no v-html). Columns, age line and "no reading" unchanged.
- Tests: src/__tests__/dispatchProblems.spec.js (8 mount tests); dispatchBoard.spec.js selector scoped to `section[data-column=...]` because problem cards also carry data-column.
- Proof: docs/plans/assets/nc-tower-tfs-16/pipeline-problems.png from the shipped component via render-pipeline.spec.js (harness got two mock alerts added). pipeline.png untouched.

## Results
vitest: 44 files, 491 tests passed (includes the 8 new).

## Notes / follow-ups (not built)
- Cause 'usage stop', 'no commits', 'timeout' only match if the delivered alert/waiting/step text says so; the snapshot carries no cause field, so unmatched problems are 'other' (e.g. a plain held slice with "parked for review").
- Alert ts of the collapsed example in the shot (2026-12-13) is mock data. Alert ts is only used when it parses (epoch s/ms or date string).
- Per-row actions (Stop, Mark grade, Requeue, Move builder, Acknowledge/Undo, bulk Acknowledge), filters, expandable row timeline, 40-row paging: follow-ups.
- Alert text is shown by DispatchBoard.vue (not SliceCard.vue) to stay inside the file budget.
