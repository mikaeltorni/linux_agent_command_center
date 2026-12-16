"""Contracts for OpenCode launchers in Agent Command Center."""

from contextlib import contextmanager
from pathlib import Path
import importlib.util


ROOT = Path(__file__).resolve().parents[1]


def load_tracker():
    """Load the extensionless tracker script as a Python module."""
    path = ROOT / "scripts/codex-agent-tracker"
    spec = importlib.util.spec_from_file_location("opencode_tracker", path)
    if spec is None or spec.loader is None:
        from importlib.machinery import SourceFileLoader

        spec = importlib.util.spec_from_loader(
            "opencode_tracker", SourceFileLoader("opencode_tracker", str(path))
        )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_opencode_agent_type_and_commands_exist() -> None:
    tracker = (ROOT / "scripts/codex-agent-tracker").read_text(encoding="utf-8")
    installer = (ROOT / "lib/codex_agent_tracker.sh").read_text(encoding="utf-8")
    sessions = (ROOT / "scripts/tracker_sessions.py").read_text(encoding="utf-8")
    assert '"opencode": {' in tracker
    assert "opencode" in sessions
    for command in ("oca", "ocr", "ocac"):
        assert f'sub.add_parser("{command}"' in tracker
        assert command in installer


def test_build_opencode_launch_command_uses_mini_with_model_and_variant(monkeypatch) -> None:
    """Build an OpenCode v2 mini command with provider/model#variant and prompt.

    Parameters: monkeypatch - fixture isolating environment variables.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    module = load_tracker()
    monkeypatch.setenv("OPENCODE_MODEL", "opencode-go/glm-5.2")
    monkeypatch.setenv("OPENCODE_VARIANT", "high")
    command = module.build_opencode_launch_command(prompt="/goal hi", variant_override=None)
    assert command[1] == "mini"
    assert command[command.index("--model") + 1] == "opencode-go/glm-5.2#high"
    assert "--prompt" in command
    assert command[-1] == "/goal hi"
    assert "--auto" not in command
    assert "--variant" not in command
    assert "run" not in command
    print(None)


def test_build_opencode_launch_command_uses_mini_for_non_default_variant(monkeypatch) -> None:
    """Encode an explicit OpenCode v2 variant override in the --model #variant suffix.

    Parameters: monkeypatch - fixture isolating environment variables.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    module = load_tracker()
    monkeypatch.setenv("OPENCODE_MODEL", "opencode-go/glm-5.2")
    monkeypatch.setenv("OPENCODE_VARIANT", "high")
    command = module.build_opencode_launch_command(prompt="hi", variant_override="max")
    assert command[1] == "mini"
    assert command[command.index("--model") + 1] == "opencode-go/glm-5.2#max"
    assert "--prompt" in command
    assert command[-1] == "hi"
    assert "run" not in command
    assert "-i" not in command
    assert "--variant" not in command
    print(None)


def test_cmd_launch_opencode_wraps_through_exec_agent_command(monkeypatch) -> None:
    module = load_tracker()
    wrapped: dict[str, object] = {}

    monkeypatch.setattr(module, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(module, "prompt_from_args_or_stdin", lambda _prompt, allow_empty=False: "hi")
    monkeypatch.setattr(module, "should_prefix_goal", lambda _args: False)
    monkeypatch.setattr(module, "inject_programming_instructions", lambda prompt, _path, **kwargs: prompt)
    monkeypatch.setattr(module, "summarized_prompt_title", lambda *_args, **_kwargs: "title")
    monkeypatch.setattr(module, "set_terminal_prompt_title", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(module, "launch_feature_key", lambda: "feature")
    @contextmanager
    def fake_locked_state():
        yield {}

    monkeypatch.setattr(module, "locked_state", fake_locked_state)
    monkeypatch.setattr(module, "active_project_instance_number", lambda *_args, **_kwargs: 1)
    monkeypatch.setattr(
        module,
        "exec_agent_command",
        lambda kind, project_path, env, command: wrapped.update(
            kind=kind, project_path=project_path, command=command
        ),
    )

    result = module.cmd_launch_opencode(module.parse_args(["oca", "hi"]))

    assert result == 127
    assert wrapped["kind"] == "opencode"
    assert wrapped["project_path"] == "/repo"
    assert "--prompt" in wrapped["command"]


def test_cmd_launch_opencode_preserves_prompt_with_selected_skill(monkeypatch, tmp_path) -> None:
    """Keep the complete OpenCode prompt when a skill is selected globally.

    Parameters: monkeypatch - fixture that isolates runtime lookups; tmp_path - isolated settings and skill source directory.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}, tmp_path={tmp_path}")
    module = load_tracker()
    prompts = tmp_path / "programming-prompts"
    source = prompts / "programming_prompt_rewritten_with_evals" / "prompts" / "programming-skills" / "srp" / "SKILL.md"
    source.parent.mkdir(parents=True)
    source.write_text("---\nname: srp\n---\n# SRP\n", encoding="utf-8")
    settings = tmp_path / "settings.json"
    settings.write_text(
        '{"programming_prompts": {"skills": {"v2": {"srp": {"enabled": {"oca": true}}}}}}',
        encoding="utf-8",
    )
    wrapped: dict[str, object] = {}

    monkeypatch.setattr(module, "SETTINGS_FILE", settings)
    monkeypatch.setenv("PROGRAMMING_PROMPTS_DIR", str(prompts))
    monkeypatch.setattr(module, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(module, "prompt_from_args_or_stdin", lambda _prompt, allow_empty=False: "fix it")
    monkeypatch.setattr(module, "should_prefix_goal", lambda _args: False)
    monkeypatch.setattr(module, "summarized_prompt_title", lambda *_args, **_kwargs: "title")
    monkeypatch.setattr(module, "set_terminal_prompt_title", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(module, "launch_feature_key", lambda: "feature")

    @contextmanager
    def fake_locked_state():
        yield {}

    monkeypatch.setattr(module, "locked_state", fake_locked_state)
    monkeypatch.setattr(module, "active_project_instance_number", lambda *_args, **_kwargs: 1)
    monkeypatch.setattr(
        module,
        "exec_agent_command",
        lambda kind, project_path, env, command: wrapped.update(command=command),
    )

    result = module.cmd_launch_opencode(module.parse_args(["oca", "fix", "it"]))

    assert result == 127
    assert wrapped["command"][-1] == "fix it"
    print(None)
