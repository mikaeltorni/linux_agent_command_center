"""Regression for titles when the summary provider is rate limited."""

import json
import subprocess
from types import SimpleNamespace

from test_agent_tracker_runtime import load_tracker_module
import tracker_sessions


PROMPT = ("this should not be visible here UNLESS its ratelimited! actually we can "
          "remove it completely because the new codex fork as a timer restart")


def test_launch_uses_placeholder_when_summary_is_throttled(monkeypatch, tmp_path):
    """Keep a failed AI summary from exposing the original prompt in a title.

    Parameters: monkeypatch - isolated launch effects; tmp_path - isolated project.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    tracker = load_tracker_module()
    original_run = subprocess.run
    original_which = tracker.shutil.which
    titles = []
    calls = []
    workers = []
    monkeypatch.setenv("AGENT_COMMAND_CENTER_USE_EXTERNAL_KITTY_DESCRIPTION", "1")
    monkeypatch.setattr(tracker.shutil, "which", lambda name: "/fake/description" if name == "kitty-terminal-description" else original_which(name))
    monkeypatch.setattr(tracker, "resolve_project_root", lambda *args: str(tmp_path))
    monkeypatch.setattr(tracker, "apply_codex_instance_arg", lambda args: None)
    monkeypatch.setattr(tracker, "goal_default_enabled", lambda: False)
    monkeypatch.setattr(tracker, "read_pending_tty_paste", lambda: "")
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda title, **_kw: titles.append(title))
    monkeypatch.setattr(tracker, "subprocess", SimpleNamespace(**{
        **vars(tracker.subprocess),
        "Popen": lambda command, **_kw: workers.append(command),
    }))
    monkeypatch.setattr(tracker, "launch_agent", lambda *args, **kwargs: 0)
    monkeypatch.setattr(tracker, "launch_feature_key", lambda: "regression-session")
    monkeypatch.setattr(tracker.time, "sleep", lambda seconds: None)

    def respond(argv, **kwargs):
        """Simulate the recorded upstream 429 while retaining local Git reads.

        Parameters: argv - subprocess arguments; kwargs - subprocess options.
        Returns: the simulated or actual process result.
        """
        print(f"argv={argv} kwargs={kwargs}")
        if argv[0] == "/fake/description":
            calls.append(argv)
            payload = {"status": "error", "detail": "HTTP 429: Provider returned error", "label": "", "title": PROMPT}
            result = subprocess.CompletedProcess(argv, 0, json.dumps(payload), "")
        else:
            result = original_run(argv, **kwargs)
        print(result)
        return result

    monkeypatch.setattr(tracker.subprocess, "run", respond)
    assert tracker.main(["cx", PROMPT]) == 0
    assert calls == []
    assert titles == ["Task - no worktree"]
    command, = workers
    assert tracker.main(command[1:]) == 0
    assert len(calls) == 2
    assert titles == ["Task - no worktree", "Task - no worktree"]
    assert tracker_sessions.resolve_summary_label(str(tmp_path), "codex", "regression-session", PROMPT, root=tmp_path) == "Task"
    print(None)


def test_late_summary_replaces_placeholder_and_preserves_prompt(monkeypatch, tmp_path):
    """Publish a later successful summary through the normal title rescan.

    Parameters: monkeypatch - isolated desktop operations; tmp_path - isolated registry.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    project = str(tmp_path / "project")
    entry = tracker_sessions.record_session(
        kind="codex", project_path=project, project_name="project", summary="Task",
        tmux_name="acc-regression", session_id="regression", copy_prompt=PROMPT,
        launch_env={"CODEX_AGENT_FEATURE_KEY": "regression-session"}, root=tmp_path,
    )
    cache = tracker_sessions._feature_label_path(tmp_path, project, "regression-session")
    cache.parent.mkdir(parents=True)
    cache.write_text("Remove rate limit indicator\n")
    monkeypatch.setattr(tracker_sessions, "remember_session_monitors", lambda *a, **k: 0)
    titles = []
    tracker_sessions.rescan_live_session_titles(
        root=tmp_path, is_live=lambda name: True, read_title=lambda name: "Task - no worktree",
        write_title=lambda name, title: titles.append(title),
    )
    saved = tracker_sessions.get_session(entry["id"], root=tmp_path)
    assert saved["summary"] == "Remove rate limit indicator"
    assert saved["copy_prompt"] == PROMPT
    assert titles[0].startswith("Remove rate limit indicator - ")
    print(None)
