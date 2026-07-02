"""Contracts for Grok launchers in Agent Command Center."""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_grok_agent_type_and_g_prefixed_commands_exist() -> None:
    """Grok uses its own g prefix for launch, resume, all, and commit."""
    tracker = (ROOT / "scripts/codex-agent-tracker").read_text(encoding="utf-8")
    installer = (ROOT / "lib/codex_agent_tracker.sh").read_text(encoding="utf-8")
    assert '"grok": {' in tracker
    assert 'str(Path.home() / ".local/bin/grok")' in tracker
    for command in ("ga", "gr", "gra", "gac"):
        assert f'sub.add_parser("{command}"' in tracker
        assert command in installer


def test_grok_launch_uses_documented_prompt_and_resume_flags() -> None:
    """ACC maps prompts and sessions to Grok's official CLI contract."""
    tracker = (ROOT / "scripts/codex-agent-tracker").read_text(encoding="utf-8")
    assert 'kind == "grok"' in tracker
    assert 'command.extend(["--continue"])' in tracker
    assert 'elif kind == "grok" and prompt:' in tracker
    assert "if interactive:" in tracker
    assert "command.append(prompt)" in tracker
    assert "cmd_launch_grok" in tracker
    assert "cmd_resume_grok" in tracker


def test_acc_preflight_names_grok_and_installs_its_default_component() -> None:
    """The delegated setup remains generic and documents Grok ownership."""
    installer = (ROOT / "scripts/install_standalone.sh").read_text(encoding="utf-8")
    agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    assert "Codex/Claude/Cline/Grok" in installer
    assert "Grok" in agents
