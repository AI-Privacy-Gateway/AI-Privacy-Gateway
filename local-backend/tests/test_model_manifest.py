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


def test_manifest_pins_tier2_and_the_f3_face_model():
    raw = _manifest()
    assert raw["schema_version"] == 1
    entries = raw["models"]
    assert [entry["name"] for entry in entries] == ["tier2", "face-yunet"]
    face = entries[1]
    assert face["source"] == "url" and face["used_by"] == "DLP_FACE_MODEL"
    assert re.fullmatch(r"[0-9a-f]{40}", face["revision"])
    for item in face["files"]:
        assert face["revision"] in item["url"]
        assert re.fullmatch(r"[0-9a-f]{64}", item["sha256"])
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


def _url_entry(**overrides) -> dict:
    entry = dict(_manifest()["models"][1])
    entry["files"] = [dict(f) for f in entry["files"]]
    entry.update(overrides)
    return entry


def _write(tmp_path, entry) -> Path:
    bad = tmp_path / "m.json"
    bad.write_text(json.dumps({"schema_version": 1, "models": [entry]}), encoding="utf-8")
    return bad


def test_url_files_must_contain_the_pinned_revision(tmp_path):
    entry = _url_entry()
    entry["files"][0]["url"] = entry["files"][0]["url"].replace(entry["revision"], "main")
    result = _run("--list", manifest=_write(tmp_path, entry))
    assert result.returncode == 2
    assert "must contain the pinned revision" in result.stderr


def test_url_files_need_a_full_sha256(tmp_path):
    entry = _url_entry()
    entry["files"][0]["sha256"] = "abc"
    result = _run("--list", manifest=_write(tmp_path, entry))
    assert result.returncode == 2
    assert "sha256" in result.stderr


def test_files_are_refused_on_huggingface_entries(tmp_path):
    entry = dict(_manifest()["models"][0])
    entry["files"] = _url_entry()["files"]
    result = _run("--list", manifest=_write(tmp_path, entry))
    assert result.returncode == 2
    assert "only allowed for source=url" in result.stderr


def _load_fetch_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location("fetch_model_under_test", REPO / "scripts" / "fetch_model.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module          # dataclasses resolve their module by name
    spec.loader.exec_module(module)
    return module


class _Response:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload

    def read(self, n: int = -1) -> bytes:
        data, self._payload = self._payload[:n], self._payload[n:]
        return data

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_url_download_is_verified_and_a_mismatch_leaves_nothing(tmp_path, capsys):
    import hashlib
    fm = _load_fetch_module()
    payload = b"onnx-bytes"
    good = fm.ModelEntry(name="face-yunet", repo="r", revision="a" * 40, dest="x", source="url",
                         files=(fm.ModelFile("m.onnx", "https://h/" + "a" * 40 + "/m.onnx",
                                             hashlib.sha256(payload).hexdigest()),))
    dest = tmp_path / "good"
    assert fm._download_files(good, dest, opener=lambda url, timeout: _Response(payload)) == 0
    assert (dest / "m.onnx").read_bytes() == payload
    assert fm.verify_entry(good, dest) == []

    bad = fm.ModelEntry(name="face-yunet", repo="r", revision="a" * 40, dest="x", source="url",
                        files=(fm.ModelFile("m.onnx", "https://h/" + "a" * 40 + "/m.onnx", "0" * 64),))
    dest2 = tmp_path / "bad"
    assert fm._download_files(bad, dest2, opener=lambda url, timeout: _Response(payload)) == 3
    assert not any(p.name.endswith(".onnx") for p in dest2.iterdir())
    assert "sha256 mismatch" in capsys.readouterr().err
