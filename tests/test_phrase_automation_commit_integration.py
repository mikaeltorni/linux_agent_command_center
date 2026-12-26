"""Tests for phrase_automation commit mark-done integration."""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest
from fake_phrase_automation import fake_pa
import tracker_phrase_automation as phrase
from tracker_test_support import locked_state_stub

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
TRACKER_PATH = SCRIPTS / "codex-agent-tracker"


def load_tracker_module(name: str = "codex_agent_tracker_phrase_commit"):
    """Load the codex-agent-tracker module under a unique name."""
    sys.path.insert(0, str(SCRIPTS))
    loader = SourceFileLoader(name, str(TRACKER_PATH))
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    loader.exec_module(module)
    return module


@pytest.fixture
def tracker():
    return load_tracker_module()


LINKED = {"phrase_automation_note_id": "note-abc", "phrase_automation_notes_file": "/tmp/notes.json"}
LINK_ARGUMENTS = ["--id", "note-abc", "--notes-file", "/tmp/notes.json"]


@pytest.mark.parametrize(
    ("agent", "message", "finished"),
    [
        (LINKED, "commit", True),
        (LINKED, "  commit \n", True),
        (LINKED, "comit", False),
        (LINKED, "commit this", False),
        (LINKED, "", False),
        (LINKED, None, False),
        ({}, "commit", False),
        ({"phrase_automation_note_id": "note-abc"}, "commit", False),
    ],
)
def test_only_an_exact_commit_finishes_a_linked_note(fake_pa, agent, message, finished):
    """Any other message or a missing link leaves the note alone.

    Parameters: fake_pa - recorded command; agent - tracked agent; message - prompt;
        finished - whether the note is finished.
    Returns: None.
    """
    print(f"fake_pa={fake_pa.folder} agent={agent} message={message} finished={finished}")
    assert phrase.maybe_mark_phrase_automation_note_done(agent, message) is finished
    assert fake_pa.calls == ([["mark-in-progress-done", *LINK_ARGUMENTS]] if finished else [])
    print(None)


def test_a_transfer_names_the_new_agent(fake_pa):
    """Every setting is sent, and an empty harness sends only the link.

    Parameters: fake_pa - recorded command.
    Returns: None.
    """
    print(f"fake_pa={fake_pa.folder}")
    logged = []
    transfer = phrase.mark_phrase_automation_note_transferred
    assert transfer(
        "note-abc", notes_file="/tmp/notes.json", harness="ca", model="gpt-6-astra",
        effort="high", codex_instance=2, worktree="/repo/wt", log=logged.append,
    )
    assert transfer("note-abc", notes_file="/tmp/notes.json", harness="cca", log=logged.append)
    assert transfer("note-abc", notes_file="/tmp/notes.json", model="ignored", log=logged.append)
    assert not transfer("note-abc", log=logged.append)
    start = ["mark-in-progress-transferred", *LINK_ARGUMENTS]
    assert fake_pa.calls == [
        [*start, "--harness", "ca", "--model", "gpt-6-astra", "--effort", "high",
         "--codex-instance", "2", "--worktree", "/repo/wt"],
        [*start, "--harness", "cca", "--model", "", "--effort", "", "--codex-instance", "0", "--worktree", ""],
        start,
    ]
    assert [line.split(" ", 2)[2] for line in logged] == [
        "ok note_id=note-abc receiver=ca",
        "ok note_id=note-abc receiver=cca",
        "ok note_id=note-abc receiver=(unchanged)",
        'skipped note_id="note-abc" notes_file=""',
    ]
    print(None)


def test_a_new_note_keeps_the_prompt_and_settings(fake_pa):
    """The prompt is one argument, and unset values are left out.

    Parameters: fake_pa - recorded command.
    Returns: None.
    """
    print(f"fake_pa={fake_pa.folder}")
    fake_pa.reply(json.dumps({"note_id": "note-abc", "notes_file": "/tmp/notes.json"}))
    add = phrase.add_phrase_automation_in_progress_note
    prompt = "quick idea\nwith 'quotes' $HOME é"
    assert add(
        f" {prompt} ", harness="cca", project_path="/repo/project", model="opus-test", effort="high"
    ) == ("note-abc", "/tmp/notes.json")
    assert add("next", harness=None) == ("note-abc", "/tmp/notes.json")
    assert add("  ") == ("", "")
    assert fake_pa.calls == [
        ["add-in-progress", "--text", prompt, "--harness", "cca", "--project-path", "/repo/project",
         "--model", "opus-test", "--effort", "high"],
        ["add-in-progress", "--text", "next"],
    ]
    print(None)


def test_a_failing_command_is_logged_and_harmless(fake_pa):
    """A failure returns no link and tells why.

    Parameters: fake_pa - recorded command.
    Returns: None.
    """
    print(f"fake_pa={fake_pa.folder}")
    fake_pa.reply(code=3, stderr="bridge failed\n")
    logged = []
    assert phrase.add_phrase_automation_in_progress_note("idea", log=logged.append) == ("", "")
    assert not phrase.maybe_mark_phrase_automation_note_done(LINKED, "commit", log=logged.append)
    assert logged == [
        "phrase_automation add-in-progress command failed status=3 stderr=bridge failed",
        "phrase_automation mark-done command failed note_id=note-abc status=3 stderr=bridge failed",
    ]
    print(None)


def test_the_source_folder_is_used_without_an_installed_command(fake_pa, tmp_path, monkeypatch):
    """A configured source folder replaces a missing command.

    Parameters: fake_pa - recorded command; tmp_path - source folder; monkeypatch - environment.
    Returns: None.
    """
    print(f"fake_pa={fake_pa.folder} tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.delenv("KBW_PROJECT_DIR", raising=False)
    assert phrase.phrase_automation_available()
    (fake_pa.folder / "pa").unlink()
    logged = []
    assert not phrase.phrase_automation_available()
    assert not phrase.maybe_mark_phrase_automation_note_done(LINKED, "commit", log=logged.append)
    assert "mark-done failed note_id=note-abc error=" in logged[0]
    (tmp_path / "main.py").write_text("import sys\nsys.exit(sys.argv[1] != 'mark-in-progress-done')\n")
    monkeypatch.setenv("KBW_PROJECT_DIR", str(tmp_path))
    assert phrase.phrase_automation_available()
    assert phrase.maybe_mark_phrase_automation_note_done(LINKED, "commit")
    print(None)


def test_cmd_start_persists_phrase_automation_linkage(monkeypatch, tracker):
    monkeypatch.setenv("KBW_IN_PROGRESS_NOTE_ID", "linked-note")
    monkeypatch.setenv("KBW_NOTES_FILE", "/tmp/notes.json")
    state = {"agents": {}}

    monkeypatch.setattr(tracker, "locked_state", locked_state_stub(state))
    monkeypatch.setattr(tracker, "announce_start_async", lambda *args, **kwargs: None)

    tracker.cmd_start(
        argparse.Namespace(
            token="tok-1",
            label="Agent",
            kind="codex",
            pid=1234,
            cwd="/repo",
            command="ca test",
            voice="",
            codex_home="",
            lmstudio_model="",
            model_name="",
            project_path="/repo",
            project_name="Repo",
            completion_message="",
            feature_key="",
            instance_number="",
            agent_display="",
            queue_id="",
            followup_chain="",
            kitty_window_id="",
            terminal_device="",
            quiet=True,
        )
    )
    stored = state["agents"]["tok-1"]
    assert stored["phrase_automation_note_id"] == "linked-note"
    assert stored["phrase_automation_notes_file"] == "/tmp/notes.json"


def test_launch_agent_registers_raw_note_linkage_and_skips_resume(monkeypatch, tracker):
    """Fresh launches link once; resume launches do not duplicate the note."""
    state = {"agents": {}}
    launches: list[dict[str, str]] = []
    additions: list[dict[str, object]] = []

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Repo")
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda *args: 1)
    monkeypatch.setattr(tracker, "agent_metadata_env", lambda *args: {})
    monkeypatch.setattr(tracker, "locked_state", locked_state_stub(state))
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, project_path, env, command: launches.append(env.copy()),
    )

    def fake_add(text, **kwargs):
        additions.append({"text": text, **kwargs})
        return ("note-xyz", "/tmp/notes.json")

    monkeypatch.setattr(tracker, "add_phrase_automation_in_progress_note", fake_add)

    tracker.launch_agent(
        "codex",
        "enriched prompt that must not be stored",
        note_text="the user's original idea",
        model="gpt-test",
        reasoning_effort="low",
    )
    tracker.launch_agent("codex", "resume text", resume=True, note_text="duplicate")

    assert len(additions) == 1
    assert additions[0]["text"] == "the user's original idea"
    assert additions[0]["harness"] == "ca"
    assert additions[0]["model"] == "gpt-test"
    assert additions[0]["effort"] == "low"
    assert launches[0]["KBW_IN_PROGRESS_NOTE_ID"] == "note-xyz"
    assert "KBW_IN_PROGRESS_NOTE_ID" not in launches[1]


def test_launch_agent_preserves_notes_menu_linkage_without_duplicate(monkeypatch, tracker):
    """When phrase-automation already linked the launch, do not create another note."""
    state = {"agents": {}}
    launches: list[dict[str, str]] = []
    additions: list[dict[str, object]] = []

    def prelinked_env(*_args, **_kwargs):
        return {
            "KBW_IN_PROGRESS_NOTE_ID": "note-from-menu",
            "KBW_NOTES_FILE": "/tmp/session-notes.json",
        }

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Repo")
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda *args: 1)
    monkeypatch.setattr(tracker, "agent_metadata_env", prelinked_env)
    monkeypatch.setattr(tracker, "locked_state", locked_state_stub(state))
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, project_path, env, command: launches.append(env.copy()),
    )
    monkeypatch.setattr(
        tracker,
        "add_phrase_automation_in_progress_note",
        lambda text, **kwargs: additions.append({"text": text, **kwargs}) or ("bad", "/tmp/x"),
    )

    tracker.launch_agent(
        "codex",
        "enriched prompt",
        note_text="same task text from notes menu",
        model="gpt-test",
        reasoning_effort="medium",
    )

    assert additions == []
    assert launches[0]["KBW_IN_PROGRESS_NOTE_ID"] == "note-from-menu"
    assert launches[0]["KBW_NOTES_FILE"] == "/tmp/session-notes.json"


def test_all_supported_terminal_harnesses_have_a_note_mapping(tracker):
    """Every requested terminal front-end maps to Phrase Automation metadata.

    Parameters: tracker - loaded ACC tracker.
    Returns: None.
    """
    print(f"tracker={tracker}")
    assert tracker.AGENT_HARNESS_FOR_KIND == {
        "codex": "ca",
        "openrouter": "oa",
        "nvidia": "na",
        "claude": "cca",
        "cline": "cla",
        "grok": "ga",
        "qwen": "qa",
        "opencode": "oca",
        "vibe": "va",
        "antigravity": "aa",
    }
    print(None)


def test_codex_front_end_passes_raw_prompt_to_shared_note_registration(
    monkeypatch, tracker
):
    """Prompt forwarding must not change the text stored in notes."""
    captured: dict[str, object] = {}
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(
        tracker,
        "prompt_from_args_or_stdin",
        lambda parts, allow_empty=False: "raw idea words",
    )
    monkeypatch.setattr(tracker, "should_prefix_goal", lambda *args: False)
    monkeypatch.setattr(
        tracker,
        "inject_programming_instructions",
        lambda prompt, path, kind="codex": "enriched by shared context",
    )
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda kind, prompt, **kwargs: captured.update(
            {"kind": kind, "prompt": prompt, **kwargs}
        )
        or 127,
    )

    result = tracker.cmd_launch_codex(
        argparse.Namespace(
            prompt=["raw", "idea"],
            reasoning_effort="low",
            model="",
            supergoal_repo="",
            command="ca",
            goal=False,
            no_goal=False,
            kind="codex",
        )
    )

    assert result == 127
    assert captured["prompt"] == "raw idea words"
    assert captured["note_text"] == "raw idea words"
    assert captured["resume"] is False


def test_qwen_front_end_carries_raw_prompt_through_the_queue(monkeypatch, tracker):
    """Queued ``qa`` launches persist the raw prompt before waiting for a slot."""
    captured: dict[str, object] = {}
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Repo")
    monkeypatch.setattr(
        tracker,
        "prompt_from_args_or_stdin",
        lambda parts, allow_empty=False: "raw qa idea",
    )
    monkeypatch.setattr(tracker, "should_prefix_goal", lambda *args: False)
    monkeypatch.setattr(
        tracker,
        "inject_programming_instructions",
        lambda prompt, path, kind="qwen": "enriched qa prompt",
    )
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda *args: None)
    monkeypatch.setattr(
        tracker,
        "queue_qwen_turn",
        lambda prompt, **kwargs: captured.update({"prompt": prompt, **kwargs}) or 127,
    )

    result = tracker.cmd_queue_qwen(
        argparse.Namespace(
            prompt=["raw", "qa", "idea"],
            goal=False,
            no_goal=True,
            no_skills=True,
            supergoal_repo="",
            command="qa",
            commit_mode=False,
            reasoning_effort="high",
        )
    )

    assert result == 127
    assert captured["prompt"] == "raw qa idea"
    assert captured["note_text"] == "raw qa idea"
    assert captured["reasoning_effort"] == "high"
    assert captured["no_skills"] is True


def test_opencode_front_end_uses_raw_prompt_for_note_registration(
    monkeypatch, tracker
):
    """The ``oca`` path records and forwards the raw prompt.

    Parameters: monkeypatch - launch overrides; tracker - loaded tracker module.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tracker={tracker.__name__}")
    state = {"agents": {}}
    captured: dict[str, object] = {}

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    # The default free model only launches in a verified public repository.
    monkeypatch.setattr(tracker, "verify_public_repository", lambda _path: (True, "acme/repo"))
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Repo")
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda *args: 1)
    monkeypatch.setattr(tracker, "agent_metadata_env", lambda *args: {})
    monkeypatch.setattr(tracker, "locked_state", locked_state_stub(state))
    monkeypatch.setattr(
        tracker,
        "prompt_from_args_or_stdin",
        lambda parts, allow_empty=False: "raw open code",
    )
    monkeypatch.setattr(
        tracker,
        "inject_programming_instructions",
        lambda prompt, path, kind="opencode": "enriched",
    )
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda *args: None)
    monkeypatch.setattr(tracker, "exec_agent_command", lambda *args: None)
    monkeypatch.setattr(
        tracker,
        "attach_phrase_automation_linkage",
        lambda *args, **kwargs: captured.update(kwargs),
    )

    result = tracker.cmd_launch_opencode(
        argparse.Namespace(
            prompt=["raw", "open", "code"],
            goal=False,
            no_goal=True,
            model="",
            opencode_variant=None,
            commit_mode=False,
        )
    )

    assert result == 127
    assert captured["note_text"] == "raw open code"
    assert captured["resume"] is False
    print(None)


def _codex_user_message_state(tmp_path, agent_fields: dict) -> tuple[dict, Path]:
    path = tmp_path / "rollout.jsonl"
    state = {
        "agents": {
            "codex-run": {
                "token": "codex-run",
                "kind": "codex",
                "cwd": "/project",
                **agent_fields,
            }
        },
        "session_context": {str(path): {"cwd": "/project"}},
    }
    return state, path


def _user_message_line(message: str, timestamp: str) -> str:
    return json.dumps(
        {
            "timestamp": timestamp,
            "type": "event_msg",
            "payload": {"type": "user_message", "message": message},
        }
    )


def test_user_message_linked_commit_triggers_one_mark_done(
    monkeypatch, tracker, tmp_path, fake_pa
):
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda *args, **kwargs: None)

    state, path = _codex_user_message_state(
        tmp_path,
        {
            "phrase_automation_note_id": "note-1",
            "phrase_automation_notes_file": str(tmp_path / "notes.json"),
        },
    )
    tracker.process_session_line(state, path, _user_message_line("commit", "2026-06-10T12:00:00Z"))
    assert len(fake_pa.calls) == 1
    assert fake_pa.calls[0][-4:] == ["--id", "note-1", "--notes-file", str(tmp_path / "notes.json")]


def test_user_message_linked_comit_triggers_no_mark_done(
    monkeypatch, tracker, tmp_path, fake_pa
):
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda *args, **kwargs: None)

    state, path = _codex_user_message_state(
        tmp_path,
        {
            "phrase_automation_note_id": "note-1",
            "phrase_automation_notes_file": str(tmp_path / "notes.json"),
        },
    )
    tracker.process_session_line(state, path, _user_message_line("comit", "2026-06-10T12:00:00Z"))
    assert fake_pa.calls == []


def test_user_message_unlinked_commit_triggers_no_mark_done(
    monkeypatch, tracker, tmp_path, fake_pa
):
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda *args, **kwargs: None)

    state, path = _codex_user_message_state(tmp_path, {})
    tracker.process_session_line(state, path, _user_message_line("commit", "2026-06-10T12:00:00Z"))
    assert fake_pa.calls == []


def _turn_start_state(agent_fields: dict) -> dict:
    return {
        "agents": {
            "claude-run": {
                "token": "claude-run",
                "kind": "claude",
                "label": "Claude",
                **agent_fields,
            }
        }
    }


def _patch_turn_start(monkeypatch, tracker, state):
    monkeypatch.setattr(tracker, "locked_state", locked_state_stub(state))
    monkeypatch.setattr(tracker, "announce_prompt_start_async", lambda *args, **kwargs: None)


def test_turn_start_linked_commit_triggers_one_mark_done(
    monkeypatch, tracker, fake_pa
):
    state = _turn_start_state(
        {
            "phrase_automation_note_id": "note-2",
            "phrase_automation_notes_file": "/tmp/notes.json",
        }
    )
    _patch_turn_start(monkeypatch, tracker, state)

    tracker.cmd_turn_start(argparse.Namespace(token="claude-run", prompt="commit"))
    assert len(fake_pa.calls) == 1
    assert fake_pa.calls[0][-4:] == ["--id", "note-2", "--notes-file", "/tmp/notes.json"]


def test_turn_start_linked_comit_triggers_no_mark_done(
    monkeypatch, tracker, fake_pa
):
    state = _turn_start_state(
        {
            "phrase_automation_note_id": "note-2",
            "phrase_automation_notes_file": "/tmp/notes.json",
        }
    )
    _patch_turn_start(monkeypatch, tracker, state)

    tracker.cmd_turn_start(argparse.Namespace(token="claude-run", prompt="comit"))
    assert fake_pa.calls == []


def test_turn_start_unlinked_commit_triggers_no_mark_done(
    monkeypatch, tracker, fake_pa
):
    state = _turn_start_state({})
    _patch_turn_start(monkeypatch, tracker, state)

    tracker.cmd_turn_start(argparse.Namespace(token="claude-run", prompt="commit"))
    assert fake_pa.calls == []


def _codex_namespace(**overrides):
    """Build a ``ca`` launcher namespace with the shared launch defaults."""
    namespace = dict(
        prompt=["raw", "idea"],
        reasoning_effort="low",
        model="",
        supergoal_repo="",
        command="ca",
        goal=False,
        no_goal=False,
        no_note=False,
        kind="codex",
    )
    namespace.update(overrides)
    return argparse.Namespace(**namespace)


def test_launch_note_text_matrix(tracker):
    """``-nn``, commit flows, and resumes each suppress note registration."""
    assert tracker.launch_note_text(_codex_namespace(), "raw idea") == "raw idea"
    assert tracker.launch_note_text(_codex_namespace(no_note=True), "raw idea") is None
    assert (
        tracker.launch_note_text(_codex_namespace(), "raw idea", commit_mode=True)
        is None
    )
    assert tracker.launch_note_text(_codex_namespace(), "raw idea", resume=True) is None
    # Namespaces from older callers without the flag keep registering notes.
    assert tracker.launch_note_text(argparse.Namespace(), "raw idea") == "raw idea"


def test_no_note_flag_stops_codex_front_end_note_registration(monkeypatch, tracker):
    """``ca -nn`` launches the agent without a phrase automation note."""
    captured: dict[str, object] = {}
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(
        tracker,
        "prompt_from_args_or_stdin",
        lambda parts, allow_empty=False: "raw idea words",
    )
    monkeypatch.setattr(tracker, "should_prefix_goal", lambda *args: False)
    monkeypatch.setattr(
        tracker,
        "inject_programming_instructions",
        lambda prompt, path, kind="codex": "enriched by shared context",
    )
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda *a, **k: None)
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda kind, prompt, **kwargs: captured.update({"prompt": prompt, **kwargs})
        or 127,
    )

    assert tracker.cmd_launch_codex(_codex_namespace(no_note=True)) == 127
    assert captured["prompt"] == "raw idea words"
    assert captured["note_text"] is None


def test_attach_linkage_is_skipped_for_suppressed_note_text(monkeypatch, tracker):
    """A ``None`` note text never reaches the phrase automation CLI bridge."""
    calls: list[str] = []
    monkeypatch.setattr(
        tracker,
        "add_phrase_automation_in_progress_note",
        lambda text, **kwargs: calls.append(text) or ("id", "notes.json"),
    )
    env: dict[str, str] = {}
    tracker.attach_phrase_automation_linkage(
        "codex",
        "/repo",
        env,
        note_text=None,
        model=None,
        reasoning_effort="low",
        resume=False,
    )
    assert calls == []
    assert env == {}


def test_every_launcher_parser_accepts_the_no_note_flag(tracker):
    """All ACC launcher front-ends expose ``-nn`` with a ``False`` default."""
    parser = tracker._build_parser()
    commands = [
        "ca", "oa", "na", "nr", "cca", "ga", "gr", "gra", "cr", "ccr", "cra",
        "qa", "qr", "qra", "oca", "ocr",
    ]
    for command in commands:
        assert parser.parse_args([command, "-nn", "multi", "word", "prompt"]).no_note
        assert parser.parse_args([command, "multi", "word", "prompt"]).no_note is False
        with pytest.raises(SystemExit):
            parser.parse_args([command, "--no-note", "multi", "word"])


def test_attach_linkage_mints_a_note_inside_an_agent_session_shell(monkeypatch, tracker):
    """A terminal launch from an agent's own shell gets its own note.

    ACC keeps a finished agent's kitty window alive with ``exec bash -l``, so
    that shell still exports the parent agent's phrase-automation linkage.
    Typing ``ca1 ...`` there used to re-use the parent's note id, and the new
    codex agent never appeared in the notes app at all.
    """
    calls: list[dict[str, object]] = []
    monkeypatch.setattr(
        tracker,
        "add_phrase_automation_in_progress_note",
        lambda text, **kwargs: calls.append({"text": text, **kwargs})
        or ("fresh-note", "/notes.json"),
    )
    monkeypatch.setenv("ACC_LABEL", "Parent agent")
    monkeypatch.setenv("ACC_FEATURE_KEY", "launch-123-456")
    env = {
        "KBW_IN_PROGRESS_NOTE_ID": "parent-note",
        "KBW_NOTES_FILE": "/parent-notes.json",
    }

    tracker.attach_phrase_automation_linkage(
        "codex",
        "/repo",
        env,
        note_text="fresh terminal prompt",
        model="gpt-6-astra",
        reasoning_effort="low",
        resume=False,
    )

    assert [call["text"] for call in calls] == ["fresh terminal prompt"]
    assert env["KBW_IN_PROGRESS_NOTE_ID"] == "fresh-note"
    assert env["KBW_NOTES_FILE"] == "/notes.json"


def test_attach_linkage_keeps_notes_note_after_minting_launch_feature_key(
    monkeypatch, tracker
):
    """A launch-local title key must not turn a Notes launch into a child agent."""
    calls: list[str] = []
    monkeypatch.setattr(
        tracker,
        "add_phrase_automation_in_progress_note",
        lambda text, **kwargs: calls.append(text) or ("duplicate", "/notes.json"),
    )
    monkeypatch.delenv("ACC_LABEL", raising=False)
    monkeypatch.delenv("ACC_FEATURE_KEY", raising=False)
    tracker.launch_feature_key()
    env = {
        "KBW_IN_PROGRESS_NOTE_ID": "scheduled-note",
        "KBW_NOTES_FILE": "/notes.json",
    }

    tracker.attach_phrase_automation_linkage(
        "codex",
        "/repo",
        env,
        note_text="scheduled multi-word task",
        model="gpt-6.1-sol",
        reasoning_effort="high",
        resume=False,
    )

    assert calls == []
    assert env["KBW_IN_PROGRESS_NOTE_ID"] == "scheduled-note"


def test_attach_linkage_keeps_a_notes_menu_launch_linkage(monkeypatch, tracker):
    """Outside an agent session an inherited linkage is the caller's own note."""
    calls: list[str] = []
    monkeypatch.setattr(
        tracker,
        "add_phrase_automation_in_progress_note",
        lambda text, **kwargs: calls.append(text) or ("fresh-note", "/notes.json"),
    )
    monkeypatch.delenv("ACC_FEATURE_KEY", raising=False)
    monkeypatch.delenv("ACC_LABEL", raising=False)
    env = {
        "KBW_IN_PROGRESS_NOTE_ID": "menu-note",
        "KBW_NOTES_FILE": "/menu-notes.json",
    }

    tracker.attach_phrase_automation_linkage(
        "codex",
        "/repo",
        env,
        note_text="prompt from the notes menu",
        model=None,
        reasoning_effort="low",
        resume=False,
    )

    assert calls == []
    assert env["KBW_IN_PROGRESS_NOTE_ID"] == "menu-note"
