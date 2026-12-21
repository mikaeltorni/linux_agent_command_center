"""Tests for Claude Code SessionStart instruction hook (scripts/load_project_agents.py)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "scripts" / "load_project_agents.py"


def _load_module():
    """Load scripts/load_project_agents.py as an isolated module.

    Parameters: none.
    Returns: loaded load_project_agents module object.
    """
    print("parameters=none", file=sys.stderr)
    spec = importlib.util.spec_from_file_location("load_project_agents_under_test", MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    print(module, file=sys.stderr)
    return module


def _write_managed_claude_md(claude_dir: Path, policies: tuple[str, ...]) -> Path:
    """Create a managed global CLAUDE.md with the given selected policies.

    Parameters: claude_dir - Claude config directory; policies - policy keys to list under Selected policies.
    Returns: path to the created CLAUDE.md file.
    """
    print(f"claude_dir={claude_dir} policies={policies}", file=sys.stderr)
    claude_dir.mkdir(parents=True, exist_ok=True)
    path = claude_dir / "CLAUDE.md"
    bullets = "\n".join(f"- `{policy}`" for policy in policies)
    path.write_text(
        "<!-- programming-prompts:global-instructions:start -->\n"
        "# Global agent instructions\n\n"
        "## Selected policies\n\n"
        f"{bullets}\n"
        "<!-- programming-prompts:global-instructions:end -->\n",
        encoding="utf-8",
    )
    print(path, file=sys.stderr)
    return path


def test_session_start_emits_plain_text_global_policy_and_workflow_startup(tmp_path, monkeypatch, capsys):
    """Emit concise plain-text global policy, workflow, and worktree startup from CLAUDE.md.

    Parameters: tmp_path - temporary directory fixture; monkeypatch - env patch fixture; capsys - output capture fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} capsys={capsys}", file=sys.stderr)
    mod = _load_module()
    project = tmp_path / "proj"
    project.mkdir()
    claude_dir = tmp_path / "claude"
    claude_md = _write_managed_claude_md(
        claude_dir,
        ("claude-workflow-startup", "session-review-edits", "v2:commenting", "v2:workflow", "v2:worktree"),
    )
    workflow_file = tmp_path / "state" / "workflow" / "abc.md"
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(claude_dir))
    monkeypatch.setenv("ACC_WORKFLOW_FILE", str(workflow_file))
    monkeypatch.delenv("ACC_CLAUDE_NO_SKILLS", raising=False)
    capsys.readouterr()

    assert mod.main() == 0
    out = capsys.readouterr().out
    assert str(claude_md) in out
    assert "v2:commenting" in out
    assert "v2:workflow" in out
    assert "v2:worktree" in out
    assert str(workflow_file) in out
    assert "## Tasks" in out
    assert "## Microsteps" in out
    assert "required deliverable" in out
    assert "## Edited worktrees" in out
    assert ".worktrees" in out
    assert len(out) < 4000
    print(None, file=sys.stderr)


def test_session_start_omits_workflow_guidance_when_workflow_unselected(tmp_path, monkeypatch, capsys):
    """List selected global policies without workflow/worktree directives when unselected.

    Parameters: tmp_path - temporary directory fixture; monkeypatch - env patch fixture; capsys - output capture fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} capsys={capsys}", file=sys.stderr)
    mod = _load_module()
    project = tmp_path / "proj"
    project.mkdir()
    claude_dir = tmp_path / "claude"
    claude_md = _write_managed_claude_md(claude_dir, ("v2:commenting", "v2:testing"))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(claude_dir))
    monkeypatch.delenv("ACC_WORKFLOW_FILE", raising=False)
    monkeypatch.delenv("ACC_CLAUDE_NO_SKILLS", raising=False)
    capsys.readouterr()

    assert mod.main() == 0
    out = capsys.readouterr().out
    assert str(claude_md) in out
    assert "v2:commenting" in out
    assert "v2:testing" in out
    assert "## Microsteps" not in out
    assert "## Edited worktrees" not in out
    print(None, file=sys.stderr)


def test_session_start_respects_no_skills_and_missing_managed_policies(tmp_path, monkeypatch, capsys):
    """Suppress global policy reminders when ACC_CLAUDE_NO_SKILLS=1 or CLAUDE.md has no managed block.

    Parameters: tmp_path - temporary directory fixture; monkeypatch - env patch fixture; capsys - output capture fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} capsys={capsys}", file=sys.stderr)
    mod = _load_module()
    project = tmp_path / "proj"
    project.mkdir()
    claude_dir = tmp_path / "claude"
    _write_managed_claude_md(claude_dir, ("v2:workflow", "v2:worktree"))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(claude_dir))
    monkeypatch.setenv("ACC_CLAUDE_NO_SKILLS", "1")
    capsys.readouterr()

    assert mod.main() == 0
    assert capsys.readouterr().out == ""

    monkeypatch.delenv("ACC_CLAUDE_NO_SKILLS", raising=False)
    (claude_dir / "CLAUDE.md").write_text("# Personal notes only\n", encoding="utf-8")
    assert mod.main() == 0
    assert capsys.readouterr().out == ""
    print(None, file=sys.stderr)


def test_project_agents_only_emits_pointer_without_duplicating_large_body(tmp_path, monkeypatch, capsys):
    """Avoid duplicating or overflowing AGENTS.md when Claude Code loads it natively.

    Parameters: tmp_path - temporary directory fixture; monkeypatch - env patch fixture; capsys - output capture fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} capsys={capsys}", file=sys.stderr)
    mod = _load_module()
    project = tmp_path / "proj"
    project.mkdir()
    agents_md = project / "AGENTS.md"
    agents_md.write_text("# Repo rules\n" + ("LARGE_BODY_LINE\n" * 2000), encoding="utf-8")
    claude_dir = tmp_path / "claude"
    claude_dir.mkdir()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(claude_dir))
    monkeypatch.delenv("ACC_CLAUDE_FORCE_AGENTS_HOOK", raising=False)
    monkeypatch.delenv("ACC_CLAUDE_NO_SKILLS", raising=False)
    capsys.readouterr()

    assert mod.main() == 0
    out = capsys.readouterr().out
    assert str(agents_md) in out
    assert "LARGE_BODY_LINE" not in out
    assert len(out) < 1000
    print(None, file=sys.stderr)


def test_project_with_claude_md_and_agents_md_injects_agents_body(tmp_path, monkeypatch, capsys):
    """Inject AGENTS.md via SessionStart when a project also ships CLAUDE.md without @AGENTS.md.

    Parameters: tmp_path - temporary directory fixture; monkeypatch - env patch fixture; capsys - output capture fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} capsys={capsys}", file=sys.stderr)
    mod = _load_module()
    for claude_rel in ("CLAUDE.md", ".claude/CLAUDE.md"):
        project = tmp_path / f"proj_{claude_rel.replace('/', '_')}"
        project.mkdir(parents=True)
        claude_file = project / claude_rel
        claude_file.parent.mkdir(parents=True, exist_ok=True)
        claude_file.write_text("# Project CLAUDE instructions\n", encoding="utf-8")
        (project / "AGENTS.md").write_text("# Project AGENTS\nUNIQUE_AGENTS_RULE\n", encoding="utf-8")
        claude_dir = tmp_path / "claude"
        claude_dir.mkdir(exist_ok=True)
        monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project))
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(claude_dir))
        monkeypatch.delenv("ACC_CLAUDE_FORCE_AGENTS_HOOK", raising=False)
        capsys.readouterr()

        assert mod.main() == 0
        out = capsys.readouterr().out
        assert "UNIQUE_AGENTS_RULE" in out
    print(None, file=sys.stderr)


def test_project_claude_md_importing_agents_md_does_not_duplicate(tmp_path, monkeypatch, capsys):
    """Do not duplicate AGENTS.md when project CLAUDE.md already imports @AGENTS.md.

    Parameters: tmp_path - temporary directory fixture; monkeypatch - env patch fixture; capsys - output capture fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} capsys={capsys}", file=sys.stderr)
    mod = _load_module()
    project = tmp_path / "proj"
    project.mkdir()
    (project / "CLAUDE.md").write_text("See @AGENTS.md for shared rules.\n", encoding="utf-8")
    agents_md = project / "AGENTS.md"
    agents_md.write_text("# Project AGENTS\nSHARED_IMPORTED_RULE\n", encoding="utf-8")
    claude_dir = tmp_path / "claude"
    claude_dir.mkdir()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(claude_dir))
    monkeypatch.delenv("ACC_CLAUDE_FORCE_AGENTS_HOOK", raising=False)
    capsys.readouterr()

    assert mod.main() == 0
    out = capsys.readouterr().out
    assert str(agents_md) in out
    assert "SHARED_IMPORTED_RULE" not in out
    print(None, file=sys.stderr)


def test_force_agents_hook_always_injects_full_agents_body(tmp_path, monkeypatch, capsys):
    """ACC_CLAUDE_FORCE_AGENTS_HOOK=1 should always inject the full AGENTS.md body.

    Parameters: tmp_path - temporary directory fixture; monkeypatch - env patch fixture; capsys - output capture fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} capsys={capsys}", file=sys.stderr)
    mod = _load_module()
    project = tmp_path / "proj"
    project.mkdir()
    (project / "AGENTS.md").write_text("# Project AGENTS\nFORCED_AGENTS_RULE\n", encoding="utf-8")
    claude_dir = tmp_path / "claude"
    claude_dir.mkdir()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(claude_dir))
    monkeypatch.setenv("ACC_CLAUDE_FORCE_AGENTS_HOOK", "1")
    capsys.readouterr()

    assert mod.main() == 0
    out = capsys.readouterr().out
    assert "FORCED_AGENTS_RULE" in out
    print(None, file=sys.stderr)
