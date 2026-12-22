"""test_worktree_transfer checks: plan scenarios (split from tests/test_worktree_transfer.py)."""

from __future__ import annotations
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
import pytest
from worktree_transfer import TRANSFER_READ_HISTORY_INSTRUCTION, TRANSFER_USER_INSTRUCTION_HEADER, TRANSFER_WORKTREE_INSTRUCTION_TEMPLATE, build_transfer_prompt, capture_session_transcript, harness_kind, prepare_transfer_plan, transfer_launch_allowed, write_transfer_transcript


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
