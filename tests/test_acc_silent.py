"""Public command checks for ACC's shared silent mode.

The fake speech engine records the environment passed by the dispatcher. It
keeps these checks isolated from audio playback and user TTS state.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
ACC_ENTRYPOINT = ROOT / "scripts" / "agent-command-center"


def _install_fake_agent_tts(home: Path, capture_file: Path) -> Path:
    """Install a recorder in an isolated user home.

    Parameters: home - isolated home directory; capture_file - destination for the engine call record.
    Returns: path to the fake agent-tts executable.
    """
    print(f"home={home}, capture_file={capture_file}")
    executable = home / ".local" / "bin" / "agent-tts"
    executable.parent.mkdir(parents=True, exist_ok=True)
    executable.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys\n"
        "from pathlib import Path\n"
        "record = {\n"
        "    'arguments': sys.argv[1:],\n"
        "    'tracker_state_dir': os.environ.get('CODEX_AGENT_TRACKER_STATE_DIR'),\n"
        "    'codex_home': os.environ.get('CODEX_HOME'),\n"
        "    'announce_workspace': os.environ.get('ATTS_ANNOUNCE_WORKSPACE'),\n"
        "}\n"
        "Path(os.environ['ACC_SILENT_CAPTURE']).write_text(json.dumps(record), encoding='utf-8')\n",
        encoding="utf-8",
    )
    executable.chmod(0o755)
    print(executable)
    return executable


def _run_silent_command(
    home: Path,
    codex_home: Path,
    capture_file: Path,
    action_args: tuple[str, ...],
) -> tuple[int, str]:
    """Run the public ACC silent command with isolated environment state.

    Parameters: home - isolated home directory; codex_home - simulated harness home; capture_file - fake engine record path; action_args - silent action arguments.
    Returns: process exit code and final diagnostic line.
    """
    print(
        f"home={home}, codex_home={codex_home}, "
        f"capture_file={capture_file}, action_args={action_args}"
    )
    home.mkdir(parents=True, exist_ok=True)
    environment = os.environ.copy()
    for name in (
        "ATTS_STATE_DIR",
        "ATTS_ANNOUNCE_WORKSPACE",
        "AGENT_COMMAND_CENTER_ANNOUNCE_WORKSPACE",
        "ATTS_SILENT",
        "ACC_SILENT",
        "CODEX_AGENT_TRACKER_STATE_DIR",
    ):
        environment.pop(name, None)
    environment["HOME"] = str(home)
    environment["CODEX_HOME"] = str(codex_home)
    environment["ACC_SILENT_CAPTURE"] = str(capture_file)
    environment["ATTS_ANNOUNCE_WORKSPACE"] = "1"
    environment["AGENT_COMMAND_CENTER_ANNOUNCE_WORKSPACE"] = "1"
    result = subprocess.run(
        [str(ACC_ENTRYPOINT), "silent", *action_args],
        check=False,
        capture_output=True,
        env=environment,
        text=True,
    )
    diagnostic = result.stderr.strip().splitlines()[-1] if result.stderr.strip() else ""
    summary = (result.returncode, diagnostic)
    print(summary)
    return summary


@pytest.mark.parametrize(
    ("harness", "codex_home_suffix"),
    [
        ("ca", ".codex"),
        ("cx1", ".codex"),
        ("cx2", ".codex-account-2"),
        ("cx3", ".codex-account-3"),
        ("cca", ".claude"),
        ("cla", ".cline"),
        ("qa", ".codex-qwen"),
        ("oa", ".codex-openrouter"),
        ("na", ".codex-nvidia"),
        ("ga", ".grok"),
        ("oca", ".local/share/opencode"),
        ("api", ".codex-api"),
    ],
)
def test_silent_on_uses_shared_tracker_state_for_each_harness(
    harness: str,
    codex_home_suffix: str,
    tmp_path: Path,
) -> None:
    """Check mute delegation shares ACC state for every harness home.

    Parameters: harness - harness or Codex account shortcut under test; codex_home_suffix - its isolated runtime home; tmp_path - pytest temporary directory.
    Returns: None.
    """
    print(f"harness={harness}, codex_home_suffix={codex_home_suffix}, tmp_path={tmp_path}")
    home = tmp_path / "home"
    capture_file = tmp_path / "agent-tts-call.json"
    _install_fake_agent_tts(home, capture_file)
    codex_home = home / codex_home_suffix

    return_code, diagnostic = _run_silent_command(home, codex_home, capture_file, ("on",))

    assert return_code == 0, diagnostic
    call = json.loads(capture_file.read_text(encoding="utf-8"))
    assert call["arguments"][:2] == ["silent", "on"]
    assert call["codex_home"] == str(codex_home)
    assert call["tracker_state_dir"] == str(home / ".local/state/codex-agent-tracker")
    assert call["announce_workspace"] == "0"
    print(None)


@pytest.mark.parametrize(
    ("action_args", "expected_action"),
    [
        ((), "toggle"),
        (("off",), "off"),
        (("status",), "status"),
    ],
)
def test_silent_default_and_other_actions_remain_available(
    action_args: tuple[str, ...],
    expected_action: str,
    tmp_path: Path,
) -> None:
    """Check default toggle, unmute, and status action delegation.

    Parameters: action_args - public silent arguments; expected_action - engine action expected after parsing; tmp_path - pytest temporary directory.
    Returns: None.
    """
    print(f"action_args={action_args}, expected_action={expected_action}, tmp_path={tmp_path}")
    home = tmp_path / "home"
    capture_file = tmp_path / "agent-tts-call.json"
    _install_fake_agent_tts(home, capture_file)

    return_code, diagnostic = _run_silent_command(home, home / ".codex", capture_file, action_args)

    assert return_code == 0, diagnostic
    call = json.loads(capture_file.read_text(encoding="utf-8"))
    assert call["arguments"][:2] == ["silent", expected_action]
    assert call["tracker_state_dir"] == str(home / ".local/state/codex-agent-tracker")
    assert call["announce_workspace"] == "0"
    print(None)


@pytest.mark.parametrize(
    ("action_args", "error_fragment"),
    [
        (("quiet",), "invalid choice"),
        (("on", "extra"), "unrecognized arguments"),
    ],
)
def test_silent_rejects_unknown_and_extra_actions_without_delegating(
    action_args: tuple[str, ...],
    error_fragment: str,
    tmp_path: Path,
) -> None:
    """Check malformed silent actions fail before changing engine state.

    Parameters: action_args - malformed public silent arguments; error_fragment - expected argparse diagnostic; tmp_path - pytest temporary directory.
    Returns: None.
    """
    print(f"action_args={action_args}, tmp_path={tmp_path}")
    home = tmp_path / "home"
    capture_file = tmp_path / "agent-tts-call.json"
    _install_fake_agent_tts(home, capture_file)

    return_code, diagnostic = _run_silent_command(home, home / ".codex", capture_file, action_args)

    assert return_code == 2
    assert error_fragment in diagnostic
    assert not capture_file.exists()
    print(None)
