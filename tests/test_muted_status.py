"""Read live mute state through the public model-status publisher."""
import json
from pathlib import Path

import pytest
from acc_model_status_bar import publish_model_status, read_model_status_payload


@pytest.mark.parametrize("flag,expected", [("1", True), ("0", False), ("on", True), ("", False), (None, False)])
def test_status_publishes_mute_and_live_changes(tmp_path, monkeypatch, flag, expected):
    """Expose mute independently of provider presence and refresh after a toggle.

    Parameters: tmp_path - isolated state root; monkeypatch - environment fixture; flag - persisted flag or absent file; expected - independently expected mute state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} flag={flag} expected={expected}")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    for name in ("ATTS_STATE_DIR", "ATTS_SILENT", "ACC_SILENT"):
        monkeypatch.delenv(name, raising=False)
    state = tmp_path / "acc"
    state.mkdir()
    if flag is not None:
        (state / "silent").write_text(flag)
    payload = publish_model_status([], [], state_dir=state, harness_rates=[])
    assert payload["announcements_muted"] is expected
    assert read_model_status_payload(state / "model_status_bar.json")["announcements_muted"] is expected
    assert payload["providers"] == []
    assert payload["total_live"] == 0
    (state / "silent").write_text("0" if expected else "1")
    updated = publish_model_status([], [], state_dir=state, harness_rates=[])
    assert updated["announcements_muted"] is (not expected)
    print(None)


@pytest.mark.parametrize("environment,expected", [({"ATTS_SILENT": "1"}, True), ({"ATTS_SILENT": "0", "ACC_SILENT": "1"}, False), ({"ATTS_SILENT": "", "ACC_SILENT": "yes"}, True), ({"ACC_SILENT": "0"}, False)])
def test_status_uses_engine_override_precedence(tmp_path, monkeypatch, environment, expected):
    """Match canonical and legacy engine environment overrides in the indicator.

    Parameters: tmp_path - isolated state; monkeypatch - environment fixture; environment - nonsecret TTS flags; expected - engine-contract mute state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} environment={environment} expected={expected}")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    for name in ("ATTS_STATE_DIR", "ATTS_SILENT", "ACC_SILENT"):
        monkeypatch.delenv(name, raising=False)
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    payload = publish_model_status([], [], state_dir=tmp_path / "acc", harness_rates=[])
    assert payload["announcements_muted"] is expected
    print(None)


def test_status_honors_custom_tts_state_and_legacy_fallback(tmp_path, monkeypatch):
    """Read the same custom settings root and legacy fallback as agent-tts.

    Parameters: tmp_path - isolated home; monkeypatch - environment fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.setenv("HOME", str(tmp_path))
    for name in ("ATTS_SILENT", "ACC_SILENT"):
        monkeypatch.delenv(name, raising=False)
    custom = tmp_path / "engine"
    legacy = tmp_path / ".local/state/codex-agent-tracker"
    custom.mkdir()
    legacy.mkdir(parents=True)
    (legacy / "silent").write_text("1")
    monkeypatch.setenv("ATTS_STATE_DIR", str(custom))
    assert publish_model_status([], [], state_dir=tmp_path / "acc", harness_rates=[])["announcements_muted"] is True
    (custom / "silent").write_text("0")
    assert publish_model_status([], [], state_dir=tmp_path / "acc", harness_rates=[])["announcements_muted"] is False
    print(None)
