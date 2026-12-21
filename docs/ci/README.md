# CI Documentation Index

This directory records the implementation history and operational guidance for Fast CI, Integration CI, security reporting, container validation, and the future external-testing interface. Reports 01 through 08 are preserved as historical implementation snapshots; operational instructions are maintained in the developer guide, runbook, and README so there is a single current source of truth.

## Implementation history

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

## Operational documents

| Document | Purpose |
|---|---|
| [README CI/CD section](../../README.md#cicd) | Workflow architecture, tools, enforcement policy, hosted validation, and current boundaries |
| [05d-security-triage-and-enforcement-policy.md](05d-security-triage-and-enforcement-policy.md) | Consolidated findings, record/package/component distinctions, owner status, and dated enforcement plan |
| [developer-ci-guide.md](developer-ci-guide.md) | Branch/PR flow, workflow selection, local reproduction, integration infrastructure, security exceptions, hosted status, and branch-protection proposal |
| [ci-troubleshooting-runbook.md](ci-troubleshooting-runbook.md) | Evidence-led troubleshooting, known incidents, hosted validation checklist, and branch-protection activation/rollback |

## Current boundaries

- Fast CI and Integration CI are implemented within the approved scope. This does not mean branch protection, external testing, remediation, Deep Testing, release automation, or deployment is active or complete.
- Valid vulnerability and static-analysis findings remain report-only until the dated enforcement phases in [05d](05d-security-triage-and-enforcement-policy.md); scanner execution and result-classification failures remain blocking. Report-only is not an approval or remediation.
- Hosted workflow-status validation passed for Fast CI #16, Integration CI #4, and Testing gate #4 at source `e6d7a2f`; later Fast CI #18 passed the website job and `required-checks` on `1f4d359`. Raw hosted logs were inaccessible, so exact test counts, scan summaries, cache hits, and printed runtime values are not asserted. Website failures in Fast CI #15/#17 remain unresolved; see the [runbook](ci-troubleshooting-runbook.md#known-resolved-and-unresolved-incidents).
- Branch protection is planning-only: remote rulesets and check-run App identity were not verified. Proposed checks and safe activation/rollback steps are in the [developer guide](developer-ci-guide.md#branch-protection-proposal) and [runbook](ci-troubleshooting-runbook.md#branch-protection-activation-and-rollback).
- No dependency upgrade, new scanner, external test execution, Deep Testing activation, deployment, release automation, or remote branch-protection change is authorized by these reports.
- Local validations are not GitHub-hosted execution. Use the hosted validation checklist in the runbook to establish runner behavior and branch-protection state.
