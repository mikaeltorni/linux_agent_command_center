"""Shared helpers, fixtures, and constants for the test_codex_account_instances test modules.

Split out of tests/test_codex_account_instances.py, which remains a thin facade re-exporting
these names alongside the per-area test modules.
"""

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
from codex_account_instances import INSTANCE_ENV, CodexInstanceError, configure_codex_priority, create_instance, format_instance_list, list_instances, move_instance, preferred_codex_instance, remove_instance, resolve_instance, resolve_selected_instance, run_instance_command, run_login_console, select_instance, selected_codex_home, selected_instance_id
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
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(state))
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


class _ConsoleScript:
    """Scripted keyboard and ``codex login`` results for a login console."""

    def __init__(self, keys: list[str | None], results: list[int]):
        """Store the scripted keys and login exit statuses.

        Parameters: self - instance; keys - lines returned by Enter prompts,
            None meaning the console was closed; results - exit statuses
            returned by successive ``codex login`` runs.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} keys={keys} results={results}")
        self.keys = list(keys)
        self.results = list(results)
        self.events: list[str] = []
        self.envs: list[dict] = []
        print(None)

    def read_line(self, prompt: str = "") -> str:
        """Return the next scripted key line.

        Parameters: self - instance; prompt - prompt text shown to the user.
        Returns: the scripted line; raises EOFError for a closed console.
        """
        print(f"self={object.__repr__(self)} prompt={prompt!r}")
        self.events.append("enter-prompt")
        key = self.keys.pop(0)
        if key is None:
            raise EOFError
        print(key)
        return key

    def run_login(self, env: dict) -> int:
        """Record one ``codex login`` run and return its scripted status.

        Parameters: self - instance; env - environment the login runs with.
        Returns: the scripted exit status.
        """
        print(f"self={object.__repr__(self)} env_keys={sorted(env)}")
        self.events.append("codex-login")
        self.envs.append(dict(env))
        status = self.results.pop(0)
        print(status)
        return status


def _run_console_script(isolated_home: Path, argv: list[str], stdin: str) -> subprocess.CompletedProcess:
    """Run the installed-style console entrypoint with a fake ``codex``.

    Parameters: isolated_home - temporary HOME; argv - arguments after the
        script path; stdin - keyboard input fed to the console.
    Returns: the completed process.
    """
    print(f"isolated_home={isolated_home} argv={argv} stdin={stdin!r}")
    bin_dir = isolated_home / ".local" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    fake = bin_dir / "codex"
    fake.write_text(
        "#!/bin/sh\n"
        'printf "%s %s\\n" "$*" "$CODEX_HOME" >> "$HOME/codex-calls.txt"\n'
        'mkdir -p "$CODEX_HOME" && printf "{}" > "$CODEX_HOME/auth.json"\n',
        encoding="utf-8",
    )
    fake.chmod(0o755)
    env = dict(os.environ)
    env["PATH"] = f"{bin_dir}:/usr/bin:/bin"
    completed = subprocess.run(
        ["python3", str(SCRIPTS / "codex_account_instances.py"), *argv],
        input=stdin,
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
    )
    print(completed)
    return completed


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
    state_path.write_text(json.dumps({"agents": {
        "codex-a": {"kind": "codex", "codex_home": home, "codex_instance": account_id, "instance_number": 1},
        "codex-b": {"kind": "codex", "codex_home": home, "codex_instance": str(account_id), "instance_number": 2},
        "vibe-w": {"kind": "vibe", "instance_number": 4},
    }}))
    print(state_path)
    return state_path
