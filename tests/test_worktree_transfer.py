"""Tests for ACC worktree-transfer pure builders and prepare_transfer_plan."""

from __future__ import annotations

import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import pytest

from worktree_transfer import (
    TRANSFER_READ_HISTORY_INSTRUCTION,
    TRANSFER_USER_INSTRUCTION_HEADER,
    TRANSFER_WORKTREE_INSTRUCTION_TEMPLATE,
    build_transfer_prompt,
    capture_session_transcript,
    harness_kind,
    prepare_transfer_plan,
    transfer_launch_allowed,
    write_transfer_transcript,
)


def test_capture_session_transcript_reads_every_pane_from_oldest_history():
    """A source session includes every pane, joined, from history start to end."""
    calls: list[list[str]] = []

    def run(argv):
        calls.append(list(argv))
        if argv[1] == "list-panes":
            return subprocess.CompletedProcess(
                argv,
                0,
                stdout="%1\tmain:0.0\n%2\tmain:1.0\n",
                stderr="",
            )
        pane = argv[-1]
        body = "oldest line\nlatest line" if pane == "%1" else "tool pane end"
        return subprocess.CompletedProcess(argv, 0, stdout=body, stderr="")

    transcript = capture_session_transcript("acc-source", runner=run)

    assert transcript is not None
    assert "## tmux pane main:0.0 (%1)" in transcript
    assert "oldest line\nlatest line" in transcript
    assert "## tmux pane main:1.0 (%2)" in transcript
    assert "tool pane end" in transcript
    captures = [argv for argv in calls if argv[1] == "capture-pane"]
    assert [argv[-1] for argv in captures] == ["%1", "%2"]
    assert all(argv[2:8] == ["-p", "-J", "-S", "-", "-E", "-"] for argv in captures)


def test_capture_session_transcript_falls_back_to_direct_target():
    """Older tmux/list failures still capture the selected session itself."""
    calls: list[list[str]] = []

    def run(argv):
        calls.append(list(argv))
        if argv[1] == "list-panes":
            return subprocess.CompletedProcess(argv, 1, stdout="", stderr="no")
        return subprocess.CompletedProcess(argv, 0, stdout="whole pane", stderr="")

    assert capture_session_transcript("acc-source", runner=run) == "whole pane"
    assert calls[-1][-1] == "acc-source"


def test_build_transfer_prompt_worktree_and_user_text():
    prompt = build_transfer_prompt(
        worktree_path="/projects/.worktrees/demo",
        user_prompt="finish auth",
        note_text="OAuth task",
    )
    assert "/projects/.worktrees/demo" in prompt
    assert TRANSFER_USER_INSTRUCTION_HEADER in prompt
    assert "finish auth" in prompt
    assert "Original task note: OAuth task" in prompt
    assert TRANSFER_READ_HISTORY_INSTRUCTION not in prompt
    assert "decide whether any work remains" in prompt
    assert "ask the user one concise clarification question" in prompt
    assert "Read the transcript through its final line" in prompt
    assert "Treat the source as interrupted only" in prompt
    assert "normal final response" in prompt
    assert "agent-command-center sessions close-transfer-source" not in prompt


def test_build_transfer_prompt_empty_free_text_reads_history():
    prompt = build_transfer_prompt(
        worktree_path="/wt",
        user_prompt="",
        transcript_path="/wt/tmp/t.md",
    )
    assert TRANSFER_READ_HISTORY_INSTRUCTION in prompt
    assert "Chat transcript file: /wt/tmp/t.md" in prompt


def test_build_transfer_prompt_requires_receiver_to_close_source_with_tool():
    """A source-backed plan gives the receiver the narrow closure command."""
    prompt = build_transfer_prompt(
        worktree_path="/wt",
        transcript_path="/wt/tmp/t.md",
        close_source=True,
    )
    assert "make a shell tool call" in prompt
    assert "agent-command-center sessions close-transfer-source" in prompt


def test_transfer_launch_allowed_rules():
    assert transfer_launch_allowed(
        user_prompt="go", compact=False, transcript_available=False
    ) == (True, "")
    assert transfer_launch_allowed(
        user_prompt="", compact=False, transcript_available=True
    ) == (True, "")
    ok, reason = transfer_launch_allowed(
        user_prompt="", compact=True, transcript_available=True, compact_text=None
    )
    assert ok is False
    assert reason == "compact_unavailable_without_prompt"
    ok, reason = transfer_launch_allowed(
        user_prompt="", compact=False, transcript_available=False
    )
    assert ok is False
    assert reason == "empty_prompt_without_transcript"


def test_prepare_transfer_plan_dry_run_with_prompt(tmp_path: Path):
    plan, reason = prepare_transfer_plan(
        worktree=str(tmp_path),
        prompt="continue from here",
        dry_run=True,
        harness="cca",
        model="opus-5",
    )
    assert reason == ""
    assert plan is not None
    assert plan.dry_run is True
    assert plan.worktree == str(tmp_path.resolve())
    assert plan.harness == "cca"
    assert plan.kind == "claude"
    assert plan.model == "opus-5"
    assert TRANSFER_WORKTREE_INSTRUCTION_TEMPLATE.format(
        path=str(tmp_path.resolve())
    ) in plan.prompt
    assert "continue from here" in plan.prompt


def test_prepare_transfer_plan_fails_missing_worktree(tmp_path: Path):
    plan, reason = prepare_transfer_plan(
        worktree=str(tmp_path / "missing"),
        prompt="hi",
    )
    assert plan is None
    assert reason == "worktree_missing"


def test_prepare_transfer_plan_fails_empty_prompt_without_transcript(tmp_path: Path):
    plan, reason = prepare_transfer_plan(
        worktree=str(tmp_path),
        prompt="",
        session_id=None,
    )
    assert plan is None
    assert reason == "empty_prompt_without_transcript"


def test_prepare_transfer_plan_packages_transcript(tmp_path: Path):
    plan, reason = prepare_transfer_plan(
        worktree=str(tmp_path),
        prompt="",
        session_id="acc-1",
        capturer=lambda _sid: "user: hi\nagent: working",
        dry_run=True,
    )
    assert reason == ""
    assert plan is not None
    assert plan.transcript_path is not None
    body = Path(plan.transcript_path).read_text(encoding="utf-8")
    assert "user: hi" in body
    assert TRANSFER_READ_HISTORY_INSTRUCTION in plan.prompt
    assert "agent-command-center sessions close-transfer-source" in plan.prompt


def test_prepare_transfer_plan_compact_requires_body(tmp_path: Path):
    plan, reason = prepare_transfer_plan(
        worktree=str(tmp_path),
        prompt="",
        session_id="acc-1",
        compact=True,
        capturer=lambda _sid: "long chat",
        compactor=lambda _t: None,
    )
    assert plan is None
    assert reason == "compact_unavailable_without_prompt"


def test_prepare_transfer_plan_compact_success(tmp_path: Path):
    plan, reason = prepare_transfer_plan(
        worktree=str(tmp_path),
        prompt="",
        session_id="acc-1",
        compact=True,
        capturer=lambda _sid: "long chat",
        compactor=lambda _t: "## Next\n- finish tests",
        dry_run=True,
    )
    assert reason == ""
    assert plan is not None
    assert "Compacted chat-history" in plan.prompt
    assert Path(plan.transcript_path).read_text(encoding="utf-8").find("finish tests") >= 0


def test_prepare_transfer_plan_compacts_even_with_free_text(tmp_path: Path):
    """--compact must still run OpenRouter compact when free-text is present."""
    seen: list[str] = []

    def compact(text: str) -> str:
        seen.append(text)
        return "## Compacted\n- step A"

    plan, reason = prepare_transfer_plan(
        worktree=str(tmp_path),
        prompt="keep going",
        session_id="acc-1",
        compact=True,
        capturer=lambda _sid: "full long transcript body",
        compactor=compact,
        dry_run=True,
    )
    assert reason == ""
    assert plan is not None
    assert seen == ["full long transcript body"]
    assert "Compacted chat-history" in plan.prompt
    assert "keep going" in plan.prompt
    body = Path(plan.transcript_path).read_text(encoding="utf-8")
    assert "step A" in body
    assert "full long transcript body" not in body


def test_prepare_transfer_plan_uses_default_compactor_hook(tmp_path: Path, monkeypatch):
    """Production path: omit injectable compactor → default OpenRouter hook runs."""
    from worktree_transfer import compact_transcript_via_openrouter

    called: list[str] = []

    def fake_default(transcript: str, *, model: str | None = None) -> str | None:
        called.append(transcript)
        return "## From default\n- continue"

    monkeypatch.setattr(
        "worktree_transfer.compact_transcript_via_openrouter",
        fake_default,
    )
    # Ensure the production default is the symbol we patched.
    assert compact_transcript_via_openrouter is not None
    plan, reason = prepare_transfer_plan(
        worktree=str(tmp_path),
        prompt="",
        session_id="acc-1",
        compact=True,
        capturer=lambda _sid: "source chat",
        # compactor deliberately omitted so default is used
        dry_run=True,
    )
    assert reason == ""
    assert plan is not None
    assert called == ["source chat"]
    assert "From default" in Path(plan.transcript_path).read_text(encoding="utf-8")


def test_write_transfer_transcript(tmp_path: Path):
    path = write_transfer_transcript(str(tmp_path), "body text", compact=False)
    assert path is not None
    assert Path(path).is_file()
    assert "body text" in Path(path).read_text(encoding="utf-8")


def test_concurrent_transfers_in_same_worktree_keep_distinct_transcripts(tmp_path: Path):
    """A shared timestamp and directory cannot overwrite another source chat."""
    stamp = datetime(2026, 9, 25, 12, 38, 1)
    with ThreadPoolExecutor(max_workers=2) as pool:
        paths = list(pool.map(
            lambda body: write_transfer_transcript(str(tmp_path), body, now=stamp),
            ("first source", "second source"),
        ))
    assert all(paths)
    assert paths[0] != paths[1]
    assert "first source" in Path(paths[0]).read_text(encoding="utf-8")
    assert "second source" in Path(paths[1]).read_text(encoding="utf-8")


def test_harness_kind_mapping():
    assert harness_kind("ca") == "codex"
    assert harness_kind("cca") == "claude"
    assert harness_kind("ga") == "grok"
    assert harness_kind("oa") == "openrouter"


@pytest.mark.parametrize("harness", ["ca", "aa", "ag"])
def test_cli_parser_accepts_transfer_dry_run(tmp_path: Path, harness: str):
    """Drive the shipped codex-agent-tracker entry for transfer --dry-run.

    Parameters: tmp_path - isolated worktree; harness - receiver command.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} harness={harness}")
    import os
    import sys

    scripts = Path(__file__).resolve().parents[1] / "scripts"
    tracker = scripts / "codex-agent-tracker"
    env = {**os.environ, "PYTHONPATH": str(scripts),
           "CODEX_AGENT_TRACKER_STATE_DIR": str(tmp_path),
           "AGENT_COMMAND_CENTER_STATE_DIR": str(tmp_path)}
    result = subprocess.run(
        [
            sys.executable,
            str(tracker),
            "transfer",
            "--worktree",
            str(tmp_path),
            "--prompt",
            "keep going on the worktree",
            "--harness",
            harness,
            "--dry-run",
        ],
        capture_output=True,
        text=True,
        check=False,
        cwd=str(scripts),
        env=env,
    )
    assert result.returncode == 0, result.stderr
    assert "keep going on the worktree" in result.stdout
    assert "existing git worktree" in result.stdout
    assert str(tmp_path.resolve()) in result.stdout
    print(None)


def test_cli_parser_accepts_source_session_without_explicit_worktree(
    tmp_path: Path, monkeypatch
):
    """A picked ACC source supplies both its tmux capture id and current cwd."""
    import importlib.util
    from importlib.machinery import SourceFileLoader

    tracker_path = Path(__file__).resolve().parents[1] / "scripts" / "codex-agent-tracker"
    loader = SourceFileLoader("tracker_transfer_source", str(tracker_path))
    spec = importlib.util.spec_from_loader("tracker_transfer_source", loader)
    assert spec is not None and spec.loader is not None
    tracker = importlib.util.module_from_spec(spec)
    loader.exec_module(tracker)

    monkeypatch.setattr(
        tracker,
        "resolve_transfer_session",
        lambda _ref: {
            "id": "source-id",
            "tmux_name": "acc-claude-source",
            "transfer_worktree": str(tmp_path),
        },
    )
    monkeypatch.setattr(
        tracker,
        "prepare_transfer_plan",
        lambda **kwargs: (
            type(
                "Plan",
                (),
                {
                    "dry_run": True,
                    "prompt": "picked source prompt",
                    "transcript_path": None,
                    "worktree": kwargs["worktree"],
                    "harness": kwargs["harness"],
                },
            )(),
            "",
        ),
    )
    args = tracker.parse_args(
        ["transfer", "--source-session", "source-id", "--dry-run"]
    )

    assert tracker.run_cli(args) == 0


@pytest.mark.parametrize("with_phrase_automation", [True, False])
def test_source_transfer_exports_receiver_close_authorization(tmp_path, monkeypatch, with_phrase_automation):
    """Transfer a saved source while making its Notes retarget optional.
    Parameters: tmp_path - isolated worktree; monkeypatch - launch and environment isolation; with_phrase_automation - whether the Notes CLI is available.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}, monkeypatch={monkeypatch}, with_phrase_automation={with_phrase_automation}")
    import importlib.util
    import os
    from importlib.machinery import SourceFileLoader

    tracker_path = Path(__file__).resolve().parents[1] / "scripts" / "codex-agent-tracker"
    loader = SourceFileLoader("tracker_transfer_close_env", str(tracker_path))
    spec = importlib.util.spec_from_loader("tracker_transfer_close_env", loader)
    assert spec is not None and spec.loader is not None
    tracker = importlib.util.module_from_spec(spec)
    loader.exec_module(tracker)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.delenv("PHRASE_AUTOMATION_PROJECT_DIR", raising=False)
    monkeypatch.setenv(tracker.PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID_ENV, "stale")
    monkeypatch.setenv(tracker.PHRASE_AUTOMATION_NOTES_FILE_ENV, "/stale.json")
    if with_phrase_automation:
        pa = tmp_path / "pa"
        pa.write_text("#!/bin/sh\nexit 0\n")
        pa.chmod(0o755)
    monkeypatch.setattr(
        tracker,
        "resolve_transfer_session",
        lambda _ref: {
            "id": "source-id",
            "tmux_name": "acc-claude-source",
            "transfer_worktree": str(tmp_path),
            "launch_env": {
                "PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID": "note-linked",
                "PHRASE_AUTOMATION_NOTES_FILE": "/tmp/notes.json",
            },
        },
    )
    monkeypatch.setattr(
        tracker,
        "prepare_transfer_plan",
        lambda **kwargs: (
            type(
                "Plan",
                (),
                {
                    "dry_run": False,
                    "prompt": "continue safely",
                    "transcript_path": "/tmp/source.md",
                    "worktree": kwargs["worktree"],
                    "harness": "ca",
                    "kind": "codex",
                    "note_id": kwargs["note_id"],
                    "notes_file": kwargs["notes_file"],
                    "effort": "-max",
                    "model": None,
                },
            )(),
            "",
        ),
    )
    seen: dict[str, str | None] = {}
    marked: list[dict[str, object]] = []

    def launch(*_args, **_kwargs):
        """Capture metadata sent to the receiving launcher.
        Parameters: _args - launcher operands; _kwargs - launcher settings.
        Returns: None, exits through SystemExit as a wrapped launcher does.
        """
        print(f"_args={_args}, _kwargs={_kwargs}")
        seen["note"] = os.environ.get(tracker.PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID_ENV)
        seen["notes_file"] = os.environ.get(tracker.PHRASE_AUTOMATION_NOTES_FILE_ENV)
        seen["source"] = os.environ[tracker.ACC_TRANSFER_SOURCE_TMUX_ENV]
        seen["instance"] = os.environ[tracker.ACC_CODEX_INSTANCE_ENV]
        seen["effort"] = _kwargs["reasoning_effort"]
        raise SystemExit(0)  # The normal wrapped tmux launch path.

    monkeypatch.setattr(tracker, "launch_agent", launch)
    registry_reads = iter([
        [],
        [{"id": "receiver", "launch_env": {"ACC_TRANSFER_SOURCE_TMUX": "acc-claude-source"}}],
    ])
    monkeypatch.setattr(tracker, "list_sessions", lambda: next(registry_reads))
    monkeypatch.setattr(tracker, "transfer_receiver_health", lambda _id: "ready")
    monkeypatch.setattr(
        tracker,
        "resolve_instance",
        lambda instance_id: {"id": instance_id, "label": "work"},
    )
    monkeypatch.setattr(
        tracker,
        "mark_phrase_automation_note_transferred",
        lambda note_id, **kwargs: marked.append(
            {"note_id": note_id, **kwargs}
        )
        or with_phrase_automation,
    )
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda _title: None)
    monkeypatch.setattr(tracker, "summarized_prompt_title", lambda *_a, **_k: "title")
    monkeypatch.setattr(
        tracker,
        "default_model_for_kind",
        lambda kind: "gpt-6-astra" if kind == "codex" else "",
    )
    args = tracker.parse_args(["transfer", "--source-session", "source-id", "--codex-instance", "2"])
    assert tracker.run_cli(args) == 0
    assert seen == {
        "source": "acc-claude-source",
        "note": "note-linked" if with_phrase_automation else None,
        "notes_file": "/tmp/notes.json" if with_phrase_automation else None,
        "instance": "2",
        "effort": "max",
    }
    expected_updates = [
        {
            "note_id": "note-linked",
            "notes_file": "/tmp/notes.json",
            "harness": "ca",
            "model": "gpt-6-astra",
            "effort": "max",
            "codex_instance": 2,
            "worktree": str(tmp_path),
            "log": tracker.append_log,
        }
    ]
    assert marked == (expected_updates if with_phrase_automation else [])
    print(None)


def test_failed_transfer_launch_does_not_retarget_linked_note(tmp_path, monkeypatch):
    """A source note must keep its owner when no receiver was created."""
    import argparse
    import importlib.util
    from importlib.machinery import SourceFileLoader

    tracker_path = Path(__file__).resolve().parents[1] / "scripts" / "codex-agent-tracker"
    loader = SourceFileLoader("tracker_transfer_failed_note_link", str(tracker_path))
    spec = importlib.util.spec_from_loader("tracker_transfer_failed_note_link", loader)
    assert spec is not None and spec.loader is not None
    tracker = importlib.util.module_from_spec(spec)
    loader.exec_module(tracker)
    monkeypatch.setattr(
        tracker,
        "resolve_transfer_session",
        lambda _ref: {
            "id": "source-id",
            "tmux_name": "acc-claude-source",
            "transfer_worktree": str(tmp_path),
            "launch_env": {
                "PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID": "note-linked",
                "PHRASE_AUTOMATION_NOTES_FILE": "/tmp/notes.json",
            },
        },
    )
    monkeypatch.setattr(
        tracker,
        "prepare_transfer_plan",
        lambda **kwargs: (
            type(
                "Plan",
                (),
                {
                    "dry_run": False,
                    "prompt": "continue safely",
                    "transcript_path": "/tmp/source.md",
                    "worktree": kwargs["worktree"],
                    "harness": "cca",
                    "kind": "claude",
                    "note_id": kwargs["note_id"],
                    "notes_file": kwargs["notes_file"],
                    "effort": "high",
                    "model": "opus",
                },
            )(),
            "",
        ),
    )
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda _title: None)
    monkeypatch.setattr(tracker, "summarized_prompt_title", lambda *_a, **_k: "title")
    monkeypatch.setattr(tracker, "launch_agent", lambda *_a, **_k: 2)
    monkeypatch.setattr(
        tracker,
        "mark_phrase_automation_note_transferred",
        lambda *_a, **_k: pytest.fail("failed receiver must not retarget the note"),
    )
    args = argparse.Namespace(
        worktree="",
        prompt="",
        source_session="source-id",
        session_id="",
        compact=False,
        harness="cca",
        codex_instance=0,
        model="",
        effort="",
        note_id="",
        notes_file="",
        note_text="",
        dry_run=False,
    )

    assert tracker.cmd_transfer(args) == 2


def test_source_transfer_discards_inherited_agent_identity(tmp_path, monkeypatch):
    """The receiver owns its chosen model instead of the source agent metadata."""
    import argparse
    import importlib.util
    import os
    from importlib.machinery import SourceFileLoader

    tracker_path = Path(__file__).resolve().parents[1] / "scripts" / "codex-agent-tracker"
    loader = SourceFileLoader("tracker_transfer_fresh_identity", str(tracker_path))
    spec = importlib.util.spec_from_loader("tracker_transfer_fresh_identity", loader)
    assert spec is not None and spec.loader is not None
    tracker = importlib.util.module_from_spec(spec)
    loader.exec_module(tracker)
    monkeypatch.setattr(
        tracker,
        "resolve_transfer_session",
        lambda _ref: {
            "id": "source-id",
            "tmux_name": "acc-codex-source",
            "transfer_worktree": str(tmp_path),
            "launch_env": {},
        },
    )
    monkeypatch.setattr(
        tracker,
        "prepare_transfer_plan",
        lambda **kwargs: (
            type(
                "Plan",
                (),
                {
                    "dry_run": False,
                    "prompt": "continue safely",
                    "transcript_path": "/tmp/source.md",
                    "worktree": kwargs["worktree"],
                    "harness": "ca",
                    "kind": "codex",
                    "note_id": "",
                    "notes_file": "",
                    "effort": "medium",
                    "model": "gpt-6-astra",
                },
            )(),
            "",
        ),
    )
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda _title: None)
    monkeypatch.setattr(tracker, "summarized_prompt_title", lambda *_a, **_k: "title")
    monkeypatch.setattr(
        tracker, "mark_phrase_automation_note_transferred", lambda *_a, **_k: True
    )
    inherited = {
        "CODEX_AGENT_RUN_ID": "source-run",
        "CODEX_AGENT_SKIP_TRACKER": "1",
        "ATTS_SUPPRESS_ANNOUNCEMENTS": "1",
        "AGENT_COMMAND_CENTER_RAW_LAUNCH": "1",
        "CODEX_AGENT_MODEL_NAME": "GPT 6 Astra",
        "CODEX_AGENT_LABEL": "source label",
        "CODEX_AGENT_PROJECT_PATH": "/source",
        "CODEX_AGENT_PROJECT_NAME": "Source",
        "CODEX_AGENT_INSTANCE": "7",
    }
    for name, value in inherited.items():
        monkeypatch.setenv(name, value)
    seen: dict[str, object] = {}

    def launch(kind, prompt, **kwargs):
        seen.update(
            kind=kind,
            prompt=prompt,
            model=kwargs["model"],
            effort=kwargs["reasoning_effort"],
            inherited={name: os.environ.get(name) for name in inherited},
        )
        return 0

    monkeypatch.setattr(tracker, "launch_agent", launch)
    args = argparse.Namespace(
        worktree="",
        prompt="",
        source_session="source-id",
        session_id="",
        compact=False,
        harness="ca",
        codex_instance=0,
        model="gpt-6-astra",
        effort="medium",
        note_id="",
        notes_file="",
        note_text="",
        dry_run=False,
    )

    assert tracker.cmd_transfer(args) == 0
    assert seen["kind"] == "codex"
    assert seen["model"] == "gpt-6-astra"
    assert seen["effort"] == "medium"
    assert seen["inherited"] == {name: None for name in inherited}


def test_agent_metadata_persists_transfer_source(monkeypatch):
    """Wrapped receiver registry metadata retains the close authorization."""
    import importlib.util
    from importlib.machinery import SourceFileLoader

    tracker_path = Path(__file__).resolve().parents[1] / "scripts" / "codex-agent-tracker"
    loader = SourceFileLoader("tracker_transfer_metadata", str(tracker_path))
    spec = importlib.util.spec_from_loader("tracker_transfer_metadata", loader)
    assert spec is not None and spec.loader is not None
    tracker = importlib.util.module_from_spec(spec)
    loader.exec_module(tracker)
    monkeypatch.setenv(tracker.ACC_TRANSFER_SOURCE_TMUX_ENV, "acc-grok-source")
    monkeypatch.setattr(tracker, "launch_feature_key", lambda: "feature-key")

    env = tracker.agent_metadata_env("claude", "/repo", "repo", 2)

    assert env[tracker.ACC_TRANSFER_SOURCE_TMUX_ENV] == "acc-grok-source"


def test_transfer_menu_reuses_shared_harness_catalog(monkeypatch):
    """The browser menu and direct command expose the same supported agents."""
    import importlib.util
    from importlib.machinery import SourceFileLoader

    tracker_path = Path(__file__).resolve().parents[1] / "scripts" / "codex-agent-tracker"
    loader = SourceFileLoader("tracker_transfer_agent_menu", str(tracker_path))
    spec = importlib.util.spec_from_loader("tracker_transfer_agent_menu", loader)
    assert spec is not None and spec.loader is not None
    tracker = importlib.util.module_from_spec(spec)
    loader.exec_module(tracker)
    seen: dict[str, object] = {}

    def select(
        source,
        options,
        callback,
        *,
        codex_instances,
        models_by_harness,
        efforts_for_selection,
    ):
        seen["source"] = source
        seen["options"] = options
        seen["codex_instances"] = codex_instances
        seen["models_by_harness"] = models_by_harness
        seen["efforts"] = efforts_for_selection("ca", "gpt-6-astra")
        return callback(
            source,
            "ca",
            "check the final migration",
            2,
            "gpt-6-astra",
            "max",
        )

    monkeypatch.setattr(tracker, "select_transfer_agent_interactive", select)
    monkeypatch.setattr(
        tracker,
        "_transfer_codex_instance_options",
        lambda: [("CX1 — primary", 1, False), ("CX2 — work", 2, True)],
    )
    monkeypatch.setattr(
        tracker,
        "_transfer_model_options",
        lambda: {"ca": [("GPT-6 Astra", "gpt-6-astra", True)]},
    )

    def transfer(args):
        seen["args"] = args
        return 0

    monkeypatch.setattr(tracker, "cmd_transfer", transfer)

    result = tracker.cmd_transfer_menu(
        tracker.parse_args(["transfer-menu", "--source-session", "source-id"])
    )

    assert result == 0
    assert seen["source"] == "source-id"
    options = seen["options"]
    assert ("Codex", "ca") in options
    assert ("Claude Code", "cca") in options
    assert seen["codex_instances"][-1] == ("CX2 — work", 2, True)
    assert seen["models_by_harness"]["ca"] == [
        ("GPT-6 Astra", "gpt-6-astra", True)
    ]
    assert ("Max", "max", False) in seen["efforts"]
    args = seen["args"]
    assert args.source_session == "source-id"
    assert args.harness == "ca"
    assert args.codex_instance == 2
    assert args.model == "gpt-6-astra"
    assert args.effort == "max"
    assert args.prompt == "check the final migration"


def test_transfer_account_options_do_not_display_account_email(monkeypatch):
    """Transfer account labels show login state without exposing its email."""
    import importlib.util
    from importlib.machinery import SourceFileLoader

    tracker_path = Path(__file__).resolve().parents[1] / "scripts" / "codex-agent-tracker"
    loader = SourceFileLoader("tracker_transfer_account_labels", str(tracker_path))
    spec = importlib.util.spec_from_loader("tracker_transfer_account_labels", loader)
    assert spec is not None and spec.loader is not None
    tracker = importlib.util.module_from_spec(spec)
    loader.exec_module(tracker)
    monkeypatch.setattr(
        tracker,
        "list_instances",
        lambda: [
            {
                "id": 2,
                "label": "work",
                "account": "work@example.com",
                "logged_in": True,
                "selected": True,
            }
        ],
    )

    options = tracker._transfer_codex_instance_options()

    assert options == [("CX2 — work — logged in", 2, True)]
    assert "work@example.com" not in options[0][0]


def test_transfer_model_options_use_shared_provider_catalogs(monkeypatch):
    """Transfer rows retain catalog labels and highlight configured models in every catalog.

    Parameters: monkeypatch - scoped runtime model configuration.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from importlib.machinery import SourceFileLoader

    tracker_path = Path(__file__).resolve().parents[1] / "scripts" / "codex-agent-tracker"
    loader = SourceFileLoader("tracker_transfer_model_menu", str(tracker_path))
    spec = importlib.util.spec_from_loader("tracker_transfer_model_menu", loader)
    assert spec is not None and spec.loader is not None
    tracker = importlib.util.module_from_spec(spec)
    loader.exec_module(tracker)
    configured = {
        "codex": "gpt-6.2-astra",
        "openrouter": "stealth/ox-alpha",
        "cline": "provider/cline-fixture",
        "qwen": "local-fixture",
        "opencode": "provider/opencode-fixture",
    }
    monkeypatch.setenv("CLINE_MODEL", "provider/cline-fixture")
    monkeypatch.setenv("QWEN_CODEX_LMSTUDIO_MODEL", "local-fixture")
    monkeypatch.setenv("OPENCODE_MODEL", "provider/opencode-fixture")
    monkeypatch.setattr(
        tracker,
        "default_model_for_kind",
        lambda kind: configured.get(kind, ""),
    )

    options = tracker._transfer_model_options()

    assert (
        "GPT-6.2 Astra — previous flagship; ultra reasoning",
        "gpt-6.2-astra",
        True,
    ) in options["ca"]
    assert ("Gemini 4 Neon", "gemini-4-neon-medium", True) in options["aa"]
    assert ("GLM-5.3", "glm-5-3", False) in options["va"]
    assert options["oa"][0] == (
        "Configured — stealth/ox-alpha",
        "stealth/ox-alpha",
        True,
    )
    assert any(
        model == "fable[1m]"
        for _label, model, _selected in options["cca"]
    )
    assert ("Configured Cline model", "provider/cline-fixture", True) in options["cla"]
    assert ("Configured Local model", "local-fixture", True) in options["qa"]
    assert ("Configured OpenCode model", "provider/opencode-fixture", True) in options["oca"]
    print(None)


def test_transfer_effort_options_follow_provider_and_model_limits():
    """Reasoning rows come from shared capabilities and mark provider defaults.

    Parameters: none.
    Returns: None.
    """
    print(f"parameters=none")
    import importlib.util
    from importlib.machinery import SourceFileLoader

    tracker_path = Path(__file__).resolve().parents[1] / "scripts" / "codex-agent-tracker"
    loader = SourceFileLoader("tracker_transfer_effort_menu", str(tracker_path))
    spec = importlib.util.spec_from_loader("tracker_transfer_effort_menu", loader)
    assert spec is not None and spec.loader is not None
    tracker = importlib.util.module_from_spec(spec)
    loader.exec_module(tracker)

    gpt6 = tracker._transfer_effort_options("ca", "gpt-6-astra")

    assert [row[1] for row in tracker._transfer_effort_options("va", "glm-5-3")] == ["low", "high", "max"]
    assert tracker._transfer_effort_options("va", "") == []
    assert gpt6[0] == ("Low", "low", False)
    assert [value for _label, value, selected in gpt6 if selected] == ["medium"]
    assert [value for _label, value, _selected in gpt6][-2:] == ["max", "ultra"]
    assert tracker._transfer_effort_options("ga", "grok-composer-2.5-fast") == []
    assert tracker._transfer_effort_options("cca", "opus[1m]")[-1][1] == "max"
    print(None)


@pytest.mark.parametrize("confirm", [False, True])
@pytest.mark.parametrize(
    ("source_kind", "target", "account", "status_age"),
    [("codex", "va", None, 0), ("vibe", "ca", 1, 0), ("vibe", "ca", 2, 0),
     ("vibe", None, None, 3600)],
)
def test_transfer_window_uses_desktop_picker_before_launch(
    monkeypatch, tmp_path, confirm, source_kind, target, account, status_age,
):
    """Cancel without opening a console or confirm exactly one receiver.

    Parameters: monkeypatch - launch overrides; tmp_path - isolated tracker state;
        confirm - whether the user selects; source_kind - focused runtime;
        target - expected destination harness or None; account - expected CX pin;
        status_age - age of the poller snapshot in seconds.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} confirm={confirm} source_kind={source_kind} target={target} account={account} status_age={status_age}")
    import importlib.util
    import json
    import time
    from importlib.machinery import SourceFileLoader

    tracker_path = Path(__file__).resolve().parents[1] / "scripts" / "codex-agent-tracker"
    loader = SourceFileLoader("tracker_transfer_window", str(tracker_path))
    spec = importlib.util.spec_from_loader("tracker_transfer_window", loader)
    assert spec is not None and spec.loader is not None
    tracker = importlib.util.module_from_spec(spec)
    loader.exec_module(tracker)
    monkeypatch.setattr(tracker, "STATE_DIR", tmp_path)
    monkeypatch.setattr(
        tracker,
        "resolve_transfer_session_by_window_title",
        lambda title: {
            "id": "source-id",
            "summary": "Provider migration",
            "kind": source_kind,
            "transfer_worktree": "/repo/.worktrees/demo",
        }
        if title == "AI - Demo - old provider"
        else None,
    )
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    state_dir = tmp_path / "agentic-cli-status"
    state_dir.mkdir()
    (state_dir / "status.json").write_text(json.dumps({
        "generated_at": time.time() - status_age,
        "clis": {
            "vibe": {"enabled": True, "available": True, "windows": [
                {"label": "month", "used_percent": 50},
            ]},
            "grok": {"enabled": False, "available": True},
            "claude_code": {"enabled": True, "available": False},
            "openrouter": {"enabled": True, "available": True, "stale": True},
            "codex": {
                "enabled": True, "available": True,
                "instances": [
                    {"id": 1, "available": True, "authenticated": True, "windows": [
                        {"label": "5h", "used_percent": 100},
                        {"label": "week", "used_percent": 0},
                    ]},
                    {"id": 2, "available": True, "authenticated": True, "windows": [
                        {"label": "5h", "used_percent": 100, "resets_at": time.time() - 10},
                        {"label": "week", "used_percent": None},
                    ]},
                    {"id": 3, "available": True, "authenticated": False},
                    {"id": 4, "available": True, "authenticated": True},
                ],
            },
        },
    }), encoding="utf-8")
    monkeypatch.setattr(tracker, "list_instances", lambda: [
        {"id": instance, "label": "work", "logged_in": instance != 4}
        for instance in (1, 2, 3, 4)
    ])
    events = []

    selection = ("gpt-6.1-sol", "max") if target == "ca" else (None, None)

    def pick(title, destinations, models, efforts):
        """Check the offered cross-harness rows and simulate a selection.

        Parameters: title - menu title; destinations - displayed choices; models - catalog; efforts - tier lookup.
        Returns: the selected harness, account, instructions, model and effort, or None.
        """
        print(f"title={title} destinations={destinations} models={models} efforts={efforts}")
        assert title == "Transfer Provider migration"
        expected = {
            "codex": [("va", None)], "vibe": [("ca", 1), ("ca", 2)],
        }[source_kind] if target else []
        assert [(row[1], row[2]) for row in destinations] == expected
        if target and source_kind == "codex":
            assert [row[3] for row in destinations] == [[("monthly", 50)]]
        elif target:
            assert [row[3] for row in destinations] == [[("5h", 0), ("weekly", 100)], [("5h", 100)]]
        events.append("menu")
        if target == "ca":
            assert "gpt-6.1-sol" in [row[1] for row in models[target]]
            assert [row[1] for row in efforts(target, "gpt-6.1-sol")] == [
                "low", "medium", "high", "xhigh", "max",
            ]
        result = (target, account, "Continue here", *selection) if confirm and target else None
        print(result)
        return result

    def launch(session_id, harness, prompt, codex_instance, model, effort):
        """Capture the existing transfer pipeline's dispatch.

        Parameters: session_id - source id; harness - receiver; prompt - guidance;
            codex_instance - CX account; model - model override; effort - effort override.
        Returns: transfer status.
        """
        print(f"session_id={session_id} harness={harness} prompt={prompt} codex_instance={codex_instance} model={model} effort={effort}")
        events.append((session_id, harness, prompt, codex_instance, model, effort))
        assert "KITTY_WINDOW_ID" not in tracker.os.environ
        print(0)
        return 0

    monkeypatch.setenv("KITTY_WINDOW_ID", "34")
    monkeypatch.setattr(tracker, "pick_focused_transfer_destination", pick, raising=False)
    monkeypatch.setattr(tracker, "_launch_transfer_selection", launch)
    monkeypatch.setattr(
        tracker, "spawn_terminal_with_command",
        lambda *_args, **_kwargs: pytest.fail("the picker opened a terminal"),
    )

    result = tracker.cmd_transfer_window(
        tracker.parse_args(
            ["transfer-window", "--title", "AI - Demo - old provider"]
        )
    )

    assert result == 0
    assert events == (
        ["menu", ("source-id", target, "Continue here", account, *selection)]
        if confirm and target else ["menu"]
    )
    print(None)


def test_focused_transfer_quota_markup_uses_shared_gradient():
    """Render exhausted, intermediate, full and unknown limits distinctly.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    from tracker_sessions import focused_transfer_quota_markup

    markup = focused_transfer_quota_markup([("5h", 0), ("weekly", 50), ("monthly", 100)])
    for label, percentage, color in [
        ("5h", 0, "#ff0000"), ("weekly", 50, "#f8e45c"), ("monthly", 100, "#8ff0a4"),
    ]:
        assert f'background="{color}"> {label} {percentage}% </span>' in markup
    assert focused_transfer_quota_markup([]) == "Usage unavailable"
    print(None)


def test_transfer_window_ignores_duplicate_until_closed(monkeypatch, tmp_path):
    """Keep a single transfer active for a source and release it on close.

    Parameters: monkeypatch - collaborator fixture; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from importlib.machinery import SourceFileLoader

    tracker_path = Path(__file__).resolve().parents[1] / "scripts" / "codex-agent-tracker"
    loader = SourceFileLoader("tracker_transfer_window_lock", str(tracker_path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    tracker = importlib.util.module_from_spec(spec)
    loader.exec_module(tracker)
    monkeypatch.setattr(tracker, "STATE_DIR", tmp_path)
    monkeypatch.setattr(
        tracker, "resolve_transfer_session_by_window_title",
        lambda title: {"id": "source-id", "kind": "codex"},
    )
    args = tracker.parse_args(["transfer-window", "--title", "Source window"])
    launches = []

    def pick(title, destinations, models, efforts):
        """Simulate a still-open transfer and press its hotkey again.

        Parameters: title - menu title; destinations - displayed choices; models - catalog; efforts - tier lookup.
        Returns: None to close the menu.
        """
        print(f"title={title} destinations={destinations} models={models} efforts={efforts}")
        launches.append(title)
        if len(launches) == 1:
            assert tracker.cmd_transfer_window(args) == 0
        print(None)

    monkeypatch.setattr(tracker, "pick_focused_transfer_destination", pick, raising=False)
    assert tracker.cmd_transfer_window(args) == 0
    assert len(launches) == 1
    assert tracker.cmd_transfer_window(args) == 0
    assert len(launches) == 2
    print(None)


def test_transfer_window_refuses_unknown_title(monkeypatch, capsys):
    """A non-ACC focused terminal cannot be used as an accidental source."""
    import importlib.util
    from importlib.machinery import SourceFileLoader

    tracker_path = Path(__file__).resolve().parents[1] / "scripts" / "codex-agent-tracker"
    loader = SourceFileLoader("tracker_transfer_window_missing", str(tracker_path))
    spec = importlib.util.spec_from_loader("tracker_transfer_window_missing", loader)
    assert spec is not None and spec.loader is not None
    tracker = importlib.util.module_from_spec(spec)
    loader.exec_module(tracker)
    monkeypatch.setattr(
        tracker, "resolve_transfer_session_by_window_title", lambda _title: None
    )
    monkeypatch.setattr(
        tracker,
        "spawn_terminal_with_command",
        lambda *_args, **_kwargs: pytest.fail("must not open a terminal"),
    )

    args = tracker.parse_args(["transfer-window", "--title", "plain shell"])
    assert tracker.cmd_transfer_window(args) == 2
    assert "no ACC session matches focused window title" in capsys.readouterr().err


def test_transfer_window_reopens_after_receiver_console_detaches(monkeypatch, tmp_path):
    """Block a repeat while the exact linked receiver's console is attached.

    Parameters: monkeypatch - launch and client fixtures; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from importlib.machinery import SourceFileLoader

    import tracker_sessions

    tracker_path = Path(__file__).resolve().parents[1] / "scripts" / "codex-agent-tracker"
    loader = SourceFileLoader("tracker_transfer_receiver_guard", str(tracker_path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    tracker = importlib.util.module_from_spec(spec)
    loader.exec_module(tracker)
    monkeypatch.setattr(tracker, "STATE_DIR", tmp_path)
    monkeypatch.setattr(tracker, "resolve_transfer_session_by_window_title", lambda title: {
        "id": title, "kind": "codex", "tmux_name": f"acc-{title}",
    })
    tracker_sessions.record_session(
        kind="vibe", project_path=str(tmp_path), project_name="Demo",
        summary="Receiver", tmux_name="acc-receiver", session_id="receiver",
        launch_env={tracker.ACC_TRANSFER_SOURCE_TMUX_ENV: "acc-source"},
    )
    clients = {"acc-receiver": [(99, "/dev/pts/99")]}
    monkeypatch.setattr(tracker_sessions, "_tmux_client_sessions", lambda: clients)
    menu_titles = []
    monkeypatch.setattr(tracker, "pick_focused_transfer_destination",
                        lambda title, destinations, *_: menu_titles.append(title))
    source = tracker.parse_args(["transfer-window", "--title", "source"])
    other = tracker.parse_args(["transfer-window", "--title", "other"])
    assert tracker.cmd_transfer_window(source) == 0
    assert menu_titles == []
    assert tracker.cmd_transfer_window(other) == 0
    assert menu_titles == ["Transfer other"]
    clients.clear()
    assert tracker.cmd_transfer_window(source) == 0
    assert menu_titles == ["Transfer other", "Transfer source"]
    print(None)


@pytest.mark.parametrize("clipboard_ok", [True, False])
@pytest.mark.parametrize("entrypoint", ["copy-window", "transfer"])
@pytest.mark.parametrize("has_transcript", [True, False])
def test_copy_window_exports_transfer_prompt_without_launching(
    monkeypatch, tmp_path, clipboard_ok, entrypoint, has_transcript,
):
    """Copy exports F6 context, never launch argv or source-closing authority."""
    import importlib.util
    from importlib.machinery import SourceFileLoader

    tracker_path = Path(__file__).resolve().parents[1] / "scripts" / "codex-agent-tracker"
    loader = SourceFileLoader("tracker_copy_window", str(tracker_path))
    spec = importlib.util.spec_from_loader("tracker_copy_window", loader)
    assert spec is not None and spec.loader is not None
    tracker = importlib.util.module_from_spec(spec)
    loader.exec_module(tracker)
    source = {
        "id": "source-id",
        "tmux_name": "acc-source",
        "transfer_worktree": str(tmp_path),
        "copy_prompt": "obsolete original prompt",
        "launch_command": ["bash", "-c", "LIVE=wrong-shell-command"],
    }
    monkeypatch.setattr(tracker, "resolve_transfer_session", lambda _id: source)
    import worktree_transfer
    monkeypatch.setattr(
        worktree_transfer, "capture_session_transcript",
        lambda session: "user: finish the parser\nassistant: regression test still pending"
        if has_transcript else None,
    )
    monkeypatch.setattr(
        tracker, "annotate_agent_prompt", lambda kind, prompt: prompt + "\n\nselected skills",
    )
    monkeypatch.setattr(tracker, "append_log", lambda _message: None)
    monkeypatch.setattr(
        tracker,
        "resolve_transfer_session_by_window_title",
        lambda title: source
        if title == "AI - Demo - codex"
        else None,
    )
    copied: list[str] = []
    notified: list[bool] = []
    monkeypatch.setattr(
        tracker,
        "copy_prompt_to_clipboard",
        lambda prompt: copied.append(prompt) or clipboard_ok,
    )
    monkeypatch.setattr(
        tracker,
        "notify_prompt_copied",
        lambda: notified.append(True) or True,
    )
    monkeypatch.setattr(
        tracker,
        "spawn_terminal_with_command",
        lambda *_args, **_kwargs: pytest.fail("copy must not open a terminal"),
    )
    for name in ("launch_agent", "mark_phrase_automation_note_transferred", "_clear_inherited_transfer_identity"):
        monkeypatch.setattr(tracker, name, lambda *a, **kw: pytest.fail("copy changed source state"))
    original_cwd = Path.cwd()

    args = tracker.parse_args(
        ["copy-window", "--title", "AI - Demo - codex"] if entrypoint == "copy-window"
        else ["transfer", "--source-session", "source-id", "--copy"]
    )
    result = args.func(args)

    assert Path.cwd() == original_cwd
    if not has_transcript:
        assert result == 2
        assert copied == notified == []
        return
    assert result == (0 if clipboard_ok else 1)
    assert len(copied) == 1
    transcript_path = next((tmp_path / "tmp").glob("transfer-transcript*"))
    assert "regression test still pending" in transcript_path.read_text()
    assert copied[0] == build_transfer_prompt(
        worktree_path=str(tmp_path), transcript_path=str(transcript_path), close_source=False,
    ) + "\n\nselected skills"
    assert "close-transfer-source" not in copied[0]
    assert "wrong-shell-command" not in copied[0]
    assert notified == ([True] if clipboard_ok else [])


def test_copy_window_refuses_unknown_title(monkeypatch, capsys):
    """A non-ACC focused terminal cannot be copied accidentally."""
    import importlib.util
    from importlib.machinery import SourceFileLoader

    tracker_path = Path(__file__).resolve().parents[1] / "scripts" / "codex-agent-tracker"
    loader = SourceFileLoader("tracker_copy_window_missing", str(tracker_path))
    spec = importlib.util.spec_from_loader("tracker_copy_window_missing", loader)
    assert spec is not None and spec.loader is not None
    tracker = importlib.util.module_from_spec(spec)
    loader.exec_module(tracker)
    monkeypatch.setattr(
        tracker, "resolve_transfer_session_by_window_title", lambda _title: None
    )

    args = tracker.parse_args(["copy-window", "--title", "plain shell"])
    assert tracker.cmd_copy_window(args) == 2
    assert "no ACC session matches focused window title" in capsys.readouterr().err


@pytest.mark.parametrize("command", ["transfer-window", "copy-window"])
def test_desktop_window_action_resolves_only_the_supplied_session(monkeypatch, command):
    """Use the exact taskbar source for desktop transfer and copy.
    Parameters: monkeypatch - isolated dependency replacements; command - desktop public command.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} command={command}")
    import importlib.util
    from unittest.mock import Mock
    from importlib.machinery import SourceFileLoader

    tracker_path = Path(__file__).resolve().parents[1] / "scripts" / "codex-agent-tracker"
    loader = SourceFileLoader("tracker_exact_window_source", str(tracker_path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    tracker = importlib.util.module_from_spec(spec)
    loader.exec_module(tracker)
    picked = Mock(return_value=0)
    copied = Mock(return_value=0)
    resolve_title = Mock(side_effect=AssertionError("Must not use the focused title"))
    source = {"id": "hover-exact", "summary": "Same title as another console"}
    monkeypatch.setattr(tracker, "get_session", lambda session_id: source if session_id == source["id"] else None)
    monkeypatch.setattr(tracker, "resolve_transfer_session_by_window_title", resolve_title)
    monkeypatch.setattr(tracker, "_show_focused_transfer", picked)
    monkeypatch.setattr(tracker, "cmd_transfer", copied)

    args = tracker.parse_args([command, "--session-id", "hover-exact"])
    assert args.func(args) == 0
    if command == "transfer-window":
        picked.assert_called_once_with(source)
        copied.assert_not_called()
    else:
        sent = copied.call_args.args[0]
        assert (sent.source_session, sent.copy_only) == ("hover-exact", True)
        picked.assert_not_called()

    missing = tracker.parse_args([command, "--session-id", "missing"])
    assert missing.func(missing) == 2
    assert picked.call_count + copied.call_count == 1
    resolve_title.assert_not_called()
    print(None)


def test_desktop_antigravity_tier(monkeypatch, tmp_path):
    """Send the selected native tier through the desktop command.
    Parameters: monkeypatch - isolated receiver; tmp_path - lock directory.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import runpy
    module = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/codex-agent-tracker"))
    command = module["cmd_transfer_window"]
    launches = []
    monkeypatch.setitem(command.__globals__, "STATE_DIR", tmp_path)
    monkeypatch.setitem(command.__globals__, "get_session", lambda sid: {"id": sid, "kind": "vibe"})
    monkeypatch.setitem(command.__globals__, "_focused_transfer_destinations",
                        lambda kind: [("Google Antigravity", "aa", None, [])])
    monkeypatch.setitem(command.__globals__, "pick_focused_transfer_destination",
                        lambda *_: ("aa", None, "", "gemini-4-neon-medium", "high"))
    monkeypatch.setitem(command.__globals__, "cmd_transfer", lambda args: launches.append(args) or 0)
    assert command(module["parse_args"](["transfer-window", "--session-id", "demo"])) == 0
    assert [(args.model, args.effort) for args in launches] == [("gemini-4-neon-high", "")]
    print(None)
