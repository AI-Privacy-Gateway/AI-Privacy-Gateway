"""DLP_TIER2_MODEL points Tier 2 at a pinned local snapshot.

Each case runs in a fresh interpreter: reloading app.pipeline.engine in-process would replace the
shared vault/masker that the API modules already hold and break later tests.
"""
import os
import subprocess
import sys


def _engine_value(expr: str, *, drop: str, **env_overrides) -> str:
    """Evaluate `expr` against `app.pipeline.engine` in a fresh interpreter.

    `drop` is the env var the case must unset first (a value exported in the parent shell would
    otherwise mask the default under test).
    """
    env = {k: v for k, v in os.environ.items() if k != drop}
    env.update(DLP_TIER2_ENABLED="false", DLP_VAULT_PERSIST="false", DLP_WARM_TIER2="false", **env_overrides)
    out = subprocess.run([sys.executable, "-c", f"import app.pipeline.engine as e; print({expr})"],
                         capture_output=True, text=True, env=env, timeout=120)
    assert out.returncode == 0, out.stderr[-500:]
    return out.stdout.strip()


def _model_name(**env_overrides) -> str:
    return _engine_value("e._tier2.config.model_name", drop="DLP_TIER2_MODEL", **env_overrides)


def test_model_env_override():
    assert _model_name(DLP_TIER2_MODEL="/opt/doppel/model") == "/opt/doppel/model"


def test_model_default_when_unset():
    assert _model_name() == "Hager290/gliner2_FT"


def test_file_strict_defaults_to_true_in_production_config():
    """With DLP_FILE_STRICT unset (production), oversized files fail closed instead of being
    silently truncated."""
    assert _engine_value("e.FILE_STRICT_DEFAULT", drop="DLP_FILE_STRICT") == "True"
