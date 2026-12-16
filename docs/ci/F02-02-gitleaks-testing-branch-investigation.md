# F02-02 — Gitleaks Testing-Branch Failure Investigation

- **Date:** 2026-12-14
- **Scope:** investigate only the recurring Fast CI Gitleaks failure for PR #6 targeting `testing`.
- **Implementation:** non-functional wording correction in the dependency manifest and a validated, sanitized job summary. Gitleaks version, full-history/merge-diff coverage, mandatory job, required gate, development, and testing are unchanged.
- **Hosted revalidation:** pending. The failed run was observed; no post-fix hosted success is claimed.

## Hosted failure and revisions

GitHub Actions run **49367021574**, attempt 1, was a `pull_request` run for PR #6 from `ci/cd-optimization` to `testing`. The API confirmed source SHA `74d861846a2c77c7087d735ee863191ee8cc7312`, testing base SHA `67a3ff164004a295ef32d0b824d8526e3e670205`, and synthetic merge SHA `2ad40c5c767fd56c50d8182dde1072cd566b1fc5`. Failed job **151929405713** was `secret-scanning (Gitleaks)`; its `Scan all fetched Git history` step failed. The required-checks aggregate failed as expected; other upstream jobs succeeded per the reported run.

The run used workflow revision `74d861846a2c77c7087d735ee863191ee8cc7312`. At that revision the scanner command was:

```sh
gitleaks git --config .gitleaks.toml --log-opts="--all -m HEAD" --redact .
```

The runner log endpoint returned HTTP 403. Therefore the hosted finding itself was not available; the finding below is from an independent reproduction against the exact advertised source, target, and merge SHAs, not a claim that the hosted raw record was observed.

## Revision and history comparison

The PR metadata, `git ls-remote`, and the fetched disposable clone agreed on all three PR SHAs. The source and target refs in the current repository were verified before editing; no fetch or branch update was made in the user's worktree. The revision/config comparison is:

| Ref | SHA | Requirements/config state |
|---|---|---|
| `testing` target | `67a3ff164004a295ef32d0b824d8526e3e670205` | `cloud-backend/requirements.txt` and `.gitleaks.toml` are absent from this tree. |
| `development` | `6c043c21412e0bdf08da1a37a4cc3f7c94013ec8` | The requirements file is present; its blob is `889364e7cd871960cd56f4cb3d7ef1e8558b124f`. `.gitleaks.toml` is absent. |
| PR source | `74d861846a2c77c7087d735ee863191ee8cc7312` | The same requirements blob is present. `.gitleaks.toml` blob is `9c4dcacd8ad3ef9cb0e58b2185d93320bb3478bb`. |
| PR synthetic merge | `2ad40c5c767fd56c50d8182dde1072cd566b1fc5` | Testing is first parent; source is second parent; source config is in the merged tree. |

Testing is an ancestor of development and source. Source is 22 commits ahead of development and 69 commits ahead of testing. Thus development already has the dependency comment and did not reproduce the target-specific *new-file merge diff*. The old PR #3 development merge ref is no longer advertised or present in the fetched object database; F02-01 retains its earlier local reproduction. The config has the existing exact allowlists for the original requirements-file finding and its earlier merge duplicate; no config revision on `testing` predates the PR because that file does not exist in the target tree.

## Reproduction and sanitized finding

Using checksum-verified Gitleaks 8.30.1 in a disposable full-history clone, the exact workflow command against synthetic merge `2ad40c5c767fd56c50d8182dde1072cd566b1fc5` returned **1**. A separate JSON-report execution also returned **1** and contained exactly one finding. Only the approved metadata fields are recorded here:

| Rule ID | File path | Start line | End line | Commit SHA | Fingerprint |
|---|---|---:|---:|---|---|
| `generic-api-key` | `cloud-backend/requirements.txt` | 1 | 1 | `2ad40c5c767fd56c50d8182dde1072cd566b1fc5` | `2ad40c5c767fd56c50d8182dde1072cd566b1fc5:cloud-backend/requirements.txt:generic-api-key:1` |

No matched value or source snippet is reproduced. The raw report was kept in `/tmp` during analysis and removed after extraction. Gitleaks' JSON report retains the `Secret` field even when `--redact` is supplied; this was verified without emitting that field. Raw reports must therefore never be printed or uploaded.

## Classification and exposure assessment

**Classification: verified non-sensitive package-description false positive, repeated by the testing merge diff.** The reproduced finding's matched field was compared in memory with the `generic-api-key` record attributed to immutable commit `692c088c1ebba0a152a1c2457702f3874b18dad3`; the values were exactly equal. F02-01 documents that historical record as a FastAPI requirements-description match, and `.gitleaks.toml` scopes its exception to that exact rule, commit, and path. No matched text was printed or retained in the report. The current record is not a new credential: it is the same previously reviewed match appearing under a new synthetic merge SHA. `testing` lacks the requirements file, so GitHub's synthetic merge introduces its content as a patch under that new SHA; the historical source/merge exceptions cannot match it. `development` already has the file and therefore does not create this particular new-file diff.

No evidence indicates a genuine or potentially live credential, synthetic test fixture, public cryptographic key/checksum, or unresolved secret. No owner rotation or incident-response action is indicated for this verified comment-only match. If a later run reports a different value/path/commit, this classification does not apply: stop automatic remediation, notify the component owner with sanitized metadata, and assess revocation/rotation and access logs before any history action. Do not rewrite history automatically.

## Remediation and exception boundary

The non-functional comment was reworded to remove the source of the historical package-description match from the newly introduced file diff. Dependency declarations, installation instructions, runtime behavior, application code, and test assertions are unchanged. Existing `.gitleaks.toml` entries remain exactly scoped by rule, immutable historical commit, and file path; no new rule, path, directory, Markdown, hexadecimal, or repository exclusion was added.

An exception for merge SHA `2ad40c5c767fd56c50d8182dde1072cd566b1fc5` would be brittle: any source update changes the synthetic merge SHA while the same missing-file diff could be scanned again. Rephrasing the non-functional comment removes the detector trigger while preserving `--all -m HEAD` and retaining the existing historical exceptions. A disposable synthetic merge of the revised source onto unchanged testing produced zero findings. Neither remote branch was modified.

## Diagnostic improvement

The secret-scanning step now writes Gitleaks JSON to a temporary runner file, suppresses scanner stdout/stderr, validates the report schema and metadata types, and emits only rule ID, file path, line bounds, commit SHA, and fingerprint to the step summary. HTML-sensitive metadata characters are escaped. No matched value, match text, entropy, or source snippet is included. The temporary raw report is removed by an exit trap and is not an artifact.

Gitleaks exit 0 is preserved for a valid empty report; exit 1 is preserved for valid findings after the sanitized summary is written; execution errors above 1 are returned unchanged. Missing, malformed, incomplete, or status-inconsistent reports fail closed. The mandatory job and `required-checks` behavior are unchanged.

## Local validation

| Check | Result |
|---|---|
| Exact hosted-merge reproduction, Gitleaks 8.30.1 | One finding; exit 1. |
| Reproduction metadata extraction | One record; only rule, path, start/end line, commit, and fingerprint retained in `/tmp`. |
| Revised source merged onto testing in a disposable clone | Exact workflow command; zero findings; exit 0. |
| Current local history | Exact workflow command against the current workspace refs; 0 findings; exit 0. |
| Development synthetic merge | Reconstructed from current `development` and revised source refs; exact command and report command both exit 0; 0 findings. |
| Testing synthetic merge | Reconstructed from current `testing` and revised source refs; exact command and report command both exit 0; 0 findings. |
| Existing exact exceptions | Full fetched branch-history baseline in a disposable clone; 0 findings; exit 0. The historical allowlist file was unchanged. |
| Existing `AND` semantics | Baseline exact tuple was clean; temporary config copies mismatching the rule, commit, or path each returned exit 1 with 2 findings. No config changes were retained. |
| Same-file boundary | A random high-entropy synthetic token in `cloud-backend/requirements.txt` was detected; 1 finding; exit 1. |
| Other-file boundary | Adding a synthetic token in a separate file was detected; 2 total findings; exit 1. |
| Later-commit boundary | A new same-file synthetic token in a later commit was detected; 3 total findings; exit 1. |
| Invalid Gitleaks configuration | Gitleaks returned exit 1; the scan remained blocking. |
| Scanner-step failure and report handling | Actual YAML step tested with a fake scanner: finding exit 1 preserved, clean exit 0 passed, execution error exit 2 preserved, invalid report exit 1 blocked. Temporary report count after each run: 0. |
| Sanitized diagnostic | Sentinel fixture value and source text were absent from the step summary/log; HTML and newline characters in metadata were escaped. |
| Actionlint | `/tmp/actionlint .github/workflows/*.yml`, Actionlint 1.7.12; passed. |
| Workflow YAML | PyYAML `BaseLoader` parsed all three workflow files; passed. |
| Fast CI required gate | Eight existing gate outcomes exercised: all-success accepted; failure, skipped, cancelled, unexpected, missing job, malformed JSON, and non-object JSON rejected. |
| Whitespace and scope | `git diff --check` passed; `.gitleaks.toml`, `integration.yml`, and `testing-gate.yml` unchanged. |

The Gitleaks archive matched the official v8.30.1 checksum. The failed run's hosted logs were inaccessible (HTTP 403); its exact report and exact runner checkout log cannot be independently confirmed. `F02-hosted-validation-results.md` was not present in the workspace. Ruff was not run because no Python utility changed. No hosted success is claimed.

## Hosted revalidation

After this branch is pushed by its owner, rerun Fast CI for PR #6 against `testing`. Confirm `secret-scanning (Gitleaks)` and `required-checks` succeed, and verify the source/base/merge SHAs in the run metadata. A success must be observed before calling this hosted-validated. If the run still fails, use only the sanitized step summary and investigate the new metadata; never expose or upload the raw Gitleaks report. No commit, push, merge, or branch-protection change is performed by this investigation.