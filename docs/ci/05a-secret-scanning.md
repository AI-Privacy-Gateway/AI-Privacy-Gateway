# 05A — Secret scanning with Gitleaks

- **Date:** 2026-12-13
- **Scope:** repository secret scanning only. Dependency vulnerability scanning, Bandit, container scanning, Deep Testing, and deployment automation remain out of scope.
- **Architecture:** Fast CI adds mandatory `secret-scanning`; `required-checks` aggregates seven upstream jobs. Integration CI and Testing gate are unchanged.
- **Hosted validation:** no GitHub-hosted run has been observed for this implementation.

## Security audit

The audit covered environment files and examples, workflows, Dockerfiles and Compose, local/cloud backend and database configuration, extension configuration, dashboard and website configuration, test fixtures, synthetic PII/evaluation datasets, security/red-team examples, documentation, and ignore rules. It used local repository inspection only; no repository content or suspected value was sent to an external scanning service.

| Surface | Audit result |
| --- | --- |
| Environment files | Only the tracked `dashboard/.env.example` was present outside ignored virtual environments and generated output. Its cloud backend URL is a local-development URL with no URL userinfo. `.gitignore` excludes `.env` and `.env.*` except `.env.example`. |
| GitHub Actions | Workflow credentials are references or documented synthetic integration-test values. The workflow token permission remains read-only. No external scanner credential is needed. |
| Docker and Compose | Backend configuration is supplied through environment variables; local observability defaults are documented for local-only use. No credential-bearing image build argument was identified. |
| Backends and database | Application configuration reads database/API credentials from environment or test fixtures. The PostgreSQL CI credentials are synthetic test values. |
| Extension/dashboard/website | The extension manifest contains a public key used as extension identity material, not a private credential. Dashboard and website configuration uses local/example endpoints and environment references. |
| Tests/security examples | Detector tests and file-validation tests intentionally contain synthetic provider-token and PEM-shaped inputs. They exercise detection/validation behavior and are not usable credentials. |
| Evaluation data and notebooks | Historical `eval` documentation and data-generation code identify generated/synthetic evaluation material. Notebook private-key detections occur in explicit quick-test/self-test cells. |
| Ignore rules | `.gitignore` excludes environment files and generated artifacts from Git, but it does not replace secret scanning. No broad Gitleaks path exclusion was added. |

The scan identified no confirmed real credential. The current tracked tree and available history contain the findings classified below; no finding was silently labeled a false positive.

Classification summary: no credible real credential remains unresolved; application configuration uses environment-variable references; the extension manifest key is public identifier material; the env example and documentation contain local/development placeholders; integration database values are synthetic test credentials; and detector/red-team examples are synthetic security fixtures.

## Scanner and integrity

- **Gitleaks:** 8.30.1, pinned exactly.
- **Artifact:** `gitleaks_8.30.1_linux_x64.tar.gz` from the official versioned release.
- **Verification:** CI downloads the release's published `gitleaks_8.30.1_checksums.txt` and verifies the exact Linux x64 archive with `sha256sum --check` before extraction. Local validation used the same release asset and checksum file; the checksum matched and the binary reported 8.30.1.
- **Runtime:** one standalone binary; no application, Python, Node, or ML dependencies are installed.
- **Redaction:** all scans pass `--redact`; CI does not write a scanner report file. This report contains no matched credential values.

## Baseline and finding status

The checkout was not shallow. `git rev-list --count --all HEAD` reported **94 reachable commit objects**, including **12 merge commits**. With the CI strategy `gitleaks git --log-opts="--all -m HEAD"`, Gitleaks reported **90 commits scanned** (patch-bearing commits, including merge-parent diffs). The baseline also included a `dir` scan of tracked and non-ignored working-tree files. Scanner output was captured locally and summarized by rule/path only; temporary reports were removed.

| Scope | Findings | Rule IDs | Result |
| --- | ---: | --- | --- |
| Tracked working tree | 9 | `generic-api-key`, `private-key`, `github-pat`, `gcp-api-key`, `stripe-access-token` | Scan exited 1 on detections. Review classified all nine as synthetic detector/file-validation test inputs, public manifest identity material, or the FastAPI description match. |
| Available Git history, built-in rules only | 77 across 90 scanned commits | `generic-api-key` 65; `jwt` 4; `private-key` 5; `github-pat` 1; `gcp-api-key` 1; `stripe-access-token` 1 | Initial scan exited 1 on detections. All findings were reviewed and classified as synthetic evaluation/security fixtures or non-secret public/lexical matches. |
| Repository-config compatibility check | 1 additional `generic-api-key` on the detector signature test | `generic-api-key` 1 | The explicit API-key signature test contains a synthetic provider example when the repository config is active. It is covered by the exact test-file/commit exception. |
| Final configured history scan | 0 residual findings | none | Exit 0 after applying the reviewed, exact-scope exceptions. |

Grouped history findings:

| Path | Findings | Classification and evidence |
| --- | ---: | --- |
| `eval/detection_ft/data/train_v5.jsonl` | 54 | Generated synthetic training corpus; its README and generator describe synthetic examples. |
| `eval/detection_ft/data/semantic_test_v2.jsonl` | 3 | Synthetic evaluation corpus documented with the evaluation-generation material. |
| `eval/eval_set_v1.json` | 5 | Generated evaluation prompts/data; findings are test JWT/API-key examples, not runtime configuration. |
| `eval/eval_set_v1_prompts.csv` | 3 | Generated evaluation prompt examples. |
| `local-backend/dlp_core/tier1/test_tier1.py` | 4 default-only findings, plus 1 repository-config finding | Provider credential signatures are explicit synthetic detector test cases. |
| `local-backend/tests/test_file_handling.py` | 2 | PEM-shaped test inputs are inside the PEM validation test. |
| `eval/Detection Model Experiments/V2/merged-pipeline-evaluation-v2.ipynb` | 1 | PEM-shaped sample is in a documented quick-test code cell. |
| `eval/Detection Model Experiments/V3/merged-pipeline-evaluation-v3.ipynb` | 1 | PEM-shaped sample is in a quick self-test code cell. |
| `local-backend/dlp_core/test_routing_storage.py` | 1 | Synthetic API-key input in the audit-metadata test. |
| `extension/manifest.json` | 1 | Public extension identity key; not a private signing key or credential. |
| `cloud-backend/requirements.txt` | 2 | `generic-api-key` lexical matches on a FastAPI package description comment in two immutable commits. |

The standalone directory scan also encountered ignored local Python bytecode and website build output when run against the unfiltered working directory. Those generated artifacts were not part of the tracked-tree baseline or CI scan. CI scans Git history rather than walking runner caches/build output.

## Narrow exceptions

`.gitleaks.toml` extends the built-in rules and adds 14 allowlists. Each allowlist is constrained by **rule ID, exact immutable commit, and exact file path**. The exceptions cover only the reviewed findings listed above; no rule is disabled, no test directory/component is excluded, and no generated baseline accepts arbitrary future findings. A matching path changed in a later commit has a different commit ID and remains detectable.

Rationales are included alongside each exception in `.gitleaks.toml`. Findings in each evaluation data file are grouped by their rule/path/commit tuple; each group is supported by the documented synthetic-data provenance. The exceptions are not a scanner baseline and none accepts unresolved findings.

## Fast CI

The `secret-scanning` job has `contents: read`, a 10-minute timeout, and no application dependency installation. It verifies and installs Gitleaks 8.30.1, then scans all fetched refs plus checked-out `HEAD` and merge-parent patches using `gitleaks git --log-opts="--all -m HEAD" --redact`.

GitHub's pull-request payload identifies base/head SHAs; push payloads identify before/after SHAs, with a zero `before` value for a newly created ref. This implementation deliberately scans all available history rather than selecting event ranges: it therefore does not depend on a PR merge-base, a push `before` object, or `HEAD~1`. `actions/checkout` uses `fetch-depth: 0`; the scanner step fails closed if the repository is shallow, `HEAD` cannot be resolved, or no commits are available. The same strategy covers PRs, pushes, and `workflow_dispatch` without `pull_request_target` or third-party scanning credentials.

`required-checks` now requires success from `code-quality`, `secret-scanning`, `local-backend`, `cloud-backend`, `extension`, `dashboard`, and `website`. Its existing JSON parsing and fail-closed behavior are preserved. Failure, skipped, cancelled, missing, malformed, or unexpected upstream results must fail the gate. `integration-required` is unchanged.

## Validation

| Check | Command/method | Actual result |
| --- | --- | --- |
| Version and artifact integrity | `/tmp/gitleaks version`; published v8.30.1 checksum file and Linux x64 archive verified with `sha256sum --check` | Version 8.30.1; checksum matched. |
| Default-only history baseline | `gitleaks git --config <temporary default-rules config> --log-opts="--all -m HEAD" --redact` | Exit 1 for 77 reviewed findings; Gitleaks reported 90 commits scanned. Six rule IDs as tabulated above. No scanner execution error. |
| Final configured history scan | `gitleaks git --config .gitleaks.toml --log-opts="--all -m HEAD" --redact .` | Exit 0; 0 residual findings. |
| Tracked/non-ignored working tree | Copied `git ls-files -co --exclude-standard` paths to a temporary directory, then `gitleaks dir --config .gitleaks.toml --redact` | Exit 1 for 9 previously classified findings. No new finding in the workflow, config, or this report. |
| Clean negative fixture | Temporary Git repository containing no credential-shaped data | Passed with exit 0. |
| Synthetic positive fixture | Temporary commit with a non-production GitHub-token-shaped value in the detector-test path | Detected and failed with exit 1. Captured output did not contain the fixture value. |
| Exception boundary | Positive fixture committed later to the same path covered by a historical exception | Still detected and failed; the commit-scoped exception did not suppress it. |
| Scanner failure handling | Deliberately missing config path | Returned nonzero; failure was propagated. |
| Actionlint | `/tmp/actionlint .github/workflows/*.yml` | Passed on all three workflows. |
| Blocking Ruff | Ruff 0.17.7 from the isolated quality environment: `ruff check local-backend cloud-backend packages/dlp_core scripts` | Passed: “All checks passed!”. |
| Existing quality reporter tests | `.github/scripts/test_quality_report.py` | 8 tests passed. |
| YAML and gate fixtures | PyYAML `BaseLoader`; actual required-checks Bash script extracted from `ci.yml` | All three workflows parsed. Gate passed all-success and failed for scanner failure, skipped, cancelled, unexpected result, missing job, malformed JSON, and non-object JSON. |
| Integration isolation | `git diff --quiet -- .github/workflows/integration.yml .github/workflows/testing-gate.yml` | Passed; both files unchanged. |
| Whitespace | `git diff --check` | Passed. |

Temporary fixture repositories, scanner logs, and JSON reports were removed. The synthetic positive fixture was never written to the workspace repository.

No GitHub-hosted execution is claimed. The local checkout exposes 94 reachable commit objects, and Gitleaks reports 90 commits scanned with merge-parent diffs. Remote-only refs not fetched by the checkout are outside the local baseline.

## Remediation and remaining work

If a future finding is not covered by documented synthetic evidence, treat it as a security blocker. Do not add an exception or rewrite history as a first response. Identify the credential owner and provider, revoke/rotate the credential, remove the exposed value from active files, assess access logs and downstream copies, then coordinate any history cleanup separately. Keep the finding redacted in issues, logs, and reports.

Remaining validation limitation: a GitHub-hosted run of the new seven-job Fast CI and branch-protection behavior has not been observed. Task 05B remains separate and should define dependency-vulnerability scanning scope, advisory policy, and lockfile coverage. No Task 05B work is included here.