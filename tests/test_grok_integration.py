"""Contracts for Grok launchers in Agent Command Center."""

from pathlib import Path
import importlib.util

import pytest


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
    """Grok uses its own g prefix for launch, resume, all, and commit.
    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    tracker = (ROOT / "scripts/codex-agent-tracker").read_text(encoding="utf-8")
    installer = (ROOT / "lib/codex_agent_tracker.sh").read_text(encoding="utf-8")
    assert '"grok": {' in tracker
    assert 'str(Path.home() / ".local/bin/grok")' in tracker
    for command in ("ga", "gr", "gra", "gac"):
        assert f'sub.add_parser("{command}"' in tracker
        assert command in installer
    print(None)


def test_grok_launch_uses_documented_prompt_and_resume_flags() -> None:
    """ACC maps prompts and sessions to Grok's official CLI contract.
    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    tracker = (ROOT / "scripts/codex-agent-tracker").read_text(encoding="utf-8")
    assert 'kind == "grok"' in tracker
    assert 'command.extend(["--continue"])' in tracker
    assert 'elif kind == "grok" and prompt:' in tracker
    assert "if interactive:" in tracker
    assert "command.append(prompt)" in tracker
    assert "cmd_launch_grok" in tracker
    assert "cmd_resume_grok" in tracker
    print(None)


def test_bare_grok_resume_opens_interactive_session_picker(monkeypatch) -> None:
    """Bare ``gr`` should open Grok's global session picker inside the TUI.

    Parameters: monkeypatch - scoped environment and runtime hooks.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    tracker = load_tracker()
    launched = {}
    monkeypatch.delenv("GROK_CODEX_MODEL", raising=False)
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
    command = launched["command"]
    assert command[0] == tracker.AGENT_TYPES["grok"]["command"]
    assert command[command.index("-m") + 1] == "grok-4.6"
    assert command[command.index("--reasoning-effort") + 1] == "medium"
    assert command[-1] == "/resume"
    print(None)


def test_prompted_grok_resume_still_continues_latest_session(monkeypatch) -> None:
    """A follow-up passed to ``gr`` should preserve the existing continuation path."""
    tracker = load_tracker()
    launched = {}
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "inject_programming_instructions", lambda prompt, path, **kwargs: prompt)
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


def test_grok_metadata_preserves_configured_model_env(monkeypatch) -> None:
    """Tmux session metadata must carry the configured Grok model variable."""
    monkeypatch.setenv("GROK_CODEX_MODEL", "grok-4.5")
    tracker = load_tracker()

    env = tracker.agent_metadata_env("grok", "/repo", "Repo", 1)

    assert env["GROK_CODEX_MODEL"] == "grok-4.5"


def test_grok_metadata_defaults_model_env_when_unset(monkeypatch) -> None:
    """Bare-wrapper forwarding gets grok-4.6 when GROK_CODEX_MODEL is unset."""
    monkeypatch.delenv("GROK_CODEX_MODEL", raising=False)
    tracker = load_tracker()

    env = tracker.agent_metadata_env("grok", "/repo", "Repo", 1)

    assert env["GROK_CODEX_MODEL"] == "grok-4.6"



def test_grok_model_shortcuts_parse_to_exact_ids() -> None:
    """Grok launchers resolve every supported shortcut to an exact model ID."""
    tracker = load_tracker()
    assert tracker.parse_args(["ga", "-comp", "task"]).model == "grok-composer-2.5-fast"
    assert tracker.parse_args(["ga", "-grok", "task"]).model == "grok-4.7"
    assert tracker.parse_args(["ga", "-grok47", "task"]).model == "grok-4.7"
    assert tracker.parse_args(["ga", "-grok-4.7", "task"]).model == "grok-4.7"
    assert tracker.parse_args(["ga", "-grok46", "task"]).model == "grok-4.6"
    assert tracker.parse_args(["ga", "-grok-4.6", "task"]).model == "grok-4.6"
    assert tracker.parse_args(["ga", "-grok45", "task"]).model == "grok-4.5"
    assert tracker.parse_args(["ga", "-grok-4.5", "task"]).model == "grok-4.5"
    assert tracker.parse_args(["gac", "-grok", "commit"]).model == "grok-4.7"
    assert tracker.parse_args(["gac", "-grok-4.5", "commit"]).model == "grok-4.5"
    # Flags are consumed; multi-word remainder stays prompt text.
    parsed = tracker.parse_args(["ga", "-comp", "ship", "the", "fix"])
    assert parsed.model == "grok-composer-2.5-fast"
    assert parsed.prompt == ["ship", "the", "fix"]
    parsed = tracker.parse_args(["gr", "-grok", "keep", "going"])
    assert parsed.model == "grok-4.7"
    assert parsed.prompt == ["keep", "going"]


def test_grok_goal_prefix_is_applied_before_launch(monkeypatch) -> None:
    """The Grok launch handler should convert -g into a /goal prompt."""
    tracker = load_tracker()
    launched = []
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda title: None)
    monkeypatch.setattr(tracker, "summarized_prompt_title", lambda prompt, path, feature_key="": prompt)
    monkeypatch.setattr(tracker, "inject_programming_instructions", lambda prompt, path, **kwargs: prompt)
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda kind, prompt, **kwargs: launched.append((kind, prompt, kwargs)) or 0,
    )

    args = tracker.parse_args(["ga", "-g", "finish", "the", "task"])
    assert tracker.cmd_launch_grok(args) == 0
    assert launched[0][0:2] == ("grok", "/goal finish the task")


def test_grok_launch_uses_configured_model_env(monkeypatch) -> None:
    """``ga`` must forward GROK_CODEX_MODEL to the native Grok CLI."""
    tracker = load_tracker()
    launched: dict = {}
    monkeypatch.setenv("GROK_CODEX_MODEL", "grok-4.5")
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda title: None)
    monkeypatch.setattr(tracker, "summarized_prompt_title", lambda prompt, path, feature_key="": prompt)
    monkeypatch.setattr(
        tracker,
        "inject_programming_instructions",
        lambda prompt, path, **_kwargs: prompt,
    )
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda kind, prompt, **kwargs: launched.update(kind=kind, prompt=prompt, **kwargs) or 0,
    )

    assert tracker.cmd_launch_grok(tracker.parse_args(["ga", "-ng", "use", "the", "env"])) == 0
    assert launched["model"] == "grok-4.5"


def test_grok_launch_defaults_to_grok_46_and_accepts_grok_47_override(monkeypatch) -> None:
    """No model flag defaults to Grok 4.6; ``-grok47`` selects Grok 4.7."""
    tracker = load_tracker()
    launched: dict = {}
    monkeypatch.delenv("GROK_CODEX_MODEL", raising=False)
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda title: None)
    monkeypatch.setattr(tracker, "summarized_prompt_title", lambda prompt, path, feature_key="": prompt)
    monkeypatch.setattr(
        tracker,
        "inject_programming_instructions",
        lambda prompt, path, **_kwargs: prompt,
    )
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda kind, prompt, **kwargs: launched.update(kind=kind, prompt=prompt, **kwargs) or 0,
    )

    assert tracker.cmd_launch_grok(tracker.parse_args(["ga", "-ng", "default", "model"])) == 0
    assert launched["model"] == "grok-4.6"

    launched.clear()
    assert tracker.cmd_launch_grok(
        tracker.parse_args(["ga", "-grok47", "-ng", "use", "explicit", "model"])
    ) == 0
    assert launched["model"] == "grok-4.7"
    assert launched["prompt"] == "use explicit model"


def test_grok_launch_forwards_comp_flag_model(monkeypatch) -> None:
    """``ga -comp`` must launch with the exact Composer 2.5 upstream id."""
    tracker = load_tracker()
    launched: dict = {}
    monkeypatch.delenv("GROK_CODEX_MODEL", raising=False)
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda title: None)
    monkeypatch.setattr(tracker, "summarized_prompt_title", lambda prompt, path, feature_key="": prompt)
    monkeypatch.setattr(
        tracker,
        "inject_programming_instructions",
        lambda prompt, path, **_kwargs: prompt,
    )
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda kind, prompt, **kwargs: launched.update(kind=kind, prompt=prompt, **kwargs) or 0,
    )

    assert tracker.cmd_launch_grok(tracker.parse_args(["ga", "-comp", "-ng", "use", "composer"])) == 0
    assert launched["model"] == "grok-composer-2.5-fast"
    assert launched["prompt"]  # prompt still present after flag consumption


def test_grok_resume_uses_configured_model_env(monkeypatch) -> None:
    """Grok resume aliases must use GROK_CODEX_MODEL when no flag overrides it."""
    tracker = load_tracker()
    launched: dict = {}
    monkeypatch.setenv("GROK_CODEX_MODEL", "grok-composer-2.5-fast")
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(
        tracker,
        "inject_programming_instructions",
        lambda prompt, path, **_kwargs: prompt,
    )
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda kind, prompt, **kwargs: launched.update(kind=kind, prompt=prompt, **kwargs) or 0,
    )

    assert tracker.cmd_resume_grok(tracker.parse_args(["gr", "-ng", "continue"])) == 0
    assert launched["model"] == "grok-composer-2.5-fast"


def test_grok_wrapper_routes_through_acc_raw_launch() -> None:
    """Bare ``grok`` must exec ACC's tracked launch, not the raw binary.

    Mirrors the codex wrapper: when not already inside an ACC launch, ``grok``
    dispatches into ``agent-command-center raw-launch --kind grok`` so it is
    tracked and enters the same tmux/worktree path as ``ga``.
    """
    wrapper = (ROOT / "lib" / "grok_wrapper.sh").read_text(encoding="utf-8")
    assert 'install_tracking_grok_wrapper()' in wrapper
    # The unquoted heredoc escapes $ as \$ in the template; the installed
    # launcher keeps the live variable expansion.
    assert r'exec "\$acc_dispatcher" raw-launch --kind grok -- "\$0" "\$@"' in wrapper
    # The guard prevents the wrapper from re-dispatching once raw-launch runs it.
    assert 'ACC_SESSION_RUN' in wrapper
    assert 'ACC_RAW_LAUNCH' in wrapper
    # The raw binary is invoked directly inside the wrapper (recursion guard set).
    assert "/.grok/bin/grok" in wrapper


def test_grok_wrapper_carries_grok_specific_defaults() -> None:
    """The generated grok launcher keeps the Grok voice and bypass-permissions."""
    wrapper = (ROOT / "lib" / "grok_wrapper.sh").read_text(encoding="utf-8")
    assert "GROK_TTS_VOICE" in wrapper
    assert "af_kore" in wrapper
    assert "--permission-mode bypassPermissions" in wrapper
    assert "--kind grok" in wrapper
    assert "GROK_CODEX_MODEL" in wrapper
    assert 'set -- --model "\\$GROK_CODEX_MODEL"' in wrapper


def test_grok_wrapper_does_not_duplicate_acc_lifecycle_tracking() -> None:
    """ACC-owned launches must not create a second wrapper tracker record."""
    wrapper = (ROOT / "lib" / "grok_wrapper.sh").read_text(encoding="utf-8")
    tracking_guard = wrapper.split('if [ -x "\\$tracker" ]', 1)[1].split(
        "then", 1
    )[0]
    assert "ACC_SESSION_RUN" in tracking_guard
    assert "ACC_RAW_LAUNCH" in tracking_guard
    assert "track_lifecycle=0" in wrapper
    assert 'if [ "\\$track_lifecycle" = 1 ] && [ -x "\\$tracker" ]; then' in wrapper


def test_grok_wrapper_heredoc_contains_no_command_substitution() -> None:
    """The generated wrapper's unquoted heredoc must not execute comment text."""
    wrapper = (ROOT / "lib" / "grok_wrapper.sh").read_text(encoding="utf-8")
    generated_body = wrapper.split("<<EOF", 1)[1].split("\nEOF", 1)[0]
    assert "`" not in generated_body


def test_installer_registers_grok_wrapper_component() -> None:
    """The standalone installer exposes a grok_wrapper component entry."""
    components = (ROOT / "installer" / "components.sh").read_text(encoding="utf-8")
    assert "install_tracking_grok_wrapper" in components
    assert "detect_grok_wrapper" in components
    assert "uninstall_grok_wrapper" in components
    assert 'grok_wrapper|' in components
    lifecycle = (ROOT / "lib" / "lifecycle.sh").read_text(encoding="utf-8")
    assert "detect_grok_wrapper()" in lifecycle
    assert "uninstall_grok_wrapper()" in lifecycle
    standalone = (ROOT / "scripts" / "install_standalone.sh").read_text(encoding="utf-8")
    assert 'source "$SCRIPT_DIR/lib/grok_wrapper.sh"' in standalone


def test_grok_launch_wraps_in_tmux_and_preserves_worktree(monkeypatch) -> None:
    """A Grok launch uses the shared tmux wrapper with the project path."""
    tracker = load_tracker()
    wrapped: dict = {}

    monkeypatch.setattr(
        tracker, "sessions_enabled", lambda: True
    )
    monkeypatch.setattr(tracker, "session_run_active", lambda: False)
    monkeypatch.setattr(
        tracker,
        "wrap_launch_in_tmux",
        lambda **kwargs: wrapped.update(kwargs) or 0,
    )

    with pytest.raises(SystemExit) as exc:
        tracker.exec_agent_command(
            "grok",
            "/repo",
            {"ACC_AGENT_PROJECT_NAME": "repo"},
            [tracker.AGENT_TYPES["grok"]["command"], "--single", "do work"],
        )
    assert exc.value.code == 0
    assert wrapped["kind"] == "grok"
    assert wrapped["project_path"] == "/repo"
    assert wrapped["command"][-2:] == ["--single", "do work"]


def test_grok_wrapper_matches_codex_wrapper_contract() -> None:
    """Both native wrappers share the same ACC dispatch/recursion contract."""
    grok = (ROOT / "lib" / "grok_wrapper.sh").read_text(encoding="utf-8")
    codex = (ROOT / "lib" / "codex_wrapper.sh").read_text(encoding="utf-8")
    for marker in (
        'ACC_SESSION_RUN',
        'ACC_RAW_LAUNCH',
        'raw-launch',
        'agent-command-center',
    ):
        assert marker in grok, f"grok wrapper missing {marker}"
        assert marker in codex, f"codex wrapper missing {marker}"


def test_grok_raw_launch_then_direct_exec_does_not_recurse(monkeypatch) -> None:
    """End-to-end guard: a bare ``grok`` wrapper dispatch ends at the binary.

    When the user runs ``grok`` (the ACC wrapper), it execs
    ``raw-launch --kind grok``. That sets ``RAW_LAUNCH`` and calls
    ``exec_agent_command``, which runs the binary directly. A second guard in
    ``exec_agent_command`` keeps ``RAW_LAUNCH`` set so the wrapped binary
    (now ``~/.local/bin/grok`` again) runs native instead of looping back into
    ``raw-launch``. This is the regression for the original bug where ``ga``
    worked but bare ``grok`` bypassed ACC entirely and could recurse.
    """
    tracker = load_tracker()
    monkeypatch.setattr(tracker, "sessions_enabled", lambda: False)
    monkeypatch.setattr(tracker, "session_run_active", lambda: False)
    monkeypatch.setattr(
        tracker, "resolve_summary_label", lambda *a, **k: "task"
    )
    monkeypatch.setattr(
        tracker, "wrap_launch_in_tmux",
        lambda **k: (_ for _ in ()).throw(AssertionError("grok must not wrap tmux")),
    )

    # raw-launch -> exec_agent_command path
    raw_dispatches: list[list] = []
    monkeypatch.setattr(
        tracker, "_exec_agent_command_impl",
        lambda kind, project_path, env, command: raw_dispatches.append((kind, dict(env), list(command))),
    )

    class _Args:
        kind = "grok"
        command = [tracker.AGENT_TYPES["grok"]["command"], "do", "work"]

    tracker.cmd_raw_launch(_Args())
    assert raw_dispatches, "raw-launch must reach exec_agent_command"
    kind, env, command = raw_dispatches[0]
    assert kind == "grok"
    # RAW_LAUNCH set by raw-launch AND preserved by exec_agent_command
    assert env.get("ACC_RAW_LAUNCH") == "1"
    assert command[0] == tracker.AGENT_TYPES["grok"]["command"]
