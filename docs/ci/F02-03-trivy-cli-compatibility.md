# F02-03 — Trivy CLI Compatibility Correction

- **Date:** 2026-12-15
- **Branch:** `fix/ci-trivy-compatibility`, based on `ci/cd-optimization`
- **Scope:** Correct Trivy CLI invocation in both Integration CI container jobs; no application, packaging, scanner-policy, or Gitleaks changes.
- **Hosted revalidation:** Not run by this local implementation. No commit, push, or merge was performed.

## Hosted failure evidence

The supplied GitHub-hosted evidence is PR #6, Integration CI run `49367021607`, workflow revision `74d861846a2c77c7087d735ee863191ee8cc7312`:

| Job | Job ID | Failed step |
|---|---:|---|
| `local-container` | `151929405206` | Install checksum-verified Trivy and scan local image |
| `cloud-container` | `151929405743` | Install checksum-verified Trivy and scan cloud image |

Both failed with `FATAL Fatal error unknown flag: --db-repository`. The local and cloud integration jobs passed; `integration-required` failed as expected because both container jobs were unsuccessful.

## Verified root cause

Both container jobs shared the same defective implementation in `.github/workflows/integration.yml`. Their version probe supplied the image-only `--db-repository` option to Trivy's root command. The shared reporter also assembled its scan command with `--db-repository` before the `image` subcommand, which the pinned CLI does not accept. Thus the hosted failure occurred in the version probe, and the reporter command held a second argument-placement defect that would fail when reached.

This is incorrect CLI argument placement and reuse of image-scan arguments in the version probe. It is not a Trivy 0.77.0 capability gap: that release supports both the configured database repository and cache directory for image scans.

## Reproduction and compatibility evidence

The official `trivy_0.77.0_Linux-64bit.tar.gz` archive was downloaded with its published release checksum file. `sha256sum --check` returned success (`trivy_0.77.0_Linux-64bit.tar.gz: OK`); the published archive digest is `c9504e6ff8184b91e8e7266c84ad8538f76347f1e5488e07cb083855883cd9a6`. The extracted binary reported `Version: 0.77.0`.

Original failing command structure:

```text
trivy --cache-dir <cache> --db-repository ghcr.io/aquasecurity/trivy-db:2 --version
```

Reproduction exit code: **1**. Sanitized error: `Error: unknown flag: --db-repository` / `FATAL Fatal error unknown flag: --db-repository`.

Pinned CLI help checks confirmed:

- Root help supports `--cache-dir` and `--version`; it does not list `--db-repository`.
- Image help usage is `trivy image [flags] IMAGE_NAME`; it supports `--db-repository strings`, `--cache-dir string`, `--scanners`, `--format`, and `--timeout`.
- `trivy --version` succeeds and reports 0.77.0.
- Root `--cache-dir` followed by `image --db-repository ... --help` exits 0.
- `image --cache-dir ... --db-repository ... --help` exits 0.
- The original root-level invocation exits 1 with the unknown-flag error.

These checks establish that the database repository option belongs after `image`; the cache directory is accepted there as well as globally.

## Correction

Both workflow jobs now call the reporter's dedicated version verifier. Its only Trivy arguments are the executable and `--version`; it also requires the expected pinned version `0.77.0`.

The shared image command builder now constructs:

```text
trivy image --cache-dir <cache> --db-repository ghcr.io/aquasecurity/trivy-db:2 --scanners vuln --format json --timeout 900s <image>
```

The image name remains the final target argument. The same builder serves local and cloud scans. Database updates remain enabled (no `--skip-update` or offline mode); the configured GHCR database repository and cache path remain in use.

## Regression coverage

The existing reporter test suite was extended to cover:

- A version probe containing only `--version`, exact expected-version validation, and no leakage of image-only flags.
- Correct local and cloud command construction, including `image`-relative database/cache flags and preservation of the intended image target.
- Actual Trivy 0.77.0 CLI compatibility, including reproduction of the old failure and successful corrected help parsing. The test was run with the checksum-verified binary via `TRIVY_BINARY`.
- Complete JSON report parsing, immutable image-ID inclusion, and report-only vulnerability findings.
- Blocking behavior for scanner execution errors, invalid database configuration, missing images, malformed/incomplete JSON, and unexpected scanner exits.

Focused command:

```text
TRIVY_BINARY=/tmp/trivy-0.77.0-compat/trivy ./.venv/bin/python .github/scripts/test_container_security_report.py
```

Result: exit **0**, **20 tests passed**.

## Existing image scan validation

The existing Task 07A validation images were available. They were reused directly; neither image was rebuilt. Docker IDs were inspected immediately before the scans and matched the reporter's image identity.

| Image | Immutable image ID | Scan result | Duration | Exit | Vulnerability records |
|---|---|---|---:|---:|---:|
| `doppel-local-ci:validation` | `sha256:e816b840acfa0ea4a10a9d4fbc22a799a699df20a28cda99934984a3a78776d5` | Findings, report valid | 118.00 s | 0 | 289 |
| `doppel-cloud-ci:validation` | `sha256:7b7ee284045479182587bc0b3da921e199867049594bc766aad97695d29925a4` | Findings, report valid | 7.68 s | 0 | 254 |

The first scan initialized the Trivy database from the configured GHCR repository. The initially absent cache then contained `db/trivy.db` (2,004,545,536 bytes) and `db/metadata.json`; the cloud scan reused this cache. The reporter parsed the emitted JSON, verified the inspected image IDs, and produced complete summaries.

Actual scan commands (both returned exit 0):

```text
PATH="/tmp/trivy-0.77.0-compat:$PATH" /usr/bin/time -f 'elapsed_seconds=%e exit_code=%x' ./.venv/bin/python .github/scripts/container_security_report.py trivy --image doppel-local-ci:validation --cache-dir "$HOME/.cache/trivy" --db-repository ghcr.io/aquasecurity/trivy-db:2 --timeout 900
PATH="/tmp/trivy-0.77.0-compat:$PATH" /usr/bin/time -f 'elapsed_seconds=%e exit_code=%x' ./.venv/bin/python .github/scripts/container_security_report.py trivy --image doppel-cloud-ci:validation --cache-dir "$HOME/.cache/trivy" --db-repository ghcr.io/aquasecurity/trivy-db:2 --timeout 900
```

Current findings are report-only: local has 0 Critical, 59 High, 100 Medium, 116 Low, and 14 Unknown; cloud has 0 Critical, 56 High, 94 Medium, 90 Low, and 14 Unknown. Counts are point-in-time and differ slightly from the earlier 07B baseline as advisory data changes. Both scans completed successfully; findings did not change the process exit code.

No container runtime smoke tests were run as part of this correction. Earlier 07A smoke results remain historical and are not claimed as new validation.

## Preserved guarantees and architecture

- Trivy remains pinned at 0.77.0 and archive checksum verification remains in both container jobs.
- Configured vulnerability database repository, database update behavior, cache restore/use, OS and application dependency vulnerability scanning, JSON output, image identity verification, and the 900-second scanner timeout remain intact.
- Valid findings remain report-only. Scanner installation, version, database/network, timeout, malformed/incomplete report, missing-image, and unexpected-exit errors remain blocking.
- Report validation and container cleanup remain unchanged.
- The mandatory Integration jobs remain `local-integration`, `cloud-integration`, `local-container`, and `cloud-container`; `integration-required` still requires all four.
- Workflow triggers, branch filters, concurrency, least-privilege permissions, job timeouts, build contexts, CPU-only Torch packaging, Docker cache scopes, PostgreSQL 16, migrations/schema checks, readiness checks, networking, and cleanup were not changed.
- Successful integration jobs and all Gitleaks configuration/behavior were left untouched.

## Local validation and limitations

| Check | Command/result |
|---|---|
| Trivy archive checksum and version | Published checksum verified (`OK`); `./trivy --version` and reporter verification reported 0.77.0, exit 0. |
| Root/image help and argument compatibility | Root help and image help succeeded; actual-binary regression reproduced the original invocation failure (exit 1) and accepted the corrected image options (exit 0). |
| Reporter regression suite | `TRIVY_BINARY=/tmp/trivy-0.77.0-compat/trivy ./.venv/bin/python .github/scripts/test_container_security_report.py`; exit 0, 20 tests. |
| Integration aggregate gate | `./.venv/bin/python .github/scripts/test_integration_gate.py`; exit 0. All-success accepted; malformed, non-object, missing, skipped, cancelled, and failed fixtures rejected. |
| Fast CI gate fixtures | The actual inline gate script from `ci.yml` ran under Bash; all-success accepted, and failure/skipped/cancelled/missing/malformed/non-object fixtures failed closed as expected. |
| Actionlint | `/tmp/actionlint -version` reported 1.7.12; `/tmp/actionlint .github/workflows/*.yml` passed all workflows, exit 0. |
| Blocking Ruff | `./.venv/bin/python -m ruff check local-backend cloud-backend packages/dlp_core scripts`; all checks passed, exit 0. |
| Workflow YAML/structure | PyYAML `BaseLoader` parsed all three workflows; Integration job set, four gate dependencies, `contents: read`, and branch filters matched expectations. |
| Whitespace | `git diff --check` passed after implementation and documentation edits, exit 0. |

The hosted failure has not yet been revalidated. GitHub-hosted jobs, branch protection, and runtime smoke tests were not run locally. Revalidation requires running PR #6 (or an equivalent PR containing this branch) and confirming all four required Integration jobs and the aggregate gate succeed. Do not treat this local evidence as a hosted result.
