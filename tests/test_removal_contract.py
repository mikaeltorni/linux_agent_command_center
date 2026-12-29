"""Public installer removal checks with isolated homes and service calls."""

import os
from pathlib import Path
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def removal_env(tmp_path):
    """Isolate account lookup and service commands.
    Parameters: tmp_path - disposable user home.
    Returns: isolated installer environment.
    """
    print(f"tmp_path={tmp_path}")
    tools = tmp_path / "bin"
    tools.mkdir()
    lookup = tools / "getent"
    lookup.write_text("""#!/bin/sh
if [ "$1" = passwd ]; then
    printf '%s:x:%s:%s::%s:/bin/bash\\n' "$USER" "$(id -u)" "$(id -g)" "$HOME"
else
    exec /usr/bin/getent "$@"
fi
""")
    lookup.chmod(0o755)
    for name in ("systemctl", "sudo", "gsettings", "gnome-extensions", "curl", "wget"):
        (tools / name).symlink_to("/usr/bin/false")
    env = dict(HOME=str(tmp_path), USER=os.environ["USER"], PATH=f"{tools}:/usr/bin:/bin",
               DBUS_SESSION_BUS_ADDRESS="unix:path=/dev/null", XDG_RUNTIME_DIR=str(tmp_path))
    print("result=<isolated environment>")
    return env


@pytest.mark.parametrize(("component", "owner", "ids"), [
    ("lm_studio", "linux_lmstudio_local_agents", "lm_studio_app,models"),
    ("kitty_titles", "linux_kitty_terminal_description", "env_file,kitty_remote_control,claude_hook"),
])
@pytest.mark.parametrize("exit_code", [0, 23])
def test_delegated_uninstall(tmp_path, removal_env, component, owner, ids, exit_code):
    """Check linked selections and propagate failed removals.
    Parameters: tmp_path - home, removal_env - sandbox, component - ACC ID, owner - checkout, ids - linked IDs, exit_code - linked result.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} removal_env=<isolated> component={component} owner={owner} ids={ids} exit_code={exit_code}")
    linked = tmp_path / "projects" / owner / "install.sh"
    linked.parent.mkdir(parents=True)
    linked.write_text(f'printf "%s\\n" "$@" > "$HOME/calls"\nexit {exit_code}\n')
    result = subprocess.run(["bash", "install.sh", "--uninstall", component], cwd=ROOT,
                            env=removal_env, capture_output=True, text=True, timeout=30)
    calls = tmp_path / "calls"
    assert calls.exists(), result.stderr + result.stdout
    assert calls.read_text().splitlines() == ["--uninstall", ids]
    assert (result.returncode == 0) == (exit_code == 0), result.stderr + result.stdout
    print(None)


@pytest.mark.parametrize("mode", ["default", "purge", "custom-home", "custom-prefix", "symlink", "leaf-link", "invalid"])
def test_nvidia_uninstall(tmp_path, removal_env, mode):
    """Preserve data unless the user explicitly purges safe default directories.
    Parameters: tmp_path - disposable home, removal_env - sandbox, mode - purge scenario.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} removal_env=<isolated> mode={mode}")
    home = tmp_path / ".codex-nvidia"
    prefix = tmp_path / ".local/codex-nvidia"
    other = tmp_path / "documents"
    other.mkdir()
    if mode == "symlink":
        (tmp_path / ".local").symlink_to(other)
    if mode == "leaf-link":
        home.symlink_to(other)
    if mode.startswith("custom"):
        key = "NVIDIA_CODEX_HOME" if mode == "custom-home" else "NVIDIA_CODEX_NPM_PREFIX"
        removal_env[key] = str(other)
    if mode != "default":
        removal_env["ACC_PURGE_NVIDIA_DATA"] = "yes" if mode == "invalid" else "1"
    for folder in (home, prefix, other):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "saved").write_text("keep")
    launcher = tmp_path / ".local/bin/nvidia"
    launcher.parent.mkdir(parents=True)
    launcher.touch(mode=0o755)
    result = subprocess.run(["bash", "install.sh", "--uninstall", "nvidia_notify_hook"],
                            env=removal_env, cwd=ROOT, capture_output=True, text=True, timeout=30)
    rejected = mode in ("custom-home", "custom-prefix", "symlink", "leaf-link")
    assert (result.returncode != 0) == rejected, result.stderr + result.stdout
    assert launcher.exists() == rejected
    assert (other / "saved").read_text() == "keep"
    for folder in (home, prefix):
        if mode == "purge":
            assert not folder.exists()
        else:
            assert (folder / "saved").read_text() == "keep"
    detected = subprocess.run(["bash", "install.sh", "--detect"], env=removal_env, cwd=ROOT,
                              capture_output=True, text=True, timeout=30, check=True)
    status = "installed" if rejected else "absent"
    assert f"nvidia_notify_hook\t{status}" in detected.stdout.splitlines(), detected.stdout
    print(None)
