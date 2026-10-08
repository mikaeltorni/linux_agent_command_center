"""Check ACC's shared background preservation integration."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_monitor_startup_uses_shared_preservation():
    """Use the shared recorder while keeping agent history unlimited.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    source = (ROOT / "lib/codex_agent_tracker.sh").read_text()
    assert 'tmux_background_output.py' in source
    assert 'tmux-background-output' in source
    assert '--archive-dir' in source
    assert 'scrollback/monitor' in source
    assert '"\\$background_output" start' in source
    assert '2147483647' not in source  # global history belongs to agent launcher
    sessions = (ROOT / "scripts/tracker_sessions.py").read_text()
    assert 'SESSION_HISTORY_LIMIT = 2_147_483_647' in sessions
    print(None)


def test_runtime_preinstall_copies_shared_recorder():
    """Install recording independently of optional provider selections.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    source = (ROOT / "scripts/install_standalone.sh").read_text()
    preinstall = source[source.index('preinstall_agent_command_center_runtime() {'):source.index('preinstall_agent_command_center_runtime() {') + 2200]
    assert 'tmux_background_output.py' in preinstall
    assert 'tmux-background-output' in preinstall
    print(None)
