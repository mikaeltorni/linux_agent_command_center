"""Tests for the ``acc s`` Codex account probe dispatcher."""

from __future__ import annotations

import importlib.util
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TRACKER = ROOT / "scripts" / "codex-agent-tracker"


def load_tracker():
    """Load the executable tracker as a test module."""
    sys.path.insert(0, str(ROOT / "scripts"))
    loader = SourceFileLoader("codex_agent_tracker_rate_limit_start", str(TRACKER))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_parser_exposes_acc_s_and_optional_no_note_flag():
    """The public ``acc s`` command accepts the existing ``-nn`` switch."""
    tracker = load_tracker()

    plain = tracker.parse_args(["s"])
    no_note = tracker.parse_args(["s", "-nn"])

    assert plain.func is tracker.cmd_rate_limit_start
    assert no_note.func is tracker.cmd_rate_limit_start
    assert no_note.no_note is True


def test_rate_limit_start_spawns_one_probe_per_registered_codex_instance(
    monkeypatch, tmp_path
):
    """Start probes for registered accounts with an idle window.

    Parameters: monkeypatch - pytest isolation fixture; tmp_path - temporary project.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    tracker = load_tracker()
    spawned: list[tuple[int, str]] = []

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(tracker, "resolve_project_root", lambda: str(tmp_path))
    monkeypatch.setattr(tracker, "require_git_project_root", lambda _path: None)
    monkeypatch.setattr(
        tracker,
        "list_instances",
        lambda: [{"id": 1}, {"id": 3}],
    )
    now = tracker.time.time()
    monkeypatch.setattr(tracker, "_refresh_configured_rate_limits", lambda: True)
    monkeypatch.setattr(tracker, "read_rate_limit_status", lambda: {"clis": {"codex": {"instances": [
        {"id": ident, "observed_at": now, "windows": [
            {"label": "5h", "used_percent": 1, "resets_at": now - 1},
            {"label": "week", "used_percent": 1, "resets_at": now + 86400},
        ]} for ident in (1, 3)
    ]}}})
    monkeypatch.setattr(
        tracker,
        "_spawn_rate_limit_probe",
        lambda instance_id, project_path: spawned.append((instance_id, project_path)) or True,
    )

    assert tracker.cmd_rate_limit_start(tracker.parse_args(["s"])) == 0
    assert spawned == [(1, str(tmp_path)), (3, str(tmp_path))]
    print(None)


def test_rate_limit_probe_uses_shared_ca_gpt6_low_argv(monkeypatch):
    """Probe construction keeps model and reasoning selection on ``ca``."""
    tracker = load_tracker()
    monkeypatch.setattr(tracker, "_tracker_executable_path", lambda: "/usr/bin/acc")

    assert tracker._rate_limit_probe_argv() == [
        "/usr/bin/acc",
        "ca",
        "-ng",
        "-nn",
        "-6",
        "-l",
        "Do not think. Say nothing.",
    ]


def test_spawn_rate_limit_probe_is_quiet_and_pinned_to_instance(
    monkeypatch, tmp_path
):
    """Start a pinned probe and clean only its private resources.

    Parameters: monkeypatch - pytest isolation fixture; tmp_path - temporary project.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    tracker = load_tracker()
    private = tmp_path / "probe-home"
    private.mkdir()
    monkeypatch.setattr(tracker, "_prepare_rate_limit_probe_home", lambda _id: private)
    captured: dict[str, object] = {}
    monkeypatch.setattr(
        tracker.shutil,
        "which",
        lambda name: "/usr/bin/tmux" if name == "tmux" else None,
    )
    monkeypatch.setattr(
        tracker, "_rate_limit_probe_tmux_name", lambda _id: "acc-ratelimit-3-test"
    )
    monkeypatch.setattr(tracker, "_rate_limit_probe_argv", lambda: ["acc", "ca"])
    monkeypatch.setattr(
        tracker,
        "create_tmux_agent_session",
        lambda name, path, argv, quiet=False: captured.update(
            tmux_name=name,
            cwd=path,
            argv=argv,
            quiet=quiet,
        )
        or 0,
    )
    monkeypatch.setattr(
        tracker.subprocess,
        "run",
        lambda argv, **kwargs: captured.update(cleanup=argv, cleanup_kwargs=kwargs)
        or type("Result", (), {"returncode": 0})(),
    )

    assert tracker._spawn_rate_limit_probe(3, str(tmp_path)) is True
    assert captured["tmux_name"] == "acc-ratelimit-3-test"
    assert captured["cwd"] == str(tmp_path)
    assert captured["argv"] == [
        "env",
        "ACC_CODEX_INSTANCE=3",
        "ACC_RATE_LIMIT_PROBE=1",
        f"ACC_RATE_LIMIT_CODEX_HOME={private}",
        "AGENT_COMMAND_CENTER_SESSION_RUN=1",
        "CODEX_AGENT_SKIP_TRACKER=1",
        "ATTS_SUPPRESS_ANNOUNCEMENTS=1",
        "acc",
        "ca",
    ]
    assert captured["quiet"] is True
    assert captured["cleanup"] == [
        "tmux",
        "run-shell",
        "-b",
        f"sleep 60; tmux kill-session -t acc-ratelimit-3-test; rm -rf -- {private}",
    ]
    assert captured["cleanup_kwargs"]["stdout"] is tracker.subprocess.DEVNULL
    assert captured["cleanup_kwargs"]["stderr"] is tracker.subprocess.DEVNULL
    print(None)


def test_rate_limit_probe_closes_its_session_if_cleanup_cannot_be_scheduled(
    monkeypatch, tmp_path
):
    """Close the probe and delete its private home when scheduling fails.

    Parameters: monkeypatch - pytest isolation fixture; tmp_path - temporary project.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    tracker = load_tracker()
    private = tmp_path / "probe-home"
    private.mkdir()
    monkeypatch.setattr(tracker, "_prepare_rate_limit_probe_home", lambda _id: private)
    calls = []
    monkeypatch.setattr(tracker.shutil, "which", lambda name: "/usr/bin/tmux")
    monkeypatch.setattr(
        tracker, "_rate_limit_probe_tmux_name", lambda _id: "acc-ratelimit-3-test"
    )
    monkeypatch.setattr(tracker, "_rate_limit_probe_argv", lambda: ["acc", "ca"])
    monkeypatch.setattr(tracker, "create_tmux_agent_session", lambda *_args, **_kwargs: 0)

    def fake_run(argv, **kwargs):
        """Record a cleanup call and simulate failure then success.

        Parameters: argv - command arguments; kwargs - process options.
        Returns: fake process result.
        """
        print(f"argv={argv} kwargs={kwargs}")
        calls.append(argv)

        class Result:
            returncode = 1 if len(calls) == 1 else 0

        result = Result()
        print(result)
        return result

    monkeypatch.setattr(tracker.subprocess, "run", fake_run)

    assert tracker._spawn_rate_limit_probe(3, str(tmp_path)) is False
    assert calls == [
        [
            "tmux",
            "run-shell",
            "-b",
            f"sleep 60; tmux kill-session -t acc-ratelimit-3-test; rm -rf -- {private}",
        ],
        ["tmux", "kill-session", "-t", "acc-ratelimit-3-test"],
    ]
    assert not private.exists()
    print(None)


def test_rate_limit_probe_launch_skips_title_summarization(monkeypatch, tmp_path):
    """Background probes avoid title API calls and preserve the explicit model.

    Parameters: monkeypatch - pytest isolation fixture; tmp_path - temporary project.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    tracker = load_tracker()
    launched = {}

    def fail_if_called(*_args, **_kwargs):
        raise AssertionError("probe should not set or summarize a terminal title")

    monkeypatch.setenv(tracker.RATE_LIMIT_PROBE_ENV, "1")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(tracker, "resolve_project_root", lambda: str(tmp_path))
    monkeypatch.setattr(
        tracker,
        "summarized_prompt_title",
        fail_if_called,
    )
    monkeypatch.setattr(
        tracker,
        "set_terminal_prompt_title",
        fail_if_called,
    )
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda kind, prompt, **kwargs: launched.update(
            kind=kind, prompt=prompt, kwargs=kwargs
        ) or 0,
    )
    monkeypatch.setattr(tracker, "should_prefix_goal", lambda *_args, **_kwargs: False)

    args = tracker.parse_args(
        ["ca", "-ng", "-nn", "-luna", "-l", tracker.RATE_LIMIT_PROBE_PROMPT]
    )
    assert tracker.cmd_launch_codex(args) == 0
    assert launched["prompt"] == "Do not think. Say nothing."
    assert launched["kwargs"]["model"] == "gpt-6-luna"
    assert launched["kwargs"]["reasoning_effort"] == "low"
    print(None)


def test_rate_limit_probe_metadata_preserves_quiet_child_settings(
    monkeypatch, tmp_path
):
    """Curated runtime metadata keeps probe suppression on the native CLI."""
    tracker = load_tracker()
    monkeypatch.setenv(tracker.RATE_LIMIT_PROBE_ENV, "1")
    monkeypatch.setattr(
        tracker,
        "resolve_selected_instance",
        lambda: {"id": 3, "home": str(tmp_path)},
    )
    monkeypatch.setattr(tracker, "launch_feature_key", lambda: "probe-test")

    env = tracker.agent_metadata_env("codex", str(tmp_path), "project", 1)

    assert env[tracker.RATE_LIMIT_PROBE_ENV] == "1"
    assert env["CODEX_AGENT_SKIP_TRACKER"] == "1"
    assert env["ATTS_SUPPRESS_ANNOUNCEMENTS"] == "1"
