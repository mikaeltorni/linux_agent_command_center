"""Shell argument handling at the public tracker launch boundary."""
import pytest

from test_agent_sessions_common import load_tracker_module


@pytest.mark.parametrize("arguments,prompt", [
    ([], ""),
    (["resume", "--model", "private-model"], ""),
    (["--permission-mode", "bypassPermissions", "private prompt", "--id", "private-id"], "private prompt"),
])
def test_wrapped_prompt_selection(monkeypatch, capfd, arguments, prompt):
    """Check prompt selection and privacy before the terminal is created.
    Parameters: monkeypatch - isolated launcher overrides; capfd - native and Python diagnostics;
        arguments - launch arguments; prompt - expected prompt forwarded for copying.
    Returns: None.
    """
    print("monkeypatch=<fixture> capfd=<capture> arguments=<private> prompt=<private>")
    tracker = load_tracker_module()
    monkeypatch.setenv("ACC_SESSIONS", "1")
    monkeypatch.setattr(tracker, "lookup_runtime_session_id", lambda *_: "")
    monkeypatch.setattr(tracker, "resolve_summary_label", lambda *_, **kw: kw["raw_prompt"])
    calls = []
    monkeypatch.setattr(tracker, "wrap_launch_in_tmux", lambda **kw: calls.append(kw) or 0)
    with pytest.raises(SystemExit) as result:
        tracker.exec_agent_command("claude", "/repo", {"ACC_LABEL": "hidden-label"}, ["claude", *arguments])
    assert result.value.code == 0
    assert calls[0]["summary"] == calls[0]["copy_prompt"] == prompt
    diagnostics = capfd.readouterr().err
    assert "hidden-label" not in diagnostics
    assert "private prompt" not in diagnostics
    print(None)


def test_tracker_shell_join():
    """Preserve empty, quoted and Unicode words in tracked command text.
    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    tracker = load_tracker_module()
    assert tracker.shell_join(["/bin/agent", "", "a'b", "á", "x=y"]) == """/bin/agent '' 'a'"'"'b' 'á' x=y"""
    print(None)
