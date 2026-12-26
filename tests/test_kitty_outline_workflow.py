"""test_kitty_outline checks: workflow scenarios (split from tests/test_kitty_outline.py)."""

from __future__ import annotations
from unittest.mock import patch
from kitty_outline import KittyOutlineSync, KittyOutlineTarget, OutlineNoteInput, outline_notes_from_status_entries


def test_workflow_stage_parser_reads_the_active_row(tmp_path):
    """The panel uses the one active row in the workflow plan."""
    from agent_workflow_status import read_workflow_stage

    plan = tmp_path / "tmp" / "workflow.md"
    plan.parent.mkdir()
    plan.write_text(
        "# Workflow\n\n## Tasks\n"
        "| Order | Task | Status | Details |\n"
        "| --- | --- | --- | --- |\n"
        "| 1 | Plan | complete | ready |\n"
        "| 2 | Establish worktree | complete | ready \\| isolated |\n"
        "| 3 | Write code | in_progress | editing |\n"
        "| 4 | Write documentation | pending | later |\n"
    )
    assert read_workflow_stage(tmp_path) == "Write code"
    plan.write_text(
        plan.read_text()
        .replace("| 3 | Write code | in_progress", "| 3 | Write code | complete")
        .replace("| 4 | Write documentation | pending", "| 4 | Write documentation | in_progress")
    )
    assert read_workflow_stage(tmp_path) == "Write documentation"
    assert read_workflow_stage(tmp_path / "missing") == ""
