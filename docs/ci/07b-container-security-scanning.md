# 07B — Container Security Scanning

- **Date:** 2026-12-13
- **Scope:** report-only Hadolint Dockerfile analysis and Trivy image vulnerability baselines for the existing local and cloud backend containers.
- **Application changes:** none. Dockerfiles and application dependencies were not changed.
- **Image rebuild policy:** none. The existing Task 07A validation images were scanned directly.
- **GitHub-hosted validation:** none observed. Local commands and synthetic reporter fixtures are recorded below.
- **Enforcement:** findings remain report-only. Scanner installation, database, network, timeout, malformed output, missing image/target, and unexpected exit failures remain blocking in their relevant jobs.

## Tool versions and integrity

| Tool | Pinned version | Installation | Integrity verification |
|---|---:|---|---|
| Hadolint | 2.16.1 | Official Linux x86-64 release binary | Official release SHA-256 for `hadolint-linux-x86_64`: `a61d39d96e6567f80066a978f37374116392ebae7024f1e09130eb1c96402244`; CI downloads the asset and `checksums.sha256` |
| Trivy | 0.77.0 | Official Linux 64-bit release archive | Official release SHA-256 for `trivy_0.77.0_Linux-64bit.tar.gz`: `c9504e6ff8184b91e8e7266c84ad8538f76347f1e5488e07cb083855883cd9a6`; CI downloads the versioned archive and release checksum file |

Hadolint is a lightweight standalone binary and does not install application or ML dependencies. Trivy is a standalone binary. Trivy vulnerability data comes from `ghcr.io/aquasecurity/trivy-db:2` (the official advisory database OCI repository). It updates by default; no `--skip-update` or unavailable/offline database mode is used. CI restores a keyed cache under `~/.cache/trivy`, with a pinned prefix and a UTC-date key so at most one new database entry is saved per day; the prefix fallback lets a new day start from the previous day's database before Trivy refreshes it. Required network access includes GitHub release assets, GHCR database access, and Docker Engine for local image access. Disk use is bounded by the 30-minute Trivy timeout and cache; the local Torch image required disk-backed temporary storage rather than the smaller `/tmp` tmpfs.

## Dockerfile scan scope

Both existing application Dockerfiles were scanned using JSON output:

- `local-backend/Dockerfile`
- `cloud-backend/Dockerfile`

No dashboard, website, or extension Dockerfile exists. No broad Hadolint rule exclusions were added.

## Hadolint baseline

Actual machine-readable scan: 1 finding.

| Dockerfile | Rule | Severity | Line | Finding | Assessment | Remediation | Triage |
|---|---|---|---:|---|---|---|---|
| `local-backend/Dockerfile` | `DL3013` | warning | 10 | `pip install torch` without a pinned package version | Torch is intentionally pinned operationally by the CPU-only index, but pip resolution is not reproducible by a package hash or exact version | Prefer an exact or constraints-pinned Torch version after compatibility review. The existing requirements file and CPU index behavior must remain intact | Historical/report-only |
| `cloud-backend/Dockerfile` | — | — | — | No Hadolint finding | Requirements are copied and installed with `--no-cache-dir` | Preserve; improve application dependency reproducibility separately | Clean |

Additional static assessment:

- **Runtime privileges:** neither Dockerfile declares `USER`, so containers run as root. This is a hardening gap not currently emitted by the baseline rule set.
- **Base versions:** both use `python:3.12-slim`, but no immutable digest. Digest pinning would improve reproducibility.
- **Dependency installation:** local and cloud pip installs use `--no-cache-dir`; the local direct Torch install is the one unpinned direct package call.
- **Shell behavior:** both Dockerfiles use `RUN` without shell-sensitive constructs. Pip install chains are straightforward.
- **COPY/build context:** the repository-root context and broad root `.dockerignore` are preserved. The shared package and service source are copied separately.
- **Sensitive arguments/environment:** no build secrets or build arguments are present. Runtime environment values remain in the process/container configuration.
- **HEALTHCHECK:** neither Dockerfile declares Docker `HEALTHCHECK`; runtime health is currently verified by Docker commands and Uvicorn smoke checks.
- **Reproducibility:** manifests use lower bounds and the build has no lock or hash file, so resolution may vary over time.

No Dockerfile was modified solely to eliminate the baseline finding.

## Trivy scan scope and image identity

The existing Task 07A validation images were scanned directly; no build or push occurred.

| Image tag | Immutable ID | Task 07A role | Scan result | Duration |
|---|---|---|---|---:|
| `doppel-local-ci:validation` | `sha256:e816b840acfa0ea4a10a9d4fbc22a799a699df20a28cda99934984a3a78776d5` | Existing local runtime image | Complete | 119 seconds |
| `doppel-cloud-ci:validation` | `sha256:7b7ee284045479182587bc0b3da921e199867049594bc766aad97695d29925a4` | Existing cloud runtime image | Complete | 5 seconds |

Both scans used `trivy image --scanners vuln --format json`, the shared verified DB cache, and the exact tag IDs displayed above. The local identity and cloud identity were verified with `docker image inspect` immediately before scanning. The first local attempt hit the `/tmp` tmpfs quota while extracting the Torch library; it was retried with `/var/tmp` disk-backed cache/temp paths. The DB mirror initially produced an invalid database; the successful scans used the official GHCR DB repository.

## Container vulnerability findings

Machine-readable JSON showed no Critical findings. Counts below distinguish vulnerability records/advisories from unique affected package tuples.

| Image | Vulnerability records | Unique advisory IDs | Unique affected package tuples | Critical | High | Medium | Low | Unknown | Fixed in record | Unfixed in record |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Local | 289 | 155 | 51 | 0 | 59 | 98 | 116 | 16 | 99 | 190 |
| Cloud | 254 | 120 | 47 | 0 | 56 | 92 | 90 | 16 | 64 | 190 |

“Vulnerability record” means one Trivy result. It is not a package count. A package tuple includes package name, installed version, and ecosystem.

### Ecosystem breakdown

| Image | Ecosystem | Finding records | Fixed records | Unfixed records | Severity detail |
|---|---|---:|---:|---:|---|
| Local | Debian OS packages | 248 | 58 | 190 | High 56, Medium 87, Low 89, Unknown 16 |
| Local | Python packages | 41 | 41 | 0 | High 3, Medium 11, Low 27 |
| Cloud | Debian OS packages | 248 | 58 | 190 | High 56, Medium 87, Low 89, Unknown 16 |
| Cloud | Python packages | 6 | 6 | 0 | Medium 5, Low 1 |

### Highest-priority package findings

- **Local `filelock==4.2.4`:** 30 Trivy records; 29 in the pip-audit comparison use GHSA/PYSEC records and Trivy supplied fixed candidate `4.3.0` plus one `4.2.12` fix. One of the Task 05B-confirmed Python packages.
- **Local `setuptools==78.1.0`:** Task 05B overlap; Trivy also identifies CVE-2025-47273, CVE-2026-59890, and GHSA-xmj3-9gf7-h52w with fixed candidates `78.1.1`, `83.0.0`, and `84.1.0`.
- **Local `jaraco.context==5.3.0`:** CVE-2026-23949, High, fixed `6.1.0`; additional container-only/runtime metadata finding.
- **Local `pip==25.0.1`:** six findings, Medium/Low, fixed versions ranging from `25.3` to `26.2.0`.
- **Local `wheel==0.45.1`:** CVE-2026-24049, High, fixed `0.46.2`.
- **Cloud `pip==25.0.1`:** six findings, Medium/Low, fixed versions ranging from `25.3` to `26.2.0`.
- **Both images:** Debian 13.8 packages include `libc`, SQLite, OpenSSL, GCC/runtime libraries, seccomp and util-linux components. Most OS findings are historical or currently unfixed in the exact Debian package snapshot.

Unknown severity is a Trivy/vendor metadata category, not evidence of Critical or High severity. It was not promoted to another severity.

## Comparison with Task 05B

- pip-audit previously found 37 Python advisory records across `filelock`, `orjson`, and `setuptools` in the local environment. Trivy confirmed the local `filelock` and `setuptools` packages and used CVE/NVD/GHSA identifiers rather than the pip-audit PYSEC/GHSA combination. Trivy local Python output did not report `orjson` at the exact container package/version state.
- The local Task 05B baseline is not fully identical to the container runtime: container scanning detected `jaraco.context`, `pip`, and `wheel` findings in addition to the previously audited environment.
- Trivy found container-only operating system packages in both images, primarily Debian/glibc/OpenSSL/SQLite/runtime libraries. These are not covered by pip-audit.
- The cloud image has only `pip` Python findings and the same 248 Debian OS findings as the local image. The local image additionally contains ML/runtime Python packages and therefore more Python findings.
- pip-audit and Trivy use different advisory feeds and package metadata; CVE/GHSA identifier aliases are overlap evidence but counts must not be deduplicated across ecosystems or scanner databases.
- Task 05B tracked 37 Python advisory records and package-level npm findings. This task tracks 289/254 Trivy records and 51/47 affected package tuples for containers. These counts are intentionally not compared as one metric.
- Trivy coverage was limited to OS and Python package data in this run. JavaScript packages are not application packages of these backend images; npm audit remains the dashboard/website coverage source.

## Reporting and failure handling

`.github/scripts/container_security_report.py` validates machine-readable Hadolint and Trivy output and publishes concise summaries.

- **Successful scan, no findings:** exit 0 and clean summary.
- **Successful scan, findings:** exit 0 and report-only summary; findings do not fail the job.
- **Missing Docker image/target:** blocking `ScanFailure`.
- **Missing executable:** scanner installation failure, blocking.
- **Invalid scanner configuration:** blocking.
- **Malformed JSON or invalid structure:** blocking.
- **DB failure or incomplete download:** blocking.
- **Network/proxy/DNS/TLS failure:** blocking.
- **Timeout:** bounded subprocess timeout, blocking.
- **Unexpected exit code:** blocking outside scanner-specific 0/1 behavior.
- **Incomplete scan:** never converted to clean; step exits 2.

Hadolint 0/1 findings behavior is checked against JSON. Trivy JSON shape and finding entries are checked. Raw source snippets, environment values and credentials are not published.

## Updated CI architecture

### Fast CI

- `code-quality` now installs pinned, checksum-verified Hadolint 2.16.1.
- Existing Actionlint, blocking Ruff, Ruff-format reporting, mypy reporting, pip-audit auditing and Bandit reporting remain in `code-quality`.
- The Dockerfile reporter runs synthetic fixture tests before the live report.
- No Docker build or image scan was added to Fast CI.
- The seven upstream Fast jobs and `required-checks` dependency list are unchanged.

### Integration CI

- `local-container` and `cloud-container` restore a pinned Trivy DB cache, install the pinned checksum-verified archive, inspect the image ID, scan the exact locally built tag, publish the report, then continue with existing startup/migration/runtime checks.
- Images are neither rebuilt for scanning nor pushed or published.
- Existing Buildx cache scopes, PostgreSQL networking, migration commands, health checks and cleanup traps are unchanged.
- The four upstream Integration jobs and `integration-required` gate remain unchanged.

## Container hardening backlog

| Priority | Recommendation | Immediate/future | Suggested owner |
|---|---|---|---|
| P0 | Run containers with dedicated non-root users and least capabilities | Immediate hardening | Backend/platform owner |
| P0 | Establish writable runtime directory ownership for vault/cache/log/temp paths | Immediate before non-root enablement | Backend/platform owner |
| P0 | Restrict vault and model cache permissions; verify read-only application source where possible | Immediate | Security + local backend owner |
| P1 | Add Docker `HEALTHCHECK` that matches `/health` behavior without exposing application secrets | Immediate | Backend owner |
| P1 | Pin base image digests and record digest identity in build reports | Immediate reproducibility | Platform owner |
| P1 | Replace lower-bound-only Python resolution with a compatibility-tested lock or constraints export | Immediate dependency-control | Backend/dependency owner |
| P1 | Review and remediate fixed OS/Python findings when deployment reachability permits | Immediate triage/remediation | Security + backend owners |
| P2 | Evaluate multi-stage builds for build-only packages and reduce the local 2.52GB image | Future optimization | Platform/ML owner |
| P2 | Reassess image size and remove unused ML artifacts/caches where safe | Future optimization | Local backend owner |
| P2 | Test read-only root filesystem compatibility with vault/cache/temp mounts | Future hardening | Security/platform owner |
| P2 | Keep sensitive runtime variables as secrets, and add no build-time secret transport | Immediate policy/future test | Security/platform owner |
| P2 | Generate SPDX/CycloneDX SBOMs for deployment artifacts | Future supply-chain assurance | Platform/security owner |

Immediate security concerns are privileged runtime, missing health declarations, fixed OS/Python findings, and reproducibility gaps. Multi-stage and size optimization are optimization opportunities unless a large runtime exposes avoidable attack surface.

## Future blocking policy

Historical findings remain reporting-only. A later policy may block only newly introduced confirmed Critical/High findings after baseline comparison and evidence review.

Blocking should consider:

1. Production runtime exposure and network reachability.
2. Exploitability or existing Doppel-specific reachability evidence.
3. Available fixed versions and compatibility risk.
4. OS versus application dependency findings.
5. Development-only, build-only or explicitly unreachable findings.
6. Narrow approved exceptions with owner, reason, package/advisory, review date and expiration date.

No historical finding is approved by this task. No broad package, advisory or severity suppression is allowed.

## Performance impact

- **Hadolint:** lightweight standalone binary; local scan completed in under 1 second before reporting overhead.
- **Trivy local image:** 119 seconds in the successful official-DB run for a 2.52GB image.
- **Trivy cloud image:** 5 seconds with an already warmed database/cache in the local run.
- **Database download:** approximately 148MiB and about 85–148 seconds on this network on an initially cold cache.
- **CI impact:** local container job pays database/update and scan time before startup smoke checks. Cloud container job benefits from a shared cache only within cache availability; no cross-job cache guarantees should be assumed.

## Actual validation

| Check | Result |
|---|---|
| Hadolint 2.16.1 checksum and version | Passed |
| Trivy 0.77.0 checksum and version | Passed |
| Hadolint local Dockerfile | One `DL3013` warning |
| Hadolint cloud Dockerfile | Zero findings |
| Local Task 07A image ID | `sha256:e816b840acfa0ea4a10a9d4fbc22a799a699df20a28cda99934984a3a78776d5` |
| Cloud Task 07A image ID | `sha256:7b7ee284045479182587bc0b3da921e199867049594bc766aad97695d29925a4` |
| Local Trivy JSON | Complete, 289 records |
| Cloud Trivy JSON | Complete, 254 records |
| Trivy DB official GHCR | Downloaded and initialized successfully |
| Container reporter fixture suite | 10 tests passed |
| Actual reporter Hadolint summary | Passed |
| Actual reporter Trivy JSON summaries | Passed for both existing JSON outputs |
| GitHub-hosted run | Not observed |

The live Trivy scans used the existing local images and did not rebuild or publish. No clean result was inferred from an unavailable image or database; infrastructure failures remain blocking in CI.

## Remaining blockers

- No hosted CI run or branch-protection result was observed.
- Reachability and exploitability of container findings have not been reviewed against Doppel runtime exposure.
- Debian fixed/unfixed metadata is point-in-time and may change after a base package update.
- Historical OS package findings remain reporting-only.
- No Dockerfile hardening change is implemented in this task; root execution and missing `HEALTHCHECK` remain open.
- Python manifests are not hash-locked and base images are not digest-pinned.
- The local and cloud image identities above are validated only for this local Task 07A environment, not as hosted immutable registry artifacts.

## Recommendations for Task 08

1. Review production reachability for the highest-severity fixed and unfixed container findings.
2. Establish a reviewed container baseline and narrow exception format before considering enforcement.
3. Decide whether to test non-root execution and Docker `HEALTHCHECK` separately.
4. Consider an SBOM/SBOM attestation task without deployment or publishing scope.
5. Preserve the existing eight container-scanning reporting fixtures while expanding only approved categories.
