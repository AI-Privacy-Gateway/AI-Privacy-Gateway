"""The model manifest is the only pin list; every entry must be a full commit SHA."""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
MANIFEST = REPO / "scripts" / "models.json"


def _manifest() -> dict:
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def _run(*args: str, manifest: Path | None = None) -> subprocess.CompletedProcess:
    cmd = [sys.executable, "scripts/fetch_model.py", *args]
    if manifest is not None:
        cmd += ["--manifest", str(manifest)]
    return subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, timeout=60)


def test_manifest_has_the_tier2_pin_only():
    raw = _manifest()
    assert raw["schema_version"] == 1
    entries = raw["models"]
    assert [entry["name"] for entry in entries] == ["tier2"]
    entry = entries[0]
    assert entry["repo"] == "Hager290/gliner2_FT"
    assert re.fullmatch(r"[0-9a-f]{40}", entry["revision"])
    assert entry["dest"] == "local-backend/models/gliner2-pii"
    assert entry["used_by"] == "DLP_TIER2_MODEL"
    assert entry["license"] == "apache-2.0"


def test_list_validates_and_prints_without_downloading():
    result = _run("--list")
    assert result.returncode == 0, result.stderr
    assert "tier2:" in result.stdout
    assert "Hager290/gliner2_FT@" in result.stdout


def test_short_revision_is_refused(tmp_path):
    raw = _manifest()
    raw["models"][0]["revision"] = "deadbeef"
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(raw), encoding="utf-8")
    result = _run("--list", manifest=bad)
    assert result.returncode == 2
    assert "40-character commit sha" in result.stderr


def test_destination_cannot_escape_the_repository(tmp_path):
    raw = _manifest()
    raw["models"][0]["dest"] = "../outside"
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(raw), encoding="utf-8")
    result = _run("--list", manifest=bad)
    assert result.returncode == 2
    assert "relative path inside the repository" in result.stderr


def test_unknown_name_is_an_error():
    result = _run("--name", "does-not-exist")
    assert result.returncode == 2
    assert "no manifest entry" in result.stderr


def test_legacy_revision_still_requires_a_full_sha():
    result = _run("--revision", "main")
    assert result.returncode == 2
    assert "40-character commit sha" in result.stderr


def test_revision_and_manifest_selection_cannot_be_mixed():
    result = _run("--revision", "a" * 40, "--all")
    assert result.returncode == 2
    assert "cannot be combined" in result.stderr
