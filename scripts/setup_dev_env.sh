#!/usr/bin/env bash
# Create every virtualenv and install every dependency in the repo. Safe to re-run.
set -euo pipefail

for svc in local-backend cloud-backend; do
  echo "Setting up $svc..."
  (cd "$svc" && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt)
done

for web in dashboard extension website; do
  echo "Setting up $web..."
  (cd "$web" && npm install)
done

echo "Done."
echo "  dashboard: copy dashboard/.env.example to dashboard/.env to point at a non-default backend."
echo "  backends:  configuration is via environment variables (see each component's README)."
echo "  tests:     scripts/run_all_tests.sh"
