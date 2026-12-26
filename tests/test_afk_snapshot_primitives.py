"""Direct public checks for AFK snapshot parsing and formatting primitives."""

import json

import acc_afk_snapshot as snapshot


def test_read_snapshot_defaults_missing_and_malformed_documents(tmp_path):
    """Return objects only for valid JSON documents and empty objects otherwise.

    Parameters: tmp_path - isolated snapshot directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    path = tmp_path / "snapshot.json"
    assert snapshot.read_snapshot(path) == {}
    path.write_text("[]", encoding="utf-8")
    assert snapshot.read_snapshot(path) == {}
    path.write_text("not json", encoding="utf-8")
    assert snapshot.read_snapshot(path) == {}
    path.write_text(json.dumps({"entries": [1]}), encoding="utf-8")
    assert snapshot.read_snapshot(path) == {"entries": [1]}
    print(None)


def test_delay_validation_and_muted_timeout(tmp_path, monkeypatch):
    """Accept positive integer delays and apply a distinct muted override only when muted.

    Parameters: tmp_path - isolated settings; monkeypatch - audio and environment fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    assert snapshot.idle_delay_or(True, 300) == 300
    assert snapshot.idle_delay_or(0, 300) == 300
    assert snapshot.idle_delay_or(10, 300) == 10
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"afk_timeout_seconds": 100, "afk_muted_timeout_seconds": 200}), encoding="utf-8")
    monkeypatch.setattr(snapshot, "default_audio_sink_muted", lambda: True)
    assert snapshot.read_afk_timeout(path) == 200
    monkeypatch.setattr(snapshot, "default_audio_sink_muted", lambda: False)
    assert snapshot.read_afk_timeout(path) == 100
    print(None)


def test_geometry_numbers_and_unicode_clipping():
    """Center valid geometry and normalize finite numbers and single-line card text.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    assert snapshot.inset_geometry("1920x1080+10-20") == ("1728x972+106+34", (1728, 972))
    assert snapshot.inset_geometry("invalid") == (None, None)
    assert snapshot.finite_number(2) == 2.0
    assert snapshot.finite_number(True) is None
    assert snapshot.finite_number(float("inf")) is None
    assert snapshot.clip_card_text("  Alpha\n beta  ", 9) == "Alpha be…"
    assert snapshot.clip_card_text("abcdef🙂", 4) == "abc…"
    print(None)
