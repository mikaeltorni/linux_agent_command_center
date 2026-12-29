"""Shared pytest session hooks.

Disconnects the invoking desktop and mutes real tracker and agent-tts audio for the duration of a test run so
unmocked code paths that reach the tracker do not speak real announcements.
"""

from __future__ import annotations

import atexit
import functools
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent
_SCRIPTS_DIR = _REPO_ROOT / "scripts"
sys.path.insert(0, str(_SCRIPTS_DIR))
# Last on the path, so an installed tkinter always wins over the stand-in.
sys.path.append(str(_REPO_ROOT / "tests" / "stubs"))


def _add_token_counter_checkout() -> str | None:
    """Make the shared Codex collector importable from its source checkout.

    An importable collector wins. Otherwise use the installer's lookup order:
    CODEX_TOKEN_COUNTER_DIR, a sibling checkout, then ~/projects.
    Parameters: none.
    Returns: the checkout added to sys.path, or None when none was added.
    """
    print("parameters=none", file=sys.stderr)
    module = "linux_codex_token_counter"
    result = None
    if importlib.util.find_spec(module) is None:
        override = os.environ.get("CODEX_TOKEN_COUNTER_DIR")
        owner = f"{module}_dep"
        candidates = [Path(override)] if override else [_REPO_ROOT.parent / owner, Path.home() / "projects" / owner]
        checkout = next((path for path in candidates if (path / f"{module}.py").is_file()), None)
        if checkout is not None:
            result = str(checkout)
            sys.path.append(result)
    print(result, file=sys.stderr)
    return result


_add_token_counter_checkout()


@pytest.fixture(autouse=True)
def _isolated_summary_cache(tmp_path, monkeypatch):
    """Point the OpenRouter summary cache and tracker state at fresh dirs.

    Keeps tests deterministic and offline: they never read a label cached by a
    previous run (which would skip a mocked API call) and never read or pollute
    the real tracker state dir (e.g. the hook-announcement dedup ledger), which
    would otherwise make state-touching paths order-dependent.
    Parameters: tmp_path - temporary test directory; monkeypatch - environment fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.setenv("ACC_PROJECTS_FILE", str(tmp_path / "acc-projects.json"))
    monkeypatch.delenv("ACC_DEFAULT_WORKSPACE", raising=False)
    monkeypatch.setenv("OPENROUTER_SUMMARY_CACHE_DIR", str(tmp_path / "summary-cache"))
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path / "tracker-state"))
    # Skill discovery is intentionally filesystem-backed. Keep unrelated
    # runtime tests from inheriting the developer's live programming-prompts
    # checkout; tests that exercise discovery provide their own override.
    monkeypatch.setenv("PROGRAMMING_PROMPTS_DIR", str(tmp_path / "programming-prompts"))
    # A test run started from an ACC-launched agent shell inherits launch and
    # transfer state. Launch paths branch on it, so clear it to keep results
    # identical in a plain terminal and inside an agent window. Tests that
    # cover those branches set the variables explicitly through monkeypatch.
    for name in (
        "ACC_FEATURE_KEY",
        "ACC_LABEL",
        "ACC_SESSIONS",
        "ACC_SESSION_RUN",
        "ACC_TRANSFER_SOURCE_TMUX",
    ):
        monkeypatch.delenv(name, raising=False)

    print(None)

@pytest.fixture(autouse=True)
def _immediate_failover_transfers(monkeypatch):
    """Run single-tick failover checks without the 2s click settle window.

    Tests of the settle window restore the delay explicitly; settling state
    from one test never leaks into another.
    Parameters: monkeypatch - attribute fixture.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    module = sys.modules.get("codex_failover")
    if module is not None and hasattr(module, "TRANSFER_SETTLE_SECONDS"):
        monkeypatch.setattr(module, "TRANSFER_SETTLE_SECONDS", 0.0)
        monkeypatch.setattr(module, "_settling_routes", {})
    print(None)


def isolate_session_bus() -> None:
    """Keep every child process away from the desktop session of the user.

    The installer libraries fall back to `/run/user/<uid>/bus`, so a test that
    passes its own `env` would otherwise reach the real desktop settings.
    Parameters: none.
    Returns: None.
    """
    print("parameters=none", file=sys.stderr)
    isolated = {"DBUS_SESSION_BUS_ADDRESS": "unix:path=/dev/null", "XDG_RUNTIME_DIR": _runtime_dir()}
    os.environ.update(isolated)
    if not hasattr(subprocess.Popen, "acc_isolated"):
        start = subprocess.Popen.__init__

        @functools.wraps(start)
        def start_isolated(self, *args, **kwargs) -> None:
            """Add the isolated session to an environment that lacks one.

            Parameters: self - process; args, kwargs - arguments of `Popen`.
            Returns: None.
            """
            print("self=Popen", file=sys.stderr)
            if kwargs.get("env") is not None:
                kwargs["env"] = isolated | dict(kwargs["env"])
            start(self, *args, **kwargs)
            print(None, file=sys.stderr)

        subprocess.Popen.__init__ = start_isolated
        subprocess.Popen.acc_isolated = True
    print(None, file=sys.stderr)


@functools.lru_cache(maxsize=None)
def _runtime_dir() -> str:
    """Create the private runtime directory of this test run.

    Parameters: none.
    Returns: its path, removed when the run ends.
    """
    print("parameters=none", file=sys.stderr)
    folder = tempfile.mkdtemp(prefix="acc-run-")
    atexit.register(shutil.rmtree, folder, ignore_errors=True)
    print(folder, file=sys.stderr)
    return folder


def build_native_library() -> None:
    """Build the native library and window helper used by this checkout.

    Parameters: none.
    Returns: None; without cargo, an existing build is used.
    """
    print("parameters=none", file=sys.stderr)
    if shutil.which("cargo"):
        subprocess.run(["cargo", "build", "--quiet", "--release", "--locked", "--lib", "--bin", "acc-afk-windows", "--bin", "acc-window-icons"], cwd=_REPO_ROOT, check=True)
    print(None, file=sys.stderr)


def pytest_configure(config) -> None:
    """Build the native library before any test changes HOME.

    Parameters: config - pytest configuration.
    Returns: None.
    """
    print(f"config={type(config).__name__}", file=sys.stderr)
    build_native_library()
    print(None, file=sys.stderr)


def pytest_sessionstart(session) -> None:
    """Detach tests and their child processes from the desktop and mute tracker audio.

    Forces both the canonical ``ATTS_NO_AUDIO`` flag and the legacy
    ``ACC_TRACKER_NO_AUDIO`` flag so any delegated or in-process code
    path remains silent (clips are still generated/cached, never played, and
    the desktop fallback is suppressed too), regardless of the invoking
    shell's environment.

    Parameters: session - pytest session or None for a direct check.
    Returns: None.
    """
    print(f"session={session}", file=sys.stderr)
    # A missing WINDOWID alone makes placement target the active window.
    # Empty DISPLAY and an invalid bus also block ensure_gui_session_env's
    # fallback to desktop :0 and the real session bus. Xvfb fixtures can
    # still set their own display after session startup.
    for key in ("WINDOWID", "KITTY_WINDOW_ID", "KITTY_LISTEN_ON", "KITTY_PID",
                "WAYLAND_DISPLAY", "WAYLAND_SOCKET", "XDG_ACTIVATION_TOKEN", "DESKTOP_STARTUP_ID"):
        os.environ.pop(key, None)
    os.environ["DISPLAY"] = os.environ.get("ACC_TEST_X11_DISPLAY", "")
    isolate_session_bus()
    os.environ["ATTS_NO_AUDIO"] = "1"
    os.environ["ACC_TRACKER_NO_AUDIO"] = "1"
    os.environ.setdefault("ACC_USE_EXTERNAL_KITTY_DESCRIPTION", "0")
    print(None, file=sys.stderr)
