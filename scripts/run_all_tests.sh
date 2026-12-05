#!/usr/bin/env bash
# Run every check in the repo. Safe to re-run; no model downloads (model-dependent tests self-skip).
set -euo pipefail

# local-backend's pytest.ini also collects ../packages/dlp_core, so the shared package's tests
# run exactly once and its `from dlp_core import ...` imports resolve from the editable install.
(cd local-backend && .venv/bin/pytest)
(cd cloud-backend && .venv/bin/pytest)
(cd extension && npm test && npm run lint)
(cd dashboard && npm run typecheck && npm run build)
(cd website && npm run typecheck && npm run lint && npm run build)

echo "All checks passed."
