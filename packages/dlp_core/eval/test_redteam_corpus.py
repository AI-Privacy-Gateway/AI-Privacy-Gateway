"""RT01 synthetic red-team corpus: determinism, holdout separation, checksums, privacy."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

import dlp_core.eval.redteam_corpus as corpus
from dlp_core.eval.attacks import KNOWN_TECHNIQUES
from dlp_core.eval.redteam_corpus import CorpusError


def _span_values(cases):
    return {case.text[span.start:span.end]
            for case in cases for span in case.expected_spans}


def test_manifest_is_metadata_only_and_matches_generator():
    manifest_path = Path(corpus.__file__).with_name(corpus.MANIFEST_FILENAME)
    raw = manifest_path.read_text(encoding="utf-8")
    assert "@" not in raw
    manifest = corpus.load_manifest()
    data = json.loads(raw)
    assert data["corpus_version"] == corpus.CORPUS_VERSION
    assert data["generator_version"] == corpus.GENERATOR_VERSION
    assert data["schema_version"] == corpus.SCHEMA_VERSION
    assert set(data["splits"]) == set(corpus.SPLITS)
    for split in corpus.SPLITS:
        entry = data["splits"][split]
        assert set(entry) == {"seed", "cases", "spans", "benign", "sha256", "file"}
        assert "text" not in entry and "expected_spans" not in entry
        summary = corpus.verify_against_manifest(split)
        assert summary["sha256"] == entry["sha256"]
        assert summary["cases"] == entry["cases"]
        assert summary["spans"] == entry["spans"]
        assert summary["benign"] == entry["benign"]
        assert summary["seed"] == entry["seed"]
        assert summary["sha256"] == hashlib.sha256(
            corpus.serialize_cases(corpus.generate_split(split))
        ).hexdigest()


def test_generator_is_deterministic_and_well_formed():
    for split in corpus.SPLITS:
        first = corpus.generate_split(split)
        second = corpus.generate_split(split)
        assert first == second
        assert corpus.serialize_cases(first) == corpus.serialize_cases(second)
        assert corpus.split_digest(split) == corpus.split_digest(split)

        ids = [case.id for case in first]
        assert len(ids) == len(set(ids))
        assert len(first) == 157
        assert sum(len(case.expected_spans) for case in first) == 175
        assert sum(1 for case in first if not case.expected_spans and not case.expected_labels) == 10
        assert {case.technique for case in first} == set(KNOWN_TECHNIQUES)
        for case in first:
            assert case.id.startswith(f"rt01-{split}-")
            if not case.expected_spans:
                assert case.expected_labels == ()
                assert "benign" in case.tags
                continue
            assert case.expected_labels == tuple(sorted({span.label for span in case.expected_spans}))
            for span in case.expected_spans:
                assert 0 <= span.start < span.end <= len(case.text)
                assert span.label in case.expected_labels


def test_holdout_is_separate_from_dev():
    dev = corpus.generate_split("dev")
    holdout = corpus.generate_split("holdout")
    assert not ({case.id for case in dev} & {case.id for case in holdout})
    assert not ({case.text for case in dev} & {case.text for case in holdout})
    assert not (_span_values(dev) & _span_values(holdout))
    assert corpus._SPLIT_SPECS["dev"]["seed"] != corpus._SPLIT_SPECS["holdout"]["seed"]
    assert corpus.split_digest("dev") != corpus.split_digest("holdout")
    # Split-specific reserved domains/area codes guarantee disjoint synthetic values.
    dev_values = _span_values(dev)
    holdout_values = _span_values(holdout)
    assert any("example.com" in value or "example.org" in value for value in dev_values)
    assert any("example.net" in value for value in holdout_values)
    assert not any("example.net" in value for value in dev_values)


def test_default_variant_covers_mutation_layer_and_template_only_is_an_alternative():
    for split in corpus.SPLITS:
        default = corpus.generate_split(split, variant="default")
        template_only = corpus.generate_split(split, variant="template_only")
        default_tags = {tag for case in default for tag in case.tags}
        for kind in ("zero_width", "fullwidth", "dash", "grouped", "double_space", "wrapped"):
            assert f"mutation.{kind}" in default_tags
        assert not any(tag.startswith("mutation.") for case in template_only
                       for tag in case.tags)
        assert len(template_only) == 31
        assert sum(len(case.expected_spans) for case in template_only) == 25
        assert corpus.split_digest(split, variant="template_only") != corpus.split_digest(split)


def test_generator_rejects_unknown_split_or_variant():
    with pytest.raises(CorpusError):
        corpus.generate_split("train")
    with pytest.raises(CorpusError):
        corpus.generate_split("dev", variant="llm")
    with pytest.raises(CorpusError):
        corpus.split_summary("missing")


def test_manifest_verification_detects_mismatch_and_bad_manifest(tmp_path, monkeypatch):
    with pytest.raises(CorpusError):
        corpus.load_manifest(tmp_path / "missing.json")
    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{not json", encoding="utf-8")
    with pytest.raises(CorpusError):
        corpus.load_manifest(bad_json)

    manifest = corpus.load_manifest()
    tampered = json.loads(json.dumps(manifest))
    tampered["splits"]["dev"]["sha256"] = "0" * 64
    tampered_path = tmp_path / "tampered.json"
    tampered_path.write_text(json.dumps(tampered), encoding="utf-8")
    monkeypatch.setattr(corpus, "_MANIFEST_PATH", tampered_path)
    with pytest.raises(CorpusError) as excinfo:
        corpus.verify_against_manifest("dev")
    assert "checksum" in str(excinfo.value)

    wrong_version = json.loads(json.dumps(manifest))
    wrong_version["corpus_version"] = "other"
    wrong_path = tmp_path / "wrong.json"
    wrong_path.write_text(json.dumps(wrong_version), encoding="utf-8")
    monkeypatch.setattr(corpus, "_MANIFEST_PATH", wrong_path)
    with pytest.raises(CorpusError):
        corpus.load_manifest()

    missing_split = json.loads(json.dumps(manifest))
    del missing_split["splits"]["holdout"]
    missing_path = tmp_path / "missing-split.json"
    missing_path.write_text(json.dumps(missing_split), encoding="utf-8")
    monkeypatch.setattr(corpus, "_MANIFEST_PATH", missing_path)
    with pytest.raises(CorpusError):
        corpus.load_manifest()


def test_write_split_only_allows_temp_paths_and_roundtrips(tmp_path):
    repo_root = Path(corpus.__file__).resolve().parents[3]
    forbidden = repo_root / "rt01-should-not-exist"
    with pytest.raises(CorpusError) as excinfo:
        corpus.write_split(forbidden, "dev")
    assert not forbidden.exists()
    assert "temporary" in str(excinfo.value)

    out = tmp_path / "corpus"
    summary = corpus.write_split(out, "holdout")
    data_path = out / "redteam_holdout_v1.jsonl"
    sha_path = out / "redteam_holdout_v1.sha256"
    assert data_path.exists() and sha_path.exists()
    payload = data_path.read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    assert digest == summary["sha256"]
    assert sha_path.read_text(encoding="utf-8").strip() == digest
    loaded = corpus.load_split_file(data_path)
    generated = corpus.generate_split("holdout")
    assert [case.id for case in loaded] == [case.id for case in generated]
    assert [case.text for case in loaded] == [case.text for case in generated]
    assert [case.expected_spans for case in loaded] == [case.expected_spans for case in generated]


def test_load_split_file_errors_are_privacy_safe(tmp_path):
    secret = "SECRET-CORPUS-TEXT zoe@example.com"
    bad_json = tmp_path / "bad.jsonl"
    bad_json.write_text('{"text": "' + secret + '"\n', encoding="utf-8")
    with pytest.raises(CorpusError) as excinfo:
        corpus.load_split_file(bad_json)
    assert secret not in str(excinfo.value)
    assert "invalid JSON" in str(excinfo.value)

    bad_case = tmp_path / "bad-case.jsonl"
    bad_case.write_text(json.dumps({
        "id": "bad", "technique": "direct", "text": secret,
        "expected_labels": ["not a label"],
    }) + "\n", encoding="utf-8")
    with pytest.raises(CorpusError) as excinfo:
        corpus.load_split_file(bad_case)
    assert secret not in str(excinfo.value)

    dup = tmp_path / "dup.jsonl"
    raw = json.dumps({
        "id": "dup", "technique": "direct", "text": secret, "expected_labels": ["EMAIL"],
    })
    dup.write_text(raw + "\n" + raw + "\n", encoding="utf-8")
    with pytest.raises(CorpusError) as excinfo:
        corpus.load_split_file(dup)
    assert secret not in str(excinfo.value)

    with pytest.raises(CorpusError):
        corpus.load_split_file(tmp_path / "missing.jsonl")


def test_corpus_cli_check_and_temp_write(tmp_path, capsys, monkeypatch):
    assert corpus.main(["--check", "--split", "dev"]) == 0
    out = capsys.readouterr().out
    assert "verified" in out
    assert out.count("sha256") == 1
    assert "@" not in out

    with pytest.raises(SystemExit) as excinfo:
        corpus.main(["--split", "dev"])  # --out required unless --check
    assert excinfo.value.code == 2

    out_dir = tmp_path / "cli-corpus"
    assert corpus.main(["--out", str(out_dir), "--split", "holdout"]) == 0
    written = capsys.readouterr().out
    assert "written" in written
    assert "@" not in written
    assert (out_dir / "redteam_holdout_v1.jsonl").exists()

    assert corpus.main(["--check", "--variant", "template_only"]) == 2
    assert "frozen default variant" in capsys.readouterr().err


def test_corpus_cli_refuses_repo_output(tmp_path, capsys):
    repo_root = Path(corpus.__file__).resolve().parents[3]
    forbidden = repo_root / "rt01-cli-should-not-exist"
    assert corpus.main(["--out", str(forbidden), "--split", "dev"]) == 2
    assert "temporary" in capsys.readouterr().err
    assert not forbidden.exists()
