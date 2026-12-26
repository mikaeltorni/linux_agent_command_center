"""Shared helpers, fixtures, and constants for the test_codex_account_instances test modules."""

from __future__ import annotations
import base64
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
import threading
from contextlib import closing, contextmanager
from importlib.machinery import SourceFileLoader
from pathlib import Path
import pytest
from codex_account_tools import INSTANCE_ENV
from rust_tools import tool_path
from tracker_sessions import get_session, get_session_by_tmux_name, record_session

ROOT = Path(__file__).resolve().parents[1]


SCRIPTS = ROOT / "scripts"


def load_tracker():
    """Load the extensionless tracker script as a Python module."""
    path = SCRIPTS / "codex-agent-tracker"
    spec = importlib.util.spec_from_file_location("codex_account_instance_tracker", path)
    if spec is None or spec.loader is None:
        spec = importlib.util.spec_from_loader(
            "codex_account_instance_tracker",
            SourceFileLoader("codex_account_instance_tracker", str(path)),
        )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _fake_jwt(payload: dict) -> str:
    """Return an unsigned JWT whose payload is ``payload``."""
    header = base64.urlsafe_b64encode(b'{"alg":"none"}').rstrip(b"=").decode()
    body = base64.urlsafe_b64encode(json.dumps(payload).encode()).rstrip(b"=").decode()
    return f"{header}.{body}.sig"


@pytest.fixture
def isolated_home(tmp_path, monkeypatch):
    """Point HOME and tracker state at a throwaway directory."""
    home = tmp_path / "home"
    home.mkdir()
    state = tmp_path / "tracker-state"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(state))
    monkeypatch.setenv(INSTANCE_ENV, "1")
    monkeypatch.delenv("CODEX_HOME", raising=False)
    return home


def _fake_spawn_recorder(spawned: list[dict]):
    """Return a terminal launcher that records each launch.

    Parameters: spawned - list receiving one dict per launch.
    Returns: the launcher callable.
    """
    print(f"spawned={spawned}")

    def fake_spawn(command, **kwargs):
        """Record one terminal launch.

        Parameters: command - terminal shell command; kwargs - launcher options.
        Returns: 0, a successful launch.
        """
        print(f"command={command} kwargs={kwargs}")
        spawned.append({"command": command, **kwargs})
        print(0)
        return 0

    print(fake_spawn)
    return fake_spawn


def _fake_login(home: Path, results: list[int], pause: str = "") -> dict:
    """Install a ``codex`` that records each login and answers with scripted exit codes.

    Parameters: home - test home; results - one exit code per login; pause - shell text run between
        the start and the end of a login.
    Returns: the environment for the login terminal.
    """
    print(f"home={home} results={results} pause={pause!r}")
    program = home / ".local/bin/codex"
    program.parent.mkdir(parents=True, exist_ok=True)
    (home / "results").write_text("".join(f"{code}\n" for code in results))
    program.write_text(f"""#!/bin/sh
echo "start $1 $CODEX_HOME $ACC_CODEX_INSTANCE $ACC_RAW_LAUNCH $ACC_SKIP_TRACKER $ATTS_SUPPRESS_ANNOUNCEMENTS" >> "$HOME/calls"
{pause}
code=$(head -n 1 "$HOME/results"); sed -i 1d "$HOME/results"
echo "end $CODEX_HOME" >> "$HOME/calls"
exit "$code"
""")
    program.chmod(0o755)
    result = {**os.environ, "HOME": str(home)}
    print(sorted(result))
    return result


def _login_terminal(env: dict, *arguments: str) -> subprocess.Popen:
    """Start the login terminal program.

    Parameters: env - its environment; arguments - words after the program name.
    Returns: the process with text pipes.
    """
    print(f"env={sorted(env)} arguments={arguments}")
    result = subprocess.Popen([tool_path("acc-codex-login"), *arguments], env=env, text=True,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    print(result)
    return result


def _install_codex_account_launchers(home: Path):
    """Install ``codex1``..``codex9`` into ``home`` through the real installer.

    Args:
        home: Throwaway ``TARGET_HOME`` the launchers are generated under.

    Returns:
        The completed ``subprocess`` result for the installer invocation.
    """
    return subprocess.run(
        [
            "bash",
            "-c",
            'set -e; run_as_target() { "$@"; }; msg() { :; }; '
            'source "$1/lib/codex_wrapper.sh"; install_codex_account_launchers',
            "install-codex-account-launchers",
            str(ROOT),
        ],
        cwd=ROOT,
        env={**os.environ, "HOME": str(home), "TARGET_HOME": str(home)},
        text=True,
        capture_output=True,
        check=False,
    )


def _seed_state_agents(state_dir: Path, account_id: int, home: str) -> Path:
    """Write a volatile state.json with agent records bound to one account.

    Parameters: state_dir - tracker state root; account_id - account id to bind;
        home - account home path to bind.
    Returns: the state.json path.
    """
    print(f"state_dir={state_dir} account_id={account_id} home={home}")
    state_path = state_dir / "state.json"
    state_path.parent.mkdir(parents=True, exist_ok=True)
    rows = {
        "codex-a": {"kind": "codex", "codex_home": home, "codex_instance": account_id, "instance_number": 1},
        "codex-b": {"kind": "codex", "codex_home": home, "codex_instance": str(account_id), "instance_number": 2},
        "vibe-w": {"kind": "vibe", "instance_number": 4},
    }
    state_path.write_text(json.dumps({"agents": rows, "retired_end_hook_agents": rows}))
    print(state_path)
    return state_path
