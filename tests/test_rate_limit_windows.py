"""Tests for hiding ACC agent terminals whose harness is rate limited."""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

import acc_rate_limit_windows as W

NOW = 1_000_000.0

# Process tree of a real ACC terminal: kitty owns the window, the tmux client
# that names the session is a descendant.
AGENT_TABLE: dict[int, tuple[int, str]] = {
    1: (0, "/sbin/init"),
    100: (1, "/usr/bin/kitty --class kitty-acc-agent-claude bash -lc exec"),
    101: (100, "tmux attach -t acc-claude-90b3c9092ac4"),
    200: (1, "/usr/bin/kitty --class kitty-acc-agent-codex bash -lc exec"),
    201: (200, "tmux attach -t acc-codex-02c6aea9b72d"),
    300: (1, "/usr/bin/kitty --class kitty"),
}

WINDOW_PIDS = {"100001": 100, "100002": 200, "100003": 300}

REGISTRY_ROWS = [
    {
        "tmux_name": "acc-codex-02c6aea9b72d",
        "launch_env": {"ACC_CODEX_INSTANCE": "2"},
    },
    {"tmux_name": "acc-claude-90b3c9092ac4", "launch_env": {}},
]


class FakeRunner:
    """Injectable ``subprocess.run`` double recording every xdotool call."""

    def __init__(self, *, window_ids: list[str], minimize_failures: set[str] = frozenset()):
        """Store the windows ``xdotool search`` should report.

        Args:
            window_ids: Ids returned by the search call.
            minimize_failures: Window ids whose minimize call must fail.
        """
        self.window_ids = window_ids
        self.minimize_failures = set(minimize_failures)
        self.calls: list[list[str]] = []

    def __call__(self, argv, **kwargs):
        """Return a canned result for one xdotool invocation."""
        self.calls.append(list(argv))
        action = argv[1]
        if action == "search":
            return subprocess.CompletedProcess(
                argv, 0, "\n".join(self.window_ids) + "\n", ""
            )
        if action == "getwindowpid":
            pid = WINDOW_PIDS.get(argv[2], 0)
            return subprocess.CompletedProcess(argv, 0 if pid else 1, str(pid), "")
        if action == "windowminimize":
            failed = argv[2] in self.minimize_failures
            return subprocess.CompletedProcess(argv, 1 if failed else 0, "", "")
        raise AssertionError(f"unexpected xdotool call: {argv}")

    def minimized(self) -> list[str]:
        """Return the window ids a minimize call targeted, in order."""
        return [call[2] for call in self.calls if call[1] == "windowminimize"]


def _which(name: str) -> str | None:
    """Resolve only the executables this module is allowed to use."""
    return "/usr/bin/xdotool" if name == "xdotool" else None


def _status(cli: str, windows: list[dict]) -> dict:
    """Build a poller status document holding one CLI's windows."""
    return {"clis": {cli: {"enabled": True, "windows": windows}}}


def _exhausted(cli: str, *, resets_at: float = NOW + 3600) -> dict:
    """Build a poller document whose only window has no budget left."""
    return _status(cli, [{"label": "5h", "used_percent": 100.0, "resets_at": resets_at}])


def _discover(runner: FakeRunner) -> list[W.AgentWindow]:
    """Discover agent windows against the fake process tree and registry."""
    return W.discover_agent_windows(
        which=_which,
        run=runner,
        table=AGENT_TABLE,
        registry_rows=REGISTRY_ROWS,
    )


def test_tmux_session_is_resolved_through_the_process_tree():
    """A window's tmux session comes from its descendants, not its own argv."""
    assert (
        W.tmux_session_for_pid(100, table=AGENT_TABLE) == "acc-claude-90b3c9092ac4"
    )
    assert W.tmux_session_for_pid(300, table=AGENT_TABLE) == ""


def test_prompt_text_naming_a_session_is_not_mistaken_for_an_attachment():
    """A launcher argv quoting a session name without tmux resolves to nothing."""
    table = {50: (1, "/usr/bin/kitty cca -m fix acc-claude-90b3c9092ac4 please")}
    assert W.tmux_session_for_pid(50, table=table) == ""


def test_discovery_keeps_agent_windows_and_drops_plain_terminals():
    """Only kitty windows owning an ACC tmux session become agent windows."""
    runner = FakeRunner(window_ids=["100001", "100002", "100003"])
    windows = _discover(runner)
    assert [window.tmux_name for window in windows] == [
        "acc-claude-90b3c9092ac4",
        "acc-codex-02c6aea9b72d",
    ]
    assert [window.kind for window in windows] == ["claude", "codex"]


def test_discovery_pins_the_codex_account_from_the_registry():
    """A Codex terminal carries the ChatGPT login it was launched on."""
    runner = FakeRunner(window_ids=["100001", "100002"])
    windows = {window.kind: window for window in _discover(runner)}
    assert windows["codex"].codex_instance == "2"
    assert windows["claude"].codex_instance == ""


def test_discovery_reports_nothing_without_xdotool():
    """A machine without xdotool logs and returns no windows instead of raising."""
    assert (
        W.discover_agent_windows(
            which=lambda _name: None, table=AGENT_TABLE, registry_rows=[]
        )
        == []
    )


def test_only_exhausted_harnesses_are_reported_as_rate_limited():
    """A window with budget left is never selected for hiding."""
    runner = FakeRunner(window_ids=["100001", "100002"])
    windows = _discover(runner)
    blocked = W.rate_limited_windows(
        windows, status=_exhausted("claude_code"), now=NOW
    )
    assert [window.kind for window, _timer in blocked] == ["claude"]


def test_hide_minimizes_blocked_windows_and_writes_the_ledger(tmp_path):
    """Hiding records each minimized terminal with the reset it waits for."""
    runner = FakeRunner(window_ids=["100001", "100002"])
    records = W.hide_rate_limited(
        which=_which,
        run=runner,
        status=_exhausted("claude_code", resets_at=NOW + 1800),
        now=NOW,
        root=tmp_path,
        windows=_discover(runner),
    )
    assert runner.minimized() == ["100001"]
    assert [record.tmux_name for record in records] == ["acc-claude-90b3c9092ac4"]
    assert records[0].deadline == int(NOW + 1800)
    assert records[0].hidden_at == NOW
    assert W.read_hidden_state(tmp_path) == records


def test_hide_is_idempotent_and_keeps_the_original_deadline(tmp_path):
    """Pressing the hotkey twice never re-minimizes or loses a pending restore."""
    status = _exhausted("claude_code", resets_at=NOW + 1800)
    first = FakeRunner(window_ids=["100001", "100002"])
    W.hide_rate_limited(
        which=_which,
        run=first,
        status=status,
        now=NOW,
        root=tmp_path,
        windows=_discover(first),
    )
    second = FakeRunner(window_ids=["100001", "100002"])
    records = W.hide_rate_limited(
        which=_which,
        run=second,
        status=_exhausted("claude_code", resets_at=NOW + 9999),
        now=NOW + 60,
        root=tmp_path,
        windows=_discover(second),
    )
    assert second.minimized() == []
    assert [record.deadline for record in records] == [int(NOW + 1800)]


def test_hide_drops_ledger_rows_whose_terminal_closed(tmp_path):
    """A session that no longer has a window stops waiting for a restore."""
    W.write_hidden_state(
        [
            W.HiddenWindow(
                window_id="999",
                tmux_name="acc-grok-deadbeefcafe",
                kind="grok",
                deadline=int(NOW),
            )
        ],
        tmp_path,
    )
    runner = FakeRunner(window_ids=["100001", "100002"])
    records = W.hide_rate_limited(
        which=_which,
        run=runner,
        status=_exhausted("claude_code"),
        now=NOW,
        root=tmp_path,
        windows=_discover(runner),
    )
    assert [record.tmux_name for record in records] == ["acc-claude-90b3c9092ac4"]


def test_hide_skips_a_window_the_window_manager_refused(tmp_path):
    """A rejected minimize leaves the terminal out of the restore ledger."""
    runner = FakeRunner(window_ids=["100001"], minimize_failures={"100001"})
    records = W.hide_rate_limited(
        which=_which,
        run=runner,
        status=_exhausted("claude_code"),
        now=NOW,
        root=tmp_path,
        windows=_discover(runner),
    )
    assert records == []
    assert W.read_hidden_state(tmp_path) == []


def test_hide_does_nothing_when_no_harness_is_blocked(tmp_path):
    """With budget everywhere the hotkey minimizes no window at all."""
    runner = FakeRunner(window_ids=["100001", "100002"])
    records = W.hide_rate_limited(
        which=_which,
        run=runner,
        status=_status(
            "claude_code", [{"label": "5h", "used_percent": 10.0, "resets_at": NOW + 60}]
        ),
        now=NOW,
        root=tmp_path,
        windows=_discover(runner),
    )
    assert runner.minimized() == []
    assert records == []


def test_corrupt_ledger_is_treated_as_empty(tmp_path):
    """A damaged restore ledger never blocks the hotkey."""
    W.hidden_state_path(tmp_path).write_text("{not json", encoding="utf-8")
    assert W.read_hidden_state(tmp_path) == []


def test_hide_command_reports_counts(tmp_path, capsys):
    """``hide`` prints how many terminals it hid and how many are waiting."""
    runner = FakeRunner(window_ids=["100001", "100002"])
    discovered = _discover(runner)

    def fake_hide(**kwargs):
        """Stand in for the real hide so the CLI contract is tested alone."""
        assert kwargs["root"] == tmp_path
        return [
            W.HiddenWindow(
                window_id=discovered[0].window_id,
                tmux_name=discovered[0].tmux_name,
                kind="claude",
                deadline=int(NOW),
            )
        ]

    parser = W.build_parser()
    args = parser.parse_args(["--state-root", str(tmp_path), "hide"])
    spawned: list[Path | None] = []
    original = W.hide_rate_limited
    original_spawn = W.spawn_watcher
    W.hide_rate_limited = fake_hide  # type: ignore[assignment]
    # Patch on the defining module: a real spawn would leave a background
    # watcher process running after the test.
    W.spawn_watcher = lambda *, root=None: spawned.append(root) or True  # type: ignore[assignment]
    try:
        assert args.handler(args) == 0
    finally:
        W.hide_rate_limited = original  # type: ignore[assignment]
        W.spawn_watcher = original_spawn  # type: ignore[assignment]
    assert spawned == [tmp_path]
    out = capsys.readouterr().out
    assert "hidden=1" in out
    assert "waiting=1" in out


def test_installers_copy_the_rate_limit_window_module():
    """Both ACC copy lists deploy the module so the console command imports."""
    root = Path(__file__).resolve().parent.parent
    for relative in ("lib/codex_agent_tracker.sh", "scripts/install_standalone.sh"):
        source = (root / relative).read_text(encoding="utf-8")
        assert '"$bin_dir/acc_rate_limit_windows.py"' in source, relative


class RestoreRunner:
    """Injectable ``subprocess.run`` double for restore and tile calls."""

    def __init__(self, *, activate_failures: set[str] = frozenset()):
        """Record calls and fail activation for the given window ids.

        Args:
            activate_failures: Window ids whose ``windowactivate`` must fail.
        """
        self.activate_failures = set(activate_failures)
        self.calls: list[list[str]] = []

    def __call__(self, argv, **kwargs):
        """Return a canned result for one xdotool or gdbus invocation."""
        self.calls.append(list(argv))
        if argv[0].endswith("gdbus"):
            return subprocess.CompletedProcess(argv, 0, "()", "")
        if argv[1] == "windowactivate":
            failed = argv[-1] in self.activate_failures
            return subprocess.CompletedProcess(argv, 1 if failed else 0, "", "")
        return subprocess.CompletedProcess(argv, 0, "", "")


def _restore_which(name):
    """Resolve the executables the restore and tile path is allowed to use."""
    return f"/usr/bin/{name}" if name in {"xdotool", "gdbus"} else None


def _free(cli: str) -> dict:
    """Build a poller document whose only window still has budget."""
    return _status(cli, [{"label": "5h", "used_percent": 10.0, "resets_at": NOW + 60}])


def _codex_instance_status(*, blocked_instance: int, resets_at: float) -> dict:
    """Build a poller document blocking exactly one Codex login."""
    return {
        "clis": {
            "codex": {
                "enabled": True,
                "instances": [
                    {
                        "instance": blocked_instance,
                        "selected": True,
                        "windows": [
                            {
                                "label": "5h",
                                "used_percent": 100.0,
                                "resets_at": resets_at,
                            }
                        ],
                    }
                ],
            }
        }
    }


def _merged(*documents: dict) -> dict:
    """Merge several single-CLI poller documents into one."""
    clis: dict = {}
    for document in documents:
        clis.update(document.get("clis") or {})
    return {"clis": clis}


def _hidden(window_id, tmux_name, *, kind="claude", deadline=NOW + 600, instance=""):
    """Build one ledger record."""
    return W.HiddenWindow(
        window_id=window_id,
        tmux_name=tmux_name,
        kind=kind,
        codex_instance=instance,
        deadline=int(deadline),
        hidden_at=int(NOW),
    )


def test_restorable_splits_expired_from_still_blocked():
    """A harness with budget back is ready; one still blocked keeps waiting."""
    records = [
        _hidden("100001", "acc-claude-90b3c9092ac4", kind="claude"),
        _hidden("100002", "acc-codex-02c6aea9b72d", kind="codex", instance="2"),
    ]
    status = _merged(
        _free("claude_code"),
        _codex_instance_status(blocked_instance=2, resets_at=NOW + 600),
    )
    ready, waiting = W.restorable_windows(records, status=status, now=NOW)
    assert [record.window_id for record in ready] == ["100001"]
    assert [record.window_id for record in waiting] == ["100002"]


def test_restorable_releases_a_window_whose_live_deadline_passed():
    """A stale poller that still claims a block cannot strand a window."""
    records = [_hidden("100001", "acc-claude-90b3c9092ac4")]
    status = _exhausted("claude_code", resets_at=NOW - 5)
    ready, waiting = W.restorable_windows(records, status=status, now=NOW)
    assert [record.window_id for record in ready] == ["100001"]
    assert waiting == []


def test_show_restores_and_tiles_every_hidden_window(tmp_path):
    """A manual show unminimizes all recorded windows and tiles them in order."""
    records = [
        _hidden("100001", "acc-claude-90b3c9092ac4"),
        _hidden("100002", "acc-codex-02c6aea9b72d", kind="codex", instance="2"),
    ]
    W.write_hidden_state(records, tmp_path)
    runner = RestoreRunner()
    restored = W.show_hidden(root=tmp_path, which=_restore_which, run=runner)

    assert [record.window_id for record in restored] == ["100001", "100002"]
    assert W.read_hidden_state(tmp_path) == []
    mapped = [call for call in runner.calls if call[1:2] == ["windowmap"]]
    assert [call[-1] for call in mapped] == ["100001", "100002"]
    tiles = [call for call in runner.calls if call[0].endswith("gdbus")]
    assert len(tiles) == 2
    # Windows take the half-screen slots in TILE_CYCLE order.
    assert W.tile_half_method("left") in " ".join(tiles[0])
    assert W.tile_half_method("right") in " ".join(tiles[1])


def test_show_when_ready_leaves_still_limited_windows_hidden(tmp_path):
    """``--when-ready`` restores only the harness whose limit window is over."""
    records = [
        _hidden("100001", "acc-claude-90b3c9092ac4", kind="claude"),
        _hidden("100002", "acc-codex-02c6aea9b72d", kind="codex", instance="2"),
    ]
    W.write_hidden_state(records, tmp_path)
    status = _merged(
        _free("claude_code"),
        _codex_instance_status(blocked_instance=2, resets_at=NOW + 600),
    )
    runner = RestoreRunner()
    restored = W.show_hidden(
        when_ready=True,
        root=tmp_path,
        status=status,
        now=NOW,
        which=_restore_which,
        run=runner,
    )

    assert [record.window_id for record in restored] == ["100001"]
    remaining = W.read_hidden_state(tmp_path)
    assert [record.window_id for record in remaining] == ["100002"]


def test_show_drops_a_window_that_no_longer_exists(tmp_path):
    """A closed window leaves the ledger instead of being retried forever."""
    W.write_hidden_state([_hidden("100001", "acc-claude-90b3c9092ac4")], tmp_path)
    runner = RestoreRunner(activate_failures={"100001"})
    restored = W.show_hidden(root=tmp_path, which=_restore_which, run=runner)

    assert len(restored) == 1
    assert W.read_hidden_state(tmp_path) == []
    # A window that failed to restore is never handed to the tiler.
    assert not [call for call in runner.calls if call[0].endswith("gdbus")]


def test_watch_restores_when_the_limit_window_ends(tmp_path, monkeypatch):
    """The watcher waits while blocked, then restores and stops."""
    W.write_hidden_state([_hidden("100001", "acc-claude-90b3c9092ac4")], tmp_path)
    # The watcher reads the wall clock, so the blocked round must reset in the
    # real future or its own deadline backstop would release it immediately.
    documents = [
        _exhausted("claude_code", resets_at=time.time() + 600),
        _free("claude_code"),
    ]
    monkeypatch.setattr(W, "read_status", lambda: documents.pop(0) if documents else {})
    slept: list[float] = []
    restored = W.watch_until_restored(
        root=tmp_path,
        interval=0.0,
        sleep=slept.append,
        which=_restore_which,
        run=RestoreRunner(),
        max_rounds=5,
    )

    assert restored == 1
    assert W.read_hidden_state(tmp_path) == []
    # One wait for the blocked round, none after the ledger emptied.
    assert slept == [0.0]


def test_watch_exits_immediately_with_an_empty_ledger(tmp_path):
    """Nothing hidden means the watcher never touches a window."""
    runner = RestoreRunner()
    assert (
        W.watch_until_restored(
            root=tmp_path, interval=0.0, sleep=lambda _: None,
            which=_restore_which, run=runner, max_rounds=3,
        )
        == 0
    )
    assert runner.calls == []


def test_spawn_watcher_skips_a_live_watcher(tmp_path):
    """A second hide reuses the running watcher instead of stacking one."""
    W.watch_pid_path(tmp_path).write_text(f"{os.getpid()}\n", encoding="utf-8")
    spawns: list[list[str]] = []

    def fake_popen(argv, **kwargs):
        spawns.append(list(argv))
        raise AssertionError("watcher must not be spawned twice")

    assert W.spawn_watcher(root=tmp_path, popen=fake_popen) is False
    assert spawns == []


def test_spawn_watcher_starts_a_detached_watch_and_records_its_pid(tmp_path):
    """The spawned command is this module's watch subcommand, fully detached."""
    class FakeChild:
        pid = 4242

    captured: dict[str, object] = {}

    def fake_popen(argv, **kwargs):
        captured["argv"] = list(argv)
        captured["kwargs"] = kwargs
        return FakeChild()

    assert W.spawn_watcher(root=tmp_path, popen=fake_popen) is True
    argv = captured["argv"]
    assert argv[-3:] == ["--state-root", str(tmp_path), "watch"]
    assert captured["kwargs"]["start_new_session"] is True
    assert captured["kwargs"]["stdout"] is subprocess.DEVNULL
    assert W.watch_pid_path(tmp_path).read_text(encoding="utf-8").strip() == "4242"


def test_show_command_reports_restored_and_waiting(tmp_path, capsys):
    """The show subcommand prints both counts for the hotkey wrapper."""
    W.write_hidden_state([_hidden("100001", "acc-claude-90b3c9092ac4")], tmp_path)
    parser = W.build_parser()
    args = parser.parse_args(["--state-root", str(tmp_path), "show"])
    original = W.show_hidden

    def fake_show(*, when_ready=False, root=None):
        assert when_ready is False
        W.write_hidden_state([], root)
        return [_hidden("100001", "acc-claude-90b3c9092ac4")]

    W.show_hidden = fake_show  # type: ignore[assignment]
    try:
        assert args.handler(args) == 0
    finally:
        W.show_hidden = original  # type: ignore[assignment]
    out = capsys.readouterr().out
    assert "restored=1" in out
    assert "waiting=0" in out
