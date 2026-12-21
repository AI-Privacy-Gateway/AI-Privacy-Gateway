"""The cloud control plane must be able to import the shared policy module without a model runtime.

`dlp-core` keeps Tier 2 (torch/transformers/gliner2) in an optional extra. A cloud-only install
must not need any of it: simulation and policy previews import `dlp_core.policy`, which is pure
Python. This test runs in a subprocess so an accidental top-level `import torch` anywhere on the
import path fails loudly instead of being hidden by the local virtualenv.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

_CLOUD_REQUIREMENTS = Path(__file__).resolve().parents[1] / "requirements.txt"


@pytest.mark.contract
def test_cloud_requirements_do_not_install_a_model_runtime():
    # Ignore comments: the file may explain that no model runtime is installed.
    requirements = [
        line.strip().lower()
        for line in _CLOUD_REQUIREMENTS.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    for heavy in ("torch", "gliner2", "transformers", "sentence-transformers"):
        assert not any(heavy in line for line in requirements), (
            f"{heavy} must stay out of cloud-backend/requirements.txt"
        )


@pytest.mark.contract
def test_policy_imports_without_torch(tmp_path):
    code = """
import importlib.abc
import sys

class BlockTorch(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == "torch" or fullname.startswith("torch."):
            raise ImportError("torch is intentionally blocked in this test")
        return None

sys.meta_path.insert(0, BlockTorch())

from dlp_core.policy import Action, ROUTING_TABLE, route_label

assert route_label("EMAIL").action is Action.FAKER
assert route_label("UNKNOWN_LABEL").action is Action.REDACT
assert "EMAIL" in ROUTING_TABLE
assert "torch" not in sys.modules
print("ok")
"""
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME")}
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "ok"
