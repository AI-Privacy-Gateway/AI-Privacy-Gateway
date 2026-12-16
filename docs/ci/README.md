# CI Documentation Index

This directory records the implementation and audit history for Fast CI, Integration CI, security reporting, container validation, and the future external-testing interface. Reports 01 through 08 are preserved as implementation records; later findings and corrections are additive.

## Implementation sequence

| Report | Scope |
|---|---|
| [01-baseline-audit.md](01-baseline-audit.md) | Baseline workflow, test inventory, and first fail-closed gate correction |
| [02-dependency-optimization.md](02-dependency-optimization.md) | Cloud dependency split and runtime validation |
| [03a-test-classification.md](03a-test-classification.md) | Pytest marker and coverage classification |
| [03b-workflow-separation.md](03b-workflow-separation.md) | Fast CI and Integration CI split |
| [04a-workflow-and-lint-validation.md](04a-workflow-and-lint-validation.md) | Actionlint and blocking Ruff baseline |
| [04b-formatting-and-type-analysis.md](04b-formatting-and-type-analysis.md) | Report-only Ruff formatting and mypy baselines |
| [05a-secret-scanning.md](05a-secret-scanning.md) | Gitleaks history and working-tree baseline |
| [05b-dependency-vulnerability-scanning.md](05b-dependency-vulnerability-scanning.md) | pip-audit and npm audit findings |
| [05c-static-security-analysis.md](05c-static-security-analysis.md) | Bandit baseline and contextual review |
| [06-database-and-api-integration-assurance.md](06-database-and-api-integration-assurance.md) | PostgreSQL, migrations, schema comparison, and API readiness |
| [07a-docker-build-and-runtime-validation.md](07a-docker-build-and-runtime-validation.md) | Existing backend image build/runtime validation |
| [07b-container-security-scanning.md](07b-container-security-scanning.md) | Hadolint and Trivy report-only baselines |
| [08-external-testing-integration-contract.md](08-external-testing-integration-contract.md) | Future external-test contract; no external repository is activated |
| [09-f3-ocr-integration-baseline.md](09-f3-ocr-integration-baseline.md) | F3 OCR integration ancestry, CI preservation, baseline checks, and gaps |

## Final audit deliverables

| Document | Purpose |
|---|---|
| [05d-security-triage-and-enforcement-policy.md](05d-security-triage-and-enforcement-policy.md) | Consolidated findings, record/package/component distinctions, owner status, and proposed future enforcement |
| [F01-final-implementation-audit.md](F01-final-implementation-audit.md) | Final local implementation audit, verified corrections, validation evidence, defects, and F02 readiness |
| [F02-01-gitleaks-hosted-failure.md](F02-01-gitleaks-hosted-failure.md) | PR #3 hosted Gitleaks failure investigation and checksum false-positive remediation |
| [F02-02-gitleaks-testing-branch-investigation.md](F02-02-gitleaks-testing-branch-investigation.md) | PR #6 hosted Gitleaks failure on testing and sanitized remediation evidence |
| [F02-03-trivy-cli-compatibility.md](F02-03-trivy-cli-compatibility.md) | Trivy 0.77.0 CLI compatibility investigation and correction |
| [F02-hosted-validation-results.md](F02-hosted-validation-results.md) | Final PR #6 hosted run, job, step, performance, and F02 acceptance evidence |
| [F02-04-website-build-investigation.md](F02-04-website-build-investigation.md) | Fast CI website build failures, local reproduction, and unresolved hosted cause |
| [hosted-validation-and-branch-protection.md](hosted-validation-and-branch-protection.md) | Hosted-run observation checklist and recommended required status checks |
| [F03-branch-protection-plan.md](F03-branch-protection-plan.md) | Read-only governance audit, proposed branch matrix, activation runbook, and verification plan |

## Engineering handover

| Document | Purpose |
|---|---|
| [F04-final-engineering-handover.md](F04-final-engineering-handover.md) | Consolidated architecture, implementation status, security and hosted evidence, limitations, acceptance matrix, and F04A/F04B boundary |
| [developer-ci-guide.md](developer-ci-guide.md) | Branch, pull request, workflow selection, local reproduction, gate interpretation, and escalation guidance |
| [ci-troubleshooting-runbook.md](ci-troubleshooting-runbook.md) | Evidence-led troubleshooting for scanner, build, database, API, report, and workflow failures |

## Current boundaries

- Fast CI and Integration CI are the only workflows in this implementation scope. `testing-gate.yml` remains unchanged.
- Fast CI and Integration CI implementation are complete within the approved scope. The engineering handover is consolidated in [F04-final-engineering-handover.md](F04-final-engineering-handover.md); this does not mean branch protection, external testing, remediation, Deep Testing, release automation, or deployment is active or complete.
- Vulnerability findings are report-only; scanner execution and result-classification failures remain blocking. Final PR #6 workflow statuses are recorded in [F02-hosted-validation-results.md](F02-hosted-validation-results.md); raw hosted logs were inaccessible, so exact test counts, scan summaries, cache hits, and printed runtime values are not asserted.
- The latest website investigation is [F02-04-website-build-investigation.md](F02-04-website-build-investigation.md): Fast CI #15/#17 failed at the website production-build step, #16/#18 succeeded, and the hosted cause remains unresolved.
- No dependency upgrade, new scanner, external test execution, Deep Testing activation, deployment, release automation, or remote branch-protection change is authorized by these reports.
- Local validations are not GitHub-hosted execution. Use the hosted runbook to establish runner behavior and branch-protection state.
- F03 is planning-only. Remote protection/rulesets and check-run App identity were not verified because unauthenticated GitHub API access was rate-limited; no protection state is claimed active or absent. See [F03-branch-protection-plan.md](F03-branch-protection-plan.md) for owner decisions and activation gates.
