"""Contract tests for the feature-flag registry: every capability is off unless explicitly on."""
from __future__ import annotations

import pytest

from dlp_core.features import FEATURE_FLAGS, current_flags, env_flag, feature_enabled


ALL_FLAGS = [
    "DLP_TIER3_ENABLED",
    "DLP_REWRITE_ENABLED",
    "DLP_OCR_ENABLED",
    "DLP_GATEWAY_ENABLED",
    "DLP_OTEL_ENABLED",
    "CLOUD_COPILOT_ENABLED",
    "CLOUD_INSIGHTS_ENABLED",
]


@pytest.mark.contract
def test_every_required_flag_is_registered_and_off_by_default(monkeypatch):
    for name in ALL_FLAGS:
        monkeypatch.delenv(name, raising=False)
        assert name in FEATURE_FLAGS
        assert FEATURE_FLAGS[name] is False
        assert env_flag(name) is False
        assert feature_enabled(name) is False
    assert set(ALL_FLAGS) == set(FEATURE_FLAGS)


@pytest.mark.contract
@pytest.mark.parametrize("value", ["1", "true", "TRUE", "yes", "on", " on "])
def test_truthy_values_enable(monkeypatch, value):
    monkeypatch.setenv("DLP_TIER3_ENABLED", value)
    assert env_flag("DLP_TIER3_ENABLED") is True


@pytest.mark.contract
@pytest.mark.parametrize("value", ["0", "false", "no", "off", "", "tru", "enabled"])
def test_false_or_invalid_values_stay_off(monkeypatch, value):
    monkeypatch.setenv("DLP_TIER3_ENABLED", value)
    assert env_flag("DLP_TIER3_ENABLED") is False


@pytest.mark.contract
def test_unknown_flag_is_a_programming_error():
    with pytest.raises(KeyError, match="unknown feature flag"):
        env_flag("DLP_MAGIC_ENABLED")


@pytest.mark.contract
def test_current_flags_snapshots_every_registered_flag(monkeypatch):
    monkeypatch.setenv("DLP_OCR_ENABLED", "yes")
    flags = current_flags()
    assert set(flags) == set(FEATURE_FLAGS)
    assert flags["DLP_OCR_ENABLED"] is True
    assert flags["DLP_GATEWAY_ENABLED"] is False
