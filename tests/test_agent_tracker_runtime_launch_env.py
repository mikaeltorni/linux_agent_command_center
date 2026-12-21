"""test_agent_tracker_runtime checks: launch_env scenarios (split from tests/test_agent_tracker_runtime.py)."""

from __future__ import annotations
import argparse
import importlib.util
import io
import json
import os
import sys
import time
import tomllib
from types import SimpleNamespace
import pytest
from contextlib import redirect_stdout, contextmanager
from datetime import datetime
from importlib.machinery import SourceFileLoader
from pathlib import Path
import tracker_project_context
import tracker_sessions

from test_agent_tracker_runtime_common import (
    ROOT,
    TRACKER_PATH,
    _TtyStdin,
    _capture_agent_tts,
    _patch_qr_direct_launch,
    _silent_args,
    _write_lmstudio_selection,
    load_tracker_module,
)


def test_agent_metadata_env_uses_codex_agent_display(monkeypatch):
    """Codex runtime launches should announce as Codex Agent by default."""
    monkeypatch.setenv("CODEX_TTS_VOICE", "af_test")
    tracker = load_tracker_module()

    env = tracker.agent_metadata_env(
        "codex",
        "/repo",
        "Example Project",
        3,
    )

    assert env["ACC_DISPLAY"] == "Codex Agent"
    assert env["ACC_LABEL"] == "Example Project instance 3"
    assert env["CODEX__TTS_VOICE"] == "af_test"
    assert "ACC_WORKSPACE" not in env


def test_claude_metadata_uses_pxpipe_when_package_is_detected(monkeypatch):
    """Every Claude handler should inherit the pxpipe base URL by backend kind."""
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker, "pxpipe_proxy_available", lambda: True)

    claude_env = tracker.agent_metadata_env("claude", "/repo", "Repo", 1)
    codex_env = tracker.agent_metadata_env("codex", "/repo", "Repo", 1)

    assert claude_env["ANTHROPIC_BASE_URL"] == "http://127.0.0.1:47821"
    assert "ANTHROPIC_BASE_URL" not in codex_env


def test_claude_and_codex_alias_families_route_to_their_backends():
    """Launch, resume, all-repo, and commit aliases must keep backend routing."""
    tracker = load_tracker_module()

    for command in ("cca", "ccr", "ccra", "ccc"):
        args = tracker.parse_args([command])
        if command == "ccra":
            assert args.func is tracker.cmd_resume_claude_all
        elif command == "ccr":
            assert args.func is tracker.cmd_resume_claude
        else:
            assert args.func is tracker.cmd_launch_claude

    for command in ("ca", "cr", "cra", "cac"):
        args = tracker.parse_args([command])
        assert args.func is (tracker.cmd_resume_codex if command in {"cr", "cra"} else tracker.cmd_launch_codex)


def test_claude_launch_falls_back_directly_when_pxpipe_cannot_start(monkeypatch):
    """A failed local proxy must not prevent Claude Code from launching."""
    tracker = load_tracker_module()
    calls = []

    class Result:
        """Successful Claude child returned by the subprocess double."""

        returncode = 0

    monkeypatch.setattr(tracker, "ensure_pxpipe_proxy_running", lambda: False)
    monkeypatch.setattr(tracker, "require_git_project_root", lambda path: None)
    monkeypatch.setattr(tracker, "cmd_start", lambda args: 0)
    monkeypatch.setattr(tracker, "cmd_finish", lambda args: 0)
    monkeypatch.setattr(tracker, "append_log", lambda message: calls.append(("log", message)))
    monkeypatch.setattr(tracker.os, "chdir", lambda path: None)
    monkeypatch.setattr(
        tracker.subprocess,
        "run",
        lambda command, **kwargs: calls.append(("run", kwargs["env"])) or Result(),
    )
    env = {
        "ANTHROPIC_BASE_URL": tracker.PXPIPE_PROXY_URL,
        "CODEX__TTS_VOICE": "af_sky",
    }

    with pytest.raises(SystemExit, match="0"):
        tracker.exec_agent_command("claude", "/repo", env, ["claude", "prompt"])

    child_env = next(value for kind, value in calls if kind == "run")
    assert "ANTHROPIC_BASE_URL" not in child_env
    assert any("falling back" in value for kind, value in calls if kind == "log")


def test_voice_label_uses_short_runtime_names():
    """TTS labels should announce short runtime names without project or Agent suffixes."""
    tracker = load_tracker_module()

    assert tracker.voice_label("Codex Agent", "Example Project instance 1", "codex") == "codex"
    assert tracker.voice_label("Local", "Example Project instance 1", "qwen") == "Local"
    assert tracker.voice_label("Grok Agent", "Example Project instance 1", "grok") == "grok"


def test_non_codex_launches_are_tracker_managed(monkeypatch):
    """Claude, Cline, and Grok launchers must register start and finish voices."""
    tracker = load_tracker_module()
    calls = []

    class Result:
        """Completed child-process result returned by the subprocess double."""

        returncode = 7

    monkeypatch.setattr(tracker, "cmd_start", lambda args: calls.append(("start", args)) or 0)
    monkeypatch.setattr(tracker, "cmd_finish", lambda args: calls.append(("finish", args)) or 0)
    monkeypatch.setattr(tracker, "pxpipe_proxy_available", lambda: False)
    monkeypatch.setattr(tracker, "require_git_project_root", lambda path: None)
    monkeypatch.setattr(
        tracker.subprocess,
        "run",
        lambda command, **kwargs: calls.append(("run", command, kwargs)) or Result(),
    )
    monkeypatch.setattr(tracker.os, "chdir", lambda path: None)

    for kind in ("claude", "cline", "grok"):
        calls.clear()
        env = tracker.agent_metadata_env(kind, "/repo", "Repo", 1)
        try:
            tracker.exec_agent_command(kind, "/repo", env, [f"/{kind}", "prompt"])
        except SystemExit as exc:
            assert exc.code == 7
        else:
            raise AssertionError("tracked launcher should exit with the child status")

        assert [entry[0] for entry in calls] == ["start", "run", "finish"]
        start_args = calls[0][1]
        child_env = calls[1][2]["env"]
        finish_args = calls[2][1]
        assert start_args.kind == kind
        assert start_args.voice == env["CODEX__TTS_VOICE"]
        assert start_args.project_name == "Repo"
        assert child_env["ACC_RUN_ID"] == start_args.token
        assert child_env["ATTS_LIFECYCLE_TRACKED"] == "1"
        assert finish_args.token == start_args.token
        assert finish_args.status == 7


def test_launch_agent_attaches_completion_message_to_runtime_env(monkeypatch):
    """Launch environments should include completion text for TTS on finish."""
    monkeypatch.setenv("CODEX_TTS_VOICE", "af_test")
    tracker = load_tracker_module()
    launched_envs = []
    state = {"agents": {}, "qwen_queue": [], "settings": {}}

    @contextmanager
    def fake_locked_state():
        """Provide a test double for locked state."""
        yield state

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo/example_project")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Project X")
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)

    def fake_agent_metadata_env(*args):
        """Capture the base runtime metadata returned by agent_metadata_env."""
        return {"ACC_DISPLAY": "Codex Agent"}

    def fake_exec_agent_command(kind, path, env, command):
        """Capture launch environment without replacing this process."""
        launched_envs.append(env.copy())
        return 127

    monkeypatch.setattr(tracker, "agent_metadata_env", fake_agent_metadata_env)
    monkeypatch.setattr(tracker, "exec_agent_command", fake_exec_agent_command)

    result = tracker.launch_agent(
        "codex",
        "fix tests",
        completion_message="Project X commit complete",
    )

    assert result == 127
    assert launched_envs[0]["ACC_COMPLETION_MESSAGE"] == "Project X commit complete"


def test_launch_agent_passes_project_metadata_for_qa_and_ca(monkeypatch):
    """Local and Codex launch environments should all include project metadata."""
    tracker = load_tracker_module()
    launches = []
    state = {"agents": {}, "qwen_queue": [], "settings": {}}

    @contextmanager
    def fake_locked_state():
        """Provide a test double for locked state."""
        yield state

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo/example_project")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Example Project")
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda state, path, kind: 1)
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, project_path, env, command: launches.append((kind, env)),
    )

    tracker.launch_agent("codex", "prompt")
    env = tracker.agent_metadata_env("qwen", "/repo/example_project", "Example Project", 1)
    launches.append(("qwen", env))

    assert {kind for kind, _env in launches} == {"codex", "qwen"}
    for _kind, launch_env in launches:
        assert launch_env["ACC_PROJECT_PATH"] == "/repo/example_project"
        assert launch_env["ACC_AGENT_PROJECT_NAME"] == "Example Project"


def test_launch_agent_places_reasoning_override_before_resume(monkeypatch):
    """Codex reasoning overrides should be global options, not prompt text."""
    tracker = load_tracker_module()
    launched = {}
    state = {"agents": {}, "qwen_queue": [], "settings": {}}

    @contextmanager
    def fake_locked_state():
        """Provide a test double for locked state."""
        yield state

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Repo")
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda state, path, kind: 1)
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, project_path, env, command: launched.update({"command": command}),
    )

    tracker.launch_agent("codex", "continue", resume=True, reasoning_effort="xhigh")

    assert launched["command"] == [
        tracker.AGENT_TYPES["codex"]["command"],
        "--yolo",
        "-m",
        tracker.CODEX_DEFAULT_MODEL,
        "-c",
        'model_reasoning_effort="xhigh"',
        "--cd",
        "/repo",
        "resume",
        "continue",
    ]


def test_launch_agent_filters_global_programming_skills_when_ca_is_disabled(monkeypatch, tmp_path):
    """CA's disabled state must reach Codex even when skills are global."""
    tracker = load_tracker_module()
    launched = {}
    settings = tmp_path / "settings.json"
    settings.write_text(
        json.dumps({"programming_prompts": {"ca": False}}),
        encoding="utf-8",
    )
    programming_skill = tmp_path / "programming-prompts" / "skills" / "general-programming-guidelines" / "SKILL.md"
    programming_skill.parent.mkdir(parents=True)
    programming_skill.write_text("---\nname: general-programming-guidelines\n---\n", encoding="utf-8")
    monkeypatch.setenv("PROGRAMMING_PROMPTS_DIR", str(tmp_path / "programming-prompts"))
    state = {"agents": {}, "qwen_queue": [], "settings": {}}

    @contextmanager
    def fake_locked_state():
        """Provide isolated tracker state for command construction."""
        yield state

    monkeypatch.setattr(tracker, "SETTINGS_FILE", settings)
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Repo")
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda state, path, kind: 1)
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, project_path, env, command: launched.update({"command": command}),
    )

    tracker.launch_agent("codex", "probe")

    command = launched["command"]
    assert command[:2] == [tracker.AGENT_TYPES["codex"]["command"], "--yolo"]
    assert command[2] == "-c"
    assert command[3].startswith("skills.config=")
    assert "general-programming-guidelines" in command[3]
    assert command[-1] == "probe"


@pytest.mark.parametrize(
    ("kind", "harness"),
    [("codex", "ca"), ("api", "ca"), ("qwen", "qa"), ("openrouter", "oa"), ("nvidia", "na")],
)
def test_codex_launch_filter_keeps_installer_owned_skills(monkeypatch, tmp_path, kind, harness):
    """Keep installer-owned Codex skills available independently of ACC policy toggles.

    Parameters: monkeypatch - runtime patcher; tmp_path - isolated files; kind - runtime kind; harness - corresponding ACC harness.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} kind={kind} harness={harness}")
    tracker = load_tracker_module()
    home = tmp_path / "home"
    prompts = tmp_path / "prompts"
    installed = home / ".agents/skills/programming-prompts"
    installed.mkdir(parents=True)
    native_names = {"ssh-vm", "init-project", "setup-repository-guidelines"}
    policy_names = {"general-programming-guidelines", "policy-only", "different-source"}
    for name in sorted(native_names | policy_names):
        directory = prompts / "skills" / name
        directory.mkdir(parents=True)
        (directory / "SKILL.md").write_text(f"---\nname: {name}\n---\n")
        if name in native_names:
            (installed / name).symlink_to(directory, target_is_directory=True)
    unrelated = installed / "different-source"
    unrelated.mkdir()
    (unrelated / "SKILL.md").write_text("unrelated skill")

    settings = tmp_path / "settings.json"
    settings.write_text(json.dumps({
        "programming_prompts": {
            "versions": {"original": {harness: False}},
            "skills": {"original": {"ssh-vm": {"enabled": {harness: False}}}},
        },
    }))
    monkeypatch.setattr(tracker, "SETTINGS_FILE", settings)
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.setenv("PROGRAMMING_PROMPTS_DIR", str(prompts))
    monkeypatch.delenv(tracker.RATE_LIMIT_PROBE_ENV, raising=False)

    flag, value = tracker.programming_prompt_launch_args(kind)
    assert flag == "-c"
    assert tomllib.loads(value)["skills"]["config"] == [
        {"name": name, "enabled": False} for name in sorted(policy_names)
    ]
    assert tracker.programming_prompt_launch_args(kind, no_skills=True) == []
    print(None)


def test_launch_agent_preserves_prompt_with_native_skill_delivery(monkeypatch, tmp_path):
    """Keep the user's prompt intact when skills are delivered through native files.

    Parameters: monkeypatch - runtime patcher; tmp_path - isolated skill/settings files.
    Returns: None.
    """
    print(f'monkeypatch={monkeypatch}, tmp_path={tmp_path}')
    tracker = load_tracker_module()
    launched = {}
    prompts = tmp_path / "programming-prompts"
    source = (
        prompts
        / "programming_prompt_rewritten_with_evals"
        / "prompts"
        / "programming-skills"
        / "srp"
        / "SKILL.md"
    )
    source.parent.mkdir(parents=True)
    source.write_text("---\nname: srp\n---\n# SRP\n", encoding="utf-8")
    settings = tmp_path / "settings.json"
    settings.write_text(
        json.dumps(
            {
                "programming_prompts": {
                    "skills": {"v2": {"srp": {"enabled": {"ca": True}}}}
                }
            }
        ),
        encoding="utf-8",
    )
    state = {"agents": {}, "qwen_queue": [], "settings": {}}

    @contextmanager
    def fake_locked_state():
        """Provide isolated tracker state for command construction.
        Parameters: none.
        Returns: the yielded mutable tracker state.
        """
        print('parameters=none')
        yield state
        print(None)

    monkeypatch.setattr(tracker, "SETTINGS_FILE", settings)
    monkeypatch.setenv("PROGRAMMING_PROMPTS_DIR", str(prompts))
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Repo")
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(
        tracker,
        "active_project_instance_number",
        lambda state, path, kind: 1,
    )
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, project_path, env, command: launched.update(
            {"command": command}
        ),
    )

    before = settings.read_bytes()
    tracker.launch_agent("codex", "/goal fix the bug")

    prompt = launched["command"][-1]
    assert prompt == '/goal fix the bug'
    assert settings.read_bytes() == before
    print(None)


def test_launch_agent_no_skills_preserves_vanilla_prompt_and_skill_config(
    monkeypatch, tmp_path
):
    """The no-skills option bypasses ACC prompt and native skill adjustments."""
    tracker = load_tracker_module()
    launched = {}
    prompts = tmp_path / "programming-prompts"
    source = prompts / "programming_prompt_rewritten_with_evals" / "prompts" / "programming-skills" / "srp" / "SKILL.md"
    source.parent.mkdir(parents=True)
    source.write_text("---\nname: srp\n---\n# SRP\n", encoding="utf-8")
    settings = tmp_path / "settings.json"
    settings.write_text(
        json.dumps(
            {
                "programming_prompts": {
                    "ca": False,
                    "skills": {"v2": {"srp": {"enabled": {"ca": True}}}},
                }
            }
        ),
        encoding="utf-8",
    )
    state = {"agents": {}, "qwen_queue": [], "settings": {}}

    @contextmanager
    def fake_locked_state():
        """Provide isolated tracker state for command construction."""
        yield state

    monkeypatch.setattr(tracker, "SETTINGS_FILE", settings)
    monkeypatch.setenv("PROGRAMMING_PROMPTS_DIR", str(prompts))
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Repo")
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda state, path, kind: 1)
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, project_path, env, command: launched.update({"command": command}),
    )

    tracker.launch_agent("codex", "/goal fix the bug", no_skills=True)

    command = launched["command"]
    assert not any("skills.config=" in item for item in command)
    assert command[-1] == "/goal fix the bug"


@pytest.mark.parametrize(
    "command",
    (
        "ca", "oa", "na", "nr", "cca", "cla", "clr", "ga", "gr",
        "cr", "ccr", "cra", "qa", "qr", "qra", "cac", "ccc", "clac",
        "gac", "oca", "ocr", "ocac", "qac",
    ),
)
def test_no_skills_flag_is_available_across_harness_commands(command):
    """Every prompt-bearing harness family accepts -ns before its prompt."""
    tracker = load_tracker_module()

    args = tracker.parse_args([command, "-ns", "fix", "the", "tests"])

    assert args.no_skills is True
    assert args.prompt == ["fix", "the", "tests"]


@pytest.mark.parametrize(
    ("goal_flags", "expected_prompt"),
    (([], "/goal fix the bug"), (["-ng"], "fix the bug")),
)
def test_no_skills_keeps_default_goal_unless_no_goal_is_requested(
    monkeypatch, goal_flags, expected_prompt
):
    """-ns is independent of the normal goal default and -ng override."""
    tracker = load_tracker_module()
    launched = {}
    monkeypatch.setattr(tracker, "goal_default_enabled", lambda: True)
    monkeypatch.setattr(tracker, "apply_codex_instance_arg", lambda _args: None)
    monkeypatch.setattr(tracker, "resolve_project_root", lambda: "/repo")
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda _title: None)
    monkeypatch.setattr(
        tracker,
        "summarized_prompt_title",
        lambda prompt, *_args, **_kwargs: prompt,
    )
    monkeypatch.setattr(tracker, "launch_note_text", lambda *_args, **_kwargs: "")
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda kind, prompt, **kwargs: launched.update(
            {"kind": kind, "prompt": prompt, "kwargs": kwargs}
        ) or 0,
    )

    args = tracker.parse_args(["ca", "-ns", *goal_flags, "fix", "the", "bug"])
    assert tracker.cmd_launch_codex(args) == 0

    assert launched["prompt"] == expected_prompt
    assert launched["kwargs"]["no_skills"] is True


def test_launch_agent_keeps_clean_prompt_for_focused_copy(monkeypatch):
    """The registry copy payload excludes ACC's skill annotations."""
    tracker = load_tracker_module()
    launched = {}
    monkeypatch.setenv("ACC_CODEX_INSTANCE", "1")
    monkeypatch.setattr(tracker, "goal_default_enabled", lambda: False)
    monkeypatch.setattr(
        tracker,
        "annotate_agent_prompt",
        lambda _kind, prompt, *, no_skills=False: f"{prompt}\n\nmanaged skill block",
    )
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, project_path, env, command: launched.update(
            {"kind": kind, "project_path": project_path, "command": command}
        ),
    )

    result = tracker.launch_agent("codex", "fix this in Cursor")

    assert result == 127
    command = launched["command"]
    assert command[-1].endswith("managed skill block")
    assert command.copy_prompt == "fix this in Cursor"


@pytest.mark.parametrize("kind", ["codex", "openrouter", "nvidia", "api"])
def test_codex_style_resumes_pin_default_project(monkeypatch, kind):
    """Every hosted Codex runtime must override a transcript's saved cwd."""
    tracker = load_tracker_module()
    launched = {}
    state = {"agents": {}, "qwen_queue": [], "settings": {}}

    @contextmanager
    def fake_locked_state():
        """Provide isolated tracker state for command construction."""
        yield state

    monkeypatch.setattr(tracker, "resolve_resume_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Repo")
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(
        tracker, "active_project_instance_number", lambda state, path, runtime: 1
    )
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda runtime, project_path, env, command: launched.update(
            {"project_path": project_path, "command": command}
        ),
    )

    tracker.launch_agent(kind, "continue work", resume=True)

    assert launched["project_path"] == "/repo"
    resume_index = launched["command"].index("resume")
    assert launched["command"][resume_index - 2 : resume_index] == ["--cd", "/repo"]
    assert launched["command"][resume_index + 1 :] == ["continue work"]


def test_grok_interactive_launch_uses_positional_prompt(monkeypatch):
    """A ga launch must seed the TUI instead of selecting headless single mode."""
    tracker = load_tracker_module()
    launched = {}
    state = {"agents": {}, "qwen_queue": [], "settings": {}}

    @contextmanager
    def fake_locked_state():
        """Provide isolated tracker state for command construction."""
        yield state

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Repo")
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda state, path, kind: 1)
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, project_path, env, command: launched.update({"command": command}),
    )

    tracker.launch_agent("grok", "hi", interactive=True)

    assert launched["command"] == [
        tracker.AGENT_TYPES["grok"]["command"],
        "--permission-mode",
        "bypassPermissions",
        "hi",
    ]
    assert "--always-approve" not in launched["command"]
    assert "--single" not in launched["command"]


def test_claude_launch_uses_native_effort_and_resume_flags(monkeypatch):
    """Claude resume should materialize model and effort as native CLI flags."""
    tracker = load_tracker_module()
    commands = []

    @contextmanager
    def fake_locked_state():
        """Provide an empty tracker state for the Claude launch."""
        yield {"agents": {}}

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Repo")
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda *args: 1)
    monkeypatch.setattr(tracker, "agent_metadata_env", lambda *args: {})
    monkeypatch.setattr(tracker, "exec_agent_command", lambda kind, path, env, command: commands.append(command))
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setenv("CLAUDE_MODEL", "sonnet-5[1m]")

    tracker.launch_agent("claude", "continue work", resume=True, reasoning_effort="high")

    assert commands == [[
        str(Path.home() / ".local/bin/claude"),
        "--dangerously-skip-permissions",
        "--model",
        "sonnet-5[1m]",
        "--effort",
        "high",
        "--continue",
        "continue work",
    ]]

    args = tracker.parse_args(["qa", "-g", "fix", "local"])
    assert args.goal is True
    assert args.supergoal_repo == ""
    assert args.prompt == ["fix", "local"]

    args = tracker.parse_args(["qa", "-sg", "start", "editing"])
    repo_arg, supergoal_requested = tracker._supergoal_args(args)
    assert repo_arg == ""
    assert supergoal_requested is True
    assert args.prompt == ["start", "editing"]


def test_claude_metadata_env_enables_demo_privacy_mode():
    """Claude launches should hide account details in the startup UI."""
    tracker = load_tracker_module()

    env = tracker.agent_metadata_env("claude", "/repo", "Repo", 1)

    assert env["IS_DEMO"] == "1"


def test_claude_launch_sets_no_skills_env_only_when_requested(monkeypatch):
    """Passing no_skills on Claude launches should export ACC_CLAUDE_NO_SKILLS=1.

    Parameters: monkeypatch - pytest monkeypatch fixture.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    tracker = load_tracker_module()
    captured = []

    @contextmanager
    def fake_locked_state():
        """Provide an empty tracker state for the Claude launch.

        Parameters: none.
        Returns: yields an empty state dictionary.
        """
        print("parameters=none")
        yield {"agents": {}}
        print(None)

    def capture_exec(kind, path, env, command):
        """Record the environment passed to exec_agent_command.

        Parameters: kind - agent kind; path - project root; env - launch env; command - argv.
        Returns: None.
        """
        print(f"kind={kind} path={path} env_keys={sorted(env)} command={command}")
        captured.append(dict(env))
        print(None)

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Repo")
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda *args: 1)
    monkeypatch.setattr(tracker, "agent_metadata_env", lambda *args: {})
    monkeypatch.setattr(tracker, "exec_agent_command", capture_exec)
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(tracker, "default_model_for_kind", lambda kind: "opus[1m]")

    tracker.launch_agent("claude", "fix it", no_skills=True)
    tracker.launch_agent("claude", "fix it", no_skills=False)

    assert captured[0].get("ACC_CLAUDE_NO_SKILLS") == "1"
    assert "ACC_CLAUDE_NO_SKILLS" not in captured[1]
    print(None)
