"""Public checks for the Codex weekly quota floor."""

import pytest

from test_acc_help import _reference, tracker


def test_weekly_floor_configuration(tmp_path, monkeypatch, capsys):
    """Query, persist, override and clear the threshold using ACC commands.

    Parameters: tmp_path - isolated tracker state; monkeypatch - env overrides;
        capsys - captured command output.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} capsys={capsys}")
    monkeypatch.setattr(tracker, "STATE_DIR", tmp_path)
    monkeypatch.setattr(tracker, "SETTINGS_FILE", tmp_path / "settings.json")
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.delenv("ACC_CODEX_WEEKLY_FLOOR_PERCENT", raising=False)
    for argv, status, expected in (
        ([], 0, "off"),
        (["5"], 0, "5%"),
        (["-1"], 2, "between 0 and 100"),
        (["101"], 2, "between 0 and 100"),
        (["nan"], 2, "between 0 and 100"),
        ([], 0, "5%"),
    ):
        args = tracker.parse_args(["cx-weekly-floor", *argv])
        assert args.func(args) == status, argv
        output = capsys.readouterr()
        assert expected in output.out + output.err, argv
    monkeypatch.setenv("ACC_CODEX_WEEKLY_FLOOR_PERCENT", "7.5")
    args = tracker.parse_args(["cx-weekly-floor"])
    assert args.func(args) == 0
    assert "7.5%" in capsys.readouterr().out
    monkeypatch.delenv("ACC_CODEX_WEEKLY_FLOOR_PERCENT")
    args = tracker.parse_args(["cx-weekly-floor", "--clear"])
    assert args.func(args) == 0
    assert "off" in capsys.readouterr().out
    print(None)


@pytest.mark.parametrize("topic", ["cx-weekly-floor", "env"])
def test_weekly_floor_help(topic):
    """Expose the configuration command through the public help topics.

    Parameters: topic - ACC help topic to render.
    Returns: None.
    """
    print(f"topic={topic}")
    text = _reference(topic)
    assert "cx-weekly-floor" in text
    assert "remaining" in text
    print(None)
