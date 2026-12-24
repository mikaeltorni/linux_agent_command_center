"""Live bookmark lookup asks tmux once, however many bookmarks are saved."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import tracker_sessions
from test_acc_rate_limit_refresh import load_tracker_module


def _fake_tmux(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, live: list[str]) -> Path:
    """Install a tmux stand-in that records each call.

    Parameters: tmp_path - isolated directory; monkeypatch - pytest patcher;
        live - session names reported as running.
    Returns: file holding one line per tmux call.
    """
    print(f"tmp_path={tmp_path} live={live}")
    calls, names, binary = tmp_path / "calls", tmp_path / "names", tmp_path / "bin" / "tmux"
    calls.touch()
    names.write_text("".join(f"{name}\n" for name in live), encoding="utf-8")
    binary.parent.mkdir()
    binary.write_text(
        "#!/bin/sh\n"
        f"echo \"$1\" >> '{calls}'\n"
        "case \"$1\" in\n"
        f"  list-sessions) cat '{names}' ;;\n"
        f"  has-session) grep -qxF -- \"$3\" '{names}' ;;\n"
        "esac\n",
        encoding="utf-8",
    )
    binary.chmod(0o755)
    monkeypatch.setenv("PATH", f"{binary.parent}:/usr/bin:/bin")
    print(calls)
    return calls


def _save_bookmarks(root: Path, names: list[str]) -> None:
    """Write a session registry holding one bookmark per tmux name.

    Parameters: root - tracker state directory; names - bookmarked tmux names.
    Returns: None.
    """
    print(f"root={root} names={len(names)}")
    path = tracker_sessions.registry_path(root)
    path.parent.mkdir(parents=True)
    rows = {
        f"s{index}": {"session_id": f"s{index}", "kind": "claude", "tmux_name": name}
        for index, name in enumerate(names)
    }
    path.write_text(json.dumps({"sessions": rows}), encoding="utf-8")
    print(None)


@pytest.mark.parametrize(
    ("live", "exclude", "expected"),
    [
        (["acc-claude-3", "acc-claude-7", "unrelated"], None, {"acc-claude-3", "acc-claude-7"}),
        (["acc-claude-3", "acc-claude-7"], "acc-claude-3", {"acc-claude-7"}),
        ([], None, set()),
    ],
    ids=["some-live", "excluded", "none-live"],
)
def test_live_lookup_uses_one_tmux_call(tmp_path, monkeypatch, live, exclude, expected) -> None:
    """Return only running bookmarks and ask tmux a single time.

    Parameters: tmp_path - isolated directory; monkeypatch - pytest patcher;
        live - running session names; exclude - skipped name; expected - names returned.
    Returns: None.
    """
    print(f"live={live} exclude={exclude} expected={expected}")
    calls = _fake_tmux(tmp_path, monkeypatch, live)
    _save_bookmarks(tmp_path / "state", ["", *(f"acc-claude-{n}" for n in range(40))])
    rows = tracker_sessions.live_wrapped_sessions(tmp_path / "state", exclude_tmux_name=exclude)
    assert {row["tmux_name"] for row in rows} == expected
    assert calls.read_text(encoding="utf-8").split() == ["list-sessions"]
    print(None)


@pytest.mark.parametrize(
    ("live", "expected"),
    [(["acc-codex-3"], True), (["acc-codex-4"], False), ([], False)],
    ids=["same-account", "other-account", "none-live"],
)
def test_account_live_check_uses_one_tmux_call(tmp_path, monkeypatch, live, expected) -> None:
    """The rate-limit worker checks an account without probing every bookmark.

    Parameters: tmp_path - isolated directory; monkeypatch - pytest patcher;
        live - running session names; expected - whether account 1 is in use.
    Returns: None.
    """
    print(f"live={live} expected={expected}")
    tracker = load_tracker_module()
    calls = _fake_tmux(tmp_path, monkeypatch, live)
    rows = [
        {"kind": "codex", "tmux_name": f"acc-codex-{n}", "launch_env": {tracker.ACC_CODEX_INSTANCE_ENV: "1" if n == 3 else "2"}}
        for n in range(40)
    ]
    monkeypatch.setattr(tracker, "list_sessions", lambda: rows)
    monkeypatch.setattr(tracker, "load_state", lambda: {"agents": {}})
    monkeypatch.setattr(tracker, "all_processes", lambda: {})
    monkeypatch.setattr(tracker, "_status_poller_panes", lambda: set())
    account = {"id": 1, "home": str(tmp_path / "account-1")}
    assert tracker._codex_account_has_live_instance(account) is expected
    assert calls.read_text(encoding="utf-8").split() == ["list-sessions"]
    print(None)
