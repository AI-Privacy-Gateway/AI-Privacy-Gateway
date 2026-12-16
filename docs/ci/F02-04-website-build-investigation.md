# F02-04 — Website Build Investigation

- **Date:** 2026-12-15
- **Branch:** `fix/ci-website-build-stability`, based on `ci/cd-optimization`
- **Scope:** investigate Fast CI website failures; no application, dependency, workflow, scanner, or gate changes.
- **Result:** hosted failure step is established as `npm run build`; the hosted root cause is **unresolved**. No speculative correction was made.

## Executive Result

Fast CI #15 and #17 both passed website dependency installation, dependency audit, typecheck, and lint, then failed the production-build step. The public Actions job API exposes the failing step and generic exit code 1, but not its command output, error text, stack trace, or runner environment. Logs require sign-in and were not available to this investigation.

The website's tracked inputs and the CI workflow were unchanged from the successful #12/#13 source to the failed #15 and later #17. #16 passed the same build after an unrelated Integration CI hostname-only change. A later Fast CI #18 passed the website on current docs-only head `1f4d359`. Thus no website source change correlates with the failures.

The exact website workflow reproduces a local Turbopack build error in the checked-in Google Font imports. The alternative webpack build succeeds locally. This establishes a local bundler/font-module issue, not that hosted #15/#17 had the same error. The hosted root cause remains unproven; no code or CI remediation is justified on this evidence.

## Workflow and Website Inputs

The website job in [ci.yml](../../.github/workflows/ci.yml) runs in this order:

1. Checkout (`actions/checkout@v7`).
2. Setup Node (`actions/setup-node@v7`, configured `NODE_VERSION: "20"`; npm cache enabled with `website/package-lock.json` as cache dependency path).
3. `npm ci` in `website/`.
4. `python3 ../.github/scripts/dependency_report.py npm-audit --component website --timeout 300` in `website/`.
5. `npm run typecheck`.
6. `npm run lint`.
7. `npm run build`.

The package scripts are `tsc --noEmit`, `eslint .`, and `next build && cp -r .next/static .next/standalone/.next/ && cp -r public .next/standalone/`. The build stops before the copy commands if `next build` fails. Next config enables `output: "standalone"`; TypeScript is strict and has no separate CI compiler configuration.

`package.json` permits Next `^16.1.1`; the committed lockfile resolves Next `16.3.8` and uses lockfile version 3. The lockfile and relevant source/config files have identical Git object IDs at successful source `74d8618` (#12/#13), failed source `f4f73e4` (#15), successful source `e6d7a2f` (#16), failed source `4b2752f` (#17), and current source `1f4d359` (#18). No website files changed between these revisions.

The root layout imports `Inter`, `JetBrains_Mono`, and `Fraunces` from `next/font/google`, which introduces an external Google Fonts dependency during production compilation. No build-time API request was found. `NEXT_PUBLIC_DEMO_URL` is optional and defaults to an empty string; there is no required website build secret or API URL.

The npm audit step invokes npm's advisory service and is blocking on incomplete or invalid scanner results. `setup-node` configures an npm cache keyed from the lockfile. Public job metadata does not expose cache-hit state. The workflow pins Node's major version but not an exact Node patch or npm version; failed-run logs needed to identify the actual resolved versions are unavailable.

## Hosted Evidence

The revisions below are the Actions run `head_sha` values. The test-merge SHA is not present in the public run/job metadata for #15 and #17. F02 records #16's tested merge revision; it is included only for that run.

| Fast CI | Source revision | Website result | Evidence |
|---|---|---|---|
| #12 | `74d861846a2c77c7087d735ee863191ee8cc7312` | Passed | [Run #12](https://github.com/AI-Privacy-Gateway/AI-Privacy-Gateway/actions/runs/49363206498); website job passed in 1m 32s. |
| #13 | `74d861846a2c77c7087d735ee863191ee8cc7312` | Passed | [Run #13](https://github.com/AI-Privacy-Gateway/AI-Privacy-Gateway/actions/runs/49367021574); website job passed in 1m 35s. The overall run failed in Gitleaks and the required gate, not the website. |
| #15 | `f4f73e4f7206675a1f1473fc4627a53c582b8884` | Failed | [Run #15](https://github.com/AI-Privacy-Gateway/AI-Privacy-Gateway/actions/runs/49410997186); [website job](https://github.com/AI-Privacy-Gateway/AI-Privacy-Gateway/actions/runs/49410997186/job/152085935360). |
| #16 | `e6d7a2ff3ba95ad009665cfd04efac0084781695` | Passed | [Run #16](https://github.com/AI-Privacy-Gateway/AI-Privacy-Gateway/actions/runs/49415347520); website job passed in 1m 35s. F02 records test merge `f351be291147af91ee57f6c6afb3ce7664c6b33d`. |
| #17 | `4b2752fa1edc4c797125dc041df7d87d3b7d03c8` | Failed | [Run #17](https://github.com/AI-Privacy-Gateway/AI-Privacy-Gateway/actions/runs/49431198124); [website job](https://github.com/AI-Privacy-Gateway/AI-Privacy-Gateway/actions/runs/49431198124/job/152156496554). |
| #18 | `1f4d359f27e151cea834a5c6d05bcc9006027ad6` | Passed | [Run #18](https://github.com/AI-Privacy-Gateway/AI-Privacy-Gateway/actions/runs/49564906096); website job passed in 1m 36s. This is the current docs-only head. |

### Failed-Step Detail

For both #15 and #17, the Actions Jobs API confirms successful setup, checkout, Node setup, `npm ci`, website dependency audit, typecheck, and lint. `Run npm run build` is the first failed step. The job annotation says `Process completed with exit code 1`; the job and `required-checks` aggregate both failed. No successful build step follows.

GitHub's public run and job pages say **Sign in to view logs**. Raw logs and their log-download endpoints were not accessible. Consequently these facts are unavailable for #15 and #17:

- exact compiler error, stderr/stdout, and stack trace;
- process-level detail below the failed workflow step;
- actual Node.js and npm versions;
- npm cache restore/hit state;
- the synthetic pull-request merge SHA.

The public API does confirm preceding step conclusions and timings. In #15, `npm ci` took 48s, audit 6s, typecheck 3s, lint 2s, and build 7s. In #17, they took 60s, 3s, 3s, 3s, and 9s respectively. These durations do not identify the cause. The `ubuntu-latest` runner image is mutable, so an exact hosted runner image cannot be reconstructed from available metadata.

## Revision Comparison

- The website `package.json`, lockfile, Next config, TypeScript config, layout, and CI workflow are byte-identical across #15, #16, and #17. The same website objects were already present for #12/#13 and remained on #18.
- The only change from #15 source `f4f73e4` to #16 source `e6d7a2f` is in Integration CI's PostgreSQL Docker hostname. It does not change Fast CI, website files, npm dependencies, or environment inputs.
- Changes from #16 to #17 are outside the website surface; website and workflow object IDs remain identical.
- #18 passes on current source `1f4d359` without a website correction. This is positive hosted revalidation of the current website inputs, but does not explain the earlier failures.
- Lockfile installation and website audit passed in both failed hosted runs, so hosted evidence does not support npm installation, lockfile, or audit failure. TypeScript and ESLint also passed in both.

The evidence does not support selecting a hosted root cause among Next.js compilation, external font access, host/runtime differences, memory, or cache behavior. In particular, external-resource failure is not inferred solely from `next/font/google` being present.

## Local Reproduction

The exact workflow order was run from `website/` using the committed lockfile. Node `20.20.2` and npm `10.8.2` were supplied with a temporary `npx` toolchain; the machine's global Node/npm configuration was not changed. The host has Python `3.14.4`; CI sets up Python only for other jobs, not this website job.

| Command | Result | Duration / output |
|---|---|---|
| `npm ci` | Pass | Completed from an isolated npm cache during the full sequence; exact duration was not retained. A subsequent isolated-cache install passed in 179.6s. A separate install against the existing user npm cache passed in 140.1s. These are not controlled cache-hit comparisons. |
| Website npm audit wrapper | Pass once; failed once | Passed in the full sequence. On a later run, exit 2 after 17.9s with `Dependency scan incomplete (website, npm-audit): advisory service or network failure`; the workflow sequence correctly stopped there. |
| `npm run typecheck` | Pass | Exit 0, 5.5s. |
| `npm run lint` | Pass | Exit 0, 10.4s. |
| `npm run build` | Fail, reproducible locally | Exit 1, 14.9s in the first full sequence and 7.5s on repeat. Next `16.3.8` reported 24 Turbopack errors, including `Module not found: Can't resolve '@vercel/turbopack-next/internal/font/google/font'`; the import trace points to generated `next/font/google` modules from `src/app/layout.tsx`. |
| `./node_modules/.bin/next build --webpack` | Pass as a diagnostic only | Exit 0; webpack compiled and completed static generation. It emitted repeated retries while retrieving Google Font resources. This command is not in CI and does not establish what failed on hosted runners. |

The npm audit service failure is a local reproduction limitation, not the hosted website failure: hosted audit passed on #15 and #17. Reproducible local Turbopack failure and successful webpack diagnostic support investigating the Next.js/font integration with the website owner. They do not prove that hosted failures had this error, especially given successful hosted builds on identical website inputs.

## Root Cause and Remediation

**Hosted root cause: unresolved.** Confirmed facts are the failing build step and successful preceding steps. The exact build error is unavailable. The local Turbopack font-module error is confirmed locally, while its relation to the hosted failures remains a hypothesis. Later hosted #18 succeeds without a website change.

**Remediation: none.** No dependency upgrade, lockfile change, fallback bundler, font removal, retry, timeout change, cache change, or suppressed error is justified. The website component owner should assess whether the reproducible local `next/font/google`/Turbopack behavior needs an application correction. CI owners should obtain the sanitized failed-step output before proposing a CI correction.

## Guarantees and Validation

The website job and `required-checks` definitions in [ci.yml](../../.github/workflows/ci.yml) are unchanged. The job remains mandatory and preserves `npm ci`, dependency vulnerability scanning, typechecking, linting, and production build. Scanner execution failures remain blocking, and the aggregate gate continues to require success from every mandatory job. No scanner, job, workflow, gate, or branch-protection behavior was changed.

Validation performed for this documentation-only report:

- Checked workflow order and mandatory website/aggregate job configuration against the current workflow source.
- Compared website and workflow Git object IDs across the recorded source revisions.
- Queried public GitHub run/job metadata for source SHAs, step conclusions, durations, and #18 revalidation.
- Ran the local Node 20 website workflow sequence, a repeated build, npm install observations, and a webpack diagnostic as detailed above.
- `git diff --check` to be run after this report is added.

Actionlint and Ruff were not needed because no workflow or Python CI utility changed. No backend Docker build or unrelated application suite was run.

## Ownership and Hosted Revalidation

- **Website component owner:** review the local Turbopack/Google Font resolution failure with the locked Next.js version; decide whether it represents an application defect and propose any application correction separately. No owner identity is assigned in this repository evidence.
- **CI owner:** for any future failure, provide sanitized output for the complete `Run npm run build` step, including the first error and stack trace; record actual Node/npm versions, runner image metadata, npm cache restore result, and source plus merge SHAs. Do not include secrets or raw vulnerability data.
- **Hosted revalidation:** Fast CI #18 already passed the mandatory website job and `required-checks` on current source `1f4d359`. If a new correction is proposed, run the ordinary PR workflow and retain these same metadata and sanitized step output. Do not treat local webpack success as a substitute for the configured Turbopack build.

## Remaining Limitations

The root cause of #15 and #17 cannot be established without their sanitized failed build logs and exact hosted runtime details. npm audit reached an advisory-service/network failure on one local attempt, and cache-hit behavior could not be proven. The local default build issue is repeatable, but current hosted #18 success means it is not sufficient evidence for a CI or website fix.