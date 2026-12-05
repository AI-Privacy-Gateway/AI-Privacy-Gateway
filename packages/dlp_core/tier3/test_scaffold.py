"""Tier 3 scaffold contract: configured off, unavailable, and unable to remove spans."""
from __future__ import annotations

import pytest

from dlp_core import DetectionPipeline, DetectorSpec, Span
from dlp_core.detection import Status
from dlp_core.tier3 import Tier3Config, Tier3Judge, build_spec
from dlp_core.tier3.config import DEFAULT_CUES


def test_defaults_are_off_and_inside_the_uncertain_band(monkeypatch):
    for name in ("DLP_TIER3_ENABLED", "DLP_TIER3_MODEL", "DLP_TIER3_CUES"):
        monkeypatch.delenv(name, raising=False)
    cfg = Tier3Config.from_env()
    assert cfg.enabled is False
    assert cfg.model_path is None
    assert (cfg.min_score, cfg.max_score) == (0.3, 0.75)
    assert cfg.cue_sentences == DEFAULT_CUES
    assert cfg.timeout_s > 0 and cfg.file_max_s >= cfg.max_s


def test_from_env_reads_every_setting(monkeypatch):
    monkeypatch.setenv("DLP_TIER3_ENABLED", "yes")
    monkeypatch.setenv("DLP_TIER3_MODEL", "/models/tier3")
    monkeypatch.setenv("DLP_TIER3_TIMEOUT_S", "2.5")
    monkeypatch.setenv("DLP_TIER3_PER_KCHAR_S", "0.1")
    monkeypatch.setenv("DLP_TIER3_MAX_S", "9")
    monkeypatch.setenv("DLP_TIER3_FILE_MAX_S", "45")
    monkeypatch.setenv("DLP_TIER3_MIN_SCORE", "0.35")
    monkeypatch.setenv("DLP_TIER3_MAX_SCORE", "0.7")
    monkeypatch.setenv("DLP_TIER3_CUES", " confidential , unreleased ,, ")
    cfg = Tier3Config.from_env()
    assert cfg.enabled is True
    assert cfg.model_path == "/models/tier3"
    assert (cfg.timeout_s, cfg.per_kchar_s, cfg.max_s, cfg.file_max_s) == (2.5, 0.1, 9.0, 45.0)
    assert (cfg.min_score, cfg.max_score) == (0.35, 0.7)
    assert cfg.cue_sentences == ("confidential", "unreleased")


@pytest.mark.parametrize("kwargs", [
    {"min_score": -0.1},
    {"min_score": 0.8, "max_score": 0.7},
    {"max_score": 1.1},
    {"timeout_s": 0},
    {"max_s": 0},
    {"per_kchar_s": -1},
    {"cue_sentences": ("",)},
])
def test_invalid_config_is_rejected(kwargs):
    with pytest.raises(ValueError):
        Tier3Config(**kwargs)


def test_build_spec_carries_the_tier3_budget():
    cfg = Tier3Config(enabled=True, timeout_s=1.5, per_kchar_s=0.25, max_s=8, file_max_s=40)
    spec = build_spec(cfg)
    assert isinstance(spec.refiner, Tier3Judge)
    assert spec.refiner.name == "tier3"
    assert spec.refiner.available is False
    assert spec.budget(0) == 1.5
    assert spec.budget(4000) == 2.5
    assert spec.budget(1_000_000) == 8
    assert spec.budget(1_000_000, mode="file") == 40


class _Names:
    name = "names"
    labels = frozenset({"PERSON"})

    def scan(self, text):
        start = text.index("Jane")
        return [Span(start, start + 4, "PERSON", 0.6, "names")]


def test_unavailable_stub_keeps_every_span():
    pipe = DetectionPipeline([DetectorSpec(_Names())], refiners=[build_spec(Tier3Config(enabled=True))])
    result = pipe.run("Jane wrote this")
    assert [span.label for span in result.merged] == ["PERSON"]
    assert result.refiner_reports[0].status is Status.UNAVAILABLE
    assert result.refiner_reports[0].suppressed == 0
    assert result.blocked is False
    assert result.degraded is False
