"""Pytest configuration — ensures `app` package is importable from tests.

Disables vault persistence by default so tests don't pollute ~/.pii_gateway_vault.db.
Tests that need persistence explicitly set DLP_VAULT_PERSIST=true in their own setup
or use a temp DLP_VAULT_DB_PATH.
"""
import sys
import os

# Tests must NOT write to the user's real ~/.pii_gateway_vault.db — set this BEFORE
# any app module import so engine.py reads the env var at import time.
os.environ.setdefault("DLP_VAULT_PERSIST", "false")
# The model is not installed in CI; strict file mode (the production default) would reject every file.
os.environ.setdefault("DLP_FILE_STRICT", "false")
# Tier 2 is an optional model runtime: the suite must not download or load the real
# model. If a machine happens to have it cached, GLiNER2 masks names/short tokens in
# fixtures (e.g. "Bob" -> a Faker name), so tests would depend on machine state and CI
# would pull ~1.2 GB. Model-specific tests construct fakes or use a subprocess with the
# flags they need. Set both BEFORE importing app.pipeline.engine (it reads them once).
os.environ.setdefault("DLP_TIER2_ENABLED", "false")
os.environ.setdefault("DLP_WARM_TIER2", "false")

sys.path.insert(0, os.path.dirname(__file__))
