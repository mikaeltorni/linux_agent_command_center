#!/usr/bin/env python3
"""Tests for launcher model catalogs, flags, and exact CLI forwarding."""

from __future__ import annotations

import importlib.util
import io
import sys
from contextlib import redirect_stdout
from importlib.machinery import SourceFileLoader
from pathlib import Path
from test_standalone_install_common import installed_tracker_modules
from tracker_test_support import empty_locked_state


ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"


def load_module(name: str, path: Path):
    """Load one repository script as a Python module."""
    sys.path.insert(0, str(SCRIPTS))
    loader = SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def test_catalog_contains_current_exact_model_ids():
    """Static catalogs should match the current model choices.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none", file=sys.stderr)
    catalog = load_module("agent_model_catalog_test", SCRIPTS / "agent_model_catalog.py")

    assert [spec.model for spec in catalog.MODEL_CATALOGS["codex"]] == [
        "gpt-6.3-astra",
        "gpt-6.2-astra",
        "gpt-6.2-sol",
        "gpt-6-astra",
        "gpt-6.1-sol",
        "gpt-6-luna",
        "gpt-6.1-terra",
    ]
    assert [spec.model for spec in catalog.MODEL_CATALOGS["claude"]] == [
        "fable[1m]",
        "claude-mythos-5",
        "claude-mythos-preview",
        "claude-opus-5-6",
        "opus[1m]",
        "claude-sonnet-5-6",
        "sonnet-5[1m]",
        "sonnet-4-6[1m]",
        "claude-haiku-4-5-20251001",
    ]
    assert [spec.model for spec in catalog.MODEL_CATALOGS["grok"]] == [
        "grok-composer-2.5-fast",
        "grok-4.7",
        "grok-4.6",
        "grok-4.5",
    ]
    print(None, file=sys.stderr)


def test_codex_account_model_catalog_removes_pre_gpt6_selectors():
    """Retire pre-GPT-6 account choices and preserve other provider selectors.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none", file=sys.stderr)
    catalog = load_module(
        "agent_model_catalog_retired_codex_test", SCRIPTS / "agent_model_catalog.py"
    )
    tracker = load_module(
        "codex_agent_tracker_retired_codex_test", SCRIPTS / "codex-agent-tracker"
    )
    expected_codex_models = [
        "gpt-6.3-astra",
        "gpt-6.2-astra",
        "gpt-6.2-sol",
        "gpt-6-astra",
        "gpt-6.1-sol",
        "gpt-6-luna",
        "gpt-6.1-terra",
    ]
    retired_models = (
        "gpt-5.6-sol",
        "gpt-5.6-terra",
        "gpt-5.6-luna",
        "gpt-5.5",
        "gpt-5.4",
        "gpt-5.4-mini",
        "gpt-5.3-codex-spark",
    )

    assert [spec.model for spec in catalog.model_specs("codex")] == (
        expected_codex_models
    )
    model_list = tracker.format_model_list("codex", "ca")
    assert all(model not in model_list for model in retired_models)
    assert all(model in model_list for model in expected_codex_models)

    for command in ("ca", "cx", "cac"):
        for model in retired_models:
            try:
                args = tracker.parse_args([command, f"-{model}", "probe"])
            except SystemExit as exc:
                assert exc.code != 0
            else:
                assert args.model != model, (command, model)

    for command in ("oa", "na"):
        for model in ("gpt-5.5", "gpt-5.4", "gpt-5.4-mini", "gpt-5.3-codex-spark"):
            args = tracker.parse_args([command, f"-{model}", "probe"])
            assert args.model == model, (command, model)
    print(None, file=sys.stderr)


def test_model_shortcuts_parse_to_exact_ids():
    """Friendly launcher flags should become exact model parser values.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none", file=sys.stderr)
    tracker = load_module("codex_agent_tracker_model_parse", SCRIPTS / "codex-agent-tracker")

    assert tracker.parse_args(["ca", "-gpt-6.1-sol", "fix"]).model == "gpt-6.1-sol"
    assert tracker.parse_args(["cca", "-opus-5", "fix"]).model == "opus[1m]"
    assert tracker.parse_args(["cca", "-fable", "fix"]).model == "fable[1m]"
    assert tracker.parse_args(["cca", "-fable5", "fix"]).model == "fable[1m]"
    assert tracker.parse_args(["cca", "-mythos-5", "fix"]).model == "claude-mythos-5"
    assert tracker.parse_args(["cca", "-sonnet-5", "fix"]).model == "sonnet-5[1m]"
    assert tracker.parse_args(["cca", "-sonnet5", "fix"]).model == "sonnet-5[1m]"
    assert tracker.parse_args(["ga", "-comp", "task"]).model == "grok-composer-2.5-fast"
    assert tracker.parse_args(["ga", "-grok", "task"]).model == "grok-4.7"
    assert tracker.parse_args(["ga", "-grok47", "task"]).model == "grok-4.7"
    assert tracker.parse_args(["ga", "-grok-4.7", "task"]).model == "grok-4.7"
    assert tracker.parse_args(["ga", "-grok46", "task"]).model == "grok-4.6"
    assert tracker.parse_args(["ga", "-grok-4.6", "task"]).model == "grok-4.6"
    assert tracker.parse_args(["ga", "-grok45", "task"]).model == "grok-4.5"
    assert tracker.parse_args(["ga", "-grok-4.5", "task"]).model == "grok-4.5"
    assert tracker.parse_args(["gr", "-comp", "task"]).model == "grok-composer-2.5-fast"
    assert tracker.parse_args(["gr", "-grok", "fix", "the", "bug"]).model == "grok-4.7"
    assert tracker.parse_args(["gr", "-grok", "fix", "the", "bug"]).prompt == [
        "fix",
        "the",
        "bug",
    ]
    assert tracker.parse_args(["gra", "-grok", "task"]).model == "grok-4.7"
    assert tracker.parse_args(["gra", "-grok45", "task"]).model == "grok-4.5"
    assert tracker.parse_args(["gra", "-grok-4.5", "task"]).model == "grok-4.5"
    assert tracker.parse_args(["gac", "-comp", "task"]).model == "grok-composer-2.5-fast"
    assert tracker.parse_args(["gac", "-grok", "commit"]).model == "grok-4.7"
    assert tracker.parse_args(["gac", "-grok-4.5", "task"]).model == "grok-4.5"
    # Multi-word prompts after -comp stay prompt text, not model fragments.
    assert tracker.parse_args(["ga", "-comp", "fix", "the", "bug"]).prompt == [
        "fix",
        "the",
        "bug",
    ]
    print(None, file=sys.stderr)


def test_gpt_6_1_terra_short_aliases_select_the_exact_model():
    """Resolve Terra's short model and high-effort selectors to exact values.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none", file=sys.stderr)
    catalog = load_module(
        "agent_model_catalog_gpt_6_1_terra", SCRIPTS / "agent_model_catalog.py"
    )
    tracker = load_module(
        "codex_agent_tracker_gpt_6_1_terra", SCRIPTS / "codex-agent-tracker"
    )

    assert [spec.model for spec in catalog.MODEL_CATALOGS["codex"]] == [
        "gpt-6.3-astra",
        "gpt-6.2-astra",
        "gpt-6.2-sol",
        "gpt-6-astra",
        "gpt-6.1-sol",
        "gpt-6-luna",
        "gpt-6.1-terra",
    ]
    assert catalog.supported_efforts("codex", "gpt-6.1-terra") == (
        "low",
        "medium",
        "high",
        "xhigh",
        "max",
    )
    for command in ("ca", "oa", "na"):
        for selector in ("-gpt-6.1-terra", "-terra"):
            args = tracker.parse_args([command, selector, "probe"])
            assert args.model == "gpt-6.1-terra", (command, selector)
        args = tracker.parse_args([command, "-terrah", "probe"])
        assert args.model == "gpt-6.1-terra", command
        assert args.reasoning_effort == "high", command
    for command in ("ca1", "cx2", "cr9", "cac9"):
        args = tracker.parse_args([command, "-terrah", "probe"])
        assert args.model == "gpt-6.1-terra", command
        assert args.reasoning_effort == "high", command
    print(None, file=sys.stderr)


def test_gpt6_astra_aliases_parse_to_exact_id():
    """Resolve current and legacy GPT-6 aliases across launcher families.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none", file=sys.stderr)
    tracker = load_module("codex_agent_tracker_gpt6_astra", SCRIPTS / "codex-agent-tracker")
    catalog = load_module("agent_model_catalog_gpt6_luna", SCRIPTS / "agent_model_catalog.py")

    assert tracker.parse_args(["ca", "-astra", "fix"]).model == "gpt-6.3-astra"
    assert tracker.parse_args(["ca", "-6", "fix"]).model == "gpt-6-astra"
    assert tracker.parse_args(["ca", "-gpt-6", "fix"]).model == "gpt-6-astra"
    assert tracker.parse_args(["ca", "-gpt-6-astra", "fix"]).model == "gpt-6-astra"
    assert tracker.parse_args(["ca", "-luna", "fix"]).model == "gpt-6-luna"
    assert tracker.parse_args(["ca", "-gpt-6-luna", "fix"]).model == "gpt-6-luna"
    assert tracker.parse_args(["ca", "-sol", "fix"]).model == "gpt-6.2-sol"
    assert tracker.parse_args(["ca", "-gpt-6.1-sol", "fix"]).model == "gpt-6.1-sol"
    assert tracker.parse_args(["ca", "-gpt-6-sol", "fix"]).model == "gpt-6.1-sol"
    assert catalog.supported_efforts("codex", "gpt-6-luna") == (
        "low",
        "medium",
        "high",
        "xhigh",
        "max",
    )
    # Every Codex-flag front-end shares the catalog, and the prompt survives.
    assert tracker.parse_args(["oa", "-astra", "fix"]).model == "gpt-6.3-astra"
    assert tracker.parse_args(["na", "-6", "fix"]).model == "gpt-6-astra"
    assert tracker.parse_args(["cac", "-astra"]).model == "gpt-6.3-astra"
    assert tracker.parse_args(["ca", "-6", "fix", "the", "bug"]).prompt == [
        "fix",
        "the",
        "bug",
    ]
    print(None, file=sys.stderr)


def test_bare_codex_parser_leaves_default_resolution_to_launch():
    """The parser leaves no-flag model selection for the launch resolver."""
    tracker = load_module("codex_agent_tracker_default_model_parse", SCRIPTS / "codex-agent-tracker")

    assert tracker.parse_args(["ca", "fix"]).model == ""
    assert tracker.parse_args(["cx", "fix"]).model == ""


def test_codex_account_launchers_share_astra_medium_defaults():
    """Bare and numbered Codex launchers share the Astra/medium defaults.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none", file=sys.stderr)
    tracker = load_module(
        "codex_agent_tracker_all_codex_defaults", SCRIPTS / "codex-agent-tracker"
    )
    commands = (
        "ca",
        "cx",
        *(
            f"{family}{instance}"
            for family in ("ca", "cx")
            for instance in range(1, 10)
        ),
    )

    for command in commands:
        args = tracker.parse_args([command, "finish", "the", "task"])

        assert args.model == "", command
        assert args.reasoning_effort == "medium", command
        assert args.prompt == ["finish", "the", "task"], command

    assert tracker.default_model_for_kind("codex") == "gpt-6.3-astra"
    assert tracker.DEFAULT_EFFORTS["codex"] == "medium"
    assert "gpt-6.3-astra [default model; medium by default; max fixed reasoning]" in (
        tracker.format_model_list("codex", "ca")
    )
    print(None, file=sys.stderr)


def _assert_codex_argv_pins_model_effort(command, model: str, effort: str) -> None:
    """Require the shipped Codex argv to pin its model and reasoning effort.

    Parameters: command - captured argv; model - expected model id; effort - expected reasoning tier.
    Returns: None.
    """
    print(f"command={command} model={model} effort={effort}", file=sys.stderr)
    argv = list(command)
    assert "-m" in argv
    assert argv[argv.index("-m") + 1] == model
    assert (
        "-c",
        f'model_reasoning_effort="{effort}"',
    ) in list(zip(argv, argv[1:]))
    print(None, file=sys.stderr)


def _stub_codex_launch_exec(tracker, monkeypatch, commands: list) -> None:
    """Stub process spawn so ca/cx tests drive argv without tmux or Codex."""

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Repo")
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda *args: 1)
    monkeypatch.setattr(tracker, "agent_metadata_env", lambda *args: {})
    monkeypatch.setattr(tracker, "locked_state", empty_locked_state)
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda *a, **k: None)
    monkeypatch.setattr(tracker, "summarized_prompt_title", lambda *a, **k: "title")
    monkeypatch.setattr(tracker, "attach_phrase_automation_linkage", lambda *a, **k: None)
    monkeypatch.setattr(tracker, "goal_default_enabled", lambda: False)
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, path, env, command: commands.append(command),
    )


def test_no_flag_ca_and_cx_argv_pin_astra_medium(monkeypatch):
    """No-flag ca/cx put Astra and medium reasoning on the Codex argv.

    Parameters: monkeypatch - pytest monkeypatch fixture.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}", file=sys.stderr)
    tracker = load_module(
        "codex_agent_tracker_ca_argv_astra_medium", SCRIPTS / "codex-agent-tracker"
    )
    commands = []
    _stub_codex_launch_exec(tracker, monkeypatch, commands)

    for front_end in ("ca", "cx"):
        commands.clear()
        result = tracker.cmd_launch_codex(
            tracker.parse_args([front_end, "probe", "the", "default"])
        )
        assert result == 127, front_end
        _assert_codex_argv_pins_model_effort(commands[0], "gpt-6.3-astra", "medium")
        assert commands[0][-1] == "probe the default"
    commands.clear()
    assert tracker.cmd_launch_codex(tracker.parse_args(["cac", "ship", "it"])) == 127
    _assert_codex_argv_pins_model_effort(commands[0], "gpt-6.3-astra", "low")
    print(None, file=sys.stderr)


def test_ca_explicit_model_and_effort_flags_override_defaults_on_argv(monkeypatch):
    """Explicit model and effort flags override Astra/medium launch defaults.

    Parameters: monkeypatch - pytest monkeypatch fixture.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}", file=sys.stderr)
    tracker = load_module(
        "codex_agent_tracker_ca_argv_effort_override", SCRIPTS / "codex-agent-tracker"
    )
    commands = []
    _stub_codex_launch_exec(tracker, monkeypatch, commands)

    for model_flag, effort_flag, model, effort in (
        ("-luna", "-xh", "gpt-6-luna", "xhigh"),
        ("-terra", "-l", "gpt-6.1-terra", "low"),
    ):
        commands.clear()
        result = tracker.cmd_launch_codex(
            tracker.parse_args(["ca", model_flag, effort_flag, "override", "selection"])
        )
        assert result == 127, (model_flag, effort_flag)
        _assert_codex_argv_pins_model_effort(commands[0], model, effort)
        assert commands[0][-1] == "override selection"
    print(None, file=sys.stderr)


def test_cac_argv_keeps_low_effort(monkeypatch):
    """Commit-mode cac keeps low effort despite the ca high default.

    Parameters: monkeypatch - pytest monkeypatch fixture.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}", file=sys.stderr)
    tracker = load_module(
        "codex_agent_tracker_cac_argv_low", SCRIPTS / "codex-agent-tracker"
    )
    commands = []
    _stub_codex_launch_exec(tracker, monkeypatch, commands)
    monkeypatch.setattr(tracker, "apply_commit_skill", lambda prompt: prompt)
    monkeypatch.setattr(
        tracker, "completion_message_for_project", lambda name: "done"
    )

    result = tracker.cmd_launch_codex(tracker.parse_args(["cac", "ship", "it"]))

    assert result == 127
    argv = list(commands[0])
    assert ("-c", 'model_reasoning_effort="low"') in list(zip(argv, argv[1:]))
    assert 'model_reasoning_effort="high"' not in argv
    print(None, file=sys.stderr)


def test_bare_claude_shorthands_select_current_flagships():
    """Bare -opus/-sonnet/-haiku map to the current Opus, Sonnet, and Haiku.

    Parameters: none
    Returns: None
    """
    print("parameters=none", file=sys.stderr)
    tracker = load_module("codex_agent_tracker_shorthands", SCRIPTS / "codex-agent-tracker")

    assert tracker.parse_args(["cca", "-opus", "fix"]).model == "claude-opus-5-6"
    assert tracker.parse_args(["cca", "-sonnet", "fix"]).model == "claude-sonnet-5-6"
    assert tracker.parse_args(["cca", "-haiku", "fix"]).model == "claude-haiku-4-5-20251001"
    print(None, file=sys.stderr)


def test_antigravity_opus55_and_55_tags_select_opus_5_5():
    """The opus55/55 antigravity tags resolve to the Claude Opus 5.5 medium slug.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none", file=sys.stderr)
    tracker = load_module("codex_agent_tracker_antigravity_opus55", SCRIPTS / "codex-agent-tracker")

    for tag in ("-opus55", "opus55", "-55", "55", "-opus-5-5", "claude-opus-5-5"):
        parsed = tracker.parse_args(["aa", tag, "fix"])
        assert parsed.model == "claude-opus-5-5-medium", tag
        assert parsed.prompt == ["fix"], tag
    combined = tracker.parse_args(["ag", "-opus55h", "fix"])
    assert combined.model == "claude-opus-5-5-medium"
    assert combined.reasoning_effort == "high"
    print(None, file=sys.stderr)


def test_commit_aliases_default_to_cheapest_models_and_allow_overrides():
    """Commit aliases should use the configured defaults unless overridden.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none", file=sys.stderr)
    tracker = load_module("codex_agent_tracker_commit_models", SCRIPTS / "codex-agent-tracker")

    assert tracker.parse_args(["cac"]).model is None
    assert tracker.parse_args(["cac"]).reasoning_effort == "low"
    assert tracker.parse_args(["ccc"]).model == "claude-haiku-4-5-20251001"
    assert tracker.parse_args(["cac", "-gpt-6.1-sol"]).model == "gpt-6.1-sol"
    assert tracker.parse_args(["ccc", "-opus-5"]).model == "opus[1m]"
    print(None, file=sys.stderr)


def test_launch_agent_uses_selected_model_and_native_flags(monkeypatch):
    """Each runtime should receive its native model option and exact ID.

    Parameters: monkeypatch - scoped runtime patch fixture.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}", file=sys.stderr)
    tracker = load_module("codex_agent_tracker_model_launch", SCRIPTS / "codex-agent-tracker")
    commands = []

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Repo")
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda *args: 1)
    monkeypatch.setattr(tracker, "agent_metadata_env", lambda *args: {})
    monkeypatch.setattr(tracker, "locked_state", empty_locked_state)
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, path, env, command: commands.append((kind, command)),
    )

    tracker.launch_agent("codex", "fix", model="gpt-6.1-sol")
    tracker.launch_agent("claude", "fix", model="opus[1m]")
    tracker.launch_agent("grok", "probe", model="grok-composer-2.5-fast")
    tracker.launch_agent("grok", "probe", model="grok-4.6")
    tracker.launch_agent("grok", "probe", model="grok-4.5")

    assert commands[0][1][1:3] == [
        "--yolo",
        "-m",
    ]
    assert commands[0][1][3] == "gpt-6.1-sol"
    assert commands[0][1][-1] == "fix"
    assert commands[1][1][2:4] == ["--model", "opus[1m]"]
    assert commands[1][1][-1] == "fix"
    assert commands[2][1][3:5] == ["-m", "grok-composer-2.5-fast"]
    assert commands[2][1][-1] == "probe"
    assert commands[3][1][3:5] == ["-m", "grok-4.6"]
    assert commands[3][1][-1] == "probe"
    assert commands[4][1][3:5] == ["-m", "grok-4.5"]
    assert commands[4][1][-1] == "probe"
    print(None, file=sys.stderr)


def test_default_codex_launch_pins_astra_for_selected_account(monkeypatch):
    """A selected Codex account launches with the GPT-6.3 Astra default.

    Parameters: monkeypatch - pytest monkeypatch fixture.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}", file=sys.stderr)
    tracker = load_module("codex_agent_tracker_gpt6_default", SCRIPTS / "codex-agent-tracker")
    commands = []

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Repo")
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda *args: 1)
    monkeypatch.setattr(
        tracker,
        "agent_metadata_env",
        lambda *args: {tracker.ACC_CODEX_INSTANCE_ENV: "3"},
    )
    monkeypatch.setattr(tracker, "locked_state", empty_locked_state)
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, path, env, command: commands.append((kind, env, command)),
    )

    tracker.launch_agent("codex", "fix the bug")

    assert commands[0][1][tracker.ACC_CODEX_INSTANCE_ENV] == "3"
    assert commands[0][2][1:3] == ["--yolo", "-m"]
    assert commands[0][2][3] == "gpt-6.3-astra"
    _assert_codex_argv_pins_model_effort(commands[0][2], "gpt-6.3-astra", "medium")
    assert commands[0][2][-1] == "fix the bug"
    print(None, file=sys.stderr)


def test_default_codex_launch_uses_astra_when_account_has_capacity(monkeypatch):
    """A healthy selected account uses the same GPT-6.3 Astra default.

    Parameters: monkeypatch - pytest monkeypatch fixture.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}", file=sys.stderr)
    tracker = load_module("codex_agent_tracker_gpt6_healthy_default", SCRIPTS / "codex-agent-tracker")
    commands = []

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Repo")
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda *args: 1)
    monkeypatch.setattr(
        tracker,
        "agent_metadata_env",
        lambda *args: {tracker.ACC_CODEX_INSTANCE_ENV: "3"},
    )
    monkeypatch.setattr(tracker, "locked_state", empty_locked_state)
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, path, env, command: commands.append(command),
    )

    tracker.launch_agent("codex", "use the configured default")

    assert commands[0][1:3] == ["--yolo", "-m"]
    assert commands[0][3] == "gpt-6.3-astra"
    _assert_codex_argv_pins_model_effort(commands[0], "gpt-6.3-astra", "medium")
    assert commands[0][-1] == "use the configured default"
    print(None, file=sys.stderr)


def test_launcher_ls_prints_models_without_launching(monkeypatch):
    """The ca and cca ls forms should return model lists directly."""
    tracker = load_module("codex_agent_tracker_model_ls", SCRIPTS / "codex-agent-tracker")
    monkeypatch.setattr(
        tracker,
        "format_model_list",
        lambda kind, command: f"{command}:{kind}",
    )

    for command, handler, expected in (
        ("ca", tracker.cmd_launch_codex, "ca:codex\n"),
        ("cca", tracker.cmd_launch_claude, "cca:claude\n"),
        ("ga", tracker.cmd_launch_grok, "ga:grok\n"),
    ):
        output = io.StringIO()
        with redirect_stdout(output):
            result = handler(tracker.parse_args([command, "ls"]))
        assert result == 0
        assert output.getvalue() == expected


def test_grok_no_flag_default_is_grok_46(monkeypatch):
    """Unset GROK_CODEX_MODEL resolves the shipped Grok 4.6 default."""
    tracker = load_module("codex_agent_tracker_grok_default", SCRIPTS / "codex-agent-tracker")
    monkeypatch.delenv("GROK_CODEX_MODEL", raising=False)

    assert tracker.default_model_for_kind("grok") == "grok-4.6"
    # Explicit env still wins over the catalog default.
    monkeypatch.setenv("GROK_CODEX_MODEL", "grok-composer-2.5-fast")
    assert tracker.default_model_for_kind("grok") == "grok-composer-2.5-fast"


def test_catalog_resolve_grok_short_flags():
    """Catalog flag resolution is the source of truth for -comp, -grok, and aliases."""
    catalog = load_module("agent_model_catalog_resolve_test", SCRIPTS / "agent_model_catalog.py")

    assert catalog.resolve_model_flag("grok", "-comp") == "grok-composer-2.5-fast"
    assert catalog.resolve_model_flag("grok", "comp") == "grok-composer-2.5-fast"
    assert catalog.resolve_model_flag("grok", "-grok") == "grok-4.7"
    assert catalog.resolve_model_flag("grok", "grok") == "grok-4.7"
    assert catalog.resolve_model_flag("grok", "-grok47") == "grok-4.7"
    assert catalog.resolve_model_flag("grok", "grok-4.7") == "grok-4.7"
    assert catalog.resolve_model_flag("grok", "-grok46") == "grok-4.6"
    assert catalog.resolve_model_flag("grok", "grok46") == "grok-4.6"
    assert catalog.resolve_model_flag("grok", "-grok-4.6") == "grok-4.6"
    assert catalog.resolve_model_flag("grok", "grok-4.6") == "grok-4.6"
    assert catalog.resolve_model_flag("grok", "-grok45") == "grok-4.5"
    assert catalog.resolve_model_flag("grok", "grok45") == "grok-4.5"
    assert catalog.resolve_model_flag("grok", "-grok-4.5") == "grok-4.5"
    assert catalog.resolve_model_flag("grok", "grok-4.5") == "grok-4.5"
    assert catalog.supported_efforts("grok", "grok-4.7") == (
        "low",
        "medium",
        "high",
        "xhigh",
    )
    assert catalog.DEFAULT_MODELS.get("grok") == "grok-4.6"


def test_installer_copies_model_catalog_module() -> None:
    """The shared installer deploys the model catalog and its data module.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    assert {"agent_model_catalog.py", "codex_model_definitions.py"} <= installed_tracker_modules()
    print(None)


def test_spoken_model_name_uses_catalog_labels():
    """Catalog model IDs, flags, and aliases should resolve to TTS-ready labels.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none", file=sys.stderr)
    catalog = load_module("agent_model_catalog_spoken_test", SCRIPTS / "agent_model_catalog.py")

    assert catalog.spoken_model_name("claude", "claude-fable-5") == "Fable 5"
    assert catalog.spoken_model_name("claude", "fable") == "Fable 5"
    assert catalog.spoken_model_name("claude", "haiku") == "Haiku 4 point 5"
    assert catalog.spoken_model_name("claude", "opus") == "Opus 5 point 6"
    assert catalog.spoken_model_name("claude", "claude-sonnet-5") == "Sonnet 5"
    assert catalog.spoken_model_name("codex", "gpt-6.1-sol") == "GPT 6 point 1 Sol"
    assert catalog.spoken_model_name("grok", "grok-composer-2.5-fast") == "Grok Composer 2 point 5"
    assert catalog.spoken_model_name("grok", "grok-4.7") == "Grok 4 point 7"
    assert catalog.spoken_model_name("grok", "grok-4.6") == "Grok 4 point 6"
    assert catalog.spoken_model_name("grok", "grok-4.5") == "Grok 4 point 5"
    assert catalog.spoken_model_name("grok", "grok") == "Grok 4 point 7"
    assert catalog.spoken_model_name("grok", "grok47") == "Grok 4 point 7"
    assert catalog.spoken_model_name("grok", "grok46") == "Grok 4 point 6"
    assert catalog.spoken_model_name("grok", "grok45") == "Grok 4 point 5"
    assert catalog.spoken_model_name("grok", "comp") == "Grok Composer 2 point 5"
    print(None, file=sys.stderr)


def test_spoken_model_name_humanizes_unknown_ids():
    """Unknown model IDs should be spoken as readable words, not raw slugs."""
    catalog = load_module("agent_model_catalog_spoken_fallback_test", SCRIPTS / "agent_model_catalog.py")

    assert catalog.spoken_model_name("qwen", "qwen3-coder-30b") == "Qwen3 Coder 30b"
    assert catalog.spoken_model_name("codex", "gpt-6-mini") == "GPT 6 Mini"
    assert catalog.spoken_model_name("claude", "") == ""
    # The vendor word is dropped only as a prefix, never mid-name.
    assert catalog.spoken_model_name("claude", "opus-claude-x") == "Opus Claude X"


def test_vibe_effort_without_model_falls_back_to_default_flash(monkeypatch):
    """A Vibe thinking flag alone must target the default model (Mistral 5 Flash).

    Parameters: monkeypatch - pytest monkeypatch fixture isolating the environment.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}", file=sys.stderr)
    import pytest
    catalog = load_module("agent_model_catalog_vibe_default_test", SCRIPTS / "agent_model_catalog.py")
    monkeypatch.delenv("VIBE_ACTIVE_MODEL", raising=False)
    effort_only = catalog.vibe_model_environment(None, "low")
    explicit = catalog.vibe_model_environment("mistral-5-0-flash", "low")
    assert effort_only == explicit
    assert effort_only["VIBE_ACTIVE_MODEL"] == catalog.VIBE_DEFAULT_MODEL[2]
    assert effort_only["VIBE_MODELS__mistral-5-0-flash__THINKING"] == "low"
    assert effort_only["VIBE_MODELS__mistral-5-0-flash__NAME"] == "mistral-5-0-flash"
    assert effort_only["VIBE_MODELS__mistral-5-0-flash__SUPPORTS_IMAGES"] == "true"
    # VIBE_ACTIVE_MODEL holding the provider id resolves to the same preset.
    monkeypatch.setenv("VIBE_ACTIVE_MODEL", "mistral-5-0-flash")
    assert catalog.vibe_model_environment(None, "high")["VIBE_MODELS__mistral-5-0-flash__THINKING"] == "high"
    monkeypatch.delenv("VIBE_ACTIVE_MODEL", raising=False)
    # Unknown explicit models and unsupported efforts are still rejected.
    with pytest.raises(ValueError):
        catalog.vibe_model_environment("devstral", "low")
    with pytest.raises(ValueError):
        catalog.vibe_model_environment(None, "medium")
    assert catalog.vibe_model_environment(None, None) == {}
    for spelling in ("m5f", "mistral-5-flash", "mistral-5-0-flash"):
        assert catalog.vibe_model_label(spelling) == "Mistral 5 Flash"
    for spelling in ("m5n", "mistral-5-nano", "mistral-5-0-nano"):
        assert catalog.vibe_model_label(spelling) == "Mistral 5 Nano"
    assert catalog.vibe_model_label("ml4") == "Mistral Large 4"
    print(None, file=sys.stderr)


def test_vibe_launch_selection_defaults_new_sessions_to_flash_high(monkeypatch):
    """New sessions default to Flash on high; explicit choices and resumes are kept.

    Parameters: monkeypatch - pytest monkeypatch fixture isolating the environment.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}", file=sys.stderr)
    catalog = load_module("agent_model_catalog_vibe_launch_test", SCRIPTS / "agent_model_catalog.py")
    monkeypatch.delenv("VIBE_ACTIVE_MODEL", raising=False)
    flash = "mistral-5-0-flash"
    cases = (
        (None, None, False, (flash, "high")),
        (flash, None, False, (flash, "high")),
        (None, "low", False, (None, "low")),
        ("mistral-large-4-0-3", None, False, ("mistral-large-4-0-3", None)),
        (None, None, True, (None, None)),
    )
    for model, effort, continuing, expected in cases:
        actual = catalog.vibe_launch_selection(model, effort, continuing)
        assert actual == expected, (model, effort, continuing)
    monkeypatch.setenv("VIBE_ACTIVE_MODEL", "devstral")
    assert catalog.vibe_launch_selection(None, None, False) == (None, None)
    print(None, file=sys.stderr)


def test_strip_free_marker_removes_free_word_from_model_names():
    """The free-tier marker must be removable from any model id or label.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none", file=sys.stderr)
    catalog = load_module("agent_model_catalog_free_marker", SCRIPTS / "agent_model_catalog.py")
    cases = {
        "opencode/deepseek-v4.1-flash-free": "opencode/deepseek-v4.1-flash",
        "opencode/hy3-free": "opencode/hy3",
        "nvidia/nemotron-3-super-120b-a12b:free": "nvidia/nemotron-3-super-120b-a12b",
        "Nemotron 3 Super (free)": "Nemotron 3 Super",
        "Hy3 Free": "Hy3",
        "gpt-6.3-astra": "gpt-6.3-astra",
        "": "",
    }
    for raw, expected in cases.items():
        assert catalog.strip_free_marker(raw) == expected, raw
    print(None, file=sys.stderr)


def test_model_display_labels_never_show_free_marker():
    """Tracker stats labels must not contain the free word; raw matching stays intact.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none", file=sys.stderr)
    catalog = load_module("agent_model_catalog_free_labels", SCRIPTS / "agent_model_catalog.py")
    assert catalog.model_metadata_label("opencode", "opencode/hy3-free") == "Hy3"
    assert catalog.model_metadata_label("opencode", "opencode/deepseek-v4.1-flash-free") == "DeepSeek V4.1 Flash"
    assert catalog.model_metadata_label("na", "nvidia/nemotron-3-super-120b-a12b:free") == "Nemotron 3 Super 120b A12b"
    assert catalog.display_model("opencode", "opencode/hy3-free") == "opencode/hy3"
    assert catalog.display_model("na", "nvidia/nemotron-3-super-120b-a12b:free") == "nvidia/nemotron-3-super-120b-a12b"
    assert catalog.display_model("codex", "unknown/vendor") == "unknown/vendor"
    # Functional matching still uses the raw id with its free marker.
    assert catalog.is_public_repo_only_model("opencode/deepseek-v4.1-flash-free") is True
    print(None, file=sys.stderr)


def test_antigravity_effort_suffixed_slugs_resolve_to_label_and_effort():
    """Effort-suffixed antigravity slugs show the catalog label, not the namestring.

    Antigravity folds the reasoning tier into the native model slug
    (``gemini-4-neon-high``); display and metadata must split it back out so
    every harness shows model name plus effort the same way.
    Parameters: none.
    Returns: None.
    """
    print("parameters=none", file=sys.stderr)
    catalog = load_module("agent_model_catalog_antigravity_slugs", SCRIPTS / "agent_model_catalog.py")
    assert catalog.split_model_effort("antigravity", "gemini-4-neon-high") == ("gemini-4-neon-medium", "high")
    assert catalog.split_model_effort("antigravity", "gemini-4-neon-medium") == ("gemini-4-neon-medium", "medium")
    assert catalog.split_model_effort("antigravity", "gemini-4-carbon-low") == ("gemini-4-carbon-medium", "low")
    assert catalog.split_model_effort("antigravity", "gemini-4-hydrogen-xhigh") == ("gemini-4-hydrogen-medium", "xhigh")
    assert catalog.split_model_effort("codex", "gpt-6.3-astra") == ("gpt-6.3-astra", "")
    assert catalog.split_model_effort("codex", "unknown/vendor") == ("unknown/vendor", "")
    assert catalog.display_model("antigravity", "gemini-4-neon-high") == "Gemini 4 Neon"
    assert catalog.display_model("antigravity", "gemini-4-carbon-low") == "Gemini 4 Carbon"
    assert catalog.display_model("antigravity", "gemini-4-neon-medium") == "Gemini 4 Neon"
    assert catalog.display_model("antigravity", "Gemini 4 Neon") == "Gemini 4 Neon"
    assert catalog.display_model("codex", "gpt-6.3-astra") == "GPT-6.3 Astra"
    assert catalog.display_model("codex", "unknown/vendor") == "unknown/vendor"
    assert catalog.model_metadata_label("antigravity", "gemini-4-neon-high") == "Gemini 4 Neon"
    assert catalog.model_metadata_label("antigravity", "claude-opus-5-5-low") == "Claude Opus 5.5"
    print(None, file=sys.stderr)
