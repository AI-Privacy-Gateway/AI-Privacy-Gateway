"""Flag-off is a no-op; flag-on adds a safe, unavailable refiner and keeps every span."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]

CODE = r"""
import json
from app.pipeline import engine

result = engine.detect("mail jane@example.com")
print(json.dumps({
    "refiners": len(engine._pipeline._refiners),
    "names": [spec.refiner.name for spec in engine._pipeline._refiners],
    "statuses": [report.status.value for report in result.refiner_reports],
    "labels": sorted({span.label for span in result.merged}),
    "blocked": result.blocked,
    "safe_spans": len(result.merged) > 0,
}))
"""


def _run(flag: str) -> dict:
    env = os.environ.copy()
    env.update({
        "DLP_VAULT_PERSIST": "false",
        "DLP_TIER2_ENABLED": "false",
        "DLP_WARM_TIER2": "false",
        "DLP_TIER3_ENABLED": flag,
    })
    env.pop("CLOUD_URL", None)
    proc = subprocess.run([sys.executable, "-c", CODE], cwd=BACKEND, env=env,
                          capture_output=True, text=True, timeout=90)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_tier3_flag_off_adds_no_refiner():
    out = _run("0")
    assert out["refiners"] == 0
    assert out["statuses"] == []
    assert "EMAIL" in out["labels"]


def test_tier3_flag_on_is_available_but_never_removes_a_span():
    out = _run("1")
    assert out["refiners"] == 1
    assert out["names"] == ["tier3"]
    assert out["statuses"] == ["unavailable"]
    assert "EMAIL" in out["labels"]
    assert out["blocked"] is False
    assert out["safe_spans"] is True
