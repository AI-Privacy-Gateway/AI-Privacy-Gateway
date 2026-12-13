# 07A — Docker Build and Runtime Validation

- **Date:** 2026-12-13
- **Scope:** Docker image build and disposable container runtime smoke validation for existing backend Dockerfiles.
- **Application changes:** none to business logic or feature defaults. The local Dockerfile received a verified CPU-only Torch build fix.
- **Hosted validation:** no GitHub-hosted workflow run was observed.
- **Trivy/Hadolint:** not implemented.

## Container architecture audit

Only two application components are containerized:

| Component | Dockerfile | Build context | Port | Entrypoint | Runtime dependency |
|---|---|---|---:|---|---|
| Local backend | `local-backend/Dockerfile` | repository root | 8765 | `uvicorn app.main:app --host 0.0.0.0 --port 8765` | GLiNER2/Tier 2 optional runtime |
| Cloud backend | `cloud-backend/Dockerfile` | repository root | 8000 | `uvicorn app.main:app --host 0.0.0.0 --port 8000` | PostgreSQL; Alembic migration required |

`infra/docker-compose.yml` contains only the OTel collector, Prometheus and Grafana observability stack. No dashboard, website or extension Dockerfiles exist; none were created.

### Dockerfiles and build context

- Base: `python:3.12-slim`.
- No build arguments.
- Root build context: `docker build -f <backend>/Dockerfile .`.
- `packages/` is copied to `/packages/` and `-e ../packages/dlp_core` installs `dlp-core` editable.
- The local image previously resolved PyPI Torch and attempted to download a large CUDA wheelset. The Dockerfile now installs CPU-only Torch from the repository-used PyTorch CPU index before the remaining requirements.
- The cloud image does not install Torch or model runtimes.
- Neither Dockerfile defines a non-root `USER` or Docker `HEALTHCHECK`.
- Neither Dockerfile exposes build secrets or registry credentials.
- The original `cloud-backend/.dockerignore` does not apply to a repository-root build context. A new root `.dockerignore` excludes caches, virtualenvs, frontend source, docs and disposable database files for both backend builds.

### Runtime configuration

Local smoke:

- `DLP_VAULT_PERSIST=false`
- `DLP_FILE_STRICT=false`
- `DLP_TIER2_ENABLED=false`
- `DLP_WARM_TIER2=false`
- `DLP_OTEL_ENABLED=false`

Cloud smoke:

- synthetic PostgreSQL credentials
- synthetic cloud admin/enroll keys
- optional agents disabled
- database URL uses the PostgreSQL container DNS name, never container-local `localhost`

No real PII, production credentials, external LLM request or pinned-model download was used.

## Build commands

```text
docker buildx build --load --progress=plain --tag doppel-local-ci:validation -f local-backend/Dockerfile .
docker buildx build --load --progress=plain --tag doppel-cloud-ci:validation -f cloud-backend/Dockerfile .
```

CI uses `docker/setup-buildx-action@v3`, `docker/build-push-action@v6`, `load: true`, `push: false`, SHA-local tags and separate GHA cache scopes.

## Build results

| Image | Result | Duration | Size | Base |
|---|---|---:|---:|---|
| `doppel-local-ci:validation` | passed after CPU-only Torch fix | successful correction build: 918 seconds; final no-cache verification: 577 seconds | 2,518,373,597 bytes | `python:3.12-slim` |
| `doppel-cloud-ci:validation` | passed | 148 seconds; cache rerun 82 seconds | 363,836,768 bytes | `python:3.12-slim` |

Docker: `29.10.0`; daemon: `29.10.0`, overlayfs; Buildx: `v0.37.1 0b265a...`.

The initial local build selected PyPI CUDA dependencies and timed out under the 20-minute validation limit. This is the verified Dockerfile-owned dependency/build defect; it was corrected with the CPU Torch index already used by repository CI.

## Runtime smoke results

### Local

- Actual Uvicorn entrypoint remained in use.
- `/health` passed: `status=ok`, `service=pii-gateway-backend`, `version=1.0.0`.
- Tier state: `tier1=ready`, `tier2=disabled`; cloud sync disabled.
- Smoke duration: 3 seconds.
- Container removed successfully.
- Real pinned-model startup was not exercised.

### Cloud

- PostgreSQL 16 container reached `pg_isready` in 3 seconds.
- Container-to-container database DNS passed using the PostgreSQL container name.
- First migration and repeated migration passed.
- Migration head verified: `0004`.
- Actual Uvicorn entrypoint started and `/health` passed: `status=ok`, `service=cloud-control-plane`, `version=1.0.0`.
- Migration duration: 9 seconds; application smoke: 3 seconds.
- Application container, PostgreSQL container and network were removed successfully.

## Failure and cleanup

Container validation fails for build failure, unavailable image, container exit, PostgreSQL/network failure, migration failure, migration-head mismatch, invalid health or bounded-readiness timeout. Cleanup uses `trap` and explicit container/network removal. No blanket `continue-on-error` or fake startup process is used.

## Integration CI

New independent mandatory jobs:

- `local-container`
- `cloud-container`

Preserved:

- `local-integration`
- `cloud-integration`
- PostgreSQL, migration, schema and Uvicorn checks
- integration pytest commands
- Integration CI concurrency and least-privilege permissions
- Fast CI unchanged

The gate now requires all four: `local-integration`, `cloud-integration`, `local-container`, `cloud-container`.

A reusable gate parser and synthetic fixture test cover malformed JSON, non-object needs, missing jobs, skipped, cancelled and failure results.

## Cache

- GHA cache scope: `doppel-local-container`
- GHA cache scope: `doppel-cloud-container`
- Cache: `type=gha,mode=max`
- No push, registry credentials or image publishing.

## Validation

- Docker and Buildx: passed.
- Local image build/runtime/health: passed.
- Cloud image build/runtime/health: passed.
- PostgreSQL 16/migration/head: passed.
- Container cleanup: passed.
- Gate fixtures: success accepted; malformed/missing/skipped/cancelled/failure rejected.
- YAML parsing: passed.
- Actionlint 1.7.12 checksum-verified: passed.
- Blocking Ruff: passed.
- `git diff --check`: passed.

No GitHub-hosted workflow run was observed.

## 07B readiness

Trivy should scan the exact local/cloud image tag loaded in the same container job, before cleanup, rather than rebuilding. Hadolint targets:

- `local-backend/Dockerfile`
- `cloud-backend/Dockerfile`

Trivy and Hadolint are not implemented here.
