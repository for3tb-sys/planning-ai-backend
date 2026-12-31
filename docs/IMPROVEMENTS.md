# Masar APC improvement ledger

Accepted improvements: 1 / 1000. Notified milestones: none.

Acceptance requires a unique ID, description, benefit, measured before/after, implementation commit and successful test evidence. Pending work is not counted.

Baseline evidence: GitHub Actions run 52807890782 passed Docker build, dwg2dxf version check and test_smart_plan/test_cad_import. This is baseline evidence, not a newly accepted improvement.

Use separate branches for workstreams; reconcile accepted entries by unique ID before counting. Never include private plans, rules or secrets.

| ID | Description | Benefit | Before | After | Commit | Test evidence | Status |
|---|---|---|---|---|---|---|---|

| MASAR-0001 | Validate CAD response integrity before display | Prevents misleading parcel counts and malformed result rows | Extended synthetic suite: 3/4 passed; regression failed (missing rejection) | 4/4 passed; valid response accepted and five malformed cases rejected | [6be1ef7](https://github.com/for3tb-sys/snazzy-bunny-a5d9a9/commit/6be1ef7bf8dbbbc48041d374c0992eb5a8cd1b7f) | [Draft PR #1](https://github.com/for3tb-sys/snazzy-bunny-a5d9a9/pull/1); local Node v24.24.0 `node --test tests/smart-plan.test.mjs`; commit contents re-read and matched | Accepted for tested development; pending merge, CI and real CAD integration |
