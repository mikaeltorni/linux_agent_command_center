"""Exercise the public ACC installer against an isolated speech installation."""

import os
from pathlib import Path
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def installer(tmp_path):
    """Stage the real installer with unrelated components and speech downloads isolated.
    Parameters: tmp_path - temporary installation and home.
    Returns: the environment for the staged entrypoint.
    """
    print(f"tmp_path={tmp_path}")
    for name in ("install.sh", "scripts", "configs", "lib", ".installer-support"):
        (tmp_path / name).symlink_to(ROOT / name)
    manifest = tmp_path / "installer/components.sh"
    manifest.parent.mkdir()
    manifest.write_text(r'''
source "$SOURCE/installer/components.sh"
TARGET_HOME="$HOME"
ISC_CORE=
ISC_POSTFLIGHT=
ISC_COMPONENTS=("tts_announcements|Speech|off|configure_tts_announcements|detect_tts_announcements")
# Leave desktop, package manager, other components and Git untouched.
mkdir -p "$HOME/stubs"
export PATH="$HOME/stubs:$PATH"
for step in apt_install install_window_selection_indicator_dependency preinstall_agent_command_center_runtime \
    refresh_installed_agent_tracker_runtime refresh_installed_afk_indicator flush_systemd_reload \
    acc_ensure_linked_repository; do
    unset -f "$step"
    ln -sf /bin/true "$HOME/stubs/$step"
done
''')
    owner = tmp_path / "speech"
    owner.mkdir()
    (owner / "install.sh").write_text(r'''
set -eu
echo "$*" >> "$HOME/owner-calls"
test "$*" = --prepare-speech
exit_code="${OWNER_STATUS:-0}"
if (( exit_code )); then exit "$exit_code"; fi
mkdir -p "$HOME/tools"
cp /bin/true "$HOME/tools/notify-agent"
cp /bin/true "$HOME/tools/agent-tts"
printf '#!/bin/sh\necho reconcile >> "$HOME/owner-calls"\n' > "$HOME/tools/tts-reconcile"
chmod +x "$HOME/tools/tts-reconcile"
''')
    env = {"HOME": str(tmp_path), "USER": os.environ["USER"], "PATH": os.defpath,
           "TTS_ANNOUNCEMENTS_DIR": str(owner), "SOURCE": str(ROOT)}
    print("result=<isolated installer environment>")
    return env


@pytest.mark.parametrize("missing", ["all", "notify-agent", "agent-tts", "tts-reconcile"])
def test_restore_enabled_tts(tmp_path, installer, missing):
    """Recover missing speech programs once, respecting login, opt-out and saved settings.
    Parameters: tmp_path - isolated home; installer - staged environment; missing - damaged programs.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} installer=<staged environment> missing={missing}")
    config = tmp_path / ".config/agent-tts"
    config.mkdir(parents=True)
    voices = config / "voices.json"
    voices.write_text('{"codex":"af_sky"}')
    calls = tmp_path / "owner-calls"
    tools = tmp_path / "tools"
    tools.mkdir()
    bin_dir = tmp_path / ".local/bin"
    bin_dir.mkdir(parents=True)
    for name in ("agent-tts", "tts-reconcile"):
        (bin_dir / name).symlink_to(tools / name)
    if missing != "all":
        subprocess.run(["bash", installer["TTS_ANNOUNCEMENTS_DIR"] + "/install.sh", "--prepare-speech"],
                       env=installer, check=True, timeout=10)
        calls.unlink()
        (tools / missing).unlink()
    run = ["bash", str(tmp_path / "install.sh")]
    install = [*run, "--select", ""]
    options = dict(env=installer, capture_output=True, text=True, timeout=15)
    subprocess.run(install, check=True, **options)
    assert not calls.exists()
    (config / "harness-hooks.enabled").touch()
    before = subprocess.run([*run, "--detect"], check=True, **options)
    login = subprocess.run([*run, "--refresh-harnesses"], check=True, **options)
    assert not calls.exists()
    failure_options = {**options, "env": {**installer, "OWNER_STATUS": "7"}}
    for selection in ("tts_announcements", ""):
        failure = subprocess.run([*run, "--select", selection], **failure_options)
        assert failure.returncode != 0, selection
        assert calls.read_text().splitlines() == ["--prepare-speech"], selection
        calls.unlink()
    subprocess.run(install, check=True, **options)
    hook = subprocess.run(["env", "ACC_KIND=codex", str(tools / "notify-agent")],
                          input='{"hook_event_name":"UserPromptSubmit"}', **options)
    assert hook.returncode == 0, hook.stderr
    assert "tts_announcements\tabsent" in before.stdout
    assert "--select tts_announcements" in login.stdout + login.stderr
    assert os.access(bin_dir / "agent-tts", os.X_OK)
    after = subprocess.run([*run, "--detect"], check=True, **options)
    assert "tts_announcements\tinstalled" in after.stdout
    subprocess.run(install, check=True, **options)
    assert calls.read_text().splitlines() == ["--prepare-speech", "reconcile"]
    assert voices.read_text() == '{"codex":"af_sky"}'
    print(None)
