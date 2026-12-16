# Hosted Validation and Branch Protection

- **State:** runbook only; no hosted execution or remote branch-protection change is claimed.
- **Scope:** validate the committed Fast CI and Integration CI on GitHub after F01 review.

## Hosted validation runbook

1. Push the reviewed F01 commit to the intended branch. Record the full commit SHA and workflow run URLs; do not treat local results as hosted results.
2. Open or update a pull request targeting `development`. Confirm Fast CI starts and Integration CI does not start for that PR target.
3. Confirm Fast CI contains exactly these upstream jobs: `code-quality`, `secret-scanning`, `local-backend`, `cloud-backend`, `extension`, `dashboard`, and `website`. Confirm `required-checks` waits for all seven.
4. Open or update pull requests targeting `testing` and `main`. Confirm both workflows trigger. Integration CI must contain exactly `local-integration`, `cloud-integration`, `local-container`, and `cloud-container`; `integration-required` waits for all four.
5. Confirm the quality summary reports scanners as complete or reports existing findings. Scanner installation, network/advisory, timeout, malformed-output, missing-target/image, and unexpected-exit errors must fail their job rather than publish a clean summary.
6. In Integration CI, confirm PostgreSQL 16 reaches readiness, `test_postgres_end_to_end` is present exactly once by exact testcase name and is neither skipped nor failed, migrations derive expected heads from Alembic configuration, schema comparison passes, and repeated migration leaves the revision stable.
7. Confirm local/cloud Uvicorn and container `/health` checks pass. For container jobs, compare the image ID reported by inspection and Trivy, verify no push occurred, and review cleanup steps in the job logs.
8. Confirm cancelled, skipped, failed, missing, or malformed upstream results cannot yield a green aggregate gate. Do not manufacture hosted statuses or use altered workflows to simulate a successful run.
9. Review logs and summaries for accidental secret, PII, raw dependency advisory, or application-source output. Record any hosted-only differences and resolve them before enabling protection.
10. Record the exact check display names, branch targets, run conclusions, and any runner limitations. A workflow run does not prove branch protection is configured.

### Hosted evidence record

For each observed run, record:

| Field | Value |
|---|---|
| Commit SHA | Pending |
| Fast CI run URL and conclusion | Pending |
| Integration CI run URL and conclusion | Pending |
| PR target branch(es) | Pending |
| Exact required check display names | Pending |
| PostgreSQL migration/JUnit evidence | Pending |
| Container image IDs and Trivy DB result | Pending |
| Cleanup/log confidentiality review | Pending |
| Reviewer and date | Pending |

## Branch protection recommendations

Configure remote branch rules separately; this audit does not modify them.

| Protected branch | Required stable status checks |
|---|---|
| `development` | `required-checks` |
| `testing` | `required-checks`, `integration-required` |
| `main` | `required-checks`, `integration-required` |

Recommendations:

- Require pull requests and the stable aggregate check names above. Do not make the individual upstream jobs separate required checks if the aggregate is the intended contract.
- Require at least one independent approval, dismiss stale approvals after new commits, and require CODEOWNERS/security review for workflow, dependency, Docker, and scanner-policy changes according to repository policy.
- Consider requiring branches to be up to date before merge; assess merge-queue compatibility with the workflows before enabling it.
- Apply the same rules to administrators or document any explicit bypass authority and audit process.
- Do not require `testing-gate.yml` as a branch-protection check under this scope; it remains a separate, unchanged workflow whose model/eval behavior is not a validated gate.
- Recheck that required check display names are stable after the first hosted run. Branch protection must not be inferred from YAML `needs` or a successful workflow run.

## Not part of this runbook

No external test repository, Deep Testing profile, deployment, release automation, dependency upgrade, new vulnerability threshold, or GitHub-hosted runner change is introduced. External testing remains disabled until its owner handoff and security contract are approved.
