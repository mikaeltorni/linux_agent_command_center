"""test_worktree_transfer checks: cli scenarios (split from tests/test_worktree_transfer.py)."""

from __future__ import annotations
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
import pytest
from worktree_transfer import TRANSFER_READ_HISTORY_INSTRUCTION, TRANSFER_USER_INSTRUCTION_HEADER, TRANSFER_WORKTREE_INSTRUCTION_TEMPLATE, build_transfer_prompt, capture_session_transcript, harness_kind, prepare_transfer_plan, transfer_launch_allowed, write_transfer_transcript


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
