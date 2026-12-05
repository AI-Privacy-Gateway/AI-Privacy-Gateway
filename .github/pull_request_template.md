## Summary
<!-- What does this PR change and why? Two or three sentences. -->

## Feature / task
<!-- e.g. F1 · Tier 3 engine · Engineer A. Link the issue. -->
Closes #

## Target branch
- [ ] `feat/*` / `fix/*` / `docs/*` → `development`
- [ ] `development` → `testing` (release PR)
- [ ] `testing` → `main` (sign-off PR)

## Reviewers
<!-- CODEOWNERS adds owners automatically. List anyone else you asked and why. -->
- Required (CODEOWNERS):
- Additional (cross-track pairing, e.g. Engineer D for red-team impact):

## Changes
<!-- Files or modules touched, grouped by area. -->

## Contracts touched
- [ ] None
- [ ] `Span` / detection contract
- [ ] `/api/mask` response (`suggested_rewrite`)
- [ ] Policy labels or `ROUTING_TABLE`
- [ ] Cloud API or database schema (Alembic migration included)
- [ ] Eval-set format
- [ ] Metric / span naming guide

## Privacy and safety checklist
- [ ] No prompt text, file content or real PII is logged, traced or sent to the cloud
- [ ] Fail-closed behaviour preserved (errors, timeouts and unknown labels never leak)
- [ ] New behaviour sits behind a flag that is **off by default** (name: `DLP_...`)
- [ ] New environment variables are documented in the README configuration table
- [ ] Models or dependencies are pinned to an exact version or commit

## Testing
- [ ] Unit tests added or updated
- [ ] `scripts/run_all_tests.sh` passes locally
- [ ] Model-dependent tests or eval run (required for PRs into `testing`)

<!-- Paste the relevant test output, latency or leak-rate numbers. -->

## Screenshots / API examples
<!-- UI or response changes only. Use synthetic data, never real PII. -->

## Rollout and rollback
<!-- How to enable the flag, and how to revert if it misbehaves. -->
