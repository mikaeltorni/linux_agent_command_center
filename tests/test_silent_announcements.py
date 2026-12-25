"""Check shared mute state at ACC's synchronous and detached speech boundaries."""
from importlib.machinery import SourceFileLoader
import importlib.util
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture
def speech(monkeypatch, tmp_path):
    """Capture delegated speech with conflicting standalone and ACC flags.

    Parameters: monkeypatch - isolated replacements; tmp_path - temporary fixture root.
    Returns: tracker module, engine-call records and ACC state directory.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    home = tmp_path / "home"
    acc = home / ".local/state/codex-agent-tracker"
    standalone = home / ".local/state/agent-tts"
    for root, flag in ((acc, "1"), (standalone, "0")):
        root.mkdir(parents=True)
        (root / "silent").write_text(flag)
    monkeypatch.setenv("HOME", str(home))
    for name in ("ACC_TRACKER_STATE_DIR", "ATTS_STATE_DIR", "ATTS_SILENT", "ACC_SILENT"):
        monkeypatch.delenv(name, raising=False)
    path = Path(__file__).resolve().parents[1] / "scripts/codex-agent-tracker"
    loader = SourceFileLoader("tracker_silent_announcements", str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    tracker = importlib.util.module_from_spec(spec)
    loader.exec_module(tracker)
    monkeypatch.setattr(tracker, "append_log", lambda message: None)
    monkeypatch.setattr(tracker, "agent_tts_available", lambda: True)
    monkeypatch.setattr(tracker, "read_environ", lambda pid: {"TMUX": "agent", "TMUX_PANE": "%3", "PRIVATE_TOKEN": "never-forward"})
    calls = []

    def capture(argv, **kwargs):
        """Observe settings as the standalone speech engine would resolve them.

        Parameters: argv - delegated command; kwargs - subprocess options including environment.
        Returns: successful subprocess-shaped result.
        """
        print(f"argv={argv} kwargs={list(kwargs)}")
        env = kwargs.get("env", os.environ)
        # Engine contract: standalone state precedes the legacy ACC fallback.
        root = Path(env.get("ATTS_STATE_DIR") or env.get("ACC_TRACKER_STATE_DIR") or standalone)
        flag = (root / "silent").read_text().strip()
        calls.append({"argv": argv, "muted": flag == "1", "state_dir": root,
                      "tracker_dir": env.get("ACC_TRACKER_STATE_DIR"),
                      "codex_home": env.get("CODEX_HOME"), "pane": env.get("TMUX_PANE"),
                      "private": env.get("PRIVATE_TOKEN")})
        result = SimpleNamespace(returncode=0)
        print(result)
        return result

    monkeypatch.setattr(tracker.subprocess, "run", capture)
    monkeypatch.setattr(tracker.subprocess, "Popen", capture)
    result = tracker, calls, acc
    print(result)
    return result


@pytest.mark.parametrize("account", [1, 2, 3])
@pytest.mark.parametrize("event", ["start", "finish", "clarify", "warning"])
def test_public_speech_commands_share_mute_state(speech, monkeypatch, account, event):
    """Keep public hook announcements and literal warnings muted across accounts.

    Parameters: speech - isolated tracker and capture; monkeypatch - environment fixture; account - Codex login number; event - speech command case.
    Returns: None.
    """
    print(f"speech={speech} monkeypatch={monkeypatch} account={account} event={event}")
    tracker, calls, acc = speech
    codex_home = str(acc.parent.parent.parent / f".codex-account-{account}")
    monkeypatch.setenv("CODEX_HOME", codex_home)
    if event in ("start", "finish"):
        argv = ["announce", "--event", event, "--project-name", "widget", "--completion-message", "widget done"]
    elif event == "clarify":
        argv = ["clarify", "--project-name", "widget"]
    else:
        argv = ["voice", "--text", "Rate limit warning"]
    args = tracker.parse_args([*argv, "--voice", "af_sky", "--codex-home", codex_home])
    assert args.func(args) == 0
    assert calls[-1]["muted"] is True
    assert calls[-1]["tracker_dir"] == str(acc)
    assert calls[-1]["codex_home"] == codex_home
    assert calls[-1]["state_dir"] == acc
    # An existing background process must observe the live flag after unmute.
    (acc / "silent").write_text("0")
    args = tracker.parse_args(["voice", "--text", "Announcements restored", "--voice", "af_sky", "--codex-home", codex_home])
    assert args.func(args) == 0
    assert calls[-1]["muted"] is False
    print(None)


@pytest.mark.parametrize("event", ["start", "prompt-start", "finish", "rate-limit"])
@pytest.mark.parametrize("terminal_pid", [None, 123])
def test_detached_speech_shares_mute_with_and_without_terminal(speech, event, terminal_pid):
    """Use ACC settings for detached announcements while retaining terminal identity.

    Parameters: speech - isolated tracker and capture; event - asynchronous speech case; terminal_pid - optional tracked terminal process.
    Returns: None.
    """
    print(f"speech={speech} event={event} terminal_pid={terminal_pid}")
    tracker, calls, acc = speech
    if event == "prompt-start":
        tracker.announce_prompt_start_async({"pid": terminal_pid or 0, "kind": "codex", "voice": "af_sky", "project_name": "widget"})
    elif event == "start":
        tracker.announce_start_async("Codex", "af_sky", "/accounts/cx1", "widget")
    elif event == "finish":
        tracker.announce_finish_async("Codex", "af_sky", "/accounts/cx3", "widget", terminal_pid=terminal_pid)
    else:
        tracker.spawn_agent_tts(["voice", "--text", "CX 3, Codex. Project widget has hit its rate limit."], terminal_pid=terminal_pid)
    assert len(calls) == 1
    assert calls[0]["muted"] is True
    assert calls[0]["state_dir"] == acc
    assert calls[0]["tracker_dir"] == str(acc)
    assert calls[0]["private"] is None
    if terminal_pid is not None and event != "start":
        assert calls[0]["pane"] == "%3"
    print(None)


@pytest.mark.parametrize("detached", [False, True])
def test_explicit_engine_state_override_is_preserved(speech, monkeypatch, tmp_path, detached):
    """Keep an explicit speech-engine directory consistent for controls and speech.

    Parameters: speech - isolated tracker and capture; monkeypatch - environment fixture; tmp_path - temporary root; detached - use asynchronous speech.
    Returns: None.
    """
    print(f"speech={speech} monkeypatch={monkeypatch} tmp_path={tmp_path} detached={detached}")
    tracker, calls, acc = speech
    custom = tmp_path / "custom-tts"
    custom.mkdir()
    (custom / "silent").write_text("1")
    monkeypatch.setenv("ATTS_STATE_DIR", str(custom))
    if detached:
        tracker.spawn_agent_tts(["voice", "--text", "warning"])
    else:
        args = tracker.parse_args(["silent", "status"])
        assert args.func(args) == 0
    assert calls[0]["muted"] is True
    assert calls[0]["state_dir"] == custom
    assert calls[0]["tracker_dir"] == str(acc)
    print(None)


@pytest.mark.parametrize("opened_ago, assigned, source, saved, expected", [
    (1, 6, None, None, "6"),
    (1, None, 4, None, "4"),
    (1, None, None, None, None),
    (60, 6, None, None, None),
    (1, 6, None, "open", "6"),
    (1, 6, None, "closed", "6"),
    (1, 6, None, "pending", "4"),
    (1, 6, None, "earlier boot", "4"),
    (60, 6, None, "pending", None),
])
def test_start_speech_names_the_workspace_the_window_moves_to(
        speech, monkeypatch, opened_ago, assigned, source, saved, expected):
    """Name the destination while a new window settles, then trust its live desktop.

    Parameters: speech - isolated tracker and capture; monkeypatch - placement replacements;
        opened_ago - seconds since launch; assigned - project workspace; source - transfer
        source workspace; saved - how the AFK watcher holds the session's position on
        zero-based desktop 3,
        or None; expected - spoken workspace.
    Returns: None.
    """
    print(f"speech={speech} monkeypatch={monkeypatch} opened_ago={opened_ago} assigned={assigned} "
          f"source={source} saved={saved} expected={expected}")
    from datetime import datetime, timedelta, timezone
    import tracker_sessions
    from acc_workspace_placement import ProjectPlacement

    tracker, calls, acc = speech
    opened = (datetime.now(timezone.utc) - timedelta(seconds=opened_ago)).isoformat()
    rows = [
        {"id": "other", "tmux_name": "acc-other", "project_path": "/other", "last_opened_at": opened,
         "launch_env": {"ACC_FEATURE_KEY": "launch-other"}},
        {"id": "mine", "tmux_name": "acc-mine", "project_path": "/widget", "last_opened_at": opened,
         "launch_env": {"ACC_FEATURE_KEY": "launch-mine"}},
    ]
    monkeypatch.setattr(tracker_sessions, "list_sessions", lambda root=None: rows)
    monkeypatch.setattr(
        tracker_sessions, "resolve_project_placement",
        lambda path, launch_env=None: ProjectPlacement(workspace=assigned if path == "/widget" else 9))
    monkeypatch.setattr(tracker_sessions, "_transfer_source_workspace", lambda env: source)
    if saved:
        boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        record = {"key": "tmux:acc-mine", "workspace": 3}
        (acc / "afk-window-positions.json").write_text(json.dumps({
            "boot": "earlier" if saved == "earlier boot" else boot,
            "windows": {"5": record} if saved in ("open", "earlier boot") else {},
            "closed": [record] if saved == "closed" else [],
            "pending": [record] if saved == "pending" else []}))
    tracker.announce_prompt_start_async({
        "pid": 123, "kind": "codex", "voice": "af_sky", "project_name": "widget", "feature_key": "launch-mine"})
    argv = calls[0]["argv"]
    assert (argv[argv.index("--workspace") + 1] if "--workspace" in argv else None) == expected
    print(None)
