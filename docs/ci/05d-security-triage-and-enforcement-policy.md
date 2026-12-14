# 05D — Consolidated Security Triage and Enforcement Policy

- **Date:** 2026-12-13
- **Evidence:** existing Task 05A–07B scan reports plus the final local Bandit reporter run.
- **Policy state:** reporting only for historical vulnerability/static-analysis findings. No severity threshold or automatic dependency update is enabled.
- **Approval state:** no component-owner remediation or exception approval is recorded in this repository.

## Triage rules

Keep these units separate. A scanner result row is not necessarily a unique advisory, a vulnerable package, or an affected runtime component.

- **Advisory ID:** identifier assigned by an advisory source (CVE, GHSA, PYSEC, or another namespace).
- **Vulnerability record:** one scanner-reported package/advisory match. Aliases may represent the same underlying issue.
- **Vulnerable package:** package and installed version, counted once per component/ecosystem where the source report allows it.
- **Affected component:** the resolved environment or image actually scanned. Do not merge development tools, production packages, and OS packages into one count.
- **Severity/confidence:** retain the scanner's values. `Not supplied` is not `Low`; Bandit confidence is not exploitability evidence.
- **Fix availability:** quote only a version or fix indication present in the recorded evidence. A proposed major upgrade still requires compatibility testing.
- **Owner approval:** all entries below are pending owner review unless marked otherwise. No waiver is implied by report-only CI.

## Consolidated register

| Source / finding | Advisory IDs or rule | Records and affected package(s) | Component / severity / confidence | Fix evidence | Owner / approval |
|---|---|---|---|---|---|
| Gitleaks configured history | Built-in rules: `generic-api-key`, `jwt`, `private-key`, `github-pat`, `gcp-api-key`, `stripe-access-token` | Historical Task 05A scan: 77 findings over 90 scanned commits; reviewed groups were synthetic fixtures, public identifier material, or lexical matches. F02-01 reproduced four PR #3 detections: two public release-checksum matches and two synthetic-merge duplicates, resolved by exact historical exceptions and wording correction. F02-02 reproduced one PR #6 synthetic-merge match on the previously reviewed FastAPI package-description comment; the testing target lacks that requirements file, while development already contains it. The comment was reworded without changing dependencies. | F02-01 checksum evidence was verified against official release metadata. F02-02 finding is a non-sensitive package-description false positive; no credential exposure is indicated. Historical Task 05A counts are not current-run counts. | Preserve full-history and merge-diff scanning. Existing exact commit/path/rule exceptions remain unchanged; the current merge duplicate is removed at source rather than suppressed by an unstable merge-SHA exception. Unknown findings remain blockers; revoke/rotate if a real credential is found. | Both F02 findings have verified non-sensitive classifications. No unresolved finding was approved. Hosted revalidation of PR #6 remains pending. |
| Python local environment | pip-audit; 37 vulnerability records, 3 vulnerable package records | `filelock==4.2.4` (30 advisory records); `orjson==3.13.0` (4 records); `setuptools==78.1.0` (3 records). Advisory aliases are not deduplicated here. | Local backend/model dependency resolution. pip-audit evidence supplied no severity or confidence ratings. | `filelock`: 4.3.0 candidate, with one record also listing 4.2.12. `orjson`: no fix supplied. `setuptools`: records list 78.1.1, 83.0.0, or 84.1.0. Compatibility and the affected dependency edge need owner confirmation. | Local backend/dependency owners pending; no upgrade or exception approved. |
| Dashboard npm audit | Advisory IDs were not retained per package in the prior summary; do not infer them from package counts. | 5 npm package records: `react-router-dom`, `react-router`, `vite`, `source-map-js`, `esbuild`. | Dashboard; 3 High and 2 Moderate package records. `react-router-dom` is direct production; `vite`, `source-map-js`, and `esbuild` are development/build dependencies; `react-router` is transitive. | npm offered `vite` 8.4.2 (major); `react-router` fixes include 7.18.3+, npm offered 7.18.7 (major); `source-map-js` 1.2.2. Router package findings include route/SSR-specific context. | Dashboard owner approval pending. No version change approved. |
| Website npm audit — Critical | `cross-spawn`: known ID `GHSA-ghv9-86vm-4v8m` plus additional IDs not enumerated in the retained report. Next advisory IDs not retained. | 2 Critical package records: `next@16.3.8` (direct production, multiple advisories) and `cross-spawn@7.0.6` (transitive). | Website; 2 Critical package records. Next advisories include reported RCE, DoS, and cache/disclosure scenarios, but no application reachability is asserted. | `cross-spawn` affected range includes `<7.1.1`; npm reported a fix. Next npm audit marked a fix available but the exact fixed version was not retained. | Website owner and security review are pending; highest-priority owner triage. No remediation/waiver approved. |
| Website npm audit — High/Moderate | Individual advisory IDs not retained in the previous summary. | `zod@4.6.5` (High); `minimatch@3.1.5` and `@typescript-eslint/*` / `typescript-eslint@8.71.0` (Moderate package records). | Website; one High and seven Moderate package records overall, including the two Critical records above. The seven Moderate records are package records, not necessarily seven distinct advisories. | `zod` fix >=4.6.6; `minimatch` reported fixes >=11.0.1 and 11.0.8 for separate advisories. npm marked fixes for TypeScript ESLint records but the exact versions were not retained. | Website owner approval pending. |
| Trivy local image | 155 unique advisory IDs across 289 vulnerability records; aliases are scanner-feed specific. | 51 unique affected package tuples. Debian OS: 248 records (58 fixed, 190 without a fix in the scan). Python: 41 records, all with a fixed version in the scan. Overall 99 records had fixes. | `doppel-local-ci` image scanned by ID `sha256:e816b840acfa0ea4a10a9d4fbc22a799a699df20a28cda99934984a3a78776d5`; 0 Critical, 59 High, 98 Medium, 116 Low, 16 Unknown. Severity-by-fix cross-tab was not retained. | Known High examples: `jaraco.context==5.3.0`, CVE-2026-23949, fix 6.1.0; `wheel==0.45.1`, CVE-2026-24049, fix 0.46.2. Trivy also reported `filelock` and `setuptools`; do not combine Trivy and pip-audit counts. | Local backend/platform/security owners pending. Re-scan the exact candidate image before approving fixes. |
| Trivy cloud image | 120 unique advisory IDs across 254 vulnerability records. | 47 unique affected package tuples. Debian OS: 248 records (58 fixed, 190 without a fix in the scan). Python: 6 records, all with a fixed version in the scan. Overall 64 records had fixes. | `doppel-cloud-ci` image scanned by ID `sha256:7b7ee284045479182587bc0b3da921e199867049594bc766aad97695d29925a4`; 0 Critical, 56 High, 92 Medium, 90 Low, 16 Unknown. Severity-by-fix cross-tab was not retained. | `pip==25.0.1` had six Medium/Low records with candidate fixes from 25.3 through 26.2.0. The Debian high records need current package-level report review to identify individual fixes. | Cloud backend/platform/security owners pending. |
| Bandit cloud-sync URL handling | Rule `B310`; not a vulnerability advisory ID. | One finding for `urllib.request.urlopen` in local cloud sync. | Local backend; Medium severity, High confidence under Bandit. This is a static rule result, not proof of SSRF or exploitability. | No direct fixed version. Review URL source, redirects, DNS/private-network policy, and TLS boundary. | Local backend/network owner and security approval pending. |
| Bandit XML report parser | Rules `B314` and `B405`; not advisory IDs. | Two findings on `xml.etree.ElementTree` use in `.github/scripts/external_test_report.py`. | CI tooling / future external-result verifier; B314 Medium/High confidence and B405 Low/High confidence. The external test workflow is not active; no exploitation claim is made. | Bandit recommends a hardened XML parser such as `defusedxml`. Decide and test the parser before external report input is enabled. | CI tooling owner approval required before activation. |
| Bandit evaluation digest | Rule `B324`; not an advisory ID. | One finding on SHA-1 used as an evaluation candidate deduplication key. | dlp_core evaluation; High severity, High confidence by Bandit. Existing source review says it is not used for authentication or integrity. | Keep non-security use explicit; if retained, consider `usedforsecurity=False` in a separately reviewed change. | Evaluation owner review pending; do not use as a security identifier. |
| Bandit baseline remainder | Rules include `B101`, `B105`, `B110`, `B311`, `B404`, `B603`, `B607`, `B608`, and others. | Historical Task 05C: 1,323 findings / 180 files. Final audit run: 1,330 findings / 186 files. Most are test assertions; the added report scripts explain the expanded CI-tooling scope. | Final run: 1 High, 5 Medium, 1,324 Low; confidence: 1,312 High, 16 Medium, 2 Low. Severity/confidence are tool classifications only. | No blanket suppression or automatic fix. Existing contextual notes remain in [05c-static-security-analysis.md](05c-static-security-analysis.md). | Component owners review findings by reachable source and component; no new exception approved. |
| Hadolint | Rule `DL3013`; no vulnerability advisory ID. | One Dockerfile lint warning: unpinned direct `torch` install in `local-backend/Dockerfile`. | Local container build; Hadolint warning, not a vulnerability record. | Use an exact/constraints-pinned Torch only after CPU/GPU and model compatibility approval. | Local backend/platform owner pending. |

### Zero-finding evidence

- Gitleaks' final configured history scan had 0 residual findings after narrow exact-commit/path exceptions. Its working-tree baseline had 9 reviewed synthetic/public/lexical matches, not 9 confirmed credentials.
- pip-audit reported no findings in the optimized cloud environment or CI tooling environment in Task 05B.
- npm audit reported 0 findings for the extension lockfile in Task 05B.
- Hadolint reported no finding for `cloud-backend/Dockerfile`.
- Trivy reported no Critical records for either scanned image. This is a historical point-in-time result, not a current clean bill of health.

## Prioritization

1. Website Critical `next` and `cross-spawn` records: component owner to refresh advisory IDs/fixes, assess the deployed Next features and actual dependency reachability, and select compatible updates.
2. Dashboard High records: review `vite`, `react-router`, and `source-map-js`; distinguish dev-server/build exposure from production runtime before approving major upgrades.
3. B310 cloud-sync review: evaluate redirects, URL canonicalization, DNS rebinding/private destinations, and TLS policy. No SSRF claim is made without evidence.
4. High Trivy findings with available fixes: review `jaraco.context` and `wheel` immediately; retrieve current package/advisory-level output for other High fixed rows before batching upgrades.
5. Container root execution and write permissions: design a non-root runtime and validate vault/cache/temp ownership before changing images.
6. Python dependency reproducibility: choose a compatibility-tested lock or constraints export for service environments; keep local and cloud dependency scopes separate.
7. Unpinned PyTorch: pin a compatible CPU wheel for CI and separately determine whether the local image is expected to support CUDA deployments.

All recommendations require component-owner review. No exploitability, deployed reachability, or remediation approval is inferred from package presence alone.

## Proposed future enforcement

These are proposals only. They are **not enabled** by this audit.

- Keep scanner installation, execution, timeout, malformed-output, advisory-service, database, and result-classification failures blocking. Do not let a report-only vulnerability policy mask an incomplete scan.
- After owners approve a dated baseline, fail on newly introduced confirmed Critical/High findings in production runtime dependencies and container images, with scope rules for production versus development/build-only dependencies.
- For Bandit, consider only new High-severity/high-confidence results after source reachability review; retain explicit evidence-based treatment for test assertions and evaluation helpers.
- Keep known historical findings report-only until each component's baseline is reviewed. Do not enable a blanket severity threshold in the current workflow.
- Require exceptions to name the owner, component, package/rule and advisory ID, affected version, rationale/evidence, mitigation, approval, review date, and expiry. Exceptions must be narrow, time-bounded, and re-evaluated when fixes or exposure change.
- Do not use wildcard package/rule suppressions, unbounded historical allowlists, or automatic upgrades as a substitute for review.

## Evidence limitations

The npm, pip-audit, Gitleaks, and Trivy counts are point-in-time from prior reports and advisory feeds. Individual npm IDs and some Trivy severity-by-fix combinations were not retained in those reports; this register marks them as unavailable rather than reconstructing them. Refresh scanner output and review package-level records before remediation or enforcement decisions. No hosted run, production inventory, exploitability test, or external test repository was used.
