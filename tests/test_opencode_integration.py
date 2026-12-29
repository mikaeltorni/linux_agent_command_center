"""Contracts for OpenCode launchers in Agent Command Center."""

from contextlib import contextmanager, nullcontext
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
    """Check that the tracker and installer expose the OpenCode commands.
    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    tracker = (ROOT / "scripts/codex-agent-tracker").read_text(encoding="utf-8")
    installer = (ROOT / "lib/codex_agent_tracker.sh").read_text(encoding="utf-8")
    sessions = (ROOT / "scripts/tracker_sessions.py").read_text(encoding="utf-8")
    assert '"opencode": {' in tracker
    assert "opencode" in sessions
    for command in ("oca", "ocr", "ocac"):
        assert command in installer
    print(None)


def test_build_opencode_launch_command_uses_normal_standalone_tui(monkeypatch) -> None:
    """Build a normal OpenCode v2 TUI command using --standalone --auto and --prompt.

    Parameters: monkeypatch - fixture isolating environment variables.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    module = load_tracker()
    monkeypatch.setenv("OPENCODE_MODEL", "opencode-go/glm-5.2")
    monkeypatch.setenv("OPENCODE_VARIANT", "high")
    command = module.build_opencode_launch_command(prompt="/goal hi", variant_override=None)
    assert command[1:3] == ["--standalone", "--auto"]
    assert "--prompt" in command
    assert command[-1] == "/goal hi"
    assert "mini" not in command
    assert "--model" not in command
    assert "--variant" not in command
    assert "run" not in command
    print(None)


def test_build_opencode_config_content_encodes_model_and_variant() -> None:
    """Encode OpenCode model#variant into top-level model and agents.build/plan.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    import json
    module = load_tracker()
    payload = json.loads(module.build_opencode_config_content("opencode/deepseek-v4.1-flash-free", "max"))
    assert payload["model"] == "opencode/deepseek-v4.1-flash-free#max"
    assert payload["agents"]["build"] == {"model": "opencode/deepseek-v4.1-flash-free#max"}
    assert payload["agents"]["plan"] == {"model": "opencode/deepseek-v4.1-flash-free#max"}
    assert "opencode-go" in payload.get("disabled_providers", [])
    go_payload = json.loads(module.build_opencode_config_content("opencode-go/glm-5.2", "high"))
    assert "opencode-go" not in go_payload.get("disabled_providers", [])
    default_payload = json.loads(module.build_opencode_config_content("opencode/deepseek-v4.1-flash-free", "default"))
    assert default_payload["model"] == "opencode/deepseek-v4.1-flash-free"
    assert default_payload["agents"]["build"] == {"model": "opencode/deepseek-v4.1-flash-free"}
    print(None)


def isolate_plain_launch(module, monkeypatch, tmp_path):
    """Use a plain prompt without updating live Notes or native model state.

    Parameters: module - dispatcher; monkeypatch - test overrides; tmp_path - isolated state root.
    Returns: None.
    """
    print(f"module={module} monkeypatch={monkeypatch} tmp_path={tmp_path}")
    monkeypatch.setattr(module, "goal_default_enabled", lambda: False)
    monkeypatch.setattr(module, "attach_phrase_automation_linkage", lambda *args, **kwargs: None)
    monkeypatch.setattr(module, "create_opencode_goal_session", lambda *_args, **_kwargs: "ses_isolated")
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    print(None)


def test_opencode_variant_flags_d_l_h_m_and_default_high(monkeypatch, tmp_path) -> None:
    """Map -d=default, -l=low, -h=high (and default), -m=max into OPENCODE_CONFIG_CONTENT.

    Parameters: monkeypatch - fixture isolating launch and git checks; tmp_path - fake repo path.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}, tmp_path={tmp_path}")
    import json
    module = load_tracker()
    monkeypatch.setattr(module, "resolve_project_root", lambda cwd=None: str(tmp_path))
    monkeypatch.setattr(module, "verify_public_repository", lambda _path: (True, "acme/repo"))
    isolate_plain_launch(module, monkeypatch, tmp_path)
    monkeypatch.setattr(module, "summarized_prompt_title", lambda *_args, **_kwargs: "title")
    monkeypatch.setattr(module, "set_terminal_prompt_title", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(module, "launch_feature_key", lambda: "feature")
    monkeypatch.delenv("OPENCODE_MODEL", raising=False)
    monkeypatch.delenv("OPENCODE_VARIANT", raising=False)

    @contextmanager
    def fake_locked_state():
        """Yield an empty isolated state dictionary.

        Parameters: none.
        Returns: generator yielding an empty dict.
        """
        print("parameters=none")
        yield {}
        print(None)

    monkeypatch.setattr(module, "locked_state", fake_locked_state)
    monkeypatch.setattr(module, "active_project_instance_number", lambda *_args, **_kwargs: 1)

    cases = [
        (["oca", "hi"], "opencode/deepseek-v4.1-flash-free#high"),
        (["oca", "-d", "hi"], "opencode/deepseek-v4.1-flash-free"),
        (["oca", "-l", "hi"], "opencode/deepseek-v4.1-flash-free#low"),
        (["oca", "-h", "hi"], "opencode/deepseek-v4.1-flash-free#high"),
        (["oca", "-m", "hi"], "opencode/deepseek-v4.1-flash-free#max"),
        (["oca", "-max", "hi"], "opencode/deepseek-v4.1-flash-free#max"),
    ]
    for argv, expected_model_spec in cases:
        captured: dict[str, object] = {}
        monkeypatch.setattr(
            module,
            "exec_agent_command",
            lambda kind, project_path, env, command, _cap=captured: _cap.update(env=env, command=command),
        )
        args = module.parse_args(argv)
        assert args.func(args) == 127, argv
        cfg = json.loads(captured["env"]["OPENCODE_CONFIG_CONTENT"])
        assert cfg["model"] == expected_model_spec, (argv, cfg)
        assert cfg["agents"]["build"] == {"model": expected_model_spec}, (argv, cfg)
        assert cfg["agents"]["plan"] == {"model": expected_model_spec}, (argv, cfg)
    print(None)


def test_cmd_launch_opencode_wraps_through_exec_agent_command(monkeypatch, tmp_path) -> None:
    """Verify that OpenCode launch reaches the shared execution path.

    Parameters: monkeypatch - test overrides; tmp_path - isolated native state root.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    module = load_tracker()
    wrapped: dict[str, object] = {}

    monkeypatch.setattr(module, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(module, "verify_public_repository", lambda _path: (True, "acme/repo"))
    monkeypatch.setattr(module, "prompt_from_args_or_stdin", lambda _prompt, allow_empty=False: "hi")
    isolate_plain_launch(module, monkeypatch, tmp_path)
    monkeypatch.setattr(module, "inject_programming_instructions", lambda prompt, _path, **kwargs: prompt)
    monkeypatch.setattr(module, "summarized_prompt_title", lambda *_args, **_kwargs: "title")
    monkeypatch.setattr(module, "set_terminal_prompt_title", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(module, "launch_feature_key", lambda: "feature")
    monkeypatch.setattr(module, "locked_state", lambda: nullcontext({}))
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
    print(None)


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
    monkeypatch.setattr(module, "verify_public_repository", lambda _path: (True, "acme/repo"))
    monkeypatch.setattr(module, "prompt_from_args_or_stdin", lambda _prompt, allow_empty=False: "fix it")
    isolate_plain_launch(module, monkeypatch, tmp_path)
    monkeypatch.setattr(module, "summarized_prompt_title", lambda *_args, **_kwargs: "title")
    monkeypatch.setattr(module, "set_terminal_prompt_title", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(module, "launch_feature_key", lambda: "feature")

    monkeypatch.setattr(module, "locked_state", lambda: nullcontext({}))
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


def test_opencode_deepseek_flash_catalog_and_help() -> None:
    """Expose DeepSeek V4.1 Flash (Free) flags in the OpenCode catalog and acc help.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    import agent_model_catalog as catalog
    from acc_help import render_reference

    module = load_tracker()
    for spelling in ("-deepseek-flash", "-dsf", "-flash", "-deepseek-v4.1-flash-free"):
        assert catalog.resolve_model_flag("opencode", spelling) == "opencode/deepseek-v4.1-flash-free"
    assert catalog.resolve_model_effort_flag("opencode", "dsfmax") == ("opencode/deepseek-v4.1-flash-free", "max")
    assert catalog.is_public_repo_only_model("opencode/deepseek-v4.1-flash-free") is True
    assert catalog.is_public_repo_only_model("opencode/deepseek-v4.1-flash-free#max") is True
    assert catalog.is_public_repo_only_model("opencode-go/glm-5.2") is False

    help_text = render_reference(module._build_parser(), module.AGENT_TYPES, topic="oca")
    assert "deepseek-flash" in help_text
    assert "opencode/deepseek-v4.1-flash-free" in help_text
    assert "public" in help_text.lower()
    print(None)


def test_deepseek_flash_allows_verified_public_github_repo(monkeypatch, tmp_path) -> None:
    """Allow launching DeepSeek V4.1 Flash (Free) when origin is a verified PUBLIC GitHub repo.

    Parameters: monkeypatch - fixture isolating git/gh and launch calls; tmp_path - fake repo path.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}, tmp_path={tmp_path}")
    import subprocess
    module = load_tracker()
    wrapped: dict[str, object] = {}

    def fake_run(cmd, **_kwargs):
        """Return mocked git/gh results for a verified public GitHub repository.

        Parameters: cmd - subprocess argv; _kwargs - ignored subprocess options.
        Returns: CompletedProcess matching the mocked command.
        """
        print(f"cmd={cmd} _kwargs={_kwargs}")
        if cmd[:4] == ["git", "-C", str(tmp_path), "rev-parse"]:
            res = subprocess.CompletedProcess(cmd, 0, "true\n", "")
        elif cmd[:4] == ["git", "-C", str(tmp_path), "remote"]:
            res = subprocess.CompletedProcess(cmd, 0, "git@github.com:acme/public-repo.git\n", "")
        elif cmd[:3] == ["gh", "repo", "view"] and "acme/public-repo" in cmd:
            res = subprocess.CompletedProcess(cmd, 0, '{"isPrivate": false, "visibility": "PUBLIC"}\n', "")
        else:
            raise AssertionError(f"Unexpected subprocess command: {cmd}")
        print(res)
        return res

    monkeypatch.setattr(module.subprocess, "run", fake_run)
    monkeypatch.setattr(module, "resolve_project_root", lambda cwd=None: str(tmp_path))
    isolate_plain_launch(module, monkeypatch, tmp_path)
    monkeypatch.setattr(module, "summarized_prompt_title", lambda *_args, **_kwargs: "title")
    monkeypatch.setattr(module, "set_terminal_prompt_title", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(module, "launch_feature_key", lambda: "feature")

    @contextmanager
    def fake_locked_state():
        """Yield an empty isolated tracker state dictionary.

        Parameters: none.
        Returns: generator yielding an empty dict.
        """
        print("parameters=none")
        yield {}
        print(None)

    monkeypatch.setattr(module, "locked_state", fake_locked_state)
    monkeypatch.setattr(module, "active_project_instance_number", lambda *_args, **_kwargs: 1)
    monkeypatch.setattr(
        module,
        "exec_agent_command",
        lambda kind, project_path, env, command: wrapped.update(
            kind=kind, project_path=project_path, env=env, command=command
        ),
    )

    result = module.cmd_launch_opencode(module.parse_args(["oca", "-dsf", "fix", "tests"]))
    assert result == 127
    assert wrapped["kind"] == "opencode"
    assert wrapped["command"][1:3] == ["--standalone", "--auto"]
    assert "mini" not in wrapped["command"]
    import json
    cfg = json.loads(wrapped["env"]["OPENCODE_CONFIG_CONTENT"])
    assert cfg["model"] == "opencode/deepseek-v4.1-flash-free#high"
    assert cfg["agents"]["build"] == {"model": "opencode/deepseek-v4.1-flash-free#high"}
    print(None)


def test_deepseek_flash_rejects_private_nongit_and_unverifiable_repos(monkeypatch, tmp_path, capsys) -> None:
    """Fail closed when launching DeepSeek V4.1 Flash (Free) outside a verified public repo.

    Parameters: monkeypatch - fixture isolating git/gh and launch calls; tmp_path - isolated directory;
        capsys - stderr capture fixture.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}, tmp_path={tmp_path}, capsys={capsys}")
    import subprocess
    module = load_tracker()
    launched: list[object] = []

    monkeypatch.setattr(module, "resolve_project_root", lambda cwd=None: str(tmp_path))
    monkeypatch.setattr(module, "should_prefix_goal", lambda _args: False)
    monkeypatch.setattr(module, "exec_agent_command", lambda *args, **kwargs: launched.append((args, kwargs)))

    scenarios = [
        # Private GitHub repository
        ("private", "true", "https://github.com/acme/secret.git", subprocess.CompletedProcess([], 0, '{"isPrivate": true, "visibility": "PRIVATE"}', "")),
        # Internal GitHub repository
        ("internal", "true", "https://github.com/acme/internal.git", subprocess.CompletedProcess([], 0, '{"isPrivate": false, "visibility": "INTERNAL"}', "")),
        # Not a git repository
        ("non-git", None, None, None),
        # Git repo with no origin remote
        ("no-origin", "true", None, None),
        # Non-GitHub remote
        ("non-github", "true", "git@gitlab.com:acme/project.git", None),
        # gh CLI failure / offline
        ("gh-error", "true", "https://github.com/acme/public-repo.git", subprocess.CompletedProcess([], 1, "", "network error")),
    ]

    for label, is_git, remote_url, gh_result in scenarios:
        def make_fake_run(_is_git=is_git, _remote=remote_url, _gh=gh_result):
            """Create a subprocess.run stub for one repository visibility scenario.

            Parameters: _is_git - rev-parse output or None; _remote - origin URL or None; _gh - gh repo view result.
            Returns: stub callable matching subprocess.run.
            """
            print(f"_is_git={_is_git} _remote={_remote} _gh={_gh}")
            def _fake_run(cmd, **_kwargs):
                """Return the stubbed git or gh result for the current scenario.

                Parameters: cmd - subprocess argv; _kwargs - ignored subprocess options.
                Returns: CompletedProcess for the scenario.
                """
                print(f"cmd={cmd} _kwargs={_kwargs}")
                if cmd[:4] == ["git", "-C", str(tmp_path), "rev-parse"]:
                    if _is_git is None:
                        res = subprocess.CompletedProcess(cmd, 128, "", "not a git repository")
                    else:
                        res = subprocess.CompletedProcess(cmd, 0, f"{_is_git}\n", "")
                elif cmd[:4] == ["git", "-C", str(tmp_path), "remote"]:
                    if _remote is None:
                        res = subprocess.CompletedProcess(cmd, 2, "", "No such remote 'origin'")
                    else:
                        res = subprocess.CompletedProcess(cmd, 0, f"{_remote}\n", "")
                elif cmd[:3] == ["gh", "repo", "view"]:
                    assert _gh is not None
                    res = _gh
                else:
                    raise AssertionError(f"Unexpected command in {label}: {cmd}")
                print(res)
                return res
            print(_fake_run)
            return _fake_run

        monkeypatch.setattr(module.subprocess, "run", make_fake_run())
        for argv in (
            ["oca", "-dsf", "hi"],
            ["oca", "--model", "opencode/deepseek-v4.1-flash-free", "hi"],
            ["ocr", "-dsf"],
            ["ocac", "-dsf"],
        ):
            args = module.parse_args(argv)
            assert args.func(args) == 2, (label, argv)
            err = capsys.readouterr().err
            assert "PUBLIC" in err or "public" in err.lower(), (label, argv, err)
            assert launched == [], (label, argv)

    # Also block when set via OPENCODE_MODEL environment variable without explicit flag
    monkeypatch.setenv("OPENCODE_MODEL", "opencode/deepseek-v4.1-flash-free")
    monkeypatch.setattr(
        module.subprocess,
        "run",
        lambda cmd, **_kwargs: subprocess.CompletedProcess(cmd, 128, "", "not a git repository"),
    )
    args = module.parse_args(["oca", "hi"])
    assert args.func(args) == 2
    assert launched == []
    print(None)


def test_exec_agent_command_blocks_deepseek_flash_on_private_repo(monkeypatch, tmp_path, capsys) -> None:
    """Block free DeepSeek V4.1 Flash at the final exec boundary too (no session-resume bypass).

    Parameters: monkeypatch - fixture isolating git/gh and execvpe; tmp_path - isolated git directory;
        capsys - stderr capture fixture.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}, tmp_path={tmp_path}, capsys={capsys}")
    import subprocess
    module = load_tracker()
    exec_calls: list[object] = []

    def fake_run(cmd, **_kwargs):
        """Return mocked git/gh results for a private GitHub repository.

        Parameters: cmd - subprocess argv; _kwargs - ignored subprocess options.
        Returns: CompletedProcess matching the mocked command.
        """
        print(f"cmd={cmd} _kwargs={_kwargs}")
        if "rev-parse" in cmd:
            res = subprocess.CompletedProcess(cmd, 0, "true\n", "")
        elif "remote" in cmd:
            res = subprocess.CompletedProcess(cmd, 0, "https://github.com/acme/private-repo.git\n", "")
        elif cmd[:3] == ["gh", "repo", "view"]:
            res = subprocess.CompletedProcess(cmd, 0, '{"isPrivate": true, "visibility": "PRIVATE"}\n', "")
        else:
            res = subprocess.CompletedProcess(cmd, 0, "", "")
        print(res)
        return res

    monkeypatch.setattr(module.subprocess, "run", fake_run)
    monkeypatch.setattr(module.os, "execvpe", lambda *args, **kwargs: exec_calls.append((args, kwargs)))

    try:
        module._exec_agent_command_impl(
            "opencode",
            str(tmp_path),
            {"OPENCODE_CONFIG_CONTENT": '{"model":"opencode/deepseek-v4.1-flash-free","agent":{"build":{"model":"opencode/deepseek-v4.1-flash-free","variant":"high"}}}'},
            ["opencode", "--standalone", "--auto", "--prompt", "hi"],
        )
        raise AssertionError("Expected SystemExit(2) for private repo")
    except SystemExit as exc:
        assert exc.code == 2
    assert "public" in capsys.readouterr().err.lower()
    assert exec_calls == []
    print(None)


def test_opencode_default_model_is_deepseek_flash_free(monkeypatch) -> None:
    """Default OpenCode launches and installer config to opencode/deepseek-v4.1-flash-free.

    Parameters: monkeypatch - fixture clearing OPENCODE_MODEL.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    module = load_tracker()
    monkeypatch.delenv("OPENCODE_MODEL", raising=False)
    assert module.default_model_for_kind("opencode") == "opencode/deepseek-v4.1-flash-free"
    installer = (ROOT / "lib/codex_agent_tracker.sh").read_text(encoding="utf-8")
    assert 'OPENCODE_MODEL:-opencode/deepseek-v4.1-flash-free' in installer
    print(None)


def test_opencode_goal_command_preamble_is_removed() -> None:
    """Do not install a custom OpenCode /goal preamble; clean up any old goal.md on install.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    command_file = ROOT / "scripts/opencode-goal-command.md"
    assert not command_file.exists()
    installer = (ROOT / "lib/codex_agent_tracker.sh").read_text(encoding="utf-8")
    assert "opencode-goal-command.md" not in installer
    assert 'rm -f "$TARGET_HOME/.config/opencode/commands/goal.md"' in installer
    print(None)


def test_opencode_launch_syncs_state_model_json_variant(monkeypatch, tmp_path) -> None:
    """Keep OpenCode's state model.json variant map aligned with -d/-l/-h/-m flags.

    Parameters: monkeypatch - fixture isolating XDG_STATE_HOME and launch calls; tmp_path - isolated state/repo root.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}, tmp_path={tmp_path}")
    import json
    module = load_tracker()
    state_home = tmp_path / "state"
    model_json = state_home / "opencode" / "model.json"
    model_json.parent.mkdir(parents=True)
    model_json.write_text(
        json.dumps({"recent": [{"providerID": "opencode-go", "modelID": "glm-5.2"}], "variant": {"opencode/deepseek-v4.1-flash-free": "high"}}),
        encoding="utf-8",
    )
    monkeypatch.delenv("OPENCODE_MODEL", raising=False)
    monkeypatch.delenv("OPENCODE_VARIANT", raising=False)
    monkeypatch.setattr(module, "resolve_project_root", lambda cwd=None: str(tmp_path))
    monkeypatch.setattr(module, "verify_public_repository", lambda _path: (True, "acme/repo"))
    isolate_plain_launch(module, monkeypatch, state_home)
    monkeypatch.setattr(module, "summarized_prompt_title", lambda *_args, **_kwargs: "title")
    monkeypatch.setattr(module, "set_terminal_prompt_title", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(module, "launch_feature_key", lambda: "feature")

    @contextmanager
    def fake_locked_state():
        """Yield an empty isolated state dictionary.

        Parameters: none.
        Returns: generator yielding an empty dict.
        """
        print("parameters=none")
        yield {}
        print(None)

    monkeypatch.setattr(module, "locked_state", fake_locked_state)
    monkeypatch.setattr(module, "active_project_instance_number", lambda *_args, **_kwargs: 1)
    monkeypatch.setattr(module, "exec_agent_command", lambda *_args, **_kwargs: None)

    # -m sets max in model.json and puts the selected model first in recent
    args = module.parse_args(["oca", "-m", "hi"])
    assert args.func(args) == 127
    saved = json.loads(model_json.read_text(encoding="utf-8"))
    assert saved["variant"]["opencode/deepseek-v4.1-flash-free"] == "max"
    assert saved["recent"][0] == {"providerID": "opencode", "modelID": "deepseek-v4.1-flash-free"}

    # -d clears the model's variant override so OpenCode uses Default
    args = module.parse_args(["oca", "-d", "hi"])
    assert args.func(args) == 127
    saved = json.loads(model_json.read_text(encoding="utf-8"))
    assert "opencode/deepseek-v4.1-flash-free" not in saved["variant"]
    print(None)


def test_oca_pins_model_before_goal(monkeypatch, tmp_path):
    """Ensure fresh goals start in a session with the selected model.
    Parameters: monkeypatch - isolate launch effects; tmp_path - temporary public project.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import json
    from contextlib import nullcontext
    from unittest.mock import Mock

    tracker = load_tracker()
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setenv("OPENCODE_MODEL", "opencode/deepseek-v4.1-flash-free")
    monkeypatch.setenv("OPENCODE_VARIANT", "high")
    monkeypatch.setattr(tracker, "resolve_project_root", lambda *args: str(tmp_path))
    monkeypatch.setattr(tracker, "verify_public_repository", lambda path: (True, "acme/repo"))
    monkeypatch.setattr(tracker, "locked_state", lambda: nullcontext({}))
    monkeypatch.setattr(tracker, "set_launch_prompt_title", lambda *args: None)
    monkeypatch.setattr(tracker, "agent_metadata_env", lambda *args: {})
    monkeypatch.setattr(tracker, "attach_phrase_automation_linkage", lambda *args, **kwargs: None)
    launch = Mock()
    monkeypatch.setattr(tracker, "exec_agent_command", launch)
    create = Mock(return_value='{"data":{"id":"ses_123"}}')
    monkeypatch.setattr(tracker.subprocess, "check_output", create)
    for flag, variant in [([], "high"), (["-m"], "max")]:
        args = tracker.parse_args(["oca", *flag, "/goal say hello"])
        assert args.func(args) == 127
        command = launch.call_args.args[-1]
        assert command[1:] == ["--standalone", "--auto", "--session", "ses_123", "--prompt", "/goal say hello"]
        request = create.call_args.args[0]
        assert request[1:-1] == ["api", "--standalone", "session.create", "-d"]
        assert json.loads(request[-1]) == {
            "location": {"directory": str(tmp_path)},
            "model": {"providerID": "opencode", "id": "deepseek-v4.1-flash-free", "variant": variant},
        }
    launch.reset_mock()
    create.side_effect = OSError("session unavailable")
    args = tracker.parse_args(["oca", "-g", "say hello"])
    assert args.func(args) == 2
    launch.assert_not_called()
    print(None)


def test_opencode_fresh_non_goal_launch_pins_session_model(monkeypatch, tmp_path):
    """Ensure fresh non-goal OpenCode launches pin the selected model session.

    Parameters: monkeypatch - isolate launch effects; tmp_path - temporary public project.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import json
    from contextlib import nullcontext
    from unittest.mock import Mock

    tracker = load_tracker()
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setenv("OPENCODE_MODEL", "opencode/deepseek-v4.1-flash-free")
    monkeypatch.setenv("OPENCODE_VARIANT", "high")
    monkeypatch.setattr(tracker, "resolve_project_root", lambda *args: str(tmp_path))
    monkeypatch.setattr(tracker, "verify_public_repository", lambda path: (True, "acme/repo"))
    monkeypatch.setattr(tracker, "locked_state", lambda: nullcontext({}))
    monkeypatch.setattr(tracker, "set_launch_prompt_title", lambda *args: None)
    monkeypatch.setattr(tracker, "agent_metadata_env", lambda *args: {})
    monkeypatch.setattr(tracker, "attach_phrase_automation_linkage", lambda *args, **kwargs: None)
    launch = Mock()
    monkeypatch.setattr(tracker, "exec_agent_command", launch)
    create = Mock(return_value='{"data":{"id":"ses_non_goal"}}')
    monkeypatch.setattr(tracker.subprocess, "check_output", create)

    args = tracker.parse_args(["oca", "-ng", "say hello"])
    assert args.func(args) == 127
    command = launch.call_args.args[-1]
    assert command[1:] == ["--standalone", "--auto", "--session", "ses_non_goal", "--prompt", "say hello"]
    request = create.call_args.args[0]
    assert request[1:-1] == ["api", "--standalone", "session.create", "-d"]
    assert json.loads(request[-1]) == {
        "location": {"directory": str(tmp_path)},
        "model": {"providerID": "opencode", "id": "deepseek-v4.1-flash-free", "variant": "high"},
    }
    print(None)


def test_session_exec_submits_only_pending_opencode_goal(monkeypatch, tmp_path):
    """Submit a stalled wrapped goal once and leave changed or sent prompts alone.
    Parameters: monkeypatch - isolate tmux and process calls; tmp_path - launch root.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    from types import SimpleNamespace
    from unittest.mock import Mock

    tracker = load_tracker()
    monkeypatch.setenv("TMUX_PANE", "%41")
    monkeypatch.setattr(tracker.os, "isatty", lambda fd: False)
    monkeypatch.setattr(tracker, "_exec_agent_command_impl", lambda *args: None)
    prompt = "/goal on the review feature if theres nothing to review when hitting f4 or alt click on the session it shouldnt show anything just close the session as normally"
    args = SimpleNamespace(kind="opencode", project=str(tmp_path), env_json="{}",
                           command=["opencode", "--standalone", "--auto", "--session", "ses_test", "--prompt", prompt])
    import threading
    monkeypatch.setattr(threading.Thread, "start", lambda self: self.run())
    for draft, count in [(prompt.replace(" on the session", " on\n  ┃  the session"), 1),
                         ("", 0), (prompt + " changed", 0)]:
        screen = f"1 0\n\n  ┃\n  ┃  {draft}\n  ┃\n  ┃  Build auto · DeepSeek\n  ╹▀▀▀\n  ctrl+p commands\n"
        run = Mock(return_value=SimpleNamespace(stdout=screen, returncode=0))
        monkeypatch.setattr(tracker.subprocess, "run", run)
        assert tracker.cmd_session_exec(args) == 127
        sends = [call.args[0] for call in run.call_args_list if "send-keys" in call.args[0]]
        assert sends == [["tmux", "send-keys", "-t", "%41", "Enter"]] * count, draft
    print(None)


def test_opencode_model_selection_preserves_user_configuration() -> None:
    """Verify variant precedence and independent role settings across malformed and valid inputs.
    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    import json
    tracker = load_tracker()
    prior = {
        "agents": {"build": {"temperature": 0.3}, "plan": None, "other": {"model": "keep"}},
        "disabled_providers": ["other", "opencode-go"],
        "nested": {"name": "ä", "token": "private-fixture"},
    }
    for model, variant, expected in (
        (" x/y #high ", "default", "x/y#high"),
        ("x/y#low", "max", "x/y#max"),
        ("x/y#default", None, "x/y"),
    ):
        actual = tracker.build_opencode_config_content(model, variant, json.dumps(prior))
        assert json.loads(actual) == {
            **prior, "model": expected,
            "agents": {"build": {"temperature": 0.3, "model": expected},
                       "plan": {"model": expected}, "other": {"model": "keep"}},
        }, (model, variant)
    for existing in ("not json", "[]", "null"):
        assert tracker.build_opencode_config_content(None, existing=existing) == "{}", existing
    assert tracker.format_opencode_model_arg("x/y#low", "max") == "x/y#low"
    assert tracker.format_opencode_model_arg(" x/y ", " high ") == "x/y#high"
    print(None)


def test_opencode_state_retains_other_models_and_invalid_files(tmp_path, monkeypatch) -> None:
    """Keep unrelated recent entries and leave broken state untouched.
    Parameters: tmp_path - isolated state root; monkeypatch - redirect XDG state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    import json
    tracker = load_tracker()
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    path = tmp_path / "opencode/model.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text("{", encoding="utf-8")
    tracker.sync_opencode_state_variant("x/y", "max")
    assert path.read_text(encoding="utf-8") == "{"
    first = {"providerID": "x", "modelID": "y"}
    peer = {"providerID": "other", "modelID": "y"}
    path.write_text(json.dumps({"recent": [peer, first, first], "variant": {"other/y": "high"}}))
    tracker.sync_opencode_state_variant(" x/y#low ", "max")
    assert json.loads(path.read_text()) == {
        "recent": [first, peer], "variant": {"other/y": "high", "x/y": "max"},
    }
    tracker.sync_opencode_state_variant("x/y", "default")
    assert json.loads(path.read_text())["variant"] == {"other/y": "high"}
    print(None)
