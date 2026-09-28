"""Exercise unread task selection through the public CLI without touching X11."""

import json
import subprocess
import shutil
from pathlib import Path
from dataclasses import replace

import pytest

import acc_window_select
from acc_window_index import IndexedWindow, publish_window_index


def seed(tmp_path, monkeypatch, phases=('DONE', 'DONE'), unread=(True, True)):
    """Publish matching taskbar, lifecycle, acknowledgement and window fixtures."""
    monkeypatch.setenv('AGENT_COMMAND_CENTER_STATE_DIR', str(tmp_path))
    windows = [IndexedWindow(f'n{i}', i, 100 + i, 0, i * 640, 0, 640, 480)
               for i in range(1, len(phases) + 1)]
    entries = [dict(note_id=f'n{i}', key=f'k{i}', tmux_name=f'acc-{i}', phase=phase)
               for i, phase in enumerate(phases, 1)]
    agents = [dict(key=f'k{i}', tmux_name=f'acc-{i}', session_id=f's{i}', phase=phase,
                   last_worked_at=f'completion-{i}') for i, phase in enumerate(phases, 1)]
    (tmp_path / 'agent_status_snapshot.json').write_text(json.dumps({'entries': entries}))
    (tmp_path / 'model_status_bar.json').write_text(json.dumps({'providers': [{'agents': agents}]}))
    (tmp_path / 'model-status-unread.json').write_text(json.dumps([
        [f's{i}', dict(phase=phase, unread=seen, completedAt=f'completion-{i}')]
        for i, (phase, seen) in enumerate(zip(phases, unread), 1)]))
    publish_window_index(windows, tmp_path / 'outline_window_index.json')
    return windows


def runner(*, desktop=0, active=999, rejected=()):
    """Capture focus argv and simulate workspace/focus probes."""
    calls = []
    def run(argv, **kwargs):
        calls.append(argv)
        value = str(desktop if argv[1] == 'get_desktop' else active)
        status = int(argv[1] == 'windowactivate' and int(argv[-1]) in rejected)
        return subprocess.CompletedProcess(argv, status, stdout=value, stderr='')
    return calls, run


def invoke(run, args=('--next-unviewed',)):
    return acc_window_select.main(args, which=lambda _: '/usr/bin/xdotool', run=run)


def focused(calls):
    return [int(call[-1]) for call in calls if call[1] == 'windowactivate']


def test_focus_only_finished_unviewed_tasks(tmp_path, monkeypatch):
    seed(tmp_path, monkeypatch, phases=('RUNNING', 'WAITING', 'DONE', 'DONE'),
         unread=(True, True, False, True))
    calls, run = runner()
    assert invoke(run) == 0
    assert focused(calls) == [104]


def test_current_focus_is_already_viewed(tmp_path, monkeypatch):
    seed(tmp_path, monkeypatch)
    calls, run = runner(active=101)
    assert invoke(run) == 0
    assert focused(calls) == [102]


def test_repeated_presses_do_not_wait_for_taskbar_poll(tmp_path, monkeypatch):
    seed(tmp_path, monkeypatch)
    calls, run = runner()
    assert invoke(run) == 0
    assert invoke(run) == 0
    assert invoke(run) == 1
    assert focused(calls) == [101, 102]
    # This command never mutates the taskbar owner's acknowledgement file.
    assert all(row[1]['unread'] for row in json.loads(
        (tmp_path / 'model-status-unread.json').read_text()))


def test_failed_focus_is_not_acknowledged(tmp_path, monkeypatch):
    seed(tmp_path, monkeypatch, phases=('DONE',), unread=(True,))
    calls, run = runner(rejected=(101,))
    assert invoke(run) == 1
    calls, run = runner()
    assert invoke(run) == 0
    assert focused(calls) == [101]


def test_new_completion_rearms_a_viewed_task(tmp_path, monkeypatch):
    seed(tmp_path, monkeypatch, phases=('DONE',), unread=(False,))
    calls, run = runner()
    assert invoke(run) == 1
    payload = tmp_path / 'model_status_bar.json'
    data = json.loads(payload.read_text())
    data['providers'][0]['agents'][0]['last_worked_at'] = 'later-completion'
    payload.write_text(json.dumps(data))
    assert invoke(run) == 0
    assert focused(calls) == [101]


@pytest.mark.parametrize('filename', ['model_status_bar.json', 'agent_status_snapshot.json',
                                      'model-status-unread.json'])
def test_corrupt_inputs_fail_without_focusing(tmp_path, monkeypatch, filename):
    seed(tmp_path, monkeypatch)
    (tmp_path / filename).write_text('{broken')
    calls, run = runner()
    assert invoke(run) == 1
    assert focused(calls) == []


def test_missing_ack_file_uses_the_taskbar_first_seen_rule(tmp_path, monkeypatch):
    seed(tmp_path, monkeypatch)
    (tmp_path / 'model-status-unread.json').unlink()
    calls, run = runner()
    assert invoke(run) == 0
    assert focused(calls) == [101]


def test_unknown_workspace_does_not_guess(tmp_path, monkeypatch):
    seed(tmp_path, monkeypatch)
    calls, run = runner(desktop='unknown')
    assert invoke(run) == 1
    assert focused(calls) == []


def test_cleared_workspace_advances_to_next_workspace(tmp_path, monkeypatch):
    windows = seed(tmp_path, monkeypatch)
    publish_window_index([replace(w, desktop=3) for w in windows],
                         tmp_path / 'outline_window_index.json')
    calls, run = runner(desktop=0)
    assert invoke(run) == 0
    assert focused(calls) == [101]


@pytest.mark.parametrize('args', [('--next-unviewed', '1'),
                                  ('--next-unviewed', '--move', 'left'),
                                  ('--next-unviewed', '--list')])
def test_conflicting_modes_are_usage_errors(tmp_path, monkeypatch, args):
    seed(tmp_path, monkeypatch)
    calls, run = runner()
    with pytest.raises(SystemExit) as exc:
        invoke(run, args)
    assert exc.value.code == 2
    assert not calls


def test_installed_selector_imports_and_runs_in_clean_home(tmp_path):
    """Exercise the shipped import graph without a checkout or GUI commands."""
    root = Path(__file__).resolve().parents[1]
    installer = (root / "lib/codex_agent_tracker.sh").read_text()
    bin_dir = tmp_path / ".local/bin"
    bin_dir.mkdir(parents=True)
    for module in ("acc_logging_utils.py", "acc_window_grid.py", "acc_window_index.py",
                   "acc_unviewed_tasks.py", "acc_window_select.py"):
        assert f'"$scripts_source/{module}" "$bin_dir/{module}"' in installer
        shutil.copyfile(root / "scripts" / module, bin_dir / module)
    result = subprocess.run(
        ["/usr/bin/python3", str(bin_dir / "acc_window_select.py"), "--help"],
        cwd=tmp_path, env={"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"},
        capture_output=True, text=True, check=True)
    assert "--next-unviewed" in result.stdout
    assert "--move" in result.stdout and "--list" in result.stdout


def test_new_completion_rearms_local_cycle_acknowledgement(tmp_path, monkeypatch):
    seed(tmp_path, monkeypatch, phases=("DONE",), unread=(True,))
    calls, run = runner()
    assert invoke(run) == 0
    assert invoke(run) == 1
    payload = tmp_path / "model_status_bar.json"
    data = json.loads(payload.read_text())
    data["providers"][0]["agents"][0]["last_worked_at"] = "new-turn"
    payload.write_text(json.dumps(data))
    assert invoke(run) == 0
    assert focused(calls) == [101, 101]


def test_cycle_uses_published_badges_not_file_or_geometry_order(tmp_path, monkeypatch):
    windows = seed(tmp_path, monkeypatch, phases=("DONE", "DONE", "DONE"),
                   unread=(True, True, True))
    # Published badges outrank JSON insertion order and raw root coordinates.
    windows = [replace(windows[2], number=1, x=4000),
               replace(windows[0], number=3, x=0),
               replace(windows[1], number=2, x=2000)]
    publish_window_index([windows[1], windows[2], windows[0]],
                         tmp_path / "outline_window_index.json")
    calls, run = runner()
    assert invoke(run) == 0
    assert invoke(run) == 0
    assert invoke(run) == 0
    assert focused(calls) == [103, 102, 101]


def test_current_workspace_clears_before_advancing_and_wraps(tmp_path, monkeypatch):
    windows = seed(tmp_path, monkeypatch, phases=("DONE",) * 5, unread=(True,) * 5)
    windows = [replace(windows[0], desktop=4, number=2),
               replace(windows[1], desktop=4, number=1),
               replace(windows[2], desktop=7, number=1),
               replace(windows[3], desktop=1, number=1),
               replace(windows[4], desktop=5, number=1)]
    publish_window_index(windows, tmp_path / "outline_window_index.json")
    calls, run = runner(desktop=4)
    assert invoke(run) == 0
    assert invoke(run) == 0
    # Changing desktop probe simulates windowactivate switching workspaces.
    assert focused(calls) == [102, 101]
    calls2, run = runner(desktop=4)
    assert invoke(run) == 0
    assert focused(calls2) == [105]
    calls3, run = runner(desktop=5)
    assert invoke(run) == 0
    assert focused(calls3) == [103]
    calls4, run = runner(desktop=7)
    assert invoke(run) == 0
    assert invoke(run) == 1
    assert focused(calls4) == [104]


def test_no_unread_tasks_anywhere_keeps_focus_and_workspace(tmp_path, monkeypatch):
    windows = seed(tmp_path, monkeypatch, unread=(False, False))
    publish_window_index([windows[0], replace(windows[1], desktop=5)],
                         tmp_path / "outline_window_index.json")
    calls, run = runner(desktop=4)
    assert invoke(run) == 1
    assert focused(calls) == []
    assert all(call[1] in ("get_desktop", "getactivewindow") for call in calls)


def test_real_workspace_from_index_outranks_taskbar_catalog(tmp_path, monkeypatch):
    windows = seed(tmp_path, monkeypatch)
    publish_window_index([replace(windows[0], desktop=7), replace(windows[1], desktop=5)],
                         tmp_path / "outline_window_index.json")
    payload = tmp_path / "model_status_bar.json"
    data = json.loads(payload.read_text())
    for agent in data["providers"][0]["agents"]:
        agent["workspace"] = 1
    payload.write_text(json.dumps(data))
    calls, run = runner(desktop=4)
    assert invoke(run) == 0
    assert focused(calls) == [102]


def test_cycle_enters_queue_when_no_application_window_is_focused(tmp_path, monkeypatch):
    """Desktop/overview focus has no application id but still has a workspace."""
    seed(tmp_path, monkeypatch)
    calls, run = runner(active="no-active-window")
    assert invoke(run) == 0
    assert focused(calls) == [101]
