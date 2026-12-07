"""Public watch-command checks for once-per-episode rate-limit speech."""
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from importlib.machinery import SourceFileLoader
import importlib.util
import json
import time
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
               "activity": {}, "speech": [], "now": NOW, "snapshot": None, "spawn": tracker.spawn_agent_tts}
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
    monkeypatch.setattr(publisher, "annotate_worktree_changes", lambda rows, **kwargs: rows)

    def tick(state, rows, *, completion_text=None):
        """Publish the real lifecycle result without desktop or network effects.

        Parameters: state - tracker state; rows - registry sessions; completion_text - optional completion speech resolver.
        Returns: published snapshot.
        """
        print(f"state={state} rows={rows} completion_text={completion_text}")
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
    monkeypatch.setattr(tracker, "read_status_snapshot", lambda path=None: publisher.read_status_snapshot(path or tmp_path / "snapshot.json"))
    monkeypatch.setattr(tracker, "capture_pane_tail", lambda name: context["panes"].get(name), raising=False)
    monkeypatch.setattr(tracker, "resolve_agent_workspace_number", lambda agent, rows: "3", raising=False)
    monkeypatch.setattr(tracker, "read_rate_limit_status", lambda: context["status"])

    def run(pane, *, kind="codex", instance="2", pid=123):
        """Execute watch-sessions-once against one controlled live session.

        Parameters: pane - terminal text; kind - harness kind; instance - CX account; pid - optional tracked process.
        Returns: public command result.
        """
        print(f"pane={pane} kind={kind} instance={instance} pid={pid}")
        env = {"ACC_CODEX_INSTANCE": instance, "CODEX_AGENT_FEATURE_KEY": "fk", "CODEX_HOME": "/isolated/account"}
        context["rows"] = [{"id": "session", "kind": kind, "tmux_name": "acc-test", "project_path": "/projects/widget", "launch_env": env}]
        # A completion hook belongs to the recovered turn, not the next blocked turn.
        context["state"]["agents"] = {"token": {"token": "token", "kind": kind, "feature_key": "fk", "codex_instance": instance,
            "project_name": "widget", "project_path": "/projects/widget", "voice": "af_sky", "codex_home": "/isolated/account", "pid": pid, "active_completed_at": (NOW - timedelta(seconds=5)).isoformat() if pane.startswith("Worked") else None}}
        context["panes"]["acc-test"] = pane
        args = tracker.parse_args(["watch-sessions-once"])
        result = args.func(args)
        print(result)
        return result

    result = tracker, context, run
    print(result)
    return result


def test_rate_limit_waits_for_combined_completion_observation(watch):
    """Keep the separate rate alert behind a deferred completion observation.

    Parameters: watch - isolated public watch runner.
    Returns: None.
    """
    print(f"watch={watch}")
    _, context, run = watch
    pane = "Personal usage limit reached (Auto-continue is enabled)\nResuming in 2m\n"
    context["snapshot"] = {
        "updated_at": NOW.isoformat(),
        "completion_claim_deferred": True,
        "entries": [{"kind": "codex", "codex_instance": "2", "tmux_name": "acc-test",
                     "run_token": "token", "phase": "RATE", "rate_speech_deadline": NOW.timestamp() + 120}],
    }
    assert run(pane) == 0
    assert context["speech"] == []
    del context["snapshot"]["completion_claim_deferred"]
    assert run(pane) == 0
    assert len(context["speech"]) == 1
    print(None)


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
    assert args[args.index("--text") + 1].startswith("Codex instance 2 rate limited. Reset in 2 minutes at ")
    assert args[args.index("--voice") + 1] == "af_sky"
    assert args[args.index("--codex-home") + 1] == "/isolated/account"
    assert kwargs == {"terminal_pid": 123, "announce_workspace": False}
    context["state"] = json.loads(json.dumps(context["state"]))
    context["now"] += timedelta(seconds=1)
    run(pane.replace("2m", "1m59s"))
    run(pane.replace("2m", "1m58s"))
    assert len(context["speech"]) == 1
    run("Worked for 4s · 1:34 AM\n› \n")
    assert not context["state"]["rate_limit_announcements"]
    context["now"] += timedelta(minutes=2)
    run(pane.replace("2m", "3m"))
    assert len(context["speech"]) == 2
    print(None)


@pytest.mark.parametrize("kind,label", [("claude", "Claude instance 1"), ("grok", "Grok instance 1"),
    ("openrouter", "OpenRouter instance 1"), ("nvidia", "NVIDIA instance 1"), ("qwen", "Local instance 1"),
    ("opencode", "OpenCode instance 1"), ("cline", "Cline instance 1"), ("api", "API instance 1")])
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
    assert args[args.index("--text") + 1] == f"{label} rate limited."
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
    assert "Codex instance 1" in context["speech"][0][0][2]
    assert "Reset in 1 minute at " in context["speech"][0][0][2]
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
    assert "Codex instance 1" in context["speech"][0][0][2]
    assert "Codex instance 2" in context["speech"][1][0][2]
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


def test_missing_process_uses_registered_voice_without_workspace(watch):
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
    assert args[2].startswith("Codex instance 2 rate limited. Reset in 2 minutes at ")
    assert args[args.index("--codex-home") + 1] == "/isolated/account"
    assert "--workspace" not in args
    assert kwargs == {"terminal_pid": None, "announce_workspace": False}
    print(None)


@pytest.fixture
def multi_watch(watch):
    """Run the public watch command against multiple independently named sessions.

    Parameters: watch - existing isolated tracker and publisher fixture.
    Returns: context and multi-session watch runner.
    """
    print(f"watch={watch}")
    tracker, context, _ = watch

    def run(sessions):
        """Publish all supplied session captures and run one serialized watch scan.

        Parameters: sessions - sequence of name, kind, account and pane text tuples.
        Returns: public watch command exit code.
        """
        print(f"sessions={sessions}")
        context["rows"] = []
        context["panes"] = {}
        context["state"]["agents"] = {}
        for name, kind, instance, pane in sessions:
            token = f"token-{name}"
            context["rows"].append({"id": token, "kind": kind, "tmux_name": name,
                "project_path": "/projects/widget", "launch_env": {
                    "ACC_CODEX_INSTANCE": instance, "CODEX_AGENT_FEATURE_KEY": token,
                    "CODEX_HOME": f"/isolated/account-{instance}"}})
            context["state"]["agents"][token] = {"token": token, "kind": kind,
                "feature_key": token, "codex_instance": instance, "project_name": "widget",
                "project_path": "/projects/widget", "voice": "af_sky", "pid": 123,
                "active_completed_at": (NOW - timedelta(seconds=5)).isoformat()}
            context["panes"][name] = pane
        args = tracker.parse_args(["watch-sessions-once"])
        result = args.func(args)
        print(result)
        return result

    result = context, run
    print(result)
    return result


@pytest.mark.parametrize("kind", ["codex", "claude", "grok", "openrouter", "nvidia", "qwen", "opencode", "cline", "api"])
def test_one_announcement_for_all_sessions_of_harness_instance(multi_watch, kind):
    """Share one episode across simultaneous, renamed and newly opened sessions.

    Parameters: multi_watch - multi-session runner; kind - harness to check.
    Returns: None.
    """
    print(f"multi_watch={multi_watch} kind={kind}")
    context, run = multi_watch
    pane = "■ API Error: 429 Too Many Requests\n› \n"
    sessions = [("acc-a", kind, "2", pane), ("acc-b", kind, "2", pane)]
    assert run(sessions) == 0
    assert len(context["speech"]) == 1
    context["state"] = json.loads(json.dumps(context["state"]))
    run(list(reversed(sessions)))
    run([])
    run([("acc-new", kind, "2", pane)])
    assert len(context["speech"]) == 1
    print(None)


@pytest.mark.parametrize("reverse", [False, True])
def test_healthy_sibling_does_not_rearm_blocked_instance(multi_watch, reverse):
    """Wait for every observed sibling to recover before allowing another episode.

    Parameters: multi_watch - multi-session runner; reverse - swap row order.
    Returns: None.
    """
    print(f"multi_watch={multi_watch} reverse={reverse}")
    context, run = multi_watch
    pane = "Personal usage limit reached (Auto-continue is enabled)\nResuming in 2m\n"
    healthy = "Worked for 4s · 1:34 AM\n› \n"
    run([("acc-a", "codex", "2", pane), ("acc-b", "codex", "2", pane)])
    assert len(context["speech"]) == 1
    mixed = [("acc-a", "codex", "2", healthy), ("acc-b", "codex", "2", pane)]
    if reverse:
        mixed.reverse()
    for _ in range(3):
        run(mixed)
        assert len(context["speech"]) == 1
    run([("acc-a", "codex", "2", healthy), ("acc-b", "codex", "2", healthy)])
    assert not context["state"]["rate_limit_announcements"]
    context["now"] += timedelta(minutes=2, seconds=1)
    new_block = pane.replace("2m", "3m")
    run([("acc-a", "codex", "2", new_block), ("acc-b", "codex", "2", new_block)])
    assert len(context["speech"]) == 2
    print(None)


@pytest.mark.parametrize("uncertain", [None, "› unsent follow-up\n", "Conversation interrupted\n› \n"])
def test_unconfirmed_recovery_does_not_rearm(multi_watch, uncertain):
    """Keep episode memory during capture failures, drafts and interruptions.

    Parameters: multi_watch - multi-session runner; uncertain - unproven recovery text.
    Returns: None.
    """
    print(f"multi_watch={multi_watch} uncertain={uncertain}")
    context, run = multi_watch
    pane = "■ API Error: 429 Too Many Requests\n› \n"
    run([("acc-a", "grok", "1", pane)])
    assert len(context["speech"]) == 1
    run([("acc-a", "grok", "1", uncertain)])
    run([("acc-a", "grok", "1", pane)])
    assert len(context["speech"]) == 1
    print(None)


def test_upgrade_preserves_legacy_session_announcements(multi_watch):
    """Migrate persisted session dedupe without repeating an active account limit.

    Parameters: multi_watch - multi-session runner.
    Returns: None.
    """
    print(f"multi_watch={multi_watch}")
    context, run = multi_watch
    context["state"]["rate_limit_announcements"] = {
        "acc-old:codex:2": NOW.isoformat(), "acc-old-grok:grok:": NOW.isoformat()}
    pane = "■ API Error: 429 Too Many Requests\n› \n"
    run([("acc-new", "codex", "2", pane), ("acc-new-grok", "grok", "1", pane)])
    assert context["speech"] == []
    run([("acc-third", "codex", "3", pane)])
    assert len(context["speech"]) == 1
    assert "Codex instance 3" in context["speech"][0][0][2]
    print(None)


def test_account_quota_keeps_episode_during_other_session_recovery(multi_watch):
    """Keep the account announcement latched while its quota is still exhausted.

    Parameters: multi_watch - multi-session runner.
    Returns: None.
    """
    print(f"multi_watch={multi_watch}")
    context, run = multi_watch
    context["status"] = {"clis": {"codex": {"instances": [{"id": 2,
        "windows": [{"label": "5h", "used_percent": 100, "resets_at": NOW.timestamp() + 120}]}]}}}
    run([("acc-a", "codex", "2", "› \n"), ("acc-b", "codex", "2", "› \n")])
    assert len(context["speech"]) == 1
    run([("acc-new", "codex", "2", "Worked for 4s · 1:34 AM\n› \n")])
    assert len(context["speech"]) == 1
    print(None)


def test_missing_blocked_sibling_cannot_rearm_instance(multi_watch):
    """Do not interpret an absent blocked terminal as recovered account evidence.

    Parameters: multi_watch - multi-session runner.
    Returns: None.
    """
    print(f"multi_watch={multi_watch}")
    context, run = multi_watch
    pane = "■ API Error: 429 Too Many Requests\n› \n"
    healthy = "Worked for 4s · 1:34 AM\n› \n"
    run([("acc-a", "grok", "1", pane), ("acc-b", "grok", "1", pane)])
    assert len(context["speech"]) == 1
    run([("acc-a", "grok", "1", healthy)])
    run([("acc-b", "grok", "1", pane)])
    assert len(context["speech"]) == 1
    print(None)


@pytest.mark.parametrize("countdown,expected", [("1s", "1 minute"), ("1h1m", "1 hour and 1 minute"), ("1d2h3m", "1 day and 2 hours and 3 minutes")])
def test_reset_duration_wording(watch, countdown, expected):
    """Speak rounded reset durations clearly without project metadata.

    Parameters: watch - isolated public runner; countdown - remaining time; expected - independently required spoken duration.
    Returns: None.
    """
    print(f"watch={watch} countdown={countdown} expected={expected}")
    _, context, run = watch
    run(f"Personal usage limit reached (Auto-continue is enabled)\nResuming in {countdown}\n")
    assert len(context["speech"]) == 1
    assert context["speech"][0][0][2].startswith(f"Codex instance 2 rate limited. Reset in {expected} at ")
    print(None)


@pytest.mark.parametrize("kind", ["codex", "claude", "grok", "openrouter", "nvidia", "qwen", "opencode", "cline", "api"])
@pytest.mark.parametrize("pid", [None, 123])
def test_rate_speech_disables_engine_workspace_only_for_that_call(watch, monkeypatch, kind, pid):
    """Disable the engine suffix while preserving settings for later speech.

    Parameters: watch - isolated public runner; monkeypatch - replacements; kind - harness; pid - optional tracked process.
    Returns: None.
    """
    print(f"watch={watch} monkeypatch={monkeypatch} kind={kind} pid={pid}")
    tracker, context, run = watch
    calls = []
    monkeypatch.setenv("ATTS_ANNOUNCE_WORKSPACE", "1")
    monkeypatch.setenv("AGENT_COMMAND_CENTER_ANNOUNCE_WORKSPACE", "1")
    monkeypatch.setattr(tracker, "read_environ", lambda pid: {"TMUX": "agent", "TMUX_PANE": "%3"})
    monkeypatch.setattr(tracker.subprocess, "Popen", lambda argv, **kwargs: calls.append((argv, kwargs)))
    monkeypatch.setattr(tracker, "spawn_agent_tts", context["spawn"])
    pane = "■ API Error: 429 Too Many Requests\n› \n"
    run(pane, kind=kind, pid=pid)
    assert len(calls) == 1
    argv, options = calls[0]
    assert options["env"]["ATTS_ANNOUNCE_WORKSPACE"] == "0"
    assert "--workspace" not in argv
    assert options["env"]["CODEX_AGENT_TRACKER_STATE_DIR"] == str(tracker.STATE_DIR)
    run(pane, kind=kind, pid=pid)
    assert len(calls) == 1
    assert tracker.os.environ["ATTS_ANNOUNCE_WORKSPACE"] == "1"
    tracker.spawn_agent_tts(["voice", "--text", "Ordinary announcement"], terminal_pid=pid)
    assert len(calls) == 2
    assert calls[1][1]["env"]["ATTS_ANNOUNCE_WORKSPACE"] == "1"
    print(None)


@pytest.mark.parametrize("zone,start,digital,spoken", [
    ("UTC", datetime(2026, 10, 8, 9, 22, tzinfo=timezone.utc), "13:37", "13 37"),
    ("Europe/Helsinki", datetime(2026, 10, 8, 9, 22, tzinfo=timezone.utc), "16:37", "16 37"),
    ("UTC", datetime(2026, 10, 8, 8, 50, tzinfo=timezone.utc), "13:05", "13 oh 5"),
    ("UTC", datetime(2026, 10, 8, 8, 45, tzinfo=timezone.utc), "13:00", "13 hundred"),
    ("UTC", datetime(2026, 10, 8, 4, 45, tzinfo=timezone.utc), "09:00", "9 o'clock"),
    ("UTC", datetime(2026, 10, 8, 4, 50, tzinfo=timezone.utc), "09:05", "9 oh 5"),
    ("UTC", datetime(2026, 10, 8, 7, 45, tzinfo=timezone.utc), "12:00", "noon"),
    ("UTC", datetime(2026, 10, 8, 19, 45, tzinfo=timezone.utc), "00:00", "midnight"),
    ("UTC", datetime(2026, 10, 8, 19, 50, tzinfo=timezone.utc), "00:05", "0 oh 5"),
])
def test_reset_announcement_includes_local_digital_clock(watch, monkeypatch, zone, start, digital, spoken):
    """Record a digital deadline and speak it as a natural local clock time.

    Parameters: watch - isolated public runner; monkeypatch - isolated replacements; zone - local timezone;
        start - current UTC instant; digital - expected clock display; spoken - expected speech text.
    Returns: None.
    """
    print(f"watch={watch} monkeypatch={monkeypatch} zone={zone} start={start} digital={digital} spoken={spoken}")
    tracker, context, run = watch
    messages = []
    try:
        with monkeypatch.context() as scoped:
            scoped.setenv("TZ", zone)
            time.tzset()
            scoped.setattr(tracker, "append_log", messages.append)
            context["now"] = start
            run("Personal usage limit reached (Auto-continue is enabled)\nResuming in 4h15m\n")
            assert context["speech"][0][0][2] == f"Codex instance 2 rate limited. Reset in 4 hours and 15 minutes at {spoken}."
            assert any(f"text=Codex instance 2 rate limited. Reset in 4 hours and 15 minutes at {digital}." in message for message in messages)
    finally:
        time.tzset()
    print(None)


def test_new_quota_window_announces_after_reset_with_closed_sibling(multi_watch):
    """Speak again when a new quota window blocks after the prior reset.

    Parameters: multi_watch - public watcher with controlled poller data and panes.
    Returns: None.
    """
    print(f"multi_watch={multi_watch}")
    context, run = multi_watch
    window = {"label": "5h", "used_percent": 100, "resets_at": NOW.timestamp() + 120}
    context["status"] = {"clis": {"codex": {"instances": [{"id": 2, "windows": [window]}]}}}
    first = ("acc-old", "codex", "2", "› \n")
    remaining = ("acc-live", "codex", "2", "› \n")
    assert run([first, remaining]) == 0
    assert len(context["speech"]) == 1
    context["state"] = json.loads(json.dumps(context["state"]))
    context["now"] += timedelta(seconds=60)
    assert run([remaining]) == 0
    assert len(context["speech"]) == 1

    context["now"] += timedelta(minutes=2)
    window["resets_at"] = context["now"].timestamp() + 1800
    assert run([remaining]) == 0
    assert len(context["speech"]) == 2
    assert context["speech"][-1][0][2].startswith("Codex instance 2 rate limited. Reset in 30 minutes at ")
    assert run([remaining]) == 0
    assert len(context["speech"]) == 2
    print(None)


@pytest.mark.parametrize("reset_known", [False, True])
def test_last_running_agent_rate_limit_is_one_announcement(watch, monkeypatch, tmp_path, reset_known):
    """Exercise the real publisher and watcher when the final agent hits a limit.

    Parameters: watch - isolated public tracker; monkeypatch - external effect stubs; tmp_path - state root; reset_known - countdown or provider error.
    Returns: None.
    """
    print(f"watch={watch} monkeypatch={monkeypatch} tmp_path={tmp_path} reset_known={reset_known}")
    tracker, context, run = watch
    monkeypatch.setattr(tracker, "STATE_DIR", tmp_path)
    monkeypatch.setattr(tracker, "append_log", print)
    monkeypatch.setattr(publisher, "publish_model_status_bar", lambda *args, **kwargs: None)
    monkeypatch.setattr(publisher, "remember_finished_cli_windows", lambda *args, **kwargs: None)
    monkeypatch.setattr(publisher, "attach_task_estimates", lambda *args, **kwargs: None)
    monkeypatch.setattr(publisher, "list_acc_tmux_session_starts", lambda: {})
    original_popen = publisher.subprocess.Popen

    def capture_speech(argv, **kwargs):
        """Capture speech process requests while leaving display probes available.

        Parameters: argv - process arguments; kwargs - process options.
        Returns: real process handle for non-speech calls, or None for a recorded clip.
        """
        print(f"argv={argv} kwargs={list(kwargs)}")
        if Path(argv[0]).name == "agent-tts":
            context["speech"].append((argv, kwargs))
            print(None)
            return None
        result = original_popen(argv, **kwargs)
        print(result)
        return result

    monkeypatch.setattr(publisher.subprocess, "Popen", capture_speech)
    monkeypatch.setattr(publisher.shutil, "which", lambda name: "/mock/agent-tts")

    def publish(state, rows, *, completion_text=None):
        """Run real transition handling with a controlled pane and poller.

        Parameters: state - tracker state; rows - registry; completion_text - task wording resolver.
        Returns: published lifecycle snapshot.
        """
        print(f"state={state} rows={rows} completion_text={completion_text}")
        if context["panes"]["acc-test"].startswith("• Working"):
            state["agents"]["token"].update(active_turn=True, active_turn_id="one",
                                          active_started_at=(NOW - timedelta(minutes=1)).isoformat())
        result = publisher.publish_agent_status_tick(
            state, rows, now=context["now"], state_dir=tmp_path,
            capture_pane=context["panes"].get, tmux_has_session=lambda name: name in context["panes"],
            activity_state=context["activity"], rate_limit_status=context["status"], apply_outlines=False,
            completion_text=completion_text,
        )
        print(result)
        return result

    monkeypatch.setattr(tracker, "publish_agent_status_tick", publish)
    monkeypatch.setattr(tracker, "read_status_snapshot", lambda path=None: publisher.read_status_snapshot(path or publisher.snapshot_path(tmp_path)))
    kind = "codex" if reset_known else "grok"
    context["now"] += timedelta(seconds=15)
    assert run("• Working (1m · esc to interrupt)\n› \n", kind=kind) == 0
    assert tracker.read_status_snapshot()["entries"][0]["phase"] == "RUNNING"
    assert context["speech"] == []
    context["now"] += timedelta(seconds=1)
    pane = ("Personal usage limit reached (Auto-continue is enabled)\nResuming in 2m\n"
            if reset_known else "■ API Error: 429 Too Many Requests\n› \n")
    assert run(pane, kind=kind) == 0
    assert tracker.read_status_snapshot()["entries"][0]["phase"] == "RATE"
    assert context["speech"][0][1]["env"]["ATTS_ANNOUNCE_WORKSPACE"] == "0"
    spoken = [argv[argv.index("--completion-message") + 1] if "--completion-message" in argv
              else argv[argv.index("--text") + 1] for argv, _ in context["speech"]]
    if reset_known:
        assert len(spoken) == 1 and spoken[0].startswith(
            "All agents finished. Codex instance 2 rate limited. Reset in 2 minutes at "
        ), spoken
    else:
        assert spoken == ["All agents finished. Grok instance 1 rate limited."]
    context["now"] += timedelta(seconds=1)
    assert run(pane, kind=kind) == 0
    assert len(context["speech"]) == 1
    print(None)
