"""Public checks for skipping unread completed-task reviews."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

import acc_skip_review
from acc_unviewed_tasks import unviewed_tasks
from test_acc_unviewed_tasks import seed
from test_acc_hotkeys import (
    WINDOW_SELECT,
    _bash,
    _list_file,
    _select_slot,
    _slot_file,
)

ROOT = Path(__file__).resolve().parents[1]


def test_next_unviewed_task_is_acknowledged_without_focus(tmp_path, monkeypatch):
    """Ctrl+Enter acknowledges the next queued completion without opening it.

    Parameters: tmp_path - isolated tracker state directory; monkeypatch -
    pytest fixture for replacing the active-window probe.

    Returns: None.
    """
    print(f"tmp_path={tmp_path!r} monkeypatch={object.__repr__(monkeypatch)}")
    windows = seed(
        tmp_path,
        monkeypatch,
        phases=("DONE", "DONE"),
        unread=(False, True),
    )
    active_id = windows[0].x11_id
    commands = []
    monkeypatch.setattr(
        acc_skip_review, "active_window_id", lambda **_kwargs: active_id
    )
    monkeypatch.setattr(acc_skip_review, "current_desktop", lambda **_kwargs: 0)

    result = acc_skip_review.main(
        [],
        which=lambda _name: None,
        run=lambda *args, **kwargs: commands.append((args, kwargs)),
    )

    viewed = json.loads((tmp_path / "window-cycle-viewed.json").read_text())
    assert result == 0
    assert viewed == {"s2": "completion-2"}
    assert commands == []
    print(None)


def test_empty_queue_preserves_ack_state(tmp_path, monkeypatch):
    """A queue without completed unread tasks remains unchanged.

    Parameters: tmp_path - isolated tracker state directory; monkeypatch -
    pytest fixture for replacing the active-window probe.

    Returns: None.
    """
    print(f"tmp_path={tmp_path!r} monkeypatch={object.__repr__(monkeypatch)}")
    windows = seed(tmp_path, monkeypatch, phases=("RUNNING",), unread=(True,))
    ack_path = tmp_path / "model-status-unread.json"
    original_ack = ack_path.read_text(encoding="utf-8")
    monkeypatch.setattr(
        acc_skip_review,
        "active_window_id",
        lambda **_kwargs: windows[0].x11_id,
    )
    monkeypatch.setattr(acc_skip_review, "current_desktop", lambda **_kwargs: 0)

    result = acc_skip_review.main([], which=lambda _name: None)

    assert result == 1
    assert not (tmp_path / "window-cycle-viewed.json").exists()
    assert ack_path.read_text(encoding="utf-8") == original_ack
    print(None)


def test_unknown_workspace_preserves_unread_completion(tmp_path, monkeypatch):
    """An unknown workspace leaves the unread completion queue untouched.

    Parameters: tmp_path - isolated tracker state directory; monkeypatch -
    pytest fixture for environment and active-window probe changes.

    Returns: None.
    """
    print(f"tmp_path={tmp_path!r} monkeypatch={object.__repr__(monkeypatch)}")
    seed(tmp_path, monkeypatch, phases=("DONE",), unread=(True,))
    ack_path = tmp_path / "model-status-unread.json"
    original_ack = ack_path.read_text(encoding="utf-8")
    monkeypatch.setattr(acc_skip_review, "current_desktop", lambda **_kwargs: None)

    result = acc_skip_review.main([], which=lambda _name: None)

    assert result == 1
    assert not (tmp_path / "window-cycle-viewed.json").exists()
    assert ack_path.read_text(encoding="utf-8") == original_ack
    print(None)


def test_legacy_completion_can_be_skipped_and_new_timestamp_rearms(
    tmp_path, monkeypatch
):
    """An empty legacy timestamp is saved and a later timestamp is eligible.

    Parameters: tmp_path - isolated tracker state directory; monkeypatch -
    pytest fixture for environment, active-window, and workspace probe changes.

    Returns: None.
    """
    print(f"tmp_path={tmp_path!r} monkeypatch={object.__repr__(monkeypatch)}")
    windows = seed(tmp_path, monkeypatch, phases=("DONE",), unread=(True,))
    payload_path = tmp_path / "model_status_bar.json"
    payload = json.loads(payload_path.read_text(encoding="utf-8"))
    payload["providers"][0]["agents"][0]["last_worked_at"] = ""
    payload_path.write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setattr(
        acc_skip_review,
        "active_window_id",
        lambda **_kwargs: 999,
    )
    monkeypatch.setattr(acc_skip_review, "current_desktop", lambda **_kwargs: 0)

    assert acc_skip_review.main([], which=lambda _name: None) == 0
    viewed = json.loads((tmp_path / "window-cycle-viewed.json").read_text())
    assert viewed == {"s1": ""}
    assert unviewed_tasks(windows, None) == []

    payload["providers"][0]["agents"][0]["last_worked_at"] = "later-completion"
    payload_path.write_text(json.dumps(payload), encoding="utf-8")
    assert len(unviewed_tasks(windows, None)) == 1
    print(None)


@pytest.mark.parametrize("argv", [["extra"], ["--unknown"]])
def test_extra_arguments_are_rejected_without_state_change(
    tmp_path, monkeypatch, argv
):
    """Unexpected words and options fail before the completion is acknowledged.

    Parameters: tmp_path - isolated tracker state directory; monkeypatch -
    pytest fixture for environment setup; argv - unexpected CLI words.

    Returns: None.
    """
    print(
        f"tmp_path={tmp_path!r} monkeypatch={object.__repr__(monkeypatch)} argv={argv!r}"
    )
    seed(tmp_path, monkeypatch, phases=("DONE",), unread=(True,))
    ack_path = tmp_path / "model-status-unread.json"
    original_ack = ack_path.read_text(encoding="utf-8")

    with pytest.raises(SystemExit) as raised:
        acc_skip_review.main(argv, which=lambda _name: None)

    assert raised.value.code == 2
    assert not (tmp_path / "window-cycle-viewed.json").exists()
    assert ack_path.read_text(encoding="utf-8") == original_ack
    print(None)


def test_installed_skip_review_module_is_copied(tmp_path, monkeypatch):
    """The tracker install ships the new CLI with its existing import graph.

    Parameters: tmp_path - isolated pretend home; monkeypatch - pytest fixture
    for the environment setup used by the seeded tracker state.

    Returns: None.
    """
    print(f"tmp_path={tmp_path!r} monkeypatch={object.__repr__(monkeypatch)}")
    tracker = (ROOT / "lib/codex_agent_tracker.sh").read_text(encoding="utf-8")
    standalone = (ROOT / "scripts/install_standalone.sh").read_text(encoding="utf-8")
    assert '"$scripts_source/acc_skip_review.py" "$bin_dir/acc_skip_review.py"' in tracker
    assert "configure_codex_agent_tracker" in standalone

    bin_dir = tmp_path / ".local/bin"
    bin_dir.mkdir(parents=True)
    modules = (
        "acc_skip_review.py",
        "acc_unviewed_tasks.py",
        "acc_window_select.py",
        "acc_window_index.py",
        "acc_window_grid.py",
        "acc_logging_utils.py",
    )
    for module in modules:
        shutil.copyfile(ROOT / "scripts" / module, bin_dir / module)
    result = subprocess.run(
        ["/usr/bin/python3", str(bin_dir / "acc_skip_review.py"), "--help"],
        cwd=tmp_path,
        env={"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=True,
    )
    assert "Skip review of the next unread completed ACC task" in result.stdout

    windows = seed(tmp_path, monkeypatch, phases=("DONE", "DONE"), unread=(False, True))
    xdotool = tmp_path / "xdotool-bin/xdotool"
    xdotool.parent.mkdir()
    xdotool.write_text(
        "#!/bin/sh\n"
        "case \"$1\" in\n"
        "  get_desktop) printf '0\\n' ;;\n"
        "  getactivewindow) printf '101\\n' ;;\n"
        "esac\n",
        encoding="utf-8",
    )
    xdotool.chmod(0o755)
    launched = subprocess.run(
        ["/usr/bin/python3", str(bin_dir / "acc_skip_review.py")],
        cwd=tmp_path,
        env={
            "HOME": str(tmp_path),
            "PATH": f"{xdotool.parent}:/usr/bin:/bin",
            "AGENT_COMMAND_CENTER_STATE_DIR": str(tmp_path),
        },
        capture_output=True,
        text=True,
        check=True,
    )
    viewed = json.loads((tmp_path / "window-cycle-viewed.json").read_text())
    assert launched.returncode == 0
    assert viewed == {"s2": "completion-2"}
    assert len(windows) == 2
    print(None)


def test_skip_review_binding_install_and_uninstall(tmp_path):
    """Ctrl+Enter installs the next-task skip-review action and is removed.

    Parameters: tmp_path - isolated home containing fake GSettings state.

    Returns: None.
    """
    print(f"tmp_path={tmp_path!r}")
    (tmp_path / "bin").mkdir(exist_ok=True)
    _bash(
        f'acc_install_window_select_hotkeys "{tmp_path}/bin"',
        tmp_path,
        extra_lib=WINDOW_SELECT,
    )
    slot = _select_slot("skip-review")
    assert slot in _list_file(tmp_path)
    assert _slot_file(tmp_path, slot, "binding").read_text() == "<Control>Return"
    assert _slot_file(tmp_path, slot, "command").read_text() == (
        f"{tmp_path}/bin/acc-skip-review"
    )
    wrapper = tmp_path / "bin/acc-skip-review"
    assert wrapper.stat().st_mode & 0o111
    assert 'exec python3 "${HOME}/.local/bin/acc_skip_review.py" "$@"' in (
        wrapper.read_text(encoding="utf-8")
    )

    _bash(
        f'acc_uninstall_window_select_hotkeys "{tmp_path}/bin"',
        tmp_path,
        extra_lib=WINDOW_SELECT,
    )
    assert slot not in _list_file(tmp_path)
    assert not wrapper.exists()
    print(None)
