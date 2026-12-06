"""Public regressions for the normally launched setup-project session."""

import json
import subprocess
from types import SimpleNamespace

import pytest

from test_agent_tracker_runtime import load_tracker_module
from tracker_phrase_automation import add_phrase_automation_in_progress_note


REPORTED_PROMPT = (
    "lets make sure that the repo has MIT license and the disclaimer is at the beginning, "
    "just report this but down change it. Then we should start testing this repo on the VM "
    "that it works, however lets first refactor it fully to make it release ready and make "
    "it rust if it isnt fully already. The installer should have the options and perhaps "
    "from the ACC or whereever it is we could configure multiple codex instances here for "
    "example cx1-cx3, and claude etc. I think it should belong here tbh, this should be "
    "installable barebones without the ACC yet."
)


@pytest.mark.parametrize("prefix, indent", [("", None), ("", 2), ("self=<NotesStore object>\nProjectDocument(projects=[])\nNone\n", None)])
def test_note_bridge_keeps_linkage_after_diagnostics(prefix, indent):
    """Retain the final machine reply without creating a duplicate note.

    Parameters: prefix - observed diagnostic output preceding the JSON reply; indent - optional multiline JSON formatting.
    Returns: None.
    """
    print(f"prefix={prefix} indent={indent}")
    calls = []
    reply = {"note_id": "existing-note", "notes_file": "/tmp/notes.json", "similar_notes": []}
    result = add_phrase_automation_in_progress_note(
        REPORTED_PROMPT,
        project_path="/repo/linux_codex_claude_code_setup",
        harness="ca",
        model="gpt-6.1-sol",
        effort="high",
        runner=lambda argv: calls.append(argv) or subprocess.CompletedProcess(
            argv, 0, prefix + json.dumps(reply, indent=indent) + "\n", ""
        ),
    )
    assert result == ("existing-note", "/tmp/notes.json")
    assert len(calls) == 1
    assert calls[0][calls[0].index("--text") + 1] == REPORTED_PROMPT
    print(None)


@pytest.mark.parametrize("stdout, returncode", [
    ("", 0), ("not JSON", 0), ("[]", 0), ("{}", 0),
    ('{"note_id": null, "notes_file": "/tmp/n"}', 0),
    ('{"note_id": "n", "notes_file": []}', 0),
    ('{"note_id": "  ", "notes_file": "/tmp/n"}', 0),
    ('{"note_id": "n", "notes_file": "/tmp/n"}\ntrailing garbage', 0),
    ('{"note_id": "n", "notes_file": "/tmp/n"}', 1),
])
def test_note_bridge_rejects_failed_or_missing_final_reply(stdout, returncode):
    """Fail closed when the command or its final linkage reply is unusable.

    Parameters: stdout - bridge output; returncode - bridge process result.
    Returns: None.
    """
    print(f"stdout={stdout} returncode={returncode}")
    assert add_phrase_automation_in_progress_note(
        "simple prompt",
        runner=lambda argv: subprocess.CompletedProcess(argv, returncode, stdout, ""),
    ) == ("", "")
    print(None)


def test_launch_attaches_diagnostic_bridge_reply_once(monkeypatch):
    """Forward recovered note ownership into the persistent session environment.

    Parameters: monkeypatch - isolated bridge execution and session context.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    tracker = load_tracker_module()
    calls = []
    env = {}
    monkeypatch.setattr(tracker, "inside_tracked_agent_session", lambda: False)
    monkeypatch.setattr(
        tracker, "add_phrase_automation_in_progress_note",
        lambda text, **kwargs: add_phrase_automation_in_progress_note(
            text, **kwargs,
            runner=lambda argv: calls.append(argv) or subprocess.CompletedProcess(
                argv, 0,
                'self=<NotesStore>\nNone\n{"note_id": "restored", "notes_file": "/tmp/notes.json"}\n',
                "",
            ),
        ),
    )
    tracker.attach_phrase_automation_linkage(
        "codex", "/repo/linux_codex_claude_code_setup", env,
        note_text=REPORTED_PROMPT, model="gpt-6.1-sol", reasoning_effort="high", resume=False,
    )
    assert env == {
        "PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID": "restored",
        "PHRASE_AUTOMATION_NOTES_FILE": "/tmp/notes.json",
    }
    tracker.attach_phrase_automation_linkage(
        "codex", "/repo/linux_codex_claude_code_setup", env,
        note_text="follow up", model="gpt-6.1-sol", reasoning_effort="high", resume=True,
    )
    assert len(calls) == 1
    assert env["PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID"] == "restored"
    print(None)


@pytest.mark.parametrize("status, detail, succeeds, expected_calls", [
    ("error", "HTTP 429: Provider returned error", True, 2),
    ("rate_limited", "upstream temporarily rate limited", True, 2),
    ("error", "HTTP 429: Provider returned error", False, 2),
    ("no_key", "no OPENROUTER_API_KEY", False, 1),
    ("out_of_credits", "HTTP 402", False, 1),
    ("error", "HTTP 401", False, 1),
])
def test_public_launch_retries_only_transient_title_failure(
    monkeypatch, tmp_path, status, detail, succeeds, expected_calls
):
    """Recover an upstream throttle while preserving bounded fallback behavior.

    Parameters: monkeypatch - isolated effects; tmp_path - isolated project; status - initial helper status; detail - provider diagnostic; succeeds - whether a second call succeeds; expected_calls - bounded helper count.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} status={status} detail={detail} succeeds={succeeds} expected_calls={expected_calls}")
    tracker = load_tracker_module()
    project = tmp_path / "linux_codex_claude_code_setup"
    project.mkdir()
    titled, calls, launched, workers = [], [], [], []
    run = subprocess.run
    which = tracker.shutil.which
    monkeypatch.setenv("AGENT_COMMAND_CENTER_USE_EXTERNAL_KITTY_DESCRIPTION", "1")
    monkeypatch.setattr(tracker.shutil, "which", lambda name: "/fake/description" if name == "kitty-terminal-description" else which(name))
    monkeypatch.setattr(tracker, "resolve_project_root", lambda *args: str(project))
    monkeypatch.setattr(tracker, "apply_codex_instance_arg", lambda args: None)
    monkeypatch.setattr(tracker, "goal_default_enabled", lambda: False)
    monkeypatch.setattr(tracker, "read_pending_tty_paste", lambda: "")
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda title, **_kw: titled.append(title))
    monkeypatch.setattr(tracker, "subprocess", SimpleNamespace(**{
        **vars(tracker.subprocess),
        "Popen": lambda command, **_kw: workers.append(command),
    }))
    monkeypatch.setattr(tracker, "launch_agent", lambda *args, **kwargs: launched.append((args, kwargs)) or 0)
    monkeypatch.setattr(tracker, "launch_feature_key", lambda: "isolated-session")
    monkeypatch.setattr(tracker.time, "sleep", lambda seconds: None)

    def respond(argv, **kwargs):
        """Return provider replies only for the description subprocess.

        Parameters: argv - subprocess command; kwargs - subprocess options.
        Returns: simulated helper reply or actual local read-only subprocess result.
        """
        print(f"argv={argv} kwargs={kwargs}")
        if argv[0] == "/fake/description":
            calls.append(argv)
            payload = {"status": status, "detail": detail, "label": "", "title": "fallback"}
            if len(calls) > 1 and succeeds:
                payload = {"status": "ok", "label": "Prepare release", "title": "Prepare release"}
            result = subprocess.CompletedProcess(argv, 0, json.dumps(payload), "")
        else:
            result = run(argv, **kwargs)
        print(result)
        return result

    monkeypatch.setattr(tracker.subprocess, "run", respond)
    assert tracker.main(["ca", REPORTED_PROMPT]) == 0
    assert len(launched) == 1
    assert calls == []
    assert titled == ["Task - no worktree"]
    command, = workers
    assert tracker.main(command[1:]) == 0
    assert len(calls) == expected_calls
    if succeeds:
        assert titled == ["Task - no worktree", "Prepare release - no worktree"]
        assert tracker.read_project_feature_label(str(project), "isolated-session") == "Prepare release"
    else:
        assert titled == ["Task - no worktree", "Task - no worktree"]
        assert tracker.read_project_feature_label(str(project), "isolated-session") == ""
    print(None)
