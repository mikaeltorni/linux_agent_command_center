"""test_standalone_install checks: refresh scenarios (split from tests/test_standalone_install.py)."""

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


def test_standalone_installer_refreshes_tracker_before_delegated_setup():
    """Verify reinstalls update tracker imports before delegated Codex setup.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    installer = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(
        encoding="utf-8"
    )
    main_index = installer.index("main() {")
    preinstall_call = installer.index("preinstall_agent_command_center_runtime", main_index)
    component_call = installer.index('_isc_apply_plan "$ISC_ARGUMENT_ORIGIN"', main_index)

    assert preinstall_call < component_call
    assert "$SCRIPT_DIR/scripts/codex-agent-tracker" in installer
    assert "acc_logging_utils.py" in installed_tracker_modules()
    print(None)


def test_standalone_installer_rebuilds_installed_generated_tracker_runtime():
    """Verify a normal reinstall refreshes generated tracker files.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    installer = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(
        encoding="utf-8"
    )
    main_index = installer.index("main() {")
    component_call = installer.index('_isc_apply_plan "$ISC_ARGUMENT_ORIGIN"', main_index)
    refresh_call = installer.index(
        "refresh_installed_agent_tracker_runtime", component_call
    )

    assert component_call < refresh_call
    assert "ACC_TRACKER_RUNTIME_CONFIGURED_THIS_RUN=1" in (
        ROOT_DIR / "lib" / "codex_agent_tracker.sh"
    ).read_text(encoding="utf-8")
    print(None)


def test_standalone_installer_refreshes_installed_provider_wrappers():
    """Verify reinstalls deploy wrapper-template changes with existing receipts.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    installer = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(
        encoding="utf-8"
    )
    main_index = installer.index("main() {")
    component_call = installer.index('_isc_apply_plan "$ISC_ARGUMENT_ORIGIN"', main_index)
    wrapper_refresh = installer.index(
        "refresh_installed_agent_wrappers", component_call
    )

    assert component_call < wrapper_refresh
    print(None)


def test_wrapper_refresh_rebuilds_present_launchers_without_resurrecting_removed_ones(
    tmp_path,
):
    """Post-selection reconciliation updates only wrappers still installed."""
    installer = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(
        encoding="utf-8"
    )
    func = _extract_bash_function(installer, "refresh_installed_agent_wrappers")
    bin_dir = tmp_path / ".local/bin"
    bin_dir.mkdir(parents=True)
    for name in ("codex", "qwen-local", "nvidia"):
        path = bin_dir / name
        path.write_text("installed\n", encoding="utf-8")
        path.chmod(0o755)
    script = f"""
set -euo pipefail
TARGET_HOME="{tmp_path}"
QWEN_CODEX_LAUNCHER_COMMAND=qwen-local
OPENROUTER_CODEX_LAUNCHER_COMMAND=openrouter
NVIDIA_CODEX_LAUNCHER_COMMAND=nvidia
msg() {{ :; }}
detect_codex_wrapper() {{ [ -x "$TARGET_HOME/.local/bin/codex" ]; }}
detect_grok_wrapper() {{ [ -x "$TARGET_HOME/.local/bin/grok" ]; }}
install_tracking_codex_wrapper() {{ echo codex >> "$TARGET_HOME/calls"; }}
install_tracking_grok_wrapper() {{ echo grok >> "$TARGET_HOME/calls"; }}
setup_qwen_notify_hook() {{ echo qwen >> "$TARGET_HOME/calls"; }}
setup_openrouter_notify_hook() {{ echo openrouter >> "$TARGET_HOME/calls"; }}
setup_nvidia_notify_hook() {{ echo nvidia >> "$TARGET_HOME/calls"; }}
{func}
refresh_installed_agent_wrappers
"""
    subprocess.run(["bash", "-c", script], check=True)

    assert (tmp_path / "calls").read_text().splitlines() == [
        "codex",
        "qwen",
        "nvidia",
    ]


def test_generated_tracker_refresh_uses_real_install_markers(tmp_path):
    """Only an installed tracker is refreshed; leftover shared state is ignored."""
    installer = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(
        encoding="utf-8"
    )
    func = _extract_bash_function(
        installer, "refresh_installed_agent_tracker_runtime"
    )
    script = f"""
set -euo pipefail
TARGET_HOME="{tmp_path}"
ACC_TRACKER_SERVICE_NAME="codex-agent-tracker-tmux.service"
ACC_SERVICE_NAME="agent-command-center-tmux.service"
ACC_TRACKER_RUNTIME_CONFIGURED_THIS_RUN=0
msg() {{ :; }}
configure_codex_agent_tracker() {{
  echo refresh >> "$TARGET_HOME/calls"
  ACC_TRACKER_RUNTIME_CONFIGURED_THIS_RUN=1
}}
{func}
mkdir -p "$TARGET_HOME/.config/codex-agent-tracker"
touch "$TARGET_HOME/.config/codex-agent-tracker/sibling-state.json"
refresh_installed_agent_tracker_runtime
touch "$TARGET_HOME/.config/codex-agent-tracker/env"
refresh_installed_agent_tracker_runtime
refresh_installed_agent_tracker_runtime
"""
    subprocess.run(["bash", "-c", script], check=True)

    assert (tmp_path / "calls").read_text().splitlines() == ["refresh"]


def test_programming_prompts_are_not_installed_during_standalone_preflight():
    """The explicit ``acc pp`` command, not installation, owns prompt files."""
    installer = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(
        encoding="utf-8"
    )
    codex_source = (ROOT_DIR / "lib" / "qwen_codex.sh").read_text(encoding="utf-8")
    assert "skill-general-programming-guidelines" in installer
    assert "scripts/install_programming_plugins.sh" not in installer
    assert "install_programming_plugins_into_codex_home" not in installer
    assert "install_programming_plugins_into_codex_home" not in codex_source


def test_installer_postflight_configures_baseline_programming_skills():
    """Provider refreshes establish the baseline without clearing selections."""
    components = (ROOT_DIR / "installer" / "components.sh").read_text(encoding="utf-8")

    assert "acc_configure_programming_prompts" in components
    assert '"$command_path" pp enable --both --skill "$default_skills"' in components
    assert "ACC_PP_DEFAULT_SKILLS" in components
    assert "pp disable --skill general-programming-guidelines" in components
    assert "acc_configure_programming_prompts || return 1" in components


def test_installer_baseline_includes_evaluation_verified_skills():
    """Both installer layers default to the positively evaluated real V2 policies.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    import subprocess

    expected = (
        "v2:commits,v2:worktree,v2:workflow,v2:docs,v2:testing,"
        "v2:srp,v2:commenting,v2:logging,v2:debug"
    )
    assert "logging-vague" not in expected
    assert "v2:debug_logs" not in expected
    installer = (ROOT_DIR / "scripts/install_standalone.sh").read_text()
    assignment = next(line for line in installer.splitlines()
                      if line.startswith("ACC_PP_DEFAULT_SKILLS="))
    for override in ("", "v2:workflow"):
        script = 'unset ACC_PP_DEFAULT_SKILLS\n'
        if override:
            script += f'ACC_PP_DEFAULT_SKILLS={override}\n'
        script += assignment + '\nprintf "%s" "$ACC_PP_DEFAULT_SKILLS"'
        result = subprocess.run(["bash", "-c", script], check=True,
                                capture_output=True, text=True)
        assert result.stdout == (override or expected)
    components = (ROOT_DIR / "installer/components.sh").read_text()
    assert f"ACC_PP_DEFAULT_SKILLS:-{expected}" in components
    assert "pp enable --both --skill" in components
    print(None)


def test_acc_preflight_does_not_refresh_programming_prompt_files():
    """The setup dependency remains, but prompt files stay opt-in."""
    components = (ROOT_DIR / "installer" / "components.sh").read_text(encoding="utf-8")

    assert "install_codex_claude_setup_dependency" in components
    assert "install_programming_plugins_into_codex_home" not in components


def test_qwen_refresh_does_not_reinstall_programming_skill():
    """Qwen refreshes must preserve the explicit prompt lifecycle choice."""
    source = (ROOT_DIR / "lib" / "qwen_codex.sh").read_text(encoding="utf-8")
    body = source.split("\nrefresh_qwen_notify_hook() {", 1)[1].split(
        "\n}", 1
    )[0]
    assert "QWEN_CODEX_HOME" in body


def test_acc_does_not_install_programming_prompt_skills():
    """Programming skill installation belongs to the standalone dependency."""
    source = (ROOT_DIR / "lib" / "qwen_codex.sh").read_text(encoding="utf-8")
    assert "install_shared_codex_skills" not in source
    assert "codex_shared_skill_source" not in source


def test_standalone_installer_delegates_lmstudio_serving():
    """LM Studio owns Qwen model installation, which ACC leaves optional by default.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    source = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(encoding="utf-8")
    components = (ROOT_DIR / "installer" / "components.sh").read_text(encoding="utf-8")

    assert "install_lmstudio_local_agents" in source
    assert "acc_install_lmstudio" in components
    assert "lm_studio|LM Studio local-agent serving (optional delegated install)|off|" in components
    assert "qwen3_8_27b_model|" in components
    assert "install_qwen3_8_27b_model" in components
    default_preset = json.loads(
        (ROOT_DIR / "installation_configs" / "default.json").read_text(encoding="utf-8")
    )
    assert default_preset["components"]["qwen3_8_27b_model"]["on"] == 0
    component_listing = subprocess.run(
        ["bash", str(ROOT_DIR / "install.sh"), "--list-components"],
        capture_output=True, text=True, check=False,
    )
    assert component_listing.returncode == 0, component_listing.stderr
    qwen_component = next(
        line.split("\t") for line in component_listing.stdout.splitlines()
        if line.startswith("qwen3_8_27b_model\t")
    )
    assert qwen_component[2] == "off"
    setup_root = _sibling_checkout(
        "linux_codex_claude_code_setup", "installer/components.sh"
    )
    assert setup_root is not None, "sibling Codex/Claude setup checkout is required"
    codex_components = (setup_root / "installer" / "components.sh").read_text(encoding="utf-8")
    assert "qwen3_8_27b_model|" not in codex_components
    model_owner = _sibling_checkout(
        "linux_lmstudio_local_agents", "configs/lmstudio/model-profiles.json"
    )
    assert model_owner is not None, "sibling LM Studio owner checkout is required"
    model_catalog = json.loads(
        (model_owner / "configs" / "lmstudio" / "model-profiles.json").read_text(encoding="utf-8")
    )
    qwen_profile = next(profile for profile in model_catalog["profiles"] if profile["id"] == "qwen4-35b-a3b")
    assert qwen_profile["default_install"] is False
    assert qwen_profile["default_main"] is True
    assert qwen_profile["default_startup"] is False
    assert qwen_profile["load_key"] == "qwen4-35b-a3b-uncensored-heretic-v3"
    assert qwen_profile["context_length"] == 131072
    # ACC no longer bundles its own LM Studio serving implementation.
    assert 'source "$SCRIPT_DIR/lib/lm_studio.sh"' not in source
    assert "configure_lm_studio_local_agents" not in components
    print(None)


def test_codex_wrappers_export_tracker_run_id_for_notify_hooks():
    """Codex and Local wrappers should pass tracker metadata to compatible hooks."""
    codex_source = (ROOT_DIR / "lib" / "codex_wrapper.sh").read_text(encoding="utf-8")
    qwen_source = (ROOT_DIR / "lib" / "qwen_codex.sh").read_text(encoding="utf-8")

    assert 'export ACC_RUN_ID="\\$agent_run_id"' in codex_source
    assert '--voice "\\$CODEX__TTS_VOICE"' in codex_source
    assert '--codex-instance "\\${ACC_CODEX_INSTANCE:-}"' in codex_source
    assert '--project-name "\\${ACC_AGENT_PROJECT_NAME:-}"' in codex_source
    assert 'export ACC_RUN_ID="\\$agent_run_id"' in qwen_source


def test_generated_wrappers_do_not_start_test_tts_overlay():
    """The generated Local wrapper should not auto-play a test TTS marker."""
    qwen_source = (ROOT_DIR / "lib" / "qwen_codex.sh").read_text(encoding="utf-8")

    assert "test-tts-overlay --codex-home" not in qwen_source
    assert "Finish the current agent tracker record" not in qwen_source


def test_standalone_tts_announcements_installer_is_opt_in():
    """The linked TTS installer must not replace ACC wrappers by default."""
    source = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(encoding="utf-8")

    assert "ACC_INSTALL_TTS_ANNOUNCEMENTS" in source
    assert 'ACC_INSTALL_TTS_ANNOUNCEMENTS:-0' in source
    assert "https://github.com/mikaeltorni/linux_codex_claude_code_tts_announcements.git" in source
    assert "$TARGET_HOME/projects/linux_codex_claude_code_tts_announcements" in source
    assert 'ensure_linked_repository \\' in source
    assert '"TTS announcements" \\' in source


def test_claude_loader_removes_retired_notify_hook():
    """Claude setup should keep AGENTS loading but remove the retired ACC notify hook."""
    source = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")
    helper = (ROOT_DIR / "src" / "installer_config.rs").read_text(encoding="utf-8")

    assert "load-project-agents" in source
    assert "acc_logging_utils.py" in source
    assert '"$claude_dir/acc_logging_utils.py"' in source
    assert "acc-installer-config" in source
    assert "python3 - <<'PY'" not in source
    assert "notify_agent.py" in helper
    assert "remove_command(hooks" in helper
    assert "CLAUDE_NOTIFY_SCRIPT" not in source


def test_standalone_installer_retires_numbered_wrappers():
    """Standalone setup should retire numbered Codex and Local wrappers."""
    source = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(encoding="utf-8")
    defaults = (ROOT_DIR / "configs" / "lmstudio" / "defaults.sh").read_text(encoding="utf-8")

    assert "retire_numbered_codex_local_wrappers" in source
    assert "generate_api_wrappers.py" not in source
    assert "generate_codex_wrappers.py" not in source
    assert "generate_qwen_wrappers.py" not in source
    assert "QWEN_CODEX_WRAPPER_COUNT" not in source
    assert "CODEX_WRAPPER_COUNT" not in source
    assert "QWEN_CODEX_WRAPPER_COUNT" not in defaults
    # TTS speed/volume defaults are intentionally left unset (commented) so the
    # acc speed/volume commands govern out of the box; an uncommented value would
    # force a fixed install-wide override that shadows them. The tunables are now
    # owned by the agent-tts engine under the ATTS_ namespace.
    assert '\n# ATTS_SPEED="1.5"' in defaults
    assert '\n# ATTS_VOLUME_PERCENT="1000"' in defaults
    assert '\nATTS_VOLUME_PERCENT=' not in defaults


def test_shared_installer_delegates_kitty_remote_control():
    """ACC must not edit kitty.conf itself; the Kitty repo owns remote control."""
    source = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")

    # The allow_remote_control / kitty.conf write moved to
    # linux_kitty_terminal_description's installer.
    assert "allow_remote_control" not in source
    assert 'kitty_config_file="$kitty_config_dir/kitty.conf"' not in source
    assert "install_kitty_terminal_description_integration" in source


def test_prompt_postflight_retires_generic_before_selecting_independent_skills(tmp_path):
    """Check the postflight selection command with its source unavailable.

    Parameters: tmp_path - temporary home used to capture the selection command.
    Returns: None.
    """
    print(f"tmp_path={tmp_path!r}")
    import subprocess

    components = (ROOT_DIR / "installer/components.sh").read_text()
    function = _extract_bash_function(components, "acc_configure_programming_prompts")
    command = tmp_path / ".local/bin/acc"
    command.parent.mkdir(parents=True)
    command.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$HOME/calls"\n')
    command.chmod(0o755)
    script = f'''
set -euo pipefail
TARGET_HOME="{tmp_path}"
ACC_COMMAND=acc
PROGRAMMING_PROMPTS_DIR="{tmp_path}/absent-source"
export PYTHONPATH="{ROOT_DIR}/scripts"
unset ACC_PP_DEFAULT_SKILLS
msg() {{ :; }}
log() {{ :; }}
install_global_instruction_tool() {{ :; }}
run_as_target() {{ "$@"; }}
{function}
acc_configure_programming_prompts
'''
    subprocess.run(["bash", "-c", script], check=True, capture_output=True)
    assert (tmp_path / "calls").read_text().splitlines() == [
        "pp disable --skill general-programming-guidelines",
        "pp enable --both --skill v2:commits,v2:worktree,v2:workflow,v2:docs,"
        "v2:testing,v2:srp,v2:commenting,v2:logging,v2:debug",
        "pp rebuild",
    ]
    print(None)


def _run_prompt_postflight_with_linux_source(tmp_path, settings=None):
    """Run the postflight with the Linux skill source present.

    Parameters: tmp_path - temporary home; settings - optional ACC settings object.
    Returns: Recorded acc command lines.
    """
    print(f"tmp_path={tmp_path!r} settings={settings!r}")
    import json
    import subprocess

    components = (ROOT_DIR / "installer/components.sh").read_text()
    function = _extract_bash_function(components, "acc_configure_programming_prompts")
    command = tmp_path / ".local/bin/acc"
    command.parent.mkdir(parents=True)
    command.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$HOME/calls"\n')
    command.chmod(0o755)
    source = tmp_path / "prompts/plugins/linux-desktop-configuration/skills/linux-configuration/SKILL.md"
    source.parent.mkdir(parents=True)
    source.write_text("---\nname: linux-configuration\n---\n")
    if settings is not None:
        state = tmp_path / ".local/state/codex-agent-tracker/settings.json"
        state.parent.mkdir(parents=True)
        state.write_text(json.dumps(settings))
    script = f'''
set -euo pipefail
TARGET_HOME="{tmp_path}"
ACC_COMMAND=acc
PROGRAMMING_PROMPTS_DIR="{tmp_path}/prompts"
export PYTHONPATH="{ROOT_DIR}/scripts"
unset ACC_PP_DEFAULT_SKILLS
msg() {{ :; }}
log() {{ :; }}
install_global_instruction_tool() {{ :; }}
run_as_target() {{ "$@"; }}
{function}
acc_configure_programming_prompts
'''
    subprocess.run(["bash", "-c", script], check=True, capture_output=True)
    calls = (tmp_path / "calls").read_text().splitlines()
    print(calls)
    return calls


def test_prompt_postflight_enables_linux_configuration_for_claude(tmp_path):
    """A fresh install applies the Linux desktop rules to Claude Code.

    Parameters: tmp_path - temporary home.
    Returns: None.
    """
    calls = _run_prompt_postflight_with_linux_source(tmp_path)
    assert "pp enable -linux -cca --skill linux-configuration" in calls
    assert calls[-1] == "pp rebuild"
    print(None)


def test_prompt_postflight_preserves_explicit_claude_linux_choice(tmp_path):
    """An operator's Claude opt-out of the Linux rules survives reinstall.

    Parameters: tmp_path - temporary home.
    Returns: None.
    """
    settings = {"programming_prompts": {"skills": {"linux": {
        "linux-configuration": {"enabled": {"cca": False}}}}}}
    calls = _run_prompt_postflight_with_linux_source(tmp_path, settings)
    assert not any("-linux" in call for call in calls)
    print(None)


def test_antigravity_module_precedes_dispatcher_publication(tmp_path):
    """Keep ACC importable at the instant a reinstall publishes the tracker.

    Parameters: tmp_path - isolated installation directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    framework = _sibling_checkout("linux_installation_scripts_functions", "component_loader.sh")
    assert framework is not None
    installer = (ROOT_DIR / "scripts/install_standalone.sh").read_text()
    tracker_lib = (ROOT_DIR / "lib/codex_agent_tracker.sh").read_text()
    script = f"""
set -euo pipefail
TARGET_HOME={str(tmp_path)!r}
SCRIPT_DIR={str(ROOT_DIR)!r}
ACC_TRACKER_COMMAND=codex-agent-tracker
ISC_COMPONENT_LIB_DIR={str(framework)!r}
PROGRAMMING_PROMPTS_DIR="$TARGET_HOME/unused-prompts"
# Omit the independent token installer. Parameters: none. Returns: zero.
install_codex_token_counter_dependency() {{ printf 'parameters=none\\n0\\n'; }}
# Copy the tested native library and icon tool; omit unrelated tools. Parameters: $1 - directory. Returns: zero.
acc_install_tracker_library() {{ printf 'directory=%s\\n' "$1" >&2; install -D -m 0755 "$SCRIPT_DIR/target/release/libacc_tools.so" "$1/libacc_tools.so" && printf '0\\n' >&2; }}
acc_install_tracker_tools() {{ printf 'directory=%s\\n' "$1" >&2; install -D -m 0755 "$SCRIPT_DIR/target/release/acc-window-icons" "$1/acc-window-icons" && printf '0\\n' >&2; }}
# Import the image module as soon as the tracker is published.
# Parameters: command and its arguments. Returns: command or import status.
run_as_target() {{
    printf 'parameters=%s\\n' "$*" >&2
    local status=0
    "$@" || status=$?
    if [[ "$status" == 0 && "$1" == mv && "${{!#}}" == */codex-agent-tracker ]]; then
        local bin_dir="$TARGET_HOME/.local/bin"
        PYTHONPATH="$bin_dir" python3 -c 'from antigravity_images import run_with_initial_images' || status=$?
    fi
    printf '%s\\n' "$status" >&2
    return "$status"
}}
{_extract_bash_function(tracker_lib, "install_acc_entrypoint")}
{_extract_bash_function(installer, "preinstall_agent_command_center_runtime")}
preinstall_agent_command_center_runtime
"""
    result = subprocess.run(
        ["bash", "-c", script], capture_output=True, text=True,
        env={"HOME": str(tmp_path), "PATH": os.defpath},
    )
    assert result.returncode == 0, result.stderr
    module = tmp_path / ".local/bin/antigravity_images.py"
    assert module.read_bytes() == (ROOT_DIR / "scripts/antigravity_images.py").read_bytes()
    print(None)


def test_tracker_upgrades_token_only_collector(tmp_path):
    """Upgrade a token-only executable once and reuse the shared commit reader.
    Parameters: tmp_path - isolated installation and checkout.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    source = (ROOT_DIR / "scripts/install_standalone.sh").read_text()
    script = source[source.index("acc_install_owner_path() {"):source.index("\nCODEX_CLAUDE_SETUP_DIR=")]
    script += source[source.index("# Reuse the installed Codex collector"):source.index("# Refresh installed tracker runtime")]
    script += "\ninstall_codex_token_counter_dependency\n"
    target = tmp_path / ".local/bin/linux_codex_token_counter.py"
    target.parent.mkdir(parents=True)
    target.write_text("#!/usr/bin/env python3\n")
    target.chmod(0o755)
    owner = tmp_path / "owner"
    owner.mkdir()
    (owner / "install.sh").write_text(
        'test "$*" = "--select token_counter" || exit 2\n'
        'echo installed >> "$HOME/calls"\n'
        'cp "$SOURCE" "$HOME/.local/bin/linux_codex_token_counter.py"\n'
    )
    import linux_codex_token_counter as collector
    env = dict(os.environ, HOME=str(tmp_path), TARGET_HOME=str(tmp_path), SCRIPT_DIR=str(ROOT_DIR),
               CODEX_TOKEN_COUNTER_DIR=str(owner), SOURCE=collector.__file__)
    for _ in range(2):
        subprocess.run(["bash", "-ec", script], env=env, check=True)
        assert target.read_bytes() == Path(collector.__file__).read_bytes()
        assert (tmp_path / "calls").read_text() == "installed\n"
    print(None)
