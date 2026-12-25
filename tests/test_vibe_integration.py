"""Public checks for the Mistral Vibe launcher family."""

import json
import os
import re
from pathlib import Path
import subprocess
import pytest

from rust_tools import tool_path

ROOT = Path(__file__).resolve().parent.parent


def test_vibe_commands_are_in_public_help():
    """Expose both Vibe launch aliases and numbered instances in ACC help.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    result = subprocess.run(
        ["python3", str(ROOT / "scripts/codex-agent-tracker"), "help"],
        cwd=ROOT, env={**os.environ, "PYTHONPATH": str(ROOT / "scripts")},
        text=True, capture_output=True, check=True,
    )
    for command in ("va", "vx", "vx1", "vx2"):
        assert re.search(rf"(?<![\w-]){command}(?![\w-])", result.stdout), command
    detail = subprocess.run(
        ["python3", str(ROOT / "scripts/codex-agent-tracker"), "help", "va"],
        cwd=ROOT, env={**os.environ, "PYTHONPATH": str(ROOT / "scripts")},
        text=True, capture_output=True, check=True,
    ).stdout
    for flag in ("-ml4", "-53", "-53f", "-l", "-m", "-h", "-max", "--image", "--image-clipboard"):
        assert re.search(rf"(?<![\w-]){flag}(?![\w-])", detail), flag
    assert "Mistral Medium 3.5" not in detail
    assert "vibe update" in detail
    print(None)


@pytest.mark.parametrize("cache_kind", ["clean", "pending", "older-dismissal", "dismissed", "legacy"])
def test_generated_vibe_launcher_opens_without_an_update_prompt(tmp_path, cache_kind):
    """Run the installed wrapper with fresh and existing native Vibe data.

    Parameters: tmp_path - isolated installation and Vibe home; cache_kind - startup cache variant.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} cache_kind={cache_kind}")
    import json
    import shutil
    import tomllib

    binary = tmp_path / ".local/bin"
    binary.mkdir(parents=True)
    home = tmp_path / "custom-vibe"
    home.mkdir()
    settings = home / "config.toml"
    settings.write_text('enable_update_checks = true\n')
    cache = home / "cache.toml"
    legacy = home / "update_cache.json"
    unrelated = '[telemetry]\nlast_seen = "keep this"\n'
    update = '[update_cache]\nlatest_version = "99.0.0"\nstored_at_timestamp = 100\n'
    if cache_kind == "pending":
        cache.write_text(f'{unrelated}\n{update}')
    elif cache_kind in {"older-dismissal", "dismissed"}:
        dismissed = "98.0.0" if cache_kind == "older-dismissal" else "99.0.0"
        cache.write_text(f'{unrelated}\n{update}dismissed_version = "{dismissed}"\n')
    elif cache_kind == "legacy":
        cache.write_text(unrelated)
        legacy.write_text(json.dumps({"latest_version": "99.0.0", "stored_at_timestamp": 100, "extra": "keep"}))
    hook = binary / "acc-vibe-hook"
    shutil.copy2(tool_path("acc-vibe-hook"), hook)
    hook.chmod(0o755)
    native = binary / "vibe"
    native.write_text('#!/bin/sh\nprintf "%s\\n" "${VIBE_ENABLE_UPDATE_CHECKS-unset}" "$@"\n')
    native.chmod(0o755)
    source = (ROOT / "lib/codex_agent_tracker.sh").read_text()
    start = source.index('  run_as_target tee "$bin_dir/vibe-acc"')
    end = source.index('  for command_name in ', start)
    env = {**os.environ, "HOME": str(tmp_path), "VIBE_HOME": str(home), "PYTHONPATH": str(ROOT / "scripts")}
    install = subprocess.run(
        ["bash", "-c", 'bin_dir=$1\nrun_as_target() { "$@"; }\n' + source[start:end], "fixture", str(binary)],
        env=env, text=True, capture_output=True,
    )
    assert install.returncode == 0, install.stderr

    cases = (
        ("ACC_SESSION_RUN", ["--resume", "existing-session"]),
        ("ACC_RAW_LAUNCH", ["--yolo", "a multiword prompt"]),
    )
    first_cache = None
    for mode, args in cases:
        result = subprocess.run(
            [str(binary / "vibe-acc"), *args],
            env={**env, mode: "1", "VIBE_ENABLE_UPDATE_CHECKS": "true"}, text=True, capture_output=True,
        )
        assert result.returncode == 0, result.stderr
        if cache_kind == "clean":
            assert not cache.exists()
        else:
            assert cache.read_text().startswith(unrelated)
        if cache_kind in {"pending", "older-dismissal", "dismissed"}:
            assert tomllib.loads(cache.read_text())["update_cache"]["dismissed_version"] == "99.0.0"
        if cache_kind == "legacy":
            assert json.loads(legacy.read_text()) == {
                "latest_version": "99.0.0", "stored_at_timestamp": 100, "extra": "keep", "dismissed_version": "99.0.0",
            }
        assert result.stdout.splitlines() == ["false", *args]
        assert settings.read_text() == 'enable_update_checks = true\n'
        if first_cache is None and cache.exists():
            first_cache = cache.stat().st_mtime_ns
        elif first_cache is not None:
            assert cache.stat().st_mtime_ns == first_cache
    print(None)


def test_public_vibe_launch_aliases_accept_empty_and_multiword_prompts(monkeypatch):
    """Route both aliases and numbered launches through the tracked runtime.

    Parameters: monkeypatch - isolated substitutes for terminal and runtime effects.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from importlib.machinery import SourceFileLoader
    import sys

    sys.path.insert(0, str(ROOT / "scripts"))
    spec = importlib.util.spec_from_loader("vibe_tracker_test", SourceFileLoader("vibe_tracker_test", str(ROOT / "scripts/codex-agent-tracker")))
    tracker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tracker)
    launches = []
    monkeypatch.setattr(tracker, "launch_agent", lambda kind, prompt, **kwargs: launches.append((kind, prompt)) or 0)
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda *args: None)
    monkeypatch.setattr(tracker, "summarized_prompt_title", lambda *args, **kwargs: "test")
    monkeypatch.setattr(tracker, "resolve_project_root", lambda *args: str(ROOT))
    monkeypatch.setattr(tracker, "launch_feature_key", lambda: "test")
    for tokens, expected in ((["va"], ""), (["vx", "fix", "the", "tests"], "fix the tests"), (["vx1", "fix", "one"], "fix one"), (["vx2", "fix", "two"], "fix two")):
        args = tracker.parse_args(tokens)
        assert args.func(args) == 0, tokens
        kind, prompt = launches[-1]
        assert kind == "vibe", tokens
        assert (expected in prompt if expected else prompt == ""), tokens
    print(None)


def test_vibe_launch_forwards_image_attachments(monkeypatch, tmp_path):
    """Route va --image / -i attachments into the shared launch path.

    Parameters: monkeypatch - isolated substitutes for terminal and runtime effects; tmp_path - image location.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from importlib.machinery import SourceFileLoader
    import sys

    sys.path.insert(0, str(ROOT / "scripts"))
    spec = importlib.util.spec_from_loader("vibe_image_tracker_test", SourceFileLoader("vibe_image_tracker_test", str(ROOT / "scripts/codex-agent-tracker")))
    tracker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tracker)
    launches = []
    monkeypatch.setattr(tracker, "launch_agent", lambda kind, prompt, **kwargs: launches.append((kind, prompt, kwargs)) or 0)
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda *args: None)
    monkeypatch.setattr(tracker, "summarized_prompt_title", lambda *args, **kwargs: "test")
    monkeypatch.setattr(tracker, "resolve_project_root", lambda *args: str(ROOT))
    monkeypatch.setattr(tracker, "launch_feature_key", lambda: "test")
    image = tmp_path / "shot.png"
    image.write_bytes(b"png")
    resolved = str(image.resolve())

    args = tracker.parse_args(["va", "--image", resolved, "inspect", "the", "screenshot"])
    assert args.images == [resolved]
    assert args.func(args) == 0
    kind, prompt, kwargs = launches[-1]
    assert kind == "vibe"
    assert kwargs["image_paths"] == [resolved]
    assert "inspect the screenshot" in prompt
    print(None)


def test_vibe_registers_native_skill_and_session_surfaces():
    """Expose Vibe's native instruction, skill and tracked session owners.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    import sys
    sys.path.insert(0, str(ROOT / "scripts"))
    import programming_prompts
    import tracker_sessions

    spec = programming_prompts.HARNESS_BY_NAME["va"]
    home = Path("/isolated")
    assert home / ".vibe/AGENTS.md" in spec.instruction_paths(home)
    assert spec.skill_path(home, skill_name="testing") == home / ".vibe/skills/testing"
    assert "vibe" in tracker_sessions.SESSION_KINDS
    print(None)


def test_vibe_resume_uses_native_syntax():
    """Restore the recorded Vibe conversation with its native resume option.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    import sys
    sys.path.insert(0, str(ROOT / "scripts"))
    import tracker_sessions

    result = tracker_sessions.build_restore_command(
        {"kind": "vibe", "launch_command": ["/bin/vibe", "--yolo", "fix it"]},
        runtime_session_id="session-123",
    )
    assert result == ["/bin/vibe", "--yolo", "--resume", "session-123"]
    print(None)


def test_vibe_hook_install_preserves_existing_hooks_and_is_idempotent(tmp_path):
    """Install the session hook without replacing existing user hook content.

    Parameters: tmp_path - isolated Vibe home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    home = tmp_path / "vibe"
    home.mkdir()
    hooks = home / "hooks.toml"
    existing = '[[hooks]]\nname = "existing"\ntype = "session_start"\ncommand = "true"\n'
    hooks.write_text(existing)
    for _ in range(2):
        result = subprocess.run([str(tool_path("acc-vibe-hook")), "--install", str(home)], text=True, capture_output=True)
        assert result.returncode == 0, result.stderr
    import tomllib
    parsed = tomllib.loads(hooks.read_text())
    assert hooks.read_text().startswith(existing)
    assert [item["name"] for item in parsed["hooks"]] == [
        "existing", "acc-session-id", "acc-turn-start", "acc-turn-complete",
        "acc-turn-failed", "acc-workflow-startup", "acc-workflow-checkpoint",
    ]
    workflow, checkpoint = parsed["hooks"][-2:]
    assert workflow["type"] == "pre_agent" and workflow["match"] == "main"
    assert "--workflow-context" in workflow["command"]
    assert ">/dev/null" not in workflow["command"].replace("2>/dev/null", "")
    assert checkpoint["type"] == "post_tool" and "match" not in checkpoint
    assert "--workflow-checkpoint" in checkpoint["command"]
    print(None)


def test_vibe_hook_records_only_the_current_top_level_session(tmp_path, monkeypatch):
    """Associate the hook's native ID only with its matching Vibe tmux row.

    Parameters: tmp_path - isolated registry; monkeypatch - import path.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import tracker_sessions
    for identifier, kind in (("a", "vibe"), ("other", "codex")):
        tracker_sessions.record_session(kind=kind, project_path="/repo", project_name="repo", summary=identifier,
                                        tmux_name=f"acc-{identifier}", session_id=identifier, root=tmp_path)
    for identifier, native, parent in (("a", "nested", "native-a"), ("a", "native-a", None), ("other", "native-b", None)):
        subprocess.run(
            [str(tool_path("acc-vibe-hook"))], check=True, capture_output=True, text=True,
            env={**os.environ, "ACC_TRACKER_STATE_DIR": str(tmp_path), "ACC_VIBE_SESSION_ID": identifier},
            input=json.dumps({"hook_event_name": "session_start", "session_id": native, "parent_session_id": parent}),
        )
    saved = {name: tracker_sessions.get_session(name, root=tmp_path).get("runtime_session_id") for name in ("a", "other")}
    assert saved["a"] == "native-a" and not saved["other"]
    print(None)


def test_vibe_runtime_forwards_model_as_environment(monkeypatch):
    """Pass an interactive model alias via Vibe's environment, not a headless flag.

    Parameters: monkeypatch - isolated substitutes for state and process launch.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from importlib.machinery import SourceFileLoader
    from contextlib import nullcontext
    import sys
    sys.path.insert(0, str(ROOT / "scripts"))
    spec = importlib.util.spec_from_loader("vibe_runtime_test", SourceFileLoader("vibe_runtime_test", str(ROOT / "scripts/codex-agent-tracker")))
    tracker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tracker)
    calls = []
    monkeypatch.setattr(tracker, "resolve_project_root", lambda *args: str(ROOT))
    monkeypatch.setattr(tracker, "locked_state", lambda: nullcontext({}))
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda *args: 1)
    monkeypatch.setattr(tracker, "agent_metadata_env", lambda *args: {})
    monkeypatch.setattr(tracker, "attach_phrase_automation_linkage", lambda *args, **kwargs: None)
    monkeypatch.setattr(tracker, "exec_agent_command", lambda kind, path, env, command: calls.append((kind, env, list(command))))
    assert tracker.launch_agent("vibe", "fix tests", model="devstral", no_skills=True) == 127
    kind, env, command = calls[0]
    assert kind == "vibe"
    assert env["VIBE_ACTIVE_MODEL"] == "devstral"
    assert env["VIBE_ENABLED_SKILLS"] == "[]"
    assert env["VIBE_DISABLED_SKILLS"] == '["*"]'
    assert command[-2:] == ["--yolo", "fix tests"]
    assert "--model" not in command and "-m" not in command
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda *args: None)
    monkeypatch.setattr(tracker, "summarized_prompt_title", lambda *args, **kwargs: "test")
    for alias, flag, model, provider_id, levels, vision in (
        ("va", "-m5f", "mistral-5-0-flash", "mistral-5-0-flash", ("low", "high", "max"), True),
        ("vx", "-m5n", "mistral-5-0-nano", "mistral-5-0-nano", ("low", "high", "max"), True),
        ("va", "-ml4", "mistral-large-4-0-3", "mistral-large-4-0", ("low", "medium", "high"), True),
        ("vx1", "-53", "glm-5-3", "zai-glm-5-3", ("low", "high", "max"), False),
        ("vx2", "-53f", "zai-glm-5-3-flash", "zai-glm-5-3-flash", ("low", "high", "max"), True),
    ):
        for level in levels:
            effort_flag = "-max" if level == "max" else "-" + level[0]
            args = tracker.parse_args([alias, flag, effort_flag, "fix", "tests"])
            assert args.func(args) == 127
            _, env, command = calls[-1]
            assert env["VIBE_ACTIVE_MODEL"] == model
            prefix = f"VIBE_MODELS__{model}__"
            assert env[prefix + "THINKING"] == level
            assert env[prefix + "NAME"] == provider_id
            assert env[prefix + "SUPPORTS_IMAGES"] == ("true" if vision else "false")
            assert command[-1].endswith("fix tests")
        unsupported = "--max" if flag == "-ml4" else "--medium"
        args = tracker.parse_args([alias, flag, unsupported])
        count = len(calls)
        assert args.func(args) == 2
        assert len(calls) == count
    args = tracker.parse_args(["vx", "-53f"])
    assert args.func(args) == 127
    assert calls[-1][1]["VIBE_ACTIVE_MODEL"] == "zai-glm-5-3-flash"
    assert not any(key.endswith("__THINKING") for key in calls[-1][1])
    print(None)


def test_vibe_effort_flag_alone_uses_default_flash_model(monkeypatch):
    """Apply a thinking flag without a model flag to Vibe's default model.

    Parameters: monkeypatch - isolated substitutes for env, state and process launch.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from importlib.machinery import SourceFileLoader
    from contextlib import nullcontext
    import sys
    sys.path.insert(0, str(ROOT / "scripts"))
    spec = importlib.util.spec_from_loader("vibe_default_model_test", SourceFileLoader("vibe_default_model_test", str(ROOT / "scripts/codex-agent-tracker")))
    tracker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tracker)
    calls = []
    monkeypatch.delenv("VIBE_ACTIVE_MODEL", raising=False)
    monkeypatch.setattr(tracker, "resolve_project_root", lambda *args: str(ROOT))
    monkeypatch.setattr(tracker, "locked_state", lambda: nullcontext({}))
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda *args: 1)
    monkeypatch.setattr(tracker, "agent_metadata_env", lambda *args: {})
    monkeypatch.setattr(tracker, "attach_phrase_automation_linkage", lambda *args, **kwargs: None)
    monkeypatch.setattr(tracker, "exec_agent_command", lambda kind, path, env, command: calls.append((kind, env, list(command))))
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda *args: None)
    monkeypatch.setattr(tracker, "summarized_prompt_title", lambda *args, **kwargs: "test")
    args = tracker.parse_args(["va", "-l", "fix", "tests"])
    assert args.func(args) == 127
    _, env, command = calls[-1]
    assert env["VIBE_ACTIVE_MODEL"] == "mistral-5-0-flash"
    prefix = "VIBE_MODELS__mistral-5-0-flash__"
    assert env[prefix + "THINKING"] == "low"
    assert env[prefix + "NAME"] == "mistral-5-0-flash"
    assert env[prefix + "SUPPORTS_IMAGES"] == "true"
    assert command[-1].endswith("fix tests")
    # An effort-only launch builds exactly the same environment as -m5f -l.
    args = tracker.parse_args(["va", "-m5f", "-l", "fix", "tests"])
    assert args.func(args) == 127
    assert calls[-1][1] == env
    # VIBE_ACTIVE_MODEL holding the provider id also resolves to the Flash preset.
    monkeypatch.setenv("VIBE_ACTIVE_MODEL", "mistral-5-0-flash")
    args = tracker.parse_args(["vx", "-h", "fix", "tests"])
    assert args.func(args) == 127
    assert calls[-1][1]["VIBE_ACTIVE_MODEL"] == "mistral-5-0-flash"
    assert calls[-1][1][prefix + "THINKING"] == "high"
    monkeypatch.delenv("VIBE_ACTIVE_MODEL", raising=False)
    # An effort the default model does not support is still rejected.
    args = tracker.parse_args(["va", "-m", "fix", "tests"])
    count = len(calls)
    assert args.func(args) == 2
    assert len(calls) == count
    # A launch without flags uses Flash on high thinking.
    args = tracker.parse_args(["va", "fix", "tests"])
    assert args.func(args) == 127
    assert calls[-1][1]["VIBE_ACTIVE_MODEL"] == "mistral-5-0-flash"
    assert calls[-1][1][prefix + "THINKING"] == "high"
    print(None)


def test_vibe_hook_rejects_user_name_collision(tmp_path):
    """Leave an unrelated hook intact when it uses ACC's reserved name.

    Parameters: tmp_path - isolated Vibe home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    hooks = tmp_path / "hooks.toml"
    original = '[[hooks]]\nname="acc-session-id"\ntype="session_start"\ncommand="user-command"\n'
    hooks.write_text(original)
    result = subprocess.run([str(tool_path("acc-vibe-hook")), "--install", str(tmp_path)], capture_output=True, text=True)
    assert result.returncode != 0
    assert hooks.read_text() == original
    print(None)


def test_vibe_skill_registration_honors_custom_home(monkeypatch, tmp_path):
    """Install instructions and skills where the active VIBE_HOME loads them.

    Parameters: monkeypatch - isolated environment override; tmp_path - custom Vibe home.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import sys
    sys.path.insert(0, str(ROOT / "scripts"))
    import programming_prompts
    monkeypatch.setenv("VIBE_HOME", str(tmp_path))
    spec = programming_prompts.HARNESS_BY_NAME["va"]
    assert spec.instruction_paths(Path.home()) == (tmp_path / "AGENTS.md",)
    assert spec.skill_path(Path.home(), skill_name="testing") == tmp_path / "skills/testing"
    print(None)


def test_vibe_goal_is_sent_as_text_instead_of_an_unknown_slash_command(monkeypatch):
    """Keep goal-enabled prompts usable in Vibe and honor explicit opt-out.

    Parameters: monkeypatch - isolates settings and runtime process effects.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from importlib.machinery import SourceFileLoader
    import sys
    sys.path.insert(0, str(ROOT / "scripts"))
    spec = importlib.util.spec_from_loader("vibe_goal_test", SourceFileLoader("vibe_goal_test", str(ROOT / "scripts/codex-agent-tracker")))
    tracker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tracker)
    prompts = []
    monkeypatch.setattr(tracker, "goal_default_enabled", lambda: True)
    monkeypatch.setattr(tracker, "launch_agent", lambda kind, prompt, **kwargs: prompts.append(prompt) or 0)
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda *args: None)
    monkeypatch.setattr(tracker, "summarized_prompt_title", lambda *args, **kwargs: "test")
    monkeypatch.setattr(tracker, "resolve_project_root", lambda *args: str(ROOT))
    monkeypatch.setattr(tracker, "launch_feature_key", lambda: "test")
    for tokens in (["va", "fix", "tests"], ["vx", "-ng", "fix", "tests"]):
        args = tracker.parse_args(tokens)
        assert args.func(args) == 0
    assert prompts[0] == "Goal: fix tests"
    assert prompts[1] == "fix tests"
    print(None)


def test_vibe_hooks_keep_parallel_session_ids_separate(tmp_path):
    """Persist independent native identities for parallel sessions in one repo.

    Parameters: tmp_path - isolated ACC registry.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    import json
    import sys
    sys.path.insert(0, str(ROOT / "scripts"))
    import tracker_sessions
    for identifier in ("one", "two"):
        tracker_sessions.record_session(kind="vibe", project_path="/repo", project_name="repo", summary=identifier,
                                        tmux_name=f"acc-vibe-{identifier}", session_id=identifier, root=tmp_path)
    for identifier, native in (("two", "native-two"), ("one", "native-one")):
        env = {**os.environ, "ACC_TRACKER_STATE_DIR": str(tmp_path), "ACC_VIBE_SESSION_ID": identifier}
        payload = json.dumps({"hook_event_name": "session_start", "session_id": native, "parent_session_id": None})
        result = subprocess.run([str(tool_path("acc-vibe-hook"))], input=payload, env=env, text=True, capture_output=True)
        assert result.returncode == 0, result.stderr
    assert tracker_sessions.get_session("one", root=tmp_path)["runtime_session_id"] == "native-one"
    assert tracker_sessions.get_session("two", root=tmp_path)["runtime_session_id"] == "native-two"
    print(None)


def test_vibe_wrapped_launch_assigns_identity_before_session_start(monkeypatch, tmp_path):
    """Propagate each ACC session ID into the corresponding Vibe process.

    Parameters: monkeypatch - isolated tmux stubs; tmp_path - isolated session registry.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import sys
    sys.path.insert(0, str(ROOT / "scripts"))
    import tracker_sessions
    live = set()
    commands = []
    monkeypatch.setattr(tracker_sessions.shutil, "which", lambda name: "/usr/bin/tmux")
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda name: name in live)
    monkeypatch.setattr(tracker_sessions, "create_tmux_agent_session", lambda name, path, argv: live.add(name) or commands.append(argv) or 0)
    monkeypatch.setattr(tracker_sessions, "spawn_detached_runtime_session_id_capture", lambda **kwargs: None)
    monkeypatch.setattr(tracker_sessions, "apply_session_window_title", lambda *args: None)
    monkeypatch.setattr(tracker_sessions, "should_attach_in_new_terminal", lambda **kwargs: True)
    monkeypatch.setattr(tracker_sessions, "attach_session_in_new_terminal", lambda *args, **kwargs: 0)
    monkeypatch.setattr(tracker_sessions, "close_launching_kitty_window", lambda: None)
    for prompt in ("first", "second"):
        assert tracker_sessions.wrap_launch_in_tmux(kind="vibe", project_path="/repo", project_name="repo", env={},
            command=["vibe-acc", "--yolo", prompt], summary=prompt, tracker_executable="/bin/acc", root=tmp_path) == 0
    rows = tracker_sessions.list_sessions(root=tmp_path)
    assert len(rows) == 2
    assert all(row["launch_env"]["ACC_VIBE_SESSION_ID"] == row["id"] for row in rows)
    assert len({row["id"] for row in rows}) == 2
    assert all("ACC_VIBE_SESSION_ID" in " ".join(command) for command in commands)
    print(None)


def test_vibe_skill_selector_installs_and_reports_publicly(tmp_path):
    """Enable a catalog skill for Vibe and verify its native files and status.

    Parameters: tmp_path - isolated user home and tracker settings.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    home = tmp_path / "home"
    home.mkdir()
    prompts = tmp_path / "programming-prompts"
    source = prompts / "programming_prompt_rewritten_with_evals/prompts/programming-skills/testing/SKILL.md"
    source.parent.mkdir(parents=True)
    source.write_text("---\nname: testing\ndescription: test skill\n---\n# Testing\n")
    builder = prompts / "scripts/global_instructions.py"
    builder.parent.mkdir()
    builder.write_text("from collections import namedtuple\n"
        "Instruction = type('Instruction', (namedtuple('Base', 'key text source', defaults=['']),), {'markers': lambda self: ('<!-- programming-prompts:' + self.key + ':start -->', '<!-- programming-prompts:' + self.key + ':end -->')})\n"
        "policy_section = lambda instruction: instruction.text.strip()\n"
        "write_instructions = lambda path, instructions, **kwargs: (path.parent.mkdir(parents=True, exist_ok=True), path.write_text(''.join(i.markers()[0] + '\\n' + policy_section(i) + '\\n' + i.markers()[1] + '\\n' for i in instructions)), True)[-1]\n")
    env = {**os.environ, "HOME": str(home), "ACC_TRACKER_STATE_DIR": str(home / "state"),
           "PROGRAMMING_PROMPTS_DIR": str(prompts), "PYTHONPATH": str(ROOT / "scripts")}
    env.pop("VIBE_HOME", None)
    env.pop("CLAUDE_CONFIG_DIR", None)
    env.pop("GROK_HOME", None)
    tracker = str(ROOT / "scripts/codex-agent-tracker")
    enabled = subprocess.run(["python3", tracker, "pp", "enable", "-v2", "-va", "--skill", "v2:testing"], env=env, text=True, capture_output=True)
    assert enabled.returncode == 0, enabled.stderr
    assert (home / ".vibe/skills/testing/SKILL.md").is_file()
    assert "v2:testing" in (home / ".vibe/AGENTS.md").read_text()
    checked = subprocess.run(["python3", tracker, "pp", "status", "-va", "--skill", "v2:testing", "--check"], env=env, text=True, capture_output=True)
    assert checked.returncode == 0, checked.stderr
    assert "v2:testing in-use harnesses=va" in checked.stdout
    assert not (home / ".codex/AGENTS.md").exists()
    print(None)


def test_vibe_restore_accepts_only_captured_session_identity():
    """Restore the recorded native ID without substituting a different session.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    import importlib.util
    from importlib.machinery import SourceFileLoader
    import sys
    sys.path.insert(0, str(ROOT / "scripts"))
    spec = importlib.util.spec_from_loader("vibe_restore_test", SourceFileLoader("vibe_restore_test", str(ROOT / "scripts/codex-agent-tracker")))
    tracker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tracker)
    entry = {"kind": "vibe", "runtime_session_id": "native-one", "launch_env": {}}
    assert tracker.runtime_session_id_exists(entry, "native-one")
    assert not tracker.runtime_session_id_exists(entry, "native-two")
    print(None)


def test_vibe_supergoal_uses_shared_optional_repository_parser():
    """Treat bare -sg as the shared default rather than requiring a repository.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    import importlib.util
    from importlib.machinery import SourceFileLoader
    import sys
    sys.path.insert(0, str(ROOT / "scripts"))
    spec = importlib.util.spec_from_loader("vibe_supergoal_test", SourceFileLoader("vibe_supergoal_test", str(ROOT / "scripts/codex-agent-tracker")))
    tracker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tracker)
    args = tracker.parse_args(["va", "-sg"])
    assert args.supergoal_repo == tracker.SUPERGOAL_DEFAULT_PROMPT_TOKEN
    print(None)


def test_installed_vibe_emits_matching_session_hook(tmp_path):
    """Exercise the real Vibe hook using an isolated home and blocked proxy.

    Parameters: tmp_path - isolated Vibe home, ACC registry and export.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    import json
    import shutil
    import sys
    import pytest
    sys.path.insert(0, str(ROOT / "scripts"))
    import tracker_sessions
    vibe = shutil.which("vibe")
    if not vibe:
        pytest.skip("native Vibe is not installed")
    home = tmp_path / "home"
    project = tmp_path / "project"
    binary = home / ".local/bin"
    binary.mkdir(parents=True)
    project.mkdir()
    hook = binary / "acc-vibe-hook"
    shutil.copy2(tool_path("acc-vibe-hook"), hook)
    hook.chmod(0o755)
    dispatcher = binary / "codex-agent-tracker"
    dispatcher.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$HOME/calls"\n')
    dispatcher.chmod(0o755)
    state = tmp_path / "state"
    vibe_home = home / ".vibe"
    env = {**os.environ, "HOME": str(home), "VIBE_HOME": str(vibe_home), "PYTHONPATH": str(ROOT / "scripts"),
           "ACC_TRACKER_STATE_DIR": str(state), "ACC_VIBE_SESSION_ID": "real-smoke", "ACC_RUN_ID": "vibe-real-run", "MISTRAL_API_KEY": "fixture",
           "HTTPS_PROXY": "http://127.0.0.1:9", "HTTP_PROXY": "http://127.0.0.1:9"}
    tracker_sessions.record_session(kind="vibe", project_path=str(project), project_name="test", summary="test",
                                    tmux_name="acc-vibe-real-smoke", session_id="real-smoke", root=state)
    configured = subprocess.run([str(hook), "--install", str(vibe_home)], env=env, text=True, capture_output=True)
    assert configured.returncode == 0, configured.stderr
    export = tmp_path / "export"
    result = subprocess.run([vibe, "--workdir", str(project), "--trust", "--time-limit", "10", "--output-dir", str(export),
                             "-p", "test"], env=env, text=True, capture_output=True, timeout=35)
    assert result.returncode == 3, (result.returncode, result.stderr)
    metadata = json.loads((export / "export.json").read_text())
    row = tracker_sessions.get_session("real-smoke", root=state)
    assert metadata["session_id"] and row["runtime_session_id"] == metadata["session_id"]
    assert "turn-start --token vibe-real-run" in (home / "calls").read_text()
    print(None)


def test_vibe_turn_hooks_forward_root_events_and_ignore_subagents(tmp_path):
    """Forward Vibe's root turn start and finish to ACC without stdout protocol noise.

    Parameters: tmp_path - isolated Vibe home and fake dispatcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    import json
    import tomllib
    home = tmp_path / "home"
    binary = home / ".local/bin"
    binary.mkdir(parents=True)
    dispatcher = binary / "codex-agent-tracker"
    dispatcher.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$HOME/calls"\n')
    dispatcher.chmod(0o755)
    env = {**os.environ, "HOME": str(home), "ACC_RUN_ID": "vibe-run-1"}
    hook = str(tool_path("acc-vibe-hook"))
    installed = subprocess.run([hook, "--install", str(home / ".vibe")], env=env, capture_output=True, text=True)
    assert installed.returncode == 0, installed.stderr
    hooks = tomllib.loads((home / ".vibe/hooks.toml").read_text())["hooks"]
    assert {h["type"] for h in hooks} >= {"session_start", "pre_agent", "post_agent"}
    for event in (
        {"hook_event_name": "pre_agent", "session_id": "session", "parent_session_id": None, "turn_id": "turn-1", "prompt": "repair tests"},
        {"hook_event_name": "pre_agent", "session_id": "child", "parent_session_id": "session", "turn_id": "child-1", "prompt": "ignore"},
        {"hook_event_name": "post_agent", "session_id": "session", "parent_session_id": None},
    ):
        result = subprocess.run([hook], input=json.dumps(event), env=env, capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
        assert not result.stdout
    assert (home / "calls").read_text().splitlines() == [
        "turn-start --token vibe-run-1 --turn-id turn-1 --prompt repair tests",
        "turn-complete --token vibe-run-1 --status 0",
    ]
    print(None)


@pytest.mark.parametrize("token", ["claude-1-2", "codex-1-2", "opencode-1-2", "vibe", ""])
def test_nested_vibe_leaves_the_outer_agent_turn_alone(tmp_path, token):
    """Ignore turn events when the inherited run belongs to another harness.

    Parameters: tmp_path - isolated home and fake dispatcher; token - inherited run token.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} token={token!r}")
    import json
    home = tmp_path / "home"
    binary = home / ".local/bin"
    binary.mkdir(parents=True)
    dispatcher = binary / "codex-agent-tracker"
    dispatcher.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$HOME/calls"\n')
    dispatcher.chmod(0o755)
    journal = home / ".vibe/logs/session/unified/session/journal"
    journal.mkdir(parents=True)
    (journal / "0000000000000001.jsonl").write_text(json.dumps({"type": "projection_delta", "payload": {
        "delta": [{"state": {"latestTurn": {"id": "turn-1", "sessionId": "session", "status": "failed"}}}]}}) + "\n")
    env = {**os.environ, "HOME": str(home), "ACC_RUN_ID": token}
    for event in (
        {"hook_event_name": "pre_agent", "turn_id": "turn-1", "prompt": "What is 17x23?"},
        {"hook_event_name": "post_agent", "turn_id": "turn-1"},
        {"hook_event_name": "notification", "notification_type": "turn_failed", "transcript_path": str(journal.parent)},
    ):
        payload = {"session_id": "session", "parent_session_id": None, **event}
        result = subprocess.run([str(tool_path("acc-vibe-hook"))], input=json.dumps(payload),
                                env=env, capture_output=True, text=True)
        assert result.returncode == 0, (event, result.stderr)
        assert not (home / "calls").exists(), (event, token)
    print(None)


def test_vibe_hook_upgrades_existing_session_hook_without_duplication(tmp_path):
    """Add missing lifecycle hooks to an existing ACC session hook safely.

    Parameters: tmp_path - existing Vibe configuration directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    import tomllib
    hooks = tmp_path / "hooks.toml"
    original = '[[hooks]]\nname = "acc-session-id"\ntype = "session_start"\ncommand = \'"$HOME/.local/bin/acc-vibe-hook" >/dev/null 2>&1\'\n'
    hooks.write_text(original)
    for _ in range(2):
        result = subprocess.run([str(tool_path("acc-vibe-hook")), "--install", str(tmp_path)], capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
    entries = tomllib.loads(hooks.read_text())["hooks"]
    assert hooks.read_text().startswith(original)
    assert [(item["name"], item.get("match")) for item in entries] == [
        ("acc-session-id", None), ("acc-turn-start", "main"),
        ("acc-turn-complete", "main"), ("acc-turn-failed", "turn_failed"),
        ("acc-workflow-startup", "main"), ("acc-workflow-checkpoint", None),
    ]
    print(None)


def test_vibe_failed_turn_uses_current_journal_identity(tmp_path):
    """Finish only a currently failed native turn with its verified identity.

    Parameters: tmp_path - isolated Vibe journal and fake ACC dispatcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    import json
    home = tmp_path / "home"
    binary = home / ".local/bin"
    binary.mkdir(parents=True)
    dispatcher = binary / "codex-agent-tracker"
    dispatcher.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$HOME/calls"\n')
    dispatcher.chmod(0o755)
    journal = home / ".vibe/logs/session/unified/session-a/journal"
    journal.mkdir(parents=True)
    stream = journal / "0000000000000001.jsonl"
    event = {"hook_event_name": "notification", "notification_type": "turn_failed", "session_id": "session-a", "parent_session_id": None, "transcript_path": str(journal.parent)}
    env = {**os.environ, "HOME": str(home), "ACC_RUN_ID": "vibe-run-a"}
    hook = str(tool_path("acc-vibe-hook"))
    for status, session, expected in (("failed", "session-a", True), ("in_progress", "session-a", False), ("failed", "session-b", False)):
        state = {"type": "projection_delta", "payload": {"delta": [{"state": {"latestTurn": {"id": "turn-a", "sessionId": session, "status": status}}}]}}
        stream.write_text(json.dumps(state) + "\n")
        calls = home / "calls"
        calls.unlink(missing_ok=True)
        result = subprocess.run([hook], input=json.dumps(event), env=env, capture_output=True, text=True)
        assert result.returncode == 0, (status, session, result.stderr)
        if expected:
            assert calls.read_text().strip() == "turn-complete --token vibe-run-a --turn-id turn-a --status 1"
        else:
            assert not calls.exists(), (status, session)
    old = {"type": "projection_delta", "payload": {"delta": [{"state": {"latestTurn": {"id": "old", "sessionId": "session-a", "status": "failed"}}}]}}
    new = {"type": "projection_delta", "payload": {"delta": [{"state": {"latestTurn": {"id": "new", "sessionId": "session-a", "status": "in_progress"}}}]}}
    stream.write_text(json.dumps(old) + "\n" + json.dumps(new) + "\n")
    result = subprocess.run([hook], input=json.dumps(event), env=env, capture_output=True, text=True)
    assert result.returncode == 0 and not (home / "calls").exists()
    print(None)


def test_installed_vibe_failed_turn_forwards_journal_id(tmp_path):
    """Forward a real local-provider failure with Vibe's current turn ID.

    Parameters: tmp_path - isolated Vibe home and local failing HTTP server.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    import shutil
    import socket
    import sys
    import pytest
    vibe = shutil.which("vibe")
    if not vibe:
        pytest.skip("native Vibe is not installed")
    home = tmp_path / "home"
    project = tmp_path / "project"
    binary = home / ".local/bin"
    binary.mkdir(parents=True)
    project.mkdir()
    hook = binary / "acc-vibe-hook"
    shutil.copy2(tool_path("acc-vibe-hook"), hook)
    hook.chmod(0o755)
    dispatcher = binary / "codex-agent-tracker"
    dispatcher.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$HOME/calls"\n')
    dispatcher.chmod(0o755)
    vibe_home = home / ".vibe"
    vibe_home.mkdir()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    (vibe_home / "config.toml").write_text(f'[[providers]]\nname="mistral"\napi_base="http://127.0.0.1:{port}/v1"\napi_key_env_var="MISTRAL_API_KEY"\nbackend="mistral"\n')
    env = {**os.environ, "HOME": str(home), "VIBE_HOME": str(vibe_home), "PYTHONPATH": str(ROOT / "scripts"),
           "ACC_TRACKER_STATE_DIR": str(tmp_path / "state"), "ACC_RUN_ID": "vibe-failure-run", "MISTRAL_API_KEY": "fixture",
           "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost"}
    configured = subprocess.run([str(hook), "--install", str(vibe_home)], env=env, text=True, capture_output=True)
    assert configured.returncode == 0, configured.stderr
    server = subprocess.Popen([sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1", "--directory", str(tmp_path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        result = subprocess.run([vibe, "--workdir", str(project), "--trust", "--time-limit", "15", "-p", "test"], env=env, text=True, capture_output=True, timeout=35)
        assert result.returncode == 2, (result.returncode, result.stderr)
        calls = (home / "calls").read_text().splitlines()
        starts = [line for line in calls if line.startswith("turn-start ")]
        failures = [line for line in calls if line.startswith("turn-complete ")]
        assert len(starts) == len(failures) == 1, calls
        turn_id = starts[0].split("--turn-id ", 1)[1].split(" ", 1)[0]
        assert failures[0] == f"turn-complete --token vibe-failure-run --turn-id {turn_id} --status 1"
    finally:
        server.terminate()
        server.wait(timeout=5)
    print(None)


@pytest.mark.parametrize("preexisting_vibe_choice", [False, True])
def test_installer_migrates_existing_codex_skills_once(tmp_path, preexisting_vibe_choice):
    """Initialize Vibe from existing Codex choices without undoing later changes.

    Parameters: tmp_path - isolated home and settings; preexisting_vibe_choice - whether Vibe already has a disabled selection.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} preexisting_vibe_choice={preexisting_vibe_choice}")
    home = tmp_path / "home"
    command = home / ".local/bin/acc"
    command.parent.mkdir(parents=True)
    command.write_text(f'#!/bin/sh\nexec python3 "{ROOT}/scripts/codex-agent-tracker" "$@"\n')
    command.chmod(0o755)
    prompts = tmp_path / "prompts"
    source = prompts / "programming_prompt_rewritten_with_evals/prompts/programming-skills/testing/SKILL.md"
    source.parent.mkdir(parents=True)
    source.write_text("---\nname: testing\ndescription: test skill\n---\n# Testing\n")
    builder = prompts / "scripts/global_instructions.py"
    builder.parent.mkdir()
    builder.write_text("from collections import namedtuple\n"
        "Instruction = type('Instruction', (namedtuple('Base', 'key text source', defaults=['']),), {'markers': lambda self: ('<!-- programming-prompts:' + self.key + ':start -->', '<!-- programming-prompts:' + self.key + ':end -->')})\n"
        "policy_section = lambda instruction: instruction.text.strip()\n"
        "ensure_codex_instruction_budget = lambda *args: None\n"
        "write_instructions = lambda path, instructions, **kwargs: (path.parent.mkdir(parents=True, exist_ok=True), path.write_text(''.join(i.markers()[0] + '\\n' + policy_section(i) + '\\n' + i.markers()[1] + '\\n' for i in instructions)), True)[-1]\n")
    env = {**os.environ, "HOME": str(home), "PYTHONPATH": str(ROOT / "scripts"),
           "PROGRAMMING_PROMPTS_DIR": str(prompts)}
    env.pop("VIBE_HOME", None)
    env.pop("CODEX_HOME", None)
    env.pop("CLAUDE_CONFIG_DIR", None)
    env.pop("GROK_HOME", None)
    env.pop("ACC_TRACKER_STATE_DIR", None)
    select = subprocess.run([str(command), "pp", "enable", "-v2", "-ca", "--skill", "v2:testing"],
                            env=env, text=True, capture_output=True)
    assert select.returncode == 0, select.stderr
    if preexisting_vibe_choice:
        disabled = subprocess.run([str(command), "pp", "disable", "-v2", "-va", "--skill", "v2:testing"],
                                  env=env, text=True, capture_output=True)
        assert disabled.returncode == 0, disabled.stderr
    script = f'''source "{ROOT}/installer/components.sh"
TARGET_HOME="{home}"
ACC_COMMAND=acc
msg() {{ :; }}
log() {{ :; }}
install_global_instruction_tool() {{ :; }}
run_as_target() {{ "$@"; }}
acc_configure_programming_prompts
'''
    run = subprocess.run(["bash", "-c", script], env=env, text=True, capture_output=True)
    assert run.returncode == 0, run.stderr
    check = subprocess.run([str(command), "pp", "status", "-va", "--skill", "v2:testing", "--check"],
                           env=env, text=True, capture_output=True)
    assert check.returncode == (1 if preexisting_vibe_choice else 0), check.stdout[-1000:] + check.stderr[-1000:]
    disable = subprocess.run([str(command), "pp", "disable", "-v2", "-va", "--skill", "v2:testing"],
                             env=env, text=True, capture_output=True)
    assert disable.returncode == 0, disable.stderr
    rerun = subprocess.run(["bash", "-c", script], env=env, text=True, capture_output=True)
    assert rerun.returncode == 0, rerun.stderr
    check = subprocess.run([str(command), "pp", "status", "-va", "--skill", "v2:testing", "--check"],
                           env=env, text=True, capture_output=True)
    assert check.returncode == 1, check.stdout + check.stderr
    print(None)


@pytest.mark.parametrize("reserved", [False, True])
def test_vibe_workflow_hook_supplies_the_missing_plan_path(tmp_path, reserved):
    """Pass selected workflow context when a root turn awaits an authored plan.

    Parameters: tmp_path - isolated Vibe home and workflow path; reserved - whether ACC opened an empty file.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} reserved={reserved}")
    import json

    home = tmp_path / "vibe"
    home.mkdir()
    instructions = home / "AGENTS.md"
    plan = tmp_path / "session-plan.md"
    if reserved:
        plan.touch()
    env = {**os.environ, "VIBE_HOME": str(home), "ACC_WORKFLOW_FILE": str(plan)}
    executable = str(tool_path("acc-vibe-hook"))
    payload = {"hook_event_name": "pre_agent", "session_id": "root", "prompt": "Investigate the fixture"}
    managed = (
        "<!-- programming-prompts:vibe-workflow-startup:start -->\n"
        "## Policy: vibe-workflow-startup\n\n"
        "Read `ACC_WORKFLOW_FILE` before detailed investigation.\n"
        "<!-- programming-prompts:vibe-workflow-startup:end -->\n"
    )
    instructions.write_text(managed, encoding="utf-8")
    result = subprocess.run(
        [executable, "--workflow-context"],
        input=json.dumps(payload), env=env, capture_output=True, text=True, check=True,
    )
    context = json.loads(result.stdout)["hook_specific_output"]
    assert "prompt" not in context
    assert str(plan) in context["additional_context"]
    assert "before detailed investigation" in context["additional_context"]
    assert plan.exists() == reserved
    if reserved:
        assert plan.read_bytes() == b""

    for case in ("child", "present", "unselected", "unassigned"):
        event = {**payload, "parent_session_id": "root"} if case == "child" else payload
        if case == "present":
            plan.write_text("# Workflow\n", encoding="utf-8")
        if case == "unselected":
            plan.unlink()
            instructions.write_text("Personal instructions\n", encoding="utf-8")
        if case == "unassigned":
            instructions.write_text(managed, encoding="utf-8")
            env["ACC_WORKFLOW_FILE"] = ""
        result = subprocess.run(
            [executable, "--workflow-context"],
            input=json.dumps(event), env=env, capture_output=True, text=True, check=True,
        )
        assert result.stdout == "", case
    print(None)


@pytest.mark.parametrize("opening", ["retry", "cancel", "startup", "resume", "native-picker", "missing"])
def test_open_vibe_transfer_from_session_picker(tmp_path, monkeypatch, opening):
    """Retry a saved transfer and keep unstarted bookmarks quiet during login.

    Parameters: tmp_path - isolated ACC state and project; monkeypatch - desktop
        and tmux subprocess replacements; opening - picker action or startup mode.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} opening={opening}")
    import json
    from test_agent_sessions import load_tracker_module
    import tracker_sessions

    tracker = load_tracker_module()
    monkeypatch.setattr(tracker_sessions, "state_dir", lambda: tmp_path)
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda name: False)
    monkeypatch.setattr(tracker_sessions, "ensure_gui_session_env", lambda: None)
    monkeypatch.setattr(tracker_sessions, "gui_overlay_available", lambda: True)
    restore_errors = []
    monkeypatch.setattr(tracker_sessions, "zenity_error", restore_errors.append)
    monkeypatch.setattr(tracker_sessions, "spawn_detached_title_reassert", lambda *args: None)
    monkeypatch.setattr(tracker_sessions, "spawn_terminal_with_command", lambda *args, **kwargs: 0)
    monkeypatch.delenv("KBW_STARTUP_RESTORE", raising=False)
    if opening == "startup":
        monkeypatch.setenv("KBW_STARTUP_RESTORE", "1")
    confirmations = []
    launches = []
    run = subprocess.run
    monkeypatch.setattr(tracker_sessions.subprocess, "run", lambda argv, **kwargs: (
        (confirmations.append(argv) or subprocess.CompletedProcess(argv, int(opening != "retry")))
        if argv[:2] == ["zenity", "--question"] else run(argv, **kwargs)
    ))
    monkeypatch.setattr(tracker_sessions, "create_tmux_agent_session", lambda *args: launches.append(args) or 0)

    prompt = "Continue the transferred task.\n\nChat transcript file: saved-history.md"
    saved_command = ["/installed/vibe-acc", "--yolo", prompt]
    launch_env = {"ACC_VIBE_SESSION_ID": "transfer"}
    if opening != "native-picker":
        launch_env["ACC_TRANSFER_SOURCE_TMUX"] = "acc-codex-source"
    tracker_sessions.record_session(
        kind="vibe", project_path=str(tmp_path), project_name="Project",
        summary="Transferred task", tmux_name="acc-vibe-transfer", session_id="transfer",
        launch_command=saved_command, copy_prompt=prompt,
        launch_env=launch_env,
        runtime_session_id="native-id" if opening == "resume" else "",
        root=tmp_path,
    )

    if opening == "missing":
        assert tracker._attach_session_in_new_terminal_with_restore("missing") == 1
        assert restore_errors == ["Could not restore session 'missing'."]
        assert confirmations == launches == []
        print(None)
        return
    result = tracker._attach_session_in_new_terminal_with_restore("transfer")
    assert result == (1 if opening in {"cancel", "startup"} else 0)
    if opening in {"retry", "resume", "native-picker"}:
        [(tmux_name, project_path, argv)] = launches
        assert (tmux_name, project_path) == ("acc-vibe-transfer", str(tmp_path))
        env_index = argv.index("--env-json") + 1
        assert json.loads(argv[env_index])["ACC_VIBE_SESSION_ID"] == (
            "" if opening == "native-picker" else "transfer"
        )
        expected = {
            "retry": saved_command,
            "resume": [*saved_command[:2], "--resume", "native-id"],
            "native-picker": [*saved_command[:2], "--resume"],
        }
        assert argv[env_index + 1:] == expected[opening]
    else:
        assert launches == []
    assert len(confirmations) == int(opening in {"retry", "cancel"})
    if confirmations:
        assert confirmations[0][:2] == ["zenity", "--question"]
    if opening == "startup":
        assert restore_errors == []
    assert tracker_sessions.get_session("transfer", root=tmp_path)["launch_command"] == saved_command
    print(None)
