"""Contracts for Grok launchers in Agent Command Center."""

from pathlib import Path
import importlib.util


ROOT = Path(__file__).resolve().parents[1]


def load_tracker():
    """Load the extensionless tracker script as a Python module."""
    path = ROOT / "scripts/codex-agent-tracker"
    spec = importlib.util.spec_from_file_location("grok_goal_tracker", path)
    if spec is None or spec.loader is None:
        from importlib.machinery import SourceFileLoader

        spec = importlib.util.spec_from_loader(
            "grok_goal_tracker", SourceFileLoader("grok_goal_tracker", str(path))
        )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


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


def test_bare_grok_resume_opens_interactive_session_picker(monkeypatch) -> None:
    """Bare ``gr`` should open Grok's global session picker inside the TUI."""
    tracker = load_tracker()
    launched = {}
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, project_path, env, command: launched.update(
            kind=kind, project_path=project_path, command=command
        ),
    )

    result = tracker.cmd_resume_grok(tracker.parse_args(["gr"]))

    assert result == 127
    assert launched["kind"] == "grok"
    assert launched["project_path"] == "/repo"
    assert launched["command"] == [
        tracker.AGENT_TYPES["grok"]["command"],
        *tracker.AGENT_TYPES["grok"].get("args", []),
        "/resume",
    ]


def test_prompted_grok_resume_still_continues_latest_session(monkeypatch) -> None:
    """A follow-up passed to ``gr`` should preserve the existing continuation path."""
    tracker = load_tracker()
    launched = {}
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "inject_programming_instructions", lambda prompt, path: prompt)
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda kind, prompt, **kwargs: launched.update(kind=kind, prompt=prompt, **kwargs) or 0,
    )

    monkeypatch.setattr(tracker, "goal_default_enabled", lambda: False)
    result = tracker.cmd_resume_grok(tracker.parse_args(["gr", "continue", "work"]))

    assert result == 0
    assert launched["kind"] == "grok"
    assert launched["prompt"] == "continue work"
    assert launched["resume"] is True


def test_acc_preflight_names_grok_and_installs_its_default_component() -> None:
    """The delegated setup remains generic and documents Grok ownership."""
    installer = (ROOT / "scripts/install_standalone.sh").read_text(encoding="utf-8")
    agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    assert "Codex/Claude/Cline/Grok" in installer
    assert "Grok" in agents


def test_grok_commands_accept_goal_shortcut() -> None:
    """Every g-prefixed prompt command should expose -g and --goal."""
    tracker = load_tracker()
    for command in ("ga", "gr", "gra", "gac"):
        args = tracker.parse_args([command, "-g", "finish", "the", "task"])
        assert args.goal is True
        assert args.prompt == ["finish", "the", "task"]


def test_grok_default_voice_is_distinct_from_all_acc_runtime_defaults(monkeypatch) -> None:
    """Grok must not reuse any other ACC launch-metadata default voice."""
    monkeypatch.delenv("GROK_TTS_VOICE", raising=False)
    monkeypatch.delenv("QWEN_CODEX_TTS_VOICE", raising=False)
    monkeypatch.delenv("CLAUDE_TTS_VOICE", raising=False)
    monkeypatch.delenv("CLINE_TTS_VOICE", raising=False)
    monkeypatch.delenv("CODEX_TTS_VOICE", raising=False)
    monkeypatch.delenv("CODEX__TTS_VOICE", raising=False)
    tracker = load_tracker()
    grok_voice = tracker.agent_metadata_env("grok", "/repo", "Repo", 1)["GROK_TTS_VOICE"]
    other_defaults = {
        kind: tracker.agent_metadata_env(kind, "/repo", "Repo", 1)["CODEX__TTS_VOICE"]
        for kind in ("codex", "claude", "qwen", "cline")
    }
    assert grok_voice == "af_kore"
    assert grok_voice not in other_defaults.values()
    assert other_defaults["qwen"] == "af_heart"
    assert other_defaults["cline"] == "af_nova"


def test_grok_default_voice_is_distinct_from_qwen(monkeypatch) -> None:
    """Grok launch metadata must not reuse Local/Qwen's af_heart default."""
    monkeypatch.delenv("GROK_TTS_VOICE", raising=False)
    monkeypatch.delenv("QWEN_CODEX_TTS_VOICE", raising=False)
    tracker = load_tracker()
    grok_env = tracker.agent_metadata_env("grok", "/repo", "Repo", 1)
    qwen_env = tracker.agent_metadata_env("qwen", "/repo", "Repo", 1)
    assert grok_env["GROK_TTS_VOICE"] == "af_kore"
    assert grok_env["CODEX__TTS_VOICE"] == "af_kore"
    assert qwen_env["CODEX__TTS_VOICE"] == "af_heart"
    assert grok_env["CODEX__TTS_VOICE"] != qwen_env["CODEX__TTS_VOICE"]
    assert tracker.voice_for_kind("grok", {}) == "af_kore"



def test_grok_model_shortcuts_parse_to_exact_ids() -> None:
    """Grok launchers should resolve -comp and -grok to exact CLI model IDs."""
    tracker = load_tracker()
    assert tracker.parse_args(["ga", "-comp", "task"]).model == "grok-composer-2.5-fast"
    assert tracker.parse_args(["ga", "-grok", "task"]).model == "grok-build"
    assert tracker.parse_args(["gac", "-grok", "commit"]).model == "grok-build"


def test_grok_goal_prefix_is_applied_before_launch(monkeypatch) -> None:
    """The Grok launch handler should convert -g into a /goal prompt."""
    tracker = load_tracker()
    launched = []
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda title: None)
    monkeypatch.setattr(tracker, "summarized_prompt_title", lambda prompt, path, feature_key="": prompt)
    monkeypatch.setattr(tracker, "inject_programming_instructions", lambda prompt, path: prompt)
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda kind, prompt, **kwargs: launched.append((kind, prompt, kwargs)) or 0,
    )

    args = tracker.parse_args(["ga", "-g", "finish", "the", "task"])
    assert tracker.cmd_launch_grok(args) == 0
    assert launched[0][0:2] == ("grok", "/goal finish the task")
