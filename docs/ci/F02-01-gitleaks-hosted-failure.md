# F02-01 — Gitleaks Hosted Failure Investigation

- **Date:** 2026-12-13
- **Scope:** investigate the Fast CI secret-scanning failure for PR #3 and remediate only the individually verified public-checksum false positives.
- **Implementation scope:** application code, scanner coverage, scanner version, and mandatory gate were not changed.
- **Hosted revalidation:** not yet run after remediation; no hosted success is claimed.

## Hosted failure and revision

GitHub Actions run **49162921849**, attempt 2, completed with failure. It was a `pull_request` run for PR #3, source branch `ci/cd-optimization`, target branch `development`. The run API reported source SHA `ebc324e5bf2efa389c6fc5b1245782b33690c059`; the PR API reported target SHA `6c043c21412e0bdf08da1a37a4cc3f7c94013ec8`. The secret-scanning step failed, and the seven-job `required-checks` aggregate failed. The provided hosted scan summary said 99 commits scanned and four findings.

The PR API exposed synthetic merge commit `4360397f8aa69994a1d707ef77bdd996e87f5ec3`, with target and source as its two parents. GitHub's normal `pull_request` checkout is the merge ref; this SHA is the merge revision used for the disposable reproduction. The run API exposes the source SHA, not the runner's checked-out SHA, and the PR merge ref is no longer advertised. Thus the exact checkout for that historical attempt is inferred from PR metadata and independently reproducible, but was not confirmed from runner logs. The PR job-log endpoint returned HTTP 403, so the original hosted finding records and checkout log could not be read.

The workflow and configuration were present at source revision `ebc324e5bf2efa389c6fc5b1245782b33690c059`. The config blob was `27f14c6e84fb53b758fd848606161d5b46d5bebc`; the workflow blob was `8ff032a16f742f74e358dbb32d6a79e18269eb0d`. Checkout uses `fetch-depth: 0`. The exact scanner command is:

```sh
gitleaks git --config .gitleaks.toml --log-opts="--all -m HEAD" --redact .
```

Gitleaks is pinned to 8.30.1 and its Linux x64 archive is checked against the release checksum before use. The full-history scan, merge-parent diff scanning, read-only permissions, fail-closed checks, and seven-job required gate remain enabled.

## Reproduction and root cause

| Scan | Revision/ref set | Reachable commit objects | Findings | Exit |
|---|---|---:|---:|---:|
| Current workspace, before remediation | HEAD `ebc324e5bf2efa389c6fc5b1245782b33690c059`, all locally available refs | 104 | 2 | 1 |
| Disposable PR merge reproduction, before remediation | GitHub merge SHA `4360397f8aa69994a1d707ef77bdd996e87f5ec3` and cloned remote refs | 103 | 4 | 1 |
| PR source snapshot, after remediation | Source SHA `ebc324e5bf2efa389c6fc5b1245782b33690c059` with corrected config and documentation overlaid in a disposable clone | Not counted | 0 | 0 |
| Current workspace, after remediation | HEAD `ebc324e5bf2efa389c6fc5b1245782b33690c059`, all locally available refs | 105 | 0 | 0 |
| Disposable corrected PR merge, after remediation | Synthetic merge of target `6c043c21412e0bdf08da1a37a4cc3f7c94013ec8` and corrected source snapshot; all refs and merge-parent patches scanned | Not counted | 0 | 0 |

The two extra merge-reproduction findings are duplicate detections introduced by the synthetic merge commit's patch under `-m`; they are not additional credential occurrences. This reproduces the reported four-versus-two finding discrepancy. The hosted report's 99 and the earlier local report's 100 scanner-commit totals are not directly comparable to `git rev-list` object counts; runner logs were inaccessible, and the local checkout has additional refs. The exact scanned-commit-count difference therefore remains unverified even though the finding-count root cause is reproduced.

All four reproduced metadata records and their dispositions are:

| Rule / path / line | Commit and fingerprint | Classification and verification | Required remediation | Approval status |
|---|---|---|---|---|
| `generic-api-key`, `docs/ci/07b-container-security-scanning.md:14` | `4360397f8aa69994a1d707ef77bdd996e87f5ec3`; `4360397f8aa69994a1d707ef77bdd996e87f5ec3:docs/ci/07b-container-security-scanning.md:generic-api-key:14` | Synthetic-merge duplicate of the official Hadolint 2.16.1 release checksum; no credential | Corrected documentation wording prevents a new merge-patch match; no merge-SHA allowlist | Evidence verified; explicit repository-owner sign-off pending |
| `generic-api-key`, `docs/ci/07b-container-security-scanning.md:15` | `4360397f8aa69994a1d707ef77bdd996e87f5ec3`; `4360397f8aa69994a1d707ef77bdd996e87f5ec3:docs/ci/07b-container-security-scanning.md:generic-api-key:15` | Synthetic-merge duplicate of the official Trivy 0.77.0 release checksum; no credential | Corrected documentation wording prevents a new merge-patch match; no merge-SHA allowlist | Evidence verified; explicit repository-owner sign-off pending |
| `generic-api-key`, `docs/ci/07b-container-security-scanning.md:14` | `b6984aa66b7ec8cbefe74e88c1890d961c04704c`; `b6984aa66b7ec8cbefe74e88c1890d961c04704c:docs/ci/07b-container-security-scanning.md:generic-api-key:14` | Public Hadolint 2.16.1 release checksum, matched to official release asset digest; verified false positive | One exact rule/path/source-commit exception suppresses this immutable historical match | Evidence verified; explicit repository-owner sign-off pending |
| `generic-api-key`, `docs/ci/07b-container-security-scanning.md:15` | `b6984aa66b7ec8cbefe74e88c1890d961c04704c`; `b6984aa66b7ec8cbefe74e88c1890d961c04704c:docs/ci/07b-container-security-scanning.md:generic-api-key:15` | Public Trivy 0.77.0 release checksum, matched to official release asset digest; verified false positive | Same exact source-commit exception covers only this immutable historical match | Evidence verified; explicit repository-owner sign-off pending |

No matched values or source snippets are reproduced here.

## Checksum verification and exposure status

The finding-origin commit is `b6984aa66b7ec8cbefe74e88c1890d961c04704c`, the container-security documentation commit. The affected lines describe the official Linux x86-64 Hadolint 2.16.1 release binary and the official Linux 64-bit Trivy 0.77.0 archive. Each documented SHA-256 digest was compared programmatically with the matching asset's `digest` field in the official GitHub release API metadata; both comparisons matched. These are public artifact-integrity digests, not authentication material. No credential is indicated by any of the four reproduced records. The two unexplained hosted findings are explained by the merge-commit duplicates, not additional values.

## Narrow remediation

`.gitleaks.toml` now adds one exception constrained by rule `generic-api-key`, exact path `docs/ci/07b-container-security-scanning.md`, and immutable origin commit `b6984aa66b7ec8cbefe74e88c1890d961c04704c`. The exception suppresses only the two verified checksum matches in that source commit; it does not depend on the unstable synthetic merge SHA. The current documentation wording names the asset and its official release SHA-256 without the generic rule's `API` keyword trigger. This prevents the synthetic merge patch from creating duplicate matches while retaining the human-readable integrity values. No broad path/rule exclusion, value-format exclusion, or scanner bypass was added.

## Validation and remaining work

Before remediation, the current workspace scan used checksum-verified Gitleaks 8.30.1, the exact workflow command, and reported two findings with exit 1. In a disposable clone, the same binary/config/command against the PR merge SHA reported four findings with exit 1. After remediation, the current workspace, corrected source snapshot, and a newly constructed two-parent synthetic PR merge each scanned with zero findings and exit 0. The current workspace contains 105 reachable Git commit objects at final validation; this is not the same metric as Gitleaks' patch-bearing commits scanned. The hosted runner's 99 and the earlier local run's 100 scanner totals are retained as reported, not independently reproduced.

Temporary, uncommitted fixtures established that:

- A new generic-key finding in the same documentation file was detected.
- The same rule in another file was detected.
- A different potential secret in a new commit was detected.
- Missing config, malformed config, and an invalid scanner invocation returned nonzero.
- `--redact` output and the allowlisted metadata summary omitted the generated fixture value.

The current full-history scan also confirmed that existing exact historical allowlists, including this addition, leave zero residual findings. Actionlint passed all workflows, YAML parsing passed, all eight Fast CI required-gate fixtures passed, and `git diff --check` passed. Temporary reports, fixture repositories, and generated values were removed; none were committed or uploaded.

The only hosted evidence available after the fix will be a new GitHub Actions run. Confirm that `secret-scanning` and `required-checks` both succeed; do not describe the change as hosted-validated before that run. If a future run reports findings, preserve the run ID, attempt, PR number, source/base SHAs, merge SHA, checkout log, and sanitized records containing only rule ID, path, start/end line, commit, and fingerprint. Do not upload raw reports or logs as artifacts. Any unknown finding must remain unapproved and trigger owner notification and credential rotation assessment before remediation.