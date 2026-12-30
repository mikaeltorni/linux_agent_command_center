"""Test required programming-prompt setup through the standalone installer."""

import getpass
import json
import shutil
import subprocess

from test_standalone_install_common import ROOT_DIR


# Keep the real ACC postflight, and isolate unrelated component side effects.
ISOLATED_COMPONENTS = r"""
# Stub unrelated setup steps. Parameters: none. Returns: zero.
apt_install() { printf 'parameters=none\n0\n' >&2; }
# Skip desktop integration. Parameters: none. Returns: zero.
install_window_selection_indicator_dependency() { printf 'parameters=none\n0\n' >&2; }
# Skip runtime installation. Parameters: none. Returns: zero.
preinstall_agent_command_center_runtime() { printf 'parameters=none\n0\n' >&2; }
# Skip speech integration. Parameters: none. Returns: zero.
install_tts_announcements() { printf 'parameters=none\n0\n' >&2; }
# Skip provider installation. Parameters: none. Returns: zero.
install_codex_claude_setup_dependency() { printf 'parameters=none\n0\n' >&2; }
# Stub the selected component. Parameters: none. Returns: zero.
configure_claude_notifications() { printf 'parameters=none\n0\n' >&2; }
# Skip unrelated wrapper refresh. Parameters: none. Returns: zero.
refresh_installed_agent_wrappers() { printf 'parameters=none\n0\n' >&2; }
# Skip unrelated tracker refresh. Parameters: none. Returns: zero.
refresh_installed_agent_tracker_runtime() { printf 'parameters=none\n0\n' >&2; }
# Skip unrelated AFK refresh. Parameters: none. Returns: zero.
refresh_installed_afk_indicator() { printf 'parameters=none\n0\n' >&2; }
# Simulate a failed advisory wrapper check. Parameters: none. Returns: one.
retire_numbered_codex_local_wrappers() { printf 'parameters=none\nadvisory wrapper check failed\n1\n' >&2; return 1; }
# Simulate a failed advisory status-bar check. Parameters: none. Returns: one.
acc_reapply_status_bar_tui_configs() { printf 'parameters=none\nadvisory status-bar check failed\n1\n' >&2; return 1; }
# Reuse the fixture dispatcher. Parameters: none. Returns: zero.
install_global_instruction_tool() { printf 'parameters=none\n0\n' >&2; }
# Simulate a failed advisory summary. Parameters: none. Returns: one.
report_sudo_required() { printf 'parameters=none\nadvisory summary failed\n1\n' >&2; return 1; }
"""


def test_programming_prompt_failure_sets_installer_status(tmp_path):
    """Check a failed rebuild, then two successes in the same home.

    Parameters: tmp_path - isolated installer and target home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    checkout = tmp_path / "acc"
    checkout.mkdir()
    for name in (".installer-support", "configs", "installer", "lib", "scripts"):
        shutil.copytree(ROOT_DIR / name, checkout / name)
    shutil.copy2(ROOT_DIR / "install.sh", checkout)
    with (checkout / "installer/components.sh").open("a") as manifest:
        manifest.write(ISOLATED_COMPONENTS)

    home = tmp_path / "home"
    bin_dir = home / ".local/bin"
    bin_dir.mkdir(parents=True)
    state = home / ".local/state/codex-agent-tracker"
    state.mkdir(parents=True)
    (state / "settings.json").write_text(json.dumps({
        "programming_prompts": {"versions": {"v2": True}, "vibe_skills_initialized": True},
    }))
    for module in (checkout / "scripts").glob("*.py"):
        shutil.copy2(module, bin_dir)
    dispatcher = bin_dir / "agent-command-center"
    dispatcher.write_text(
        '#!/bin/sh\n[ "$*" != "pp rebuild" ] || {\n'
        '  printf "fixture pp rebuild\\n" >&2\n  exit "$ACC_TEST_REBUILD_STATUS"\n}\n'
    )
    dispatcher.chmod(0o755)
    test_bin = tmp_path / "bin"
    test_bin.mkdir()
    getent = test_bin / "getent"
    getent.write_text(
        '#!/bin/sh\nprintf "%s:x:%s:%s::%s:/bin/bash\\n" "$USER" "$(id -u)" "$(id -g)" "$HOME"\n'
    )
    getent.chmod(0o755)

    for rebuild_status, expected in ((7, 1), (0, 0), (0, 0)):
        result = subprocess.run(
            ["bash", "install.sh", "--select", "claude_integration"],
            cwd=checkout, text=True, capture_output=True, timeout=30,
            env={
                "HOME": str(home), "USER": getpass.getuser(),
                "PATH": f"{test_bin}:/usr/bin:/bin",
                "ACC_TEST_REBUILD_STATUS": str(rebuild_status),
            },
        )
        output = result.stdout + result.stderr
        assert "fixture pp rebuild" in output, output
        assert "advisory wrapper check failed" in output, output
        assert "advisory status-bar check failed" in output, output
        assert result.returncode == expected, output
        assert ("required postflight" in output) == (expected != 0), output
        assert ("Agent Command Center installed." in output) == (expected == 0), output
        assert ("advisory summary failed" in output) == (expected == 0), output
    print(None)
