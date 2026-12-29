"""test_standalone_install checks: components scenarios (split from tests/test_standalone_install.py)."""

from __future__ import annotations
import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from test_standalone_install_common import (
    installed_tracker_modules,
    ROOT_DIR,
    _CORE_PROBE,
    _TRACKER_UNINSTALL_PROBE,
    _extract_bash_function,
    _local_imports,
    _python_modules_installed_by_tracker_config,
    _run_core_probe,
    _sibling_checkout,
)


def test_configure_installs_programming_prompt_module():
    """configure_codex_agent_tracker should install the lifecycle helper."""
    source = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")
    assert "programming_prompts.py" in installed_tracker_modules()
    assert "agent_command_center_activation.py" in source
    assert "acc_logging_utils.py" in installed_tracker_modules()
    assert "install -D -m 0644" in source


def test_configure_installs_claude_auth_token_helper():
    """The private Claude token helper is part of every ACC installation."""
    tracker_source = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")
    standalone_source = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(encoding="utf-8")
    helper = ROOT_DIR / "scripts" / "claude-auth-token"

    assert "claude-auth-token" in tracker_source
    assert "claude-auth-token" in standalone_source
    assert helper.is_file()
    helper_source = helper.read_text(encoding="utf-8")
    assert "chmod 600" in helper_source
    assert "read -r -s token" in helper_source


def test_tracker_env_file_writes_are_chmod_600() -> None:
    """Env-file writes via tee in lib/ must be followed by chmod 600 (owner-only)."""
    tracker = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")
    sessions = (ROOT_DIR / "lib" / "agent_sessions.sh").read_text(encoding="utf-8")
    assert 'tee "$env_file"' in tracker
    assert 'chmod 600 "$env_file"' in tracker
    assert 'tee -a "$env_file"' in sessions or 'tee "$env_file"' in sessions
    assert 'chmod 600 "$env_file"' in sessions


def test_configure_installs_tracker_project_context_module():
    """configure_codex_agent_tracker should install tracker project helpers."""
    assert {"tracker_project_context.py"} <= installed_tracker_modules()


def test_prompt_history_reader_is_copied_by_both_install_paths():
    """Installed dispatchers need the provider transcript reader beside them.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    assert {
        "session_prompt_history.py", "session_prompt_images.py", "session_prompt_image_files.py",
        "session_prompt_antigravity.py", "session_prompt_opencode.py",
        "session_prompt_text.py",
    } <= installed_tracker_modules()
    for path in ("lib/codex_agent_tracker.sh", "scripts/install_standalone.sh"):
        assert "  install_tracker_modules " in (ROOT_DIR / path).read_text(encoding="utf-8"), path
    print(None)


def test_configure_installs_acc_project_environment_helper():
    """Fresh ACC shells should receive the current-project environment helper."""
    source = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")

    assert "acc_project_env.sh" in source
    assert 'export ACC_PROJECT_ENV_HELPER=' in source
    assert 'export ACC_PROJECT_SHORTCUTS_FILE=' in source
    assert "acc_update_project_env" in source
    assert "acc_install_project_env_prompt_hook" in source


def test_configure_installs_workspace_monitor_runtime_dependencies():
    """Fresh installs must provide the X11 and D-Bus monitor routing tools.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    source = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")

    assert (
        "apt_install tmux \\\n"
        "    ffmpeg xdotool libglib2.0-bin libxinerama1 xclip libnotify-bin "
        "wl-clipboard zenity" in source
    )
    print(None)


def test_configure_installs_tracker_phrase_automation_module():
    """configure_codex_agent_tracker should install phrase_automation helpers."""
    assert {"tracker_phrase_automation.py"} <= installed_tracker_modules()


def test_configure_installs_agent_note_tags_module():
    """The tags titlebar box module is copied beside the outline helper."""
    assert {"agent_note_tags.py"} <= installed_tracker_modules()


def test_configure_no_longer_installs_summarizer_modules():
    """The OpenRouter summarizer moved to linux_kitty_terminal_description.

    The tracker now consumes it through the ``kitty-terminal-description`` CLI,
    so its installer must not copy a local summarizer/cache module any more.
    """
    source = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")

    assert "openrouter_summary_cache.py" not in source
    assert "openrouter_summarizer.py" not in source


def test_tracker_installs_all_project_local_python_imports():
    """Installed tracker modules should include their project-local imports."""
    scripts_dir = ROOT_DIR / "scripts"
    source = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")
    installed_modules = _python_modules_installed_by_tracker_config(source)
    local_modules = {path.stem for path in scripts_dir.glob("*.py")}

    checked_modules = installed_modules | {"codex-agent-tracker"}
    missing: dict[str, list[str]] = {}
    for module in sorted(checked_modules):
        path = scripts_dir / module if module == "codex-agent-tracker" else scripts_dir / f"{module}.py"
        for dependency in _local_imports(path, local_modules):
            if dependency not in installed_modules:
                missing.setdefault(module, []).append(dependency)

    assert missing == {}


def test_configure_links_standalone_kitty_title_repository():
    """ACC should integrate with linux_kitty_terminal_description when present."""
    source = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")
    readme = (ROOT_DIR / "README.md").read_text(encoding="utf-8")

    assert "install_kitty_terminal_description_integration" in source
    assert "linux_kitty_terminal_description" in source
    # ACC hands its source .env to the Kitty installer, which owns extracting
    # OPENROUTER_API_KEY into its own env file.
    assert "KITTY_TERMINAL_DESCRIPTION_SOURCE_ENV" in source
    assert "linux_kitty_terminal_description" in readme
    # The Kitty installer is component-aware; delegate with --default so it never
    # drops into its interactive submenu on the inherited TTY and hangs the run.
    assert 'bash "$repo_dir/install.sh" --default' in source
    # It resolves its target user from SUDO_USER, so it must inherit the master's
    # sudo (plain bash). run_as_target's `sudo -u` would reset SUDO_USER to root
    # and install into /root.
    assert 'run_as_target env KITTY_TERMINAL_DESCRIPTION_SOURCE_ENV' not in source
    assert 'run_as_target bash "$repo_dir/install.sh"' not in source
    # The key file is resolved through the primary checkout so an installer run
    # from a task worktree never hands over a path that disappears with it.
    assert "acc_project_env_file" in source


def test_configure_does_not_install_agents_merge_automation():
    """Installer output must not reference the removed AGENTS.md merge script."""
    source = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")

    assert "activate_agent_instructions.sh" not in source
    assert "ACC_ACTIVATION_SCRIPT" not in source


def test_configure_does_not_install_bundled_skills():
    """Skill installation belongs to linux_codex_claude_code_setup."""
    source = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")

    assert "install_agent_command_center_skills" not in source
    assert "$TARGET_HOME/programming_prompts/skills/commit/SKILL.md" not in source


def test_workflow_overlay_reader_is_installed_with_the_outline_helper():
    """The installed outline module comes with the plan reader."""
    assert {"agent_workflow_status.py", "kitty_outline.py"} <= installed_tracker_modules()


def test_all_isolated_harnesses_leave_prompt_lifecycle_to_acc_pp():
    """Provider refreshes must not silently re-enable programming prompts."""
    for name in ("openrouter_codex.sh", "nvidia_codex.sh"):
        source = (ROOT_DIR / "lib" / name).read_text(encoding="utf-8")
        assert "install_programming_plugins_into_codex_home" not in source


def test_agent_sessions_is_default_on_component():
    """Agent tmux sessions are a default-on, toggleable installer component."""
    components = (ROOT_DIR / "installer" / "components.sh").read_text(encoding="utf-8")
    entry = next(
        line for line in components.splitlines() if line.strip().startswith('"agent_sessions|')
    )
    fields = entry.strip().strip('"').split("|")
    assert fields[0] == "agent_sessions"
    assert fields[2] == "on"
    assert fields[3] == "configure_agent_sessions"

    source = (ROOT_DIR / "lib" / "agent_sessions.sh").read_text(encoding="utf-8")
    assert "configure_agent_sessions()" in source
    assert "<Super>s" in source
    assert "tracker_sessions.py" in source
    assert "acc-agent-sessions-restore.service" in source
    assert "ACC_SESSIONS_RESTORE_ON_BOOT" in source


def test_kitty_titles_is_selectable_default_on_component():
    """Kitty prompt-title summarization is its own toggleable, default-on module.

    It is extracted out of the core agent_tracker component so users can opt out
    while keeping a fully working tracker (raw-prompt titles). It clones the
    linked repo on demand, like the TTS and LM Studio components.
    """
    components = (ROOT_DIR / "installer" / "components.sh").read_text(encoding="utf-8")
    kitty_entry = next(
        line for line in components.splitlines() if line.strip().startswith('"kitty_titles|')
    )
    fields = kitty_entry.strip().strip('"').split("|")
    assert fields[0] == "kitty_titles"
    assert fields[2] == "on"  # default-on but optional
    assert fields[3] == "configure_kitty_titles"

    source = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")
    assert "configure_kitty_titles()" in source
    # Clones the sibling repo on demand so a clean home reproduces the feature.
    assert "KITTY_TERMINAL_DESCRIPTION_REPO_URL" in source
    # The clone goes through the allowlist-gated wrapper when available.
    assert "ensure_fn=ensure_linked_repository" in source
    assert "acc_ensure_linked_repository" in source
    assert '"$ensure_fn" \\' in source
    # The core tracker must no longer hardwire the Kitty installer; it is now a
    # separate component a user can deselect. Extract the core function body
    # (between its own definition and the next function definition) and assert
    # the integration call is absent there.
    core_body = source.split("configure_codex_agent_tracker() {", 1)[1].split(
        "install_kitty_terminal_description_integration() {", 1
    )[0]
    assert 'install_kitty_terminal_description_integration "$acc_dir"' not in core_body


def test_tts_announcements_is_an_optional_acc_component():
    """Expose TTS as an optional component while preserving the opt-in default.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    command = ["bash", str(ROOT_DIR / "install.sh"), "--list-components"]
    quiet_env = {key: value for key, value in os.environ.items() if key != "MT_STACK_VERBOSE"}
    verbose_env = {**quiet_env, "MT_STACK_VERBOSE": "1"}
    quiet = subprocess.run(command, env=quiet_env, capture_output=True, text=True, check=False)
    verbose = subprocess.run(command, env=verbose_env, capture_output=True, text=True, check=False)
    assert quiet.returncode == 0, quiet.stderr
    assert verbose.returncode == 0, verbose.stderr
    assert quiet.stdout == verbose.stdout
    assert quiet.stderr == ""
    assert "override=" in verbose.stderr
    assert "parameters=none" in verbose.stderr
    assert "\n0\n" in verbose.stderr
    invalid_command = ["bash", str(ROOT_DIR / "install.sh"), "--select", "__mt_stack_missing_component__"]
    quiet_failure = subprocess.run(invalid_command, env=quiet_env, capture_output=True, text=True, check=False)
    verbose_failure = subprocess.run(invalid_command, env=verbose_env, capture_output=True, text=True, check=False)
    assert quiet_failure.returncode != 0
    assert verbose_failure.returncode == quiet_failure.returncode
    assert quiet_failure.stdout == verbose_failure.stdout
    assert "malformed component identifier" in quiet_failure.stderr
    assert "malformed component identifier" in verbose_failure.stderr
    entry = next(line for line in quiet.stdout.splitlines() if line.startswith("tts_announcements\t"))
    assert entry.split("\t")[2] == "off"
    print(None)


def test_shared_installer_generates_tracker_backed_helpers():
    """Shared setup should install launcher helpers through agent-command-center."""
    tracker_source = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(
        encoding="utf-8"
    )

    assert 'acc_front_ends=(ca cx cap cca cla qa ga oa na oca cr ccr clr qr gr nr ocr cra ccra clra qra gra ora nra fr acc cac ccc clac qac gac ocac oac nac)' in tracker_source
    # catN is a first-class front-end again: it switches the persisted Codex
    # login for later bare `codex` runs, so the installer must not delete it.
    assert '"ca${instance_id}" "cx${instance_id}" "cr${instance_id}" "cac${instance_id}" "cat${instance_id}"' in tracker_source
    assert 'rm -f "$bin_dir/cat${instance_id}"' not in tracker_source
    # The generated scripts must NOT freeze a default TTS speed/volume (which
    # would shadow `acc speed` / `acc volume`); they only re-export an ATTS_*
    # override when the operator explicitly set one. The tunables are owned by
    # the agent-tts engine, so the wrappers bake ATTS_ names.
    assert '"${ACC_TTS_SPEED:-1.5}"' not in tracker_source
    assert '"${ACC_TTS_VOLUME_PERCENT:-1000}"' not in tracker_source
    assert 'tts_speed_export="export ATTS_SPEED=' in tracker_source
    assert 'tts_volume_export="export ATTS_VOLUME_PERCENT=' in tracker_source
    assert '${tts_speed_export}' in tracker_source
    assert '${tts_volume_export}' in tracker_source
    # The legacy ACC_TTS_* operator override is still honored
    # as a fallback source for the baked value.
    assert "ACC_TTS_SPEED" in tracker_source
    assert "ACC_TTS_VOLUME_PERCENT" in tracker_source
    # The stale legacy-default (125) handling tied to the tracker state dir is
    # gone — the engine owns volume resolution now.
    assert "125" not in tracker_source
    assert "unset ACC_TTS_VOLUME_PERCENT" not in tracker_source
    assert 'ACC_RUNTIME_ENV_FILE="${config_dir}/env"' in tracker_source
    assert '. "\\$ACC_RUNTIME_ENV_FILE" >/dev/null || true' in tracker_source
    assert "codex-agents-speed() {" in tracker_source
    assert "codex-agents-volume() {" in tracker_source
    assert "ca|cx|cap|cca|cla|qa|ga|oa|na|oca)" in tracker_source
    assert "cr|ccr|nr|ocr)" in tracker_source
    assert "cr|ccr|gr)" not in tracker_source
    assert 'exec "$command_center_script" "\\$cmd" "\\$@"' in tracker_source


def test_standalone_installer_registers_git_identity_component():
    """ACC should source the git identity lib and offer it as a component."""
    source = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(encoding="utf-8")
    components = (ROOT_DIR / "installer" / "components.sh").read_text(encoding="utf-8")
    lib = (ROOT_DIR / "lib" / "git_identity.sh").read_text(encoding="utf-8")
    readme = (ROOT_DIR / "docs" / "installation.md").read_text(encoding="utf-8")

    assert 'source "$SCRIPT_DIR/lib/git_identity.sh"' in source
    assert "git_identity|" in components
    assert "configure_git_identity" in components
    assert "configure_git_identity()" in lib
    # Identity must come only from the public global git config, never auth creds.
    assert "git config --global --get user.name" in lib
    assert "core.hooksPath" in lib
    assert "| `git_identity` |" in readme


def test_pxpipe_proxy_is_optional_tweaks_component_with_package_detection():
    """pxpipe should be optional, grouped under Tweaks, and detect Node installs."""
    installer = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(
        encoding="utf-8"
    )
    components = (ROOT_DIR / "installer" / "components.sh").read_text(
        encoding="utf-8"
    )
    pxpipe_lib = (ROOT_DIR / "lib" / "pxpipe_proxy.sh").read_text(encoding="utf-8")
    helper = (ROOT_DIR / "scripts" / "acc-pxpipe-proxy").read_text(encoding="utf-8")
    readme = (ROOT_DIR / "docs" / "installation.md").read_text(encoding="utf-8")

    entry = next(
        line for line in components.splitlines() if line.strip().startswith('"pxpipe_proxy|')
    )
    fields = entry.strip().strip('"').split("|")
    assert fields[0] == "pxpipe_proxy"
    assert fields[2] == "off"
    assert fields[3] == "install_pxpipe_proxy"
    assert fields[4] == "detect_pxpipe_proxy"
    assert fields[6] == "Tweaks"
    assert fields[7] == "agent_tracker"
    assert "Fable 5" in fields[1]
    assert 'source "$SCRIPT_DIR/lib/pxpipe_proxy.sh"' in installer
    assert "npm install -g" in pxpipe_lib
    assert "pxpipe-proxy" in pxpipe_lib
    assert "--detect" in pxpipe_lib
    assert "node_modules/pxpipe-proxy/package.json" in helper
    assert "_npx" in helper
    assert "Fable 5" in readme


def test_pxpipe_runtime_is_installed_and_enabled_for_manual_package_activation():
    """Detected manual packages should install and boot-enable the proxy service."""
    source = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")
    pxpipe_lib = (ROOT_DIR / "lib" / "pxpipe_proxy.sh").read_text(encoding="utf-8")

    assert "configure_pxpipe_proxy_runtime" in source
    assert "acc-pxpipe-proxy" in pxpipe_lib
    assert "pxpipe-proxy.service" in pxpipe_lib
    assert 'systemctl --user enable --now "$PXPIPE_SERVICE_NAME"' in pxpipe_lib
    assert 'systemctl --user disable --now "$PXPIPE_SERVICE_NAME"' in pxpipe_lib


def test_native_tracker_upgrade_retires_only_old_modules(tmp_path):
    """Retire Python implementations superseded by the new installed library.

    Parameters: tmp_path - isolated installation directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    retired = {"cat_nested_run.py", "cat_opencode_theme.py", "task_category.py",
               "codex_account_instances.py", "codex_account_instances_login.py",
               "agent_run_start.py", "agent_status_publisher_run_record.py",
               "agent_work_history.py", "session_prompt_cache.py"}
    for name in retired | {"local-helper.py"}:
        (tmp_path / name).touch()
    installed = installed_tracker_modules(tmp_path)
    assert retired.isdisjoint(installed)
    assert {"codex_accounts.py", "local-helper.py"} <= installed
    assert installed_tracker_modules(tmp_path) == installed
    print(None)
