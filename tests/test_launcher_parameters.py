#!/usr/bin/env python3
"""Public tests for ACC console launcher parameters, -nm night mode, and RCTRL tooltips."""

from __future__ import annotations

import importlib.util
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
EXPECTED_NIGHT_MODE_SUFFIX = (
    "\n\n"
    "DO NOT ASK ANY QUESTIONS. We are running this overnight and it should be done by the morning."
)


def _load_tracker():
    """Load the extensionless dispatcher script as a Python module.

    Parameters: none.
    Returns: loaded codex-agent-tracker module.
    """
    print("parameters=none")
    if str(SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SCRIPTS))
    loader = SourceFileLoader("acc_launcher_params_tracker", str(SCRIPTS / "codex-agent-tracker"))
    spec = importlib.util.spec_from_loader("acc_launcher_params_tracker", loader)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["acc_launcher_params_tracker"] = module
    spec.loader.exec_module(module)
    print(module)
    return module


tracker = _load_tracker()

ALL_NIGHT_MODE_COMMANDS = (
    "ca", "cx", "aa", "ag", "va", "vx", "cap",
    "cr", "cra", "cac",
    "cca", "ccr", "ccc",
    "cla", "clr", "clac",
    "ga", "gr", "gra", "gac",
    "oa", "ora", "oac",
    "na", "nr", "nra", "nac",
    "qa", "qr", "qra", "qac",
    "oca", "ocr", "ocac",
)


@pytest.mark.parametrize("command", ALL_NIGHT_MODE_COMMANDS)
@pytest.mark.parametrize("flag", ("-nm", "--night-mode"))
def test_night_mode_flag_parses_across_console_commands(command: str, flag: str) -> None:
    """Accept -nm and --night-mode on every prompt-capable console command.

    Parameters: command - console front-end command; flag - short or long night-mode switch.
    Returns: None.
    """
    print(f"command={command} flag={flag}")
    args = tracker.parse_args([command, flag, "finish", "tests"])
    assert args.night_mode is True
    assert args.prompt == ["finish", "tests"]
    plain = tracker.parse_args([command, "finish", "tests"])
    assert plain.night_mode is False
    print(None)


@pytest.mark.parametrize("command", ("ca", "aa", "va", "cca", "cla", "ga", "oa", "na"))
def test_night_mode_flag_appends_overnight_suffix_at_launch(monkeypatch, command: str) -> None:
    """Append the overnight no-questions suffix once at the end of launched prompts.

    Parameters: monkeypatch - pytest monkeypatch fixture; command - fresh launch command.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} command={command}")
    dispatched: list[str] = []
    monkeypatch.setattr(tracker, "set_launch_prompt_title", lambda *args, **kwargs: None)
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: str(ROOT))
    monkeypatch.setattr(tracker, "apply_codex_instance_arg", lambda args: None)
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda kind, prompt, **kwargs: dispatched.append(prompt) or 0,
    )
    extra_flags = () if command == "cla" else ("-ng",)
    assert tracker.main([command, "-nm", *extra_flags, "finish", "the", "refactor"]) == 0
    assert len(dispatched) == 1
    assert dispatched[0].endswith(EXPECTED_NIGHT_MODE_SUFFIX)
    assert dispatched[0].count(EXPECTED_NIGHT_MODE_SUFFIX) == 1
    print(None)


def test_night_mode_flag_appends_for_qwen_opencode_and_cap(monkeypatch) -> None:
    """Verify -nm appends the overnight suffix for qa, oca, and cap clipboard copy.

    Parameters: monkeypatch - pytest monkeypatch fixture.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    queued: list[str] = []
    copied: list[str] = []
    opencode_prompts: list[str] = []
    monkeypatch.setattr(tracker, "set_launch_prompt_title", lambda *args, **kwargs: None)
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: str(ROOT))
    monkeypatch.setattr(tracker, "queue_qwen_turn", lambda prompt, **kwargs: queued.append(prompt) or 0)
    monkeypatch.setattr(tracker, "copy_prompt_to_clipboard", lambda prompt: copied.append(prompt) or True)
    monkeypatch.setattr(tracker, "notify_prompt_copied", lambda: None)
    monkeypatch.setattr(tracker, "sync_opencode_state_variant", lambda *args, **kwargs: None)
    monkeypatch.setattr(tracker, "attach_phrase_automation_linkage", lambda *args, **kwargs: None)
    monkeypatch.setattr(tracker, "annotate_agent_prompt", lambda kind, prompt, **kwargs: prompt)
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, project_path, env, command: opencode_prompts.append(command.copy_prompt),
    )

    assert tracker.main(["qa", "-nm", "-ng", "run", "nightly"]) == 0
    assert queued == [f"run nightly{EXPECTED_NIGHT_MODE_SUFFIX}"]

    assert tracker.main(["cap", "-nm", "-ng", "copy", "nightly"]) == 0
    assert copied == [f"copy nightly{EXPECTED_NIGHT_MODE_SUFFIX}"]

    tracker.main(["oca", "-nm", "-ng", "--model", "opencode/test-paid", "open", "nightly"])
    assert opencode_prompts == [f"open nightly{EXPECTED_NIGHT_MODE_SUFFIX}"]
    print(None)


def test_night_mode_flag_appears_in_kitty_guide_and_help(capsys) -> None:
    """Verify -nm/--night-mode is shown in RCTRL kitty-guide tooltips and acc help.

    Parameters: capsys - pytest stdout/stderr capture fixture.
    Returns: None.
    """
    print(f"capsys={capsys}")
    for command in ("ca", "aa", "va", "cca", "cla", "ga", "oca", "qa"):
        capsys.readouterr()
        assert tracker.main(["kitty-guide", "--command", command]) == 0
        guide = capsys.readouterr().out
        assert "-nm/--night-mode" in guide, command
        assert "overnight" in guide.lower() or "questions" in guide.lower(), command
    print(None)


@pytest.mark.parametrize("command", ("aa", "ag"))
def test_antigravity_supports_trailing_title_override(command: str) -> None:
    """Allow trailing -t TITLE override on Antigravity launcher commands.

    Parameters: command - Antigravity launcher alias.
    Returns: None.
    """
    print(f"command={command}")
    args = tracker.parse_args([command, "ship", "the", "fix", "-t", "Custom", "Title"])
    assert args.prompt == ["ship", "the", "fix"]
    assert args.title_override == "Custom Title"
    print(None)


@pytest.mark.parametrize("command", ("aa", "ag", "ga", "gr", "gra", "gac", "oca", "ocr", "ocac", "cla", "clr", "clac", "cx"))
def test_supergoal_flag_works_across_previously_missing_commands(command: str) -> None:
    """Accept -sg/--supergoal with optional repo on every harness launcher/resume command.

    Parameters: command - console front-end command previously missing -sg normalization or registration.
    Returns: None.
    """
    print(f"command={command}")
    with_prompt = tracker.parse_args([command, "-sg", "investigate", "startup"])
    assert with_prompt.supergoal_repo == tracker.SUPERGOAL_DEFAULT_PROMPT_TOKEN
    assert with_prompt.prompt == ["investigate", "startup"]

    with_repo = tracker.parse_args([command, "-sg", "owner/my_repo", "investigate", "startup"])
    assert with_repo.supergoal_repo == "owner/my_repo"
    assert with_repo.prompt == ["investigate", "startup"]
    print(None)


def test_cline_supports_goal_and_no_note_flags_while_preserving_default_prompt(monkeypatch) -> None:
    """Support -g, -ng, -nn, and -sg on cla while keeping bare cla prompts unprefixed.

    Parameters: monkeypatch - pytest monkeypatch fixture.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    dispatched: list[tuple[str, str | None]] = []
    monkeypatch.setattr(tracker, "set_launch_prompt_title", lambda *args, **kwargs: None)
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: str(ROOT))
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda kind, prompt, **kwargs: dispatched.append((prompt, kwargs.get("note_text"))) or 0,
    )
    assert tracker.main(["cla", "plain", "task"]) == 0
    assert tracker.main(["cla", "-g", "-nn", "goal", "task"]) == 0
    assert dispatched == [
        ("plain task", "plain task"),
        ("/goal goal task", None),
    ]
    print(None)


@pytest.mark.parametrize("command", ("ca", "cx", "aa", "ag", "va", "vx", "cca", "cla", "ga", "oa", "na", "qa", "oca"))
def test_all_shared_console_parameters_show_in_rctrl_tooltip(capsys, command: str) -> None:
    """Verify every fresh console launcher shows all shared parameters in RCTRL kitty-guide tooltips.

    Parameters: capsys - pytest stdout/stderr capture fixture; command - fresh console launcher.
    Returns: None.
    """
    print(f"capsys={capsys} command={command}")
    capsys.readouterr()
    assert tracker.main(["kitty-guide", "--command", command]) == 0
    guide = capsys.readouterr().out
    for expected in (
        "--image",
        "-i/--image-clipboard",
        "-g/--goal",
        "-ng/--no-goal",
        "-ns",
        "-nn",
        "-nm/--night-mode",
        "-sg/--supergoal",
        "--model",
        "-t TITLE",
    ):
        assert expected in guide, f"{command} missing {expected} in kitty-guide:\n{guide}"
    print(None)


@pytest.mark.parametrize("command", ("va", "vx", "va2", "vx3"))
def test_vibe_kitty_guide_shows_models_only_at_top_not_repeated_in_options(capsys, command: str) -> None:
    """Ensure VA/VX tooltips show model flags only under Models at top and never under Options.

    Parameters: capsys - pytest stdout/stderr capture fixture; command - Vibe launcher spelling.
    Returns: None.
    """
    print(f"capsys={capsys} command={command}")
    capsys.readouterr()
    assert tracker.main(["kitty-guide", "--command", command]) == 0
    guide = capsys.readouterr().out
    assert "Models & reasoning efforts" in guide
    assert "\nOptions\n" in guide
    models_section, options_section = guide.split("\nOptions\n", 1)
    for flag in ("-m5f", "-m5n", "-ml4", "-53", "-53f"):
        assert flag in models_section, f"{command} missing {flag} in top models section"
        assert flag not in options_section, f"{command} repeated {flag} in bottom Options section:\n{guide}"
    print(None)


@pytest.mark.parametrize("command", ("aa", "ag"))
def test_antigravity_kitty_guide_omits_bogus_effort_none(capsys, command: str) -> None:
    """Ensure AA/AG Reasoning line never emits a broken '-effort None' token.

    Parameters: capsys - pytest stdout/stderr capture fixture; command - Antigravity launcher spelling.
    Returns: None.
    """
    print(f"capsys={capsys} command={command}")
    capsys.readouterr()
    assert tracker.main(["kitty-guide", "--command", command]) == 0
    guide = capsys.readouterr().out
    assert "-effort None" not in guide
    assert "-l low" in guide and "-xh xhigh" in guide
    print(None)


def test_parameter_spec_catalog_owns_descriptions_and_feeds_tooltips_automatically(monkeypatch, capsys) -> None:
    """Verify ParameterSpec catalog entries automatically drive RCTRL kitty-guide tooltips.

    Parameters: monkeypatch - pytest monkeypatch fixture; capsys - pytest capture fixture.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} capsys={capsys}")
    import agent_parameter_catalog

    specs = agent_parameter_catalog.parameter_specs()
    assert specs
    assert all(isinstance(spec, agent_parameter_catalog.ParameterSpec) for spec in specs)
    assert all(spec.flags and spec.description for spec in specs)
    nm_spec = agent_parameter_catalog.parameter_spec_for_flag("-nm")
    assert nm_spec is not None and "--night-mode" in nm_spec.flags

    # Updating or adding a ParameterSpec in the catalog automatically updates tooltips.
    custom_nm = agent_parameter_catalog.ParameterSpec(
        flags=("-nm", "--night-mode"),
        dest="night_mode",
        description="dynamic catalog night-mode description",
    )
    custom_trailing = agent_parameter_catalog.ParameterSpec(
        flags=("-dz",),
        dest="dynamic_extra",
        metavar="TAG",
        description="dynamic catalog trailing tag",
        trailing=True,
        commands=("ca",),
    )
    updated_specs = tuple(
        custom_nm if spec.primary_flag == "-nm" else spec for spec in specs
    ) + (custom_trailing,)
    monkeypatch.setattr(agent_parameter_catalog, "PARAMETER_SPECS", updated_specs)
    capsys.readouterr()
    assert tracker.main(["kitty-guide", "--command", "ca"]) == 0
    guide = capsys.readouterr().out
    assert "dynamic catalog night-mode description" in guide
    assert "-dz TAG" in guide
    assert "dynamic catalog trailing tag" in guide
    print(None)


@pytest.mark.parametrize(("command", "handler", "commit"), [
    ("ga", "cmd_launch_grok", False),
    ("gr", "cmd_resume_grok", False),
    ("gra", "cmd_resume_grok", False),
    ("gac", "cmd_launch_grok", True),
    ("oca", "cmd_launch_opencode", False),
    ("ocr", "cmd_resume_opencode", False),
    ("ocac", "cmd_launch_opencode", True),
])
def test_provider_dispatch(command: str, handler: str, commit: bool) -> None:
    """Verify live launcher callbacks and commit mode without starting a provider.
    Parameters: command - CLI name; handler - expected tracker callback; commit - expected commit mode.
    Returns: None.
    """
    print(f"command={command} handler={handler} commit={commit}")
    args = tracker.parse_args([command, "inspect", "changes"])
    assert args.func is getattr(tracker, handler)
    assert getattr(args, "commit_mode", False) is commit
    assert args.prompt == ["inspect", "changes"]
    print(None)


@pytest.mark.parametrize("command", ["ca", "cca", "cla", "ga", "oca", "oa", "na"])
@pytest.mark.parametrize("research", [False, True])
def test_launch_without_text_routes_before_provider(monkeypatch, capsys, command, research):
    """Refuse absent instructions or print standalone research without invoking a provider.
    Parameters: monkeypatch - isolate launch hooks; capsys - capture output; command - launcher alias; research - request research only.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} capsys={capsys} command={command} research={research}")
    monkeypatch.setattr(tracker, "apply_codex_instance_arg", lambda args: None)
    monkeypatch.setattr(tracker, "resolve_project_root", lambda: "/repo")
    monkeypatch.setattr(tracker, "prompt_from_args_or_stdin", lambda *a, **kw: "")
    monkeypatch.setattr(tracker, "fetch_supergoal_research", lambda repo: "research result")
    monkeypatch.setattr(tracker, "launch_agent", lambda *a, **kw: pytest.fail("launched provider"))
    monkeypatch.setattr(tracker, "verify_public_repository", lambda path: pytest.fail("checked repo"))
    args = tracker.parse_args([command, "-sg"] if research else [command])
    capsys.readouterr()
    assert args.func(args) == (0 if research else 2)
    output = capsys.readouterr()
    if research:
        assert output.out == "research result\n"
    else:
        assert f"{command} requires a prompt." in output.err
    print(None)
