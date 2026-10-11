"""Offline public workflow summary and rendered-panel checks."""

from concurrent.futures import Future
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from test_workflow_feature_cycle import cycle_plan
from agent_workflow_status import read_workflow_progress
from kitty_outline_helper import WorkflowProgressSpec
import workflow_code_summaries as summaries


class ImmediateExecutor:
    """Execute submitted summary work deterministically without external effects."""

    def submit(self, fn, *args):
        """Run the submitted operation and return its resolved future.

        Parameters: self - executor; fn - callable; args - operation arguments.
        Returns: completed future containing the result or exception.
        """
        print(f'self={object.__repr__(self)} fn={fn} args={args}')
        future = Future()
        try:
            future.set_result(fn(*args))
        except Exception as exc:
            future.set_exception(exc)
        print(future)
        return future


def test_code_descriptions_use_shared_goal_summary_service(tmp_path, monkeypatch):
    """Summarize only code actions and render independent feature numbers below the bar.

    Parameters: tmp_path - isolated plans; monkeypatch - offline service substitutions.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} monkeypatch={monkeypatch}')
    path = cycle_plan(tmp_path)
    source = path.read_text().replace('Update parser \\| dispatch | in_progress', 'Add parser | in_progress')
    source = source.replace('| integration | 3.2 | Update parser \\| dispatch', '| integration | 3.2 | Connect dispatcher')
    path.write_text(source)
    run = MagicMock(side_effect=[MagicMock(returncode=0, stdout='{"status":"ok","label":"Parser support"}'),
                                 MagicMock(returncode=0, stdout='{"status":"ok","label":"Dispatcher integration"}')])
    monkeypatch.setattr(summaries.shutil, 'which', lambda name: '/mock/kitty-terminal-description')
    monkeypatch.setattr(summaries.subprocess, 'run', run)
    monkeypatch.setenv('AGENT_COMMAND_CENTER_USE_EXTERNAL_KITTY_DESCRIPTION', '1')
    reader = summaries.WorkflowCodeSummaries(executor=ImmediateExecutor())
    rows = reader.read(path)
    rows = reader.read(path)
    assert [(r['number'], r['summary']) for r in rows] == [('3.2', 'Parser support'), ('4.2', 'Dispatcher integration')]
    assert run.call_count == 2
    assert [call.args[0][1] for call in run.call_args_list] == ['describe', 'describe']
    assert [call.args[0][3] for call in run.call_args_list] == ['Add parser', 'Connect dispatcher']
    assert all('--model' not in call.args[0] for call in run.call_args_list)
    progress = read_workflow_progress(path)
    text = WorkflowProgressSpec(progress.tasks, progress.microsteps, code_summaries=rows).text()
    assert text.splitlines()[0] == progress.label
    assert text.splitlines()[1:] == ['3.2 · Parser support', '4.2 · Dispatcher integration']
    assert path.read_text() == source
    print(None)


@pytest.mark.parametrize('payload,rc', [('garbage', 0), ('[]', 0), ('{"status":"no_key"}', 0), ('{"status":"ok","label":""}', 0), ('{}', 1)])
def test_unavailable_summary_preserves_progress(tmp_path, monkeypatch, payload, rc):
    """Keep the measured panel usable when the summary service cannot provide a label.

    Parameters: tmp_path - isolated plan; monkeypatch - offline service; payload - invalid response; rc - return code.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} monkeypatch={monkeypatch} payload={payload} rc={rc}')
    path = cycle_plan(tmp_path)
    monkeypatch.setattr(summaries.shutil, 'which', lambda name: '/mock/kitty-terminal-description')
    monkeypatch.setattr(summaries.subprocess, 'run', lambda *args, **kw: MagicMock(returncode=rc, stdout=payload))
    monkeypatch.setenv('AGENT_COMMAND_CENTER_USE_EXTERNAL_KITTY_DESCRIPTION', '1')
    reader = summaries.WorkflowCodeSummaries(executor=ImmediateExecutor())
    reader.read(path)
    rows = reader.read(path)
    assert len(rows) == 2
    assert all(row['summary'] == '' for row in rows)
    progress = read_workflow_progress(path)
    assert WorkflowProgressSpec(progress.tasks, progress.microsteps, code_summaries=rows).text() == progress.label
    print(None)


def test_summary_lines_have_real_panel_height(tmp_path, monkeypatch):
    """Paint multiline captions in a panel tall enough for every description.

    Parameters: tmp_path - isolated plan; monkeypatch - fake X11 drawing.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} monkeypatch={monkeypatch}')
    import kitty_outline_helper as helper
    progress = read_workflow_progress(cycle_plan(tmp_path))
    rows = ({'number': '3.2', 'summary': 'Parser support', 'status': 'in_progress'},
            {'number': '4.2', 'summary': 'Dispatcher integration', 'status': 'pending'})
    display = MagicMock()
    display.text_extents.return_value = (240, 14, 11)
    display.xft_color.return_value = helper.XftColor()
    banner = helper.TerminalBannerHost(display, 'n1', align='right', y_offset=42)
    banner.spec = WorkflowProgressSpec(progress.tasks, progress.microsteps, code_summaries=rows)
    banner.win, banner._draw = 10, object()
    banner._ensure_window = lambda: True
    xft = MagicMock()
    monkeypatch.setattr(helper, '_XFT', xft)
    monkeypatch.setattr(helper, '_X11', MagicMock())
    banner.place(100, 200, 800, 4, None, None, now=1)
    assert display.place.call_args.args[4] == 14 + 3 * 14 + 2 * helper.BANNER_PAD_Y
    assert [call.args[5] for call in xft.XftDrawStringUtf8.call_args_list] == [
        progress.label.encode(), '3.2 · Parser support'.encode(), '4.2 · Dispatcher integration'.encode()]
    assert [call.args[4] for call in xft.XftDrawStringUtf8.call_args_list] == [helper.BANNER_PAD_Y + 11 + 14 + i * 14 for i in range(3)]
    print(None)


def test_installer_deploys_summary_module():
    """Include the summary reader in clean tracker installations.

    Parameters: none.
    Returns: None.
    """
    print('parameters=none')
    source = (Path(__file__).resolve().parents[1] / 'lib' / 'codex_agent_tracker.sh').read_text()
    assert '"$scripts_source/workflow_code_summaries.py" "$bin_dir/workflow_code_summaries.py"' in source
    print(None)


def test_completed_features_list_tracks_each_code_row(tmp_path, monkeypatch):
    """List each completed code feature even while another feature is still running.

    Parameters: tmp_path - isolated plan; monkeypatch - offline summary generation.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} monkeypatch={monkeypatch}')
    path = cycle_plan(tmp_path, second=True)
    monkeypatch.setattr(summaries, 'summarize_code_action', lambda action, project: 'Parser integration')
    reader = summaries.WorkflowCodeSummaries(executor=ImmediateExecutor())
    reader.read(path)
    rows = reader.read(path)
    progress = read_workflow_progress(path)
    spec = WorkflowProgressSpec(progress.tasks, progress.microsteps, code_summaries=rows)
    assert spec.text().splitlines()[1:] == ['4.2 · Parser integration', 'Completed:', '3.2 · Parser integration']
    path.write_text(path.read_text().replace('in_progress', 'complete').replace('pending', 'complete'))
    progress = read_workflow_progress(path)
    rows = reader.read(path)
    text = WorkflowProgressSpec(progress.tasks, progress.microsteps, code_summaries=rows).text()
    assert text.splitlines() == ['Complete', 'Completed:', '3.2 · Parser integration', '4.2 · Parser integration']
    # A reverted completion must immediately leave the completed list.
    path.write_text(path.read_text().replace('| parser | 3.2 | Update parser \\| dispatch | complete |',
                                            '| parser | 3.2 | Update parser \\| dispatch | pending |'))
    progress = read_workflow_progress(path)
    text = WorkflowProgressSpec(progress.tasks, progress.microsteps, code_summaries=reader.read(path)).text()
    assert text.splitlines()[1:] == ['3.2 · Parser integration', 'Completed:', '4.2 · Parser integration']
    print(None)
