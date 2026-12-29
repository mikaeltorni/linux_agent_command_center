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
