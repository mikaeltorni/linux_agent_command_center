"""Login resumes only unfinished work owned by the reopened conversation."""

import json
from unittest.mock import Mock

import pytest

import acc_runtime_history
import agent_status_publisher
import agent_workflow_status
import session_worktree
import tracker_sessions as sessions


@pytest.mark.parametrize("request_fields,completion,event,goal,expected", [
    ({}, {}, "task_started", False, True),
    ({"mode": "question"}, {}, "task_started", False, False),
    ({"awaiting_input": True}, {}, "task_started", False, False),
    ({"boot_continuation_ns": 2**62}, {}, "task_started", False, False),
    ({"turn_id": "other"}, {}, "task_started", False, False),
    ({}, {"outcome": "Complete"}, "task_started", False, False),
    ({}, {"outcome": "Interrupted"}, "task_started", False, False),
    ({}, {"outcome": "Interrupted", "shutdown_interrupted": True}, "turn_aborted", False, True),
    ({}, {}, "turn_aborted", False, False),
    ({}, {}, "task_started", True, False),
])
def test_restore_provider_at_login(tmp_path, monkeypatch, request_fields, completion, event, goal, expected):
    """Check continuation arguments in the recreated pane against saved workflow evidence.
    Parameters: tmp_path - isolated project; monkeypatch - provider and pane substitutions;
        request_fields - request overrides; completion - outcome fields; event - native event;
        goal - whether a goal is active; expected - whether to send the continuation.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} request_fields={request_fields} "
          f"completion={completion} event={event} goal={goal} expected={expected}")
    monkeypatch.setattr(agent_status_publisher, "codex_thread_has_active_goal", lambda row: goal)
    monkeypatch.setattr(session_worktree, "latest_provider_rollout_turn",
                        lambda *args: ("turn", 2.0, event, 3 * 10**9))
    argv = restore(tmp_path, monkeypatch, "qwen", request_fields, completion)
    assert (sessions.BOOT_CONTINUATION_PROMPT in argv) == expected
    print(None)


@pytest.mark.parametrize("kind,state,expected", [
    ("grok", "shutdown", "prompt"), ("grok", "interrupted", "none"),
    ("opencode", "open", "prompt"), ("opencode", "interrupted", "none"),
    ("vibe", "complete", "finish"), ("vibe", "open", "watch"), ("vibe", "prompt", "prompt"),
])
def test_native_login_turn(tmp_path, monkeypatch, kind, state, expected):
    """Distinguish provider completion, deferred recovery and immediate continuation.
    Parameters: tmp_path - isolated tracker root; monkeypatch - pane and history mocks;
        kind - provider; state - native turn state; expected - required effect.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} kind={kind} state={state} expected={expected}")
    finish, submit = Mock(), Mock(return_value=True)
    monkeypatch.setattr(agent_workflow_status, "finish_registered_workflow", finish)
    monkeypatch.setattr(sessions, "_submit_boot_prompt", submit)
    monkeypatch.setattr(sessions, "vibe_projection_checkpoint", lambda *args, **kwargs: None)
    lookup = lambda *args, **kwargs: (state, 3 * 10**9)
    monkeypatch.setattr(session_worktree, "grok_recovery_turn_state", lookup)
    monkeypatch.setattr(session_worktree, "vibe_turn_recovery_state", lookup)
    monkeypatch.setattr(acc_runtime_history, "opencode_recovery_turn_state", lookup)
    argv = restore(tmp_path, monkeypatch, kind, {}, {})
    assert (sessions.BOOT_CONTINUATION_PROMPT in argv) == (expected == "prompt")
    assert finish.call_count == int(expected == "finish")
    assert submit.call_count == int(expected == "watch")
    print(None)


def restore(tmp_path, monkeypatch, kind, request_fields, completion):
    """Reopen one bookmark through the public login path with a dummy pane.
    Parameters: tmp_path - isolated tracker root; monkeypatch - launch substitutions;
        kind - provider; request_fields - request overrides; completion - outcome fields.
    Returns: restored pane arguments.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} kind={kind} "
          f"request_fields={request_fields} completion={completion}")
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    plan = tmp_path / "tmp/workflow/saved.md"
    plan.parent.mkdir(parents=True)
    plan.write_text("# Workflow")
    plan.with_suffix(".request.json").write_text(json.dumps({
        "requested_at_ns": 10**9, "turn_id": "turn", **request_fields,
    }))
    if completion:
        plan.with_suffix(".completion.json").write_text(json.dumps({
            "requested_at_ns": 10**9, "completed_at_ns": 3 * 10**9, **completion,
        }))
    sessions.record_session(kind=kind, project_path=str(tmp_path), project_name="repo",
                            summary="sample", tmux_name="pane", session_id="saved", root=tmp_path,
                            launch_command=[kind], runtime_session_id="native",
                            launch_env={"ACC_WORKFLOW_FILE": str(plan)})
    create = Mock(return_value=0)
    monkeypatch.setattr(sessions, "tmux_has_session", lambda name: False)
    monkeypatch.setattr(sessions, "create_tmux_agent_session", create)
    monkeypatch.setattr(agent_workflow_status, "previous_shutdown_interrupted", lambda *args: False)
    assert sessions.restore_session("saved", tmp_path, boot_restore=True,
                                    runtime_id_validator=lambda row, candidate: candidate == "native")
    argv = create.call_args.args[2]
    assert "native" in argv
    print("result=<redacted pane arguments>")
    return argv


@pytest.mark.parametrize("screens,expected", [
    (["%5 12 0 1\n──\n > \n\n──"], True),
    (["%5 12 1 1\n──\n>\n──"], False),
    (["%5 12 0 1\n──\n> draft\n──", "%5 13 0 1\n──\n>\n──"], False),
    (["%5 12 0 0\n──\n>\n──", "invalid"], False),
])
def test_restore_vibe_composer(tmp_path, monkeypatch, screens, expected):
    """Send only to the same detached empty Vibe editor after recovery.
    Parameters: tmp_path - isolated tracker; monkeypatch - process mocks;
        screens - synthetic pane snapshots; expected - whether input should be sent.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} screens=<fixture> expected={expected}")
    from types import SimpleNamespace
    from unittest.mock import patch

    monkeypatch.setattr(sessions, "vibe_projection_checkpoint", lambda *args, **kwargs: None)
    lookup = lambda *args, **kwargs: ("prompt" if "reopened_at_ns" in kwargs else "open", 3 * 10**9)
    monkeypatch.setattr(session_worktree, "vibe_turn_recovery_state", lookup)
    outputs = [*screens, "submitted"]
    run = Mock(side_effect=[SimpleNamespace(stdout=text, returncode=0) for text in outputs])
    with patch.object(sessions, "subprocess", SimpleNamespace(run=run, TimeoutExpired=TimeoutError)):
        restore(tmp_path, monkeypatch, "vibe", {}, {})
    calls = [call.args[0] for call in run.call_args_list]
    assert len(calls) == len(screens) + int(expected)
    assert all(cmd[:2] == ["tmux", "display-message"] for cmd in calls[:len(screens)])
    if expected:
        assert calls[-1][:5] == ["tmux", "if-shell", "-F", "-t", "%5"]
        assert "#{==:#{pane_pid},12}" in calls[-1][5]
        assert "#{alternate_on}" in calls[-1][5]
        assert sessions.BOOT_CONTINUATION_PROMPT in calls[-1][6]
    print(None)


@pytest.mark.parametrize("placeholder", ["Ask anything...", "Plan something..."])
def test_cline_composer_input(monkeypatch, placeholder):
    """Check both Cline placeholders and preserve shell punctuation in literal input.
    Parameters: monkeypatch - isolated tmux; placeholder - empty editor label.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} placeholder={placeholder}")
    from types import SimpleNamespace
    import shlex

    run = Mock(side_effect=[
        SimpleNamespace(stdout=f"%10 3 0 0\n{placeholder}", returncode=0),
        SimpleNamespace(stdout="submitted", returncode=0),
    ])
    monkeypatch.setattr(sessions.subprocess, "run", run)
    prompt = "continue 'saved' task"
    assert sessions._submit_boot_prompt("pane", prompt)
    argv = run.call_args.args[0]
    assert argv[:5] == ["tmux", "if-shell", "-F", "-t", "%10"]
    assert argv[5] == ("#{&&:#{==:#{session_attached},0},#{&&:#{==:#{pane_pid},3},"
                       "#{&&:#{==:#{pane_dead},0},#{==:#{pane_in_mode},0}}}}")
    assert argv[6] == (f"send-keys -t %10 -l {shlex.quote(prompt)} ; "
                       "send-keys -t %10 Enter ; display-message -p submitted")
    print(None)


def test_opencode_boot_continuation_launch_watches_draft_and_stamps_recovery():
    """Verify session-exec launch marks OpenCode boot continuation for draft submission and recovery stamp.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    import acc_native

    argv = [
        "opencode", "--standalone", "--auto", "--session", "ses-v2",
        "--prompt", sessions.BOOT_CONTINUATION_PROMPT,
    ]
    command, recover, watch_goal = acc_native.call(
        None, "session_lifecycle", action="command", command_action="launch",
        argv=argv, kind="opencode", pane="%42", launcher=False,
        continuation=sessions.BOOT_CONTINUATION_PROMPT,
    )
    assert command == argv
    assert recover is True
    assert watch_goal is True
    print(None)


def test_antigravity_boot_continuation_recovers_after_power_off_shutdown(tmp_path, monkeypatch):
    """Continue an Antigravity turn interrupted during a systemd-logind SHUTDOWN=power-off sequence.

    Parameters: tmp_path - isolated tracker root; monkeypatch - pane and journalctl mocks.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    from types import SimpleNamespace

    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    plan = tmp_path / "tmp/workflow/ag.md"
    plan.parent.mkdir(parents=True)
    plan.write_text("# Workflow")
    plan.with_suffix(".request.json").write_text(json.dumps({
        "requested_at_ns": 10**9, "turn_id": "turn-ag",
    }))
    plan.with_suffix(".completion.json").write_text(json.dumps({
        "requested_at_ns": 10**9, "completed_at_ns": 3 * 10**9, "outcome": "Interrupted",
    }))
    sessions.record_session(
        kind="antigravity", project_path=str(tmp_path), project_name="repo",
        summary="ag sample", tmux_name="pane-ag", session_id="ag", root=tmp_path,
        launch_command=["antigravity-acc", "--model", "gemini-4-neon-medium"],
        runtime_session_id="12345678-1111-2222-3333-000000000001",
        launch_env={"ACC_WORKFLOW_FILE": str(plan)},
    )
    create = Mock(return_value=0)
    monkeypatch.setattr(sessions, "tmux_has_session", lambda name: False)
    monkeypatch.setattr(sessions, "create_tmux_agent_session", create)
    records = [
        json.dumps({"_BOOT_ID": "boot-prev", "__REALTIME_TIMESTAMP": str(2 * 10**6), "SHUTDOWN": "power-off"}),
        json.dumps({"_BOOT_ID": "boot-prev", "__REALTIME_TIMESTAMP": str(4 * 10**6), "UNIT": "shutdown.target"}),
        json.dumps({"_BOOT_ID": "boot-prev", "__REALTIME_TIMESTAMP": str(5 * 10**6),
                    "MESSAGE_ID": agent_workflow_status.JOURNAL_STOP_MESSAGE_ID}),
    ]

    def fake_journalctl(cmd, **kwargs):
        """Return the power-off shutdown record only when SHUTDOWN=power-off is queried.

        Parameters: cmd - journalctl command argv; kwargs - subprocess options.
        Returns: SimpleNamespace with matching JSON lines.
        """
        print(f"cmd={cmd} kwargs=<redacted>")
        lines = records if "SHUTDOWN=power-off" in cmd else records[1:]
        result = SimpleNamespace(returncode=0, stdout="\n".join(lines) + "\n")
        print(result)
        return result

    monkeypatch.setattr(agent_workflow_status.subprocess, "run", fake_journalctl)
    assert sessions.restore_session(
        "ag", tmp_path, boot_restore=True,
        runtime_id_validator=lambda row, candidate: candidate == "12345678-1111-2222-3333-000000000001",
    )
    argv = create.call_args.args[2]
    assert "--prompt-interactive" in argv
    assert sessions.BOOT_CONTINUATION_PROMPT in argv
    print(None)


def test_antigravity_boot_continuation_launch_stamps_recovery():
    """Verify session-exec launch stamps recovery for Antigravity boot continuation prompts.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    import acc_native

    argv = [
        "antigravity-acc", "--conversation", "12345678-1111-2222-3333-000000000001",
        "--prompt-interactive", sessions.BOOT_CONTINUATION_PROMPT,
    ]
    command, recover, watch_goal = acc_native.call(
        None, "session_lifecycle", action="command", command_action="launch",
        argv=argv, kind="antigravity", pane="%43", launcher=False,
        continuation=sessions.BOOT_CONTINUATION_PROMPT,
    )
    assert command == argv
    assert recover is True
    assert watch_goal is False
    print(None)
