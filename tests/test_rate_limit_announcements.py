"""Public watch-command checks for once-per-episode rate-limit speech."""
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from importlib.machinery import SourceFileLoader
import importlib.util
import json
from pathlib import Path

import pytest
import agent_status_publisher as publisher

NOW = datetime(2026, 10, 8, 12, tzinfo=timezone.utc)


@pytest.fixture
def watch(monkeypatch, tmp_path):
    """Build an isolated public watch runner with real status classification.

    Parameters: monkeypatch - replacement fixture; tmp_path - fresh state root.
    Returns: tracker, mutable test context, and public-command runner.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    path = Path(__file__).resolve().parents[1] / "scripts/codex-agent-tracker"
    loader = SourceFileLoader("tracker_rate_tts", str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    tracker = importlib.util.module_from_spec(spec)
    loader.exec_module(tracker)
    context = {"state": {"agents": {}}, "rows": [], "panes": {}, "status": {},
               "activity": {}, "speech": [], "now": NOW, "snapshot": None}
    monkeypatch.setattr(tracker, "locked_state", lambda: nullcontext(context["state"]))
    for name in ("clean_stale_agents", "scan_live_agents", "watch_session_logs_once",
                 "stop_rate_limited_turns", "process_pending_qwen_interrupts", "_maybe_rescan_live_titles"):
        monkeypatch.setattr(tracker, name, lambda *args: 0)
    monkeypatch.setattr(tracker, "list_sessions", lambda: context["rows"])
    monkeypatch.setattr(tracker, "update_stopped_agents_from_panes", lambda *args, **kwargs: 0)
    monkeypatch.setattr(tracker, "agent_tts_available", lambda: True)
    monkeypatch.setattr(tracker, "spawn_agent_tts", lambda args, **kwargs: context["speech"].append((args, kwargs)))
    monkeypatch.setattr(tracker, "now", lambda: context["now"].isoformat())
    monkeypatch.setattr(tracker.time, "time", lambda: context["now"].timestamp())

    def tick(state, rows):
        """Publish the real lifecycle result without desktop or network effects.

        Parameters: state - tracker state; rows - registry sessions.
        Returns: published snapshot.
        """
        print(f"state={state} rows={rows}")
        snapshot = context["snapshot"]
        if snapshot is None:
            entries = publisher.build_agent_status_entries(
                state, rows, now=context["now"], capture_pane=lambda name: context["panes"].get(name),
                tmux_has_session=lambda name: name in context["panes"],
                tmux_session_starts=lambda: {}, rate_limit_status=context["status"],
                activity_state=context["activity"], inactive_done_seconds=0,
            )
            snapshot = publisher.build_status_snapshot(entries, now=context["now"])
        publisher.write_status_snapshot(snapshot, path=tmp_path / "snapshot.json")
        print(snapshot)
        return snapshot

    monkeypatch.setattr(tracker, "publish_agent_status_tick", tick)
    monkeypatch.setattr(tracker, "read_status_snapshot", lambda: publisher.read_status_snapshot(tmp_path / "snapshot.json"))
    monkeypatch.setattr(tracker, "capture_pane_tail", lambda name: context["panes"].get(name), raising=False)
    monkeypatch.setattr(tracker, "resolve_agent_workspace_number", lambda agent, rows: "3", raising=False)
    monkeypatch.setattr(tracker, "read_rate_limit_status", lambda: context["status"])

    def run(pane, *, kind="codex", instance="2"):
        """Execute watch-sessions-once against one controlled live session.

        Parameters: pane - terminal text; kind - harness kind; instance - CX account.
        Returns: public command result.
        """
        print(f"pane={pane} kind={kind} instance={instance}")
        env = {"ACC_CODEX_INSTANCE": instance, "CODEX_AGENT_FEATURE_KEY": "fk", "CODEX_HOME": "/isolated/account"}
        context["rows"] = [{"id": "session", "kind": kind, "tmux_name": "acc-test", "project_path": "/projects/widget", "launch_env": env}]
        context["state"]["agents"] = {"token": {"token": "token", "kind": kind, "feature_key": "fk", "codex_instance": instance,
            "project_name": "widget", "project_path": "/projects/widget", "voice": "af_sky", "codex_home": "/isolated/account", "pid": 123, "active_completed_at": (NOW - timedelta(seconds=5)).isoformat()}}
        context["panes"]["acc-test"] = pane
        args = tracker.parse_args(["watch-sessions-once"])
        result = args.func(args)
        print(result)
        return result

    result = tracker, context, run
    print(result)
    return result


def test_countdown_announces_once_across_ticks_and_saved_state(watch):
    """Speak the account and reset duration once, retaining dedupe after reload.

    Parameters: watch - isolated public runner.
    Returns: None.
    """
    print(f"watch={watch}")
    tracker, context, run = watch
    pane = "Personal usage limit reached (Auto-continue is enabled)\nResuming in 2m\n"
    assert run(pane) == 0
    assert len(context["speech"]) == 1
    args, kwargs = context["speech"][0]
    assert args[args.index("--text") + 1] == "CX 2, Codex. Project widget has hit its rate limit. Resets in 2 minutes."
    assert args[args.index("--voice") + 1] == "af_sky"
    assert args[args.index("--codex-home") + 1] == "/isolated/account"
    assert kwargs == {"terminal_pid": 123}
    context["state"] = json.loads(json.dumps(context["state"]))
    context["now"] += timedelta(seconds=1)
    run(pane.replace("2m", "1m59s"))
    run(pane.replace("2m", "1m58s"))
    assert len(context["speech"]) == 1
    run("Worked for 4s · 1:34 AM\n› \n")
    run(pane)
    assert len(context["speech"]) == 2
    print(None)


@pytest.mark.parametrize("kind,label", [("claude", "CC 1, Claude"), ("grok", "GK 1, Grok"),
    ("openrouter", "OA 1, OpenRouter"), ("nvidia", "NA 1, NVIDIA"), ("qwen", "QA 1, Local"),
    ("opencode", "OC 1, OpenCode"), ("cline", "CL 1, Cline"), ("api", "AP 1, API")])
def test_other_harness_429_announces_without_inventing_a_reset(watch, kind, label):
    """Announce explicit throttling for every harness, with no guessed deadline.

    Parameters: watch - isolated runner; kind - harness; label - spoken identity.
    Returns: None.
    """
    print(f"watch={watch} kind={kind} label={label}")
    _, context, run = watch
    run("■ API Error: 429 Too Many Requests\n› \n", kind=kind)
    assert len(context["speech"]) == 1
    args = context["speech"][0][0]
    assert args[args.index("--text") + 1] == f"{label}. Project widget has hit its rate limit."
    run("■ API Error: 429 Too Many Requests\n› \n", kind=kind)
    assert len(context["speech"]) == 1
    print(None)


def test_account_limits_use_the_affected_cx_only(watch):
    """Follow account-specific poller blocks and expire their deadline.

    Parameters: watch - isolated runner.
    Returns: None.
    """
    print(f"watch={watch}")
    _, context, run = watch
    deadline = NOW.timestamp() + 60
    context["status"] = {"clis": {"codex": {"instances": [
        {"id": 1, "windows": [{"label": "5h", "used_percent": 100, "resets_at": deadline}]},
        {"id": 2, "windows": [{"label": "5h", "used_percent": 10, "resets_at": deadline}]},
    ]}}}
    run("› \n", instance="2")
    assert context["speech"] == []
    run("› \n", instance="1")
    assert len(context["speech"]) == 1
    assert "CX 1, Codex" in context["speech"][0][0][2]
    assert "Resets in 1 minute." in context["speech"][0][0][2]
    context["now"] += timedelta(seconds=60)
    run("› \n", instance="1")
    assert len(context["speech"]) == 1
    print(None)


@pytest.mark.parametrize("pane", ["› investigate rate limit 429\n", "• Discussed rate limit 429\n› \n",
    "■ API Error: 503 service unavailable\n› \n", "Selected model is at capacity\n› \n", "Conversation interrupted\n› \n"])
def test_non_rate_limit_states_do_not_speak(watch, pane):
    """Ignore drafts, prose, capacity, server failures and interrupted work.

    Parameters: watch - isolated runner; pane - non-throttle capture.
    Returns: None.
    """
    print(f"watch={watch} pane={pane}")
    _, context, run = watch
    run(pane)
    assert context["speech"] == []
    print(None)


def test_unavailable_audio_and_stale_snapshot_preserve_episode(watch, monkeypatch):
    """Retry missing audio and keep dedupe through transient stale observations.

    Parameters: watch - isolated runner; monkeypatch - replacement fixture.
    Returns: None.
    """
    print(f"watch={watch} monkeypatch={monkeypatch}")
    tracker, context, run = watch
    pane = "Personal usage limit reached (Auto-continue is enabled)\nResuming in 2m\n"
    monkeypatch.setattr(tracker, "agent_tts_available", lambda: False)
    run(pane)
    assert context["speech"] == []
    monkeypatch.setattr(tracker, "agent_tts_available", lambda: True)
    run(pane)
    assert len(context["speech"]) == 1
    context["snapshot"] = {"updated_at": (NOW - timedelta(minutes=10)).isoformat(), "entries": [], "by_tmux": {}}
    run(pane)
    context["snapshot"] = None
    run(pane)
    assert len(context["speech"]) == 1
    print(None)


def test_independent_accounts_keep_separate_episodes(watch):
    """Do not let one CX account suppress another account's announcement.

    Parameters: watch - isolated runner.
    Returns: None.
    """
    print(f"watch={watch}")
    _, context, run = watch
    pane = "Personal usage limit reached (Auto-continue is enabled)\nResuming in 2m\n"
    run(pane, instance="1")
    run(pane, instance="2")
    run(pane, instance="1")
    assert len(context["speech"]) == 2
    assert "CX 1, Codex" in context["speech"][0][0][2]
    assert "CX 2, Codex" in context["speech"][1][0][2]
    print(None)


def test_probe_and_suppressed_session_do_not_announce(watch):
    """Respect quiet launch metadata and synthetic account probes.

    Parameters: watch - isolated runner.
    Returns: None.
    """
    print(f"watch={watch}")
    tracker, context, run = watch
    pane = "Personal usage limit reached (Auto-continue is enabled)\nResuming in 2m\n"
    run(pane)
    context["state"]["rate_limit_announcements"].clear()
    context["speech"].clear()
    context["rows"][0]["launch_env"]["ATTS_SUPPRESS_ANNOUNCEMENTS"] = "1"
    assert tracker.announce_rate_limits_once(context["state"], context["rows"]) == 0
    assert context["speech"] == []
    snapshot = tracker.read_status_snapshot()
    snapshot["entries"][0]["tmux_name"] = "acc-ratelimit-2-test"
    context["snapshot"] = snapshot
    run(pane)
    assert context["speech"] == []
    print(None)


def test_missing_process_uses_registered_voice_and_unknown_workspace(watch):
    """Keep detached speech tied to session metadata without borrowing monitor context.

    Parameters: watch - isolated runner.
    Returns: None.
    """
    print(f"watch={watch}")
    tracker, context, run = watch
    pane = "Personal usage limit reached (Auto-continue is enabled)\nResuming in 2m\n"
    run(pane)
    context["state"]["rate_limit_announcements"].clear()
    context["state"]["agents"].clear()
    context["speech"].clear()
    assert tracker.announce_rate_limits_once(context["state"], context["rows"]) == 1
    args, kwargs = context["speech"][0]
    assert "Project widget" in args[2]
    assert args[args.index("--codex-home") + 1] == "/isolated/account"
    assert args[args.index("--workspace") + 1] == "3"
    assert kwargs == {"terminal_pid": None}
    print(None)
