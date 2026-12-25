"""Cases of the native Vibe hook that the general Vibe tests do not reach."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from rust_tools import tool_path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def hook(home: Path, payload: dict, tracker: str, **environment: str) -> tuple[int, list[str]]:
    """Send one event with a fake tracker that records its arguments.

    Parameters: home - test home; payload - hook event; tracker - extra shell lines; environment - extra variables.
    Returns: the exit status and the recorded calls, one per line.
    """
    print(f"home={home} event={payload.get('hook_event_name')} environment={environment}")
    program = home / ".local/bin/codex-agent-tracker"
    program.parent.mkdir(parents=True, exist_ok=True)
    program.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "$HOME/calls"\n{tracker}\n', encoding="utf-8")
    program.chmod(0o755)
    done = subprocess.run(
        [tool_path("acc-vibe-hook")], input=json.dumps(payload), text=True, capture_output=True, timeout=30,
        env={"PATH": os.defpath, "HOME": str(home), "ACC_RUN_ID": "vibe-run", **environment},
    )
    calls = home / "calls"
    result = done.returncode, calls.read_text(encoding="utf-8").splitlines() if calls.exists() else []
    print(f"status={result[0]} calls={len(result[1])}")
    return result


def test_a_very_long_prompt_still_starts_the_turn(tmp_path):
    """Linux limits one argument to 128 KiB, which must not lose the turn.

    Parameters: tmp_path - test home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    status, calls = hook(tmp_path, {"hook_event_name": "pre_agent", "turn_id": "t1", "prompt": "é\0" * 100_000}, "")
    assert status == 0 and len(calls) == 1
    assert calls[0].startswith("turn-start --token vibe-run --turn-id t1 --prompt éé")
    print(None)


def test_the_hook_does_not_wait_for_background_children(tmp_path):
    """The tracker may leave a speech process running after it returns.

    Parameters: tmp_path - test home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    started = time.monotonic()
    status, calls = hook(tmp_path, {"hook_event_name": "post_agent", "turn_id": "t1"}, "sleep 8 &")
    assert status == 0 and calls == ["turn-complete --token vibe-run --status 0 --turn-id t1"]
    assert time.monotonic() - started < 6
    print(None)


def test_a_failed_turn_with_a_unicode_line_separator_is_found(tmp_path):
    """U+2028 inside a JSON string does not end the journal line.

    Parameters: tmp_path - test home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    (tmp_path / "s/journal").mkdir(parents=True)
    latest = {"id": "t9", "sessionId": "s", "status": "failed", "error": "a\u2028b"}
    record = {"type": "projection_delta", "payload": {"delta": [{"state": {"latestTurn": latest}}]}}
    (tmp_path / "s/journal/1.jsonl").write_text(json.dumps(record, ensure_ascii=False) + "\n", encoding="utf-8")
    event = {"hook_event_name": "notification", "notification_type": "turn_failed", "session_id": "s",
             "transcript_path": str(tmp_path / "s")}
    assert hook(tmp_path, event, "") == (0, ["turn-complete --token vibe-run --turn-id t9 --status 1"])
    print(None)


def test_a_long_plan_identity_is_reminded_once(tmp_path):
    """Many subagent plans make a long receipt, which must still match.

    Parameters: tmp_path - test home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    plan = tmp_path / "plan.md"
    plan.write_text("## Tasks\n| 1 | Investigate | in_progress | now |\n", encoding="utf-8")
    (tmp_path / "plan.agents").mkdir()
    children = [tmp_path / f"plan.agents/{n}.md" for n in range(12)]
    past = time.time_ns() - 3600 * 10**9
    for child in children:
        child.write_text("", encoding="utf-8")
    for path in (plan, *children):
        os.utime(path, ns=(past, past))
    (tmp_path / "plan.request.json").write_text(
        json.dumps({"requested_at_ns": past - 1, "plan_requested_at_ns": past - 1, "mode": "task"}), encoding="utf-8")
    event = json.dumps({"hook_event_name": "post_tool", "tool_status": "success"})
    replies = [subprocess.run(
        [tool_path("acc-vibe-hook"), "--workflow-checkpoint"], input=event, text=True, capture_output=True, check=True,
        env={"HOME": str(tmp_path), "ACC_WORKFLOW_FILE": str(plan)}).stdout for _ in range(2)]
    assert "overdue" in replies[0] and replies[1] == ""
    print(None)


def test_a_resumed_session_reopens_the_interrupted_turn(tmp_path, monkeypatch):
    """The hook asks the tracker which turn to reopen, only for the saved conversation.

    Parameters: tmp_path - test home; monkeypatch - import path.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.syspath_prepend(str(SCRIPTS))
    import tracker_sessions
    state = tmp_path / "state"
    tracker_sessions.record_session(kind="vibe", project_path="/repo", project_name="repo", summary="s",
                                    tmux_name="acc-vibe", session_id="a", root=state)
    event = {"hook_event_name": "session_start", "session_id": "native", "transcript_path": str(tmp_path / "native"),
             "source": "resume"}
    fake = '[ "$1" != vibe-resumed-turn ] || echo turn-7'
    environment = {"ACC_VIBE_SESSION_ID": "a", "ACC_TRACKER_STATE_DIR": str(state)}
    assert hook(tmp_path, event, fake, **environment) == (0, []), "the first start only saves the conversation"
    assert tracker_sessions.get_session("a", root=state)["runtime_session_id"] == "native"
    assert hook(tmp_path, event, fake, **environment) == (0, [
        f"vibe-resumed-turn --session a --transcript {tmp_path}/native", "turn-start --token vibe-run --turn-id turn-7"])
    print(None)


def test_the_tracker_prints_the_recovered_turn(tmp_path, monkeypatch):
    """The internal command gives the recovery result, or an empty line for an unknown session.

    Parameters: tmp_path - tracker state; monkeypatch - import path.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    code = ("import sys\nfrom importlib.machinery import SourceFileLoader\n"
            "tracker = SourceFileLoader('tracker', sys.argv[1]).load_module()\n"
            "tracker.recover_vibe_resumed_turn = lambda row, native, path, root: f\"{row['id']}-{native}\"\n"
            "tracker.get_session = lambda name: {'id': name} if name == 'a' else None\n"
            "sys.argv = ['t', 'vibe-resumed-turn', '--session', sys.argv[2], '--transcript', '/x/native']\n"
            "raise SystemExit(tracker.main())\n")
    for session, expected in (("a", "a-native\n"), ("b", "\n")):
        done = subprocess.run([sys.executable, "-c", code, SCRIPTS / "codex-agent-tracker", session], text=True,
                              capture_output=True, env={**os.environ, "PYTHONPATH": str(SCRIPTS), "ACC_TRACKER_STATE_DIR": str(tmp_path)})
        assert (done.returncode, done.stdout) == (0, expected), done.stderr[-600:]
    print(None)
