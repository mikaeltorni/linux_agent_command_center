"""Offline public workflow summary and rendered-panel checks."""

from concurrent.futures import Future
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from test_workflow_feature_cycle import cycle_plan
from test_workflow_stage_segments import expected_stage_section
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
    assert text.splitlines() == [
        progress.label, '3 · Parser support', *expected_stage_section(progress),
        '', 'Todo:', '4 · Dispatcher integration']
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
    assert WorkflowProgressSpec(progress.tasks, progress.microsteps, code_summaries=rows).text().splitlines() == [
        progress.label, *expected_stage_section(progress)]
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
    expected = [progress.label, '3 · Parser support', *expected_stage_section(progress),
                '', 'Todo:', '4 · Dispatcher integration']
    assert display.place.call_args.args[4] == 14 + len(expected) * 14 + 2 * helper.BANNER_PAD_Y
    assert [call.args[5] for call in xft.XftDrawStringUtf8.call_args_list] == [
        line.encode() for line in expected]
    assert [call.args[4] for call in xft.XftDrawStringUtf8.call_args_list] == [
        helper.BANNER_PAD_Y + 11 + 14 + i * 14 for i in range(len(expected))]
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
    assert spec.text().splitlines()[1:] == [
        '4 · Parser integration', *expected_stage_section(progress),
        '', 'Completed:', '3 · Parser integration']
    path.write_text(path.read_text().replace('in_progress', 'complete').replace('pending', 'complete'))
    progress = read_workflow_progress(path)
    rows = reader.read(path)
    text = WorkflowProgressSpec(progress.tasks, progress.microsteps, code_summaries=rows).text()
    assert text.splitlines() == [
        *expected_stage_section(progress)[1:], '', 'Completed:',
        '3 · Parser integration', '4 · Parser integration']
    # A reverted completion must immediately leave the completed list.
    path.write_text(path.read_text().replace('| parser | 3.2 | Update parser \\| dispatch | complete |',
                                            '| parser | 3.2 | Update parser \\| dispatch | pending |'))
    progress = read_workflow_progress(path)
    text = WorkflowProgressSpec(progress.tasks, progress.microsteps, code_summaries=reader.read(path)).text()
    assert text.splitlines() == [
        *expected_stage_section(progress)[1:], '', 'Todo:', '3 · Parser integration',
        '', 'Completed:', '4 · Parser integration']
    print(None)


def test_durable_cache_refreshes_only_changed_code_text(tmp_path, monkeypatch):
    """Reuse results across restarts and refresh only the edited feature action.

    Parameters: tmp_path - isolated plan/cache; monkeypatch - offline LLM.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} monkeypatch={monkeypatch}')
    path = cycle_plan(tmp_path)
    cache = tmp_path / 'cache' / 'summaries.sqlite3'
    generate = MagicMock(side_effect=lambda action, project: 'Summary ' + action)
    monkeypatch.setattr(summaries, 'summarize_code_action', generate)
    reader = summaries.WorkflowCodeSummaries(executor=ImmediateExecutor(), cache_path=cache)
    original = path.read_bytes()
    reader.read(path)
    first = reader.read(path)
    assert generate.call_count == 2
    assert cache.exists()
    assert path.read_bytes() == original
    restarted = summaries.WorkflowCodeSummaries(executor=ImmediateExecutor(), cache_path=cache)
    assert restarted.read(path) == first
    assert restarted.read(path) == first
    assert generate.call_count == 2
    # Status, evidence, tests, commit rows and whitespace are not feature description edits.
    changed = path.read_text().replace('observed', 'verified').replace('in_progress', 'complete')
    changed = changed.replace('| parser | 3.1 | Update parser \\| dispatch', '| parser | 3.1 | More tests')
    changed = changed.replace('| parser | 3.3 | Update parser \\| dispatch', '| parser | 3.3 | Commit tests')
    changed = changed.replace('| integration | 3.2 | Update parser \\| dispatch', '| integration | 3.2 | Update   parser \\| dispatch')
    path.write_text(changed)
    refreshed = restarted.read(path)
    assert refreshed[0]['status'] == 'complete'
    assert refreshed[0]['summary'] == first[0]['summary']
    assert generate.call_count == 2
    changed = changed.replace('| integration | 3.2 | Update   parser \\| dispatch', '| integration | 3.2 | Add live refresh')
    path.write_text(changed)
    refreshed = restarted.read(path)
    assert generate.call_count == 3
    assert refreshed[0]['summary'] == first[0]['summary']
    assert refreshed[1]['summary'] == 'Summary Add live refresh'
    assert path.read_text() == changed
    # A second session's feature must never borrow this session's label.
    other = cycle_plan(tmp_path, name='other')
    assert len(restarted.read(other)) == 2
    assert generate.call_count == 5
    assert restarted.read(path) == refreshed
    assert generate.call_count == 5
    print(None)


@pytest.mark.parametrize('state', ['missing', 'blank', 'invalid', 'plan_pending', 'plan_active', 'missing_commit', 'duplicate_code', 'stale', 'relative'])
def test_no_generation_before_valid_authored_plan(tmp_path, monkeypatch, state):
    """Avoid spending LLM calls on missing, incomplete, stale or malformed plans.

    Parameters: tmp_path - isolated cache/plan; monkeypatch - offline LLM; state - unavailable plan form.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} monkeypatch={monkeypatch} state={state}')
    import time
    from agent_workflow_status import record_workflow_request
    path = cycle_plan(tmp_path)
    original = path.read_text()
    if state == 'missing':
        path.unlink()
    elif state == 'blank':
        path.write_text('')
    elif state == 'invalid':
        path.write_text('## Tasks\n| 1 | Plan | complete | scope |\n' + original.split('## Microsteps')[1])
    elif state in {'plan_pending', 'plan_active'}:
        status = 'pending' if state == 'plan_pending' else 'in_progress'
        path.write_text(original.replace('| 2 | Plan | complete |', f'| 2 | Plan | {status} |'))
    elif state == 'missing_commit':
        path.write_text('\n'.join(line for line in original.splitlines() if '| parser | 3.3 |' not in line))
    elif state == 'duplicate_code':
        path.write_text(original + '| 8 | Write code | parser | 3.2 | Duplicate code | pending | later |\n')
    elif state == 'stale':
        assert record_workflow_request(path, time.time() + 10)
    elif state == 'relative':
        path = Path('relative/tmp/workflow.md')
    before = path.read_bytes() if path.exists() else None
    generate = MagicMock(return_value='Generated label')
    monkeypatch.setattr(summaries, 'summarize_code_action', generate)
    reader = summaries.WorkflowCodeSummaries(executor=ImmediateExecutor(), cache_path=tmp_path / 'cache.sqlite3')
    assert reader.read(path) == ()
    assert reader.read(path) == ()
    generate.assert_not_called()
    assert (path.read_bytes() if path.exists() else None) == before
    if state in {'plan_pending', 'plan_active', 'missing_commit', 'duplicate_code', 'invalid'}:
        path.write_text(original)
        assert len(reader.read(path)) == 2
        assert generate.call_count == 2
    print(None)


@pytest.mark.parametrize('raised', [False, True])
def test_failed_generation_is_attempted_once_per_revision(tmp_path, monkeypatch, raised):
    """Persist unavailable results so polling or restart cannot repeat a failed request.

    Parameters: tmp_path - isolated plan/cache; monkeypatch - offline failed LLM; raised - whether generation raises.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} monkeypatch={monkeypatch} raised={raised}')
    path = cycle_plan(tmp_path)
    cache = tmp_path / 'cache.sqlite3'
    generate = MagicMock(side_effect=RuntimeError('service unavailable')) if raised else MagicMock(return_value='')
    monkeypatch.setattr(summaries, 'summarize_code_action', generate)
    for _ in range(3):
        reader = summaries.WorkflowCodeSummaries(executor=ImmediateExecutor(), cache_path=cache)
        assert all(row['summary'] == '' for row in reader.read(path))
    assert generate.call_count == 2
    path.write_text(path.read_text().replace('| parser | 3.2 | Update parser \\| dispatch', '| parser | 3.2 | Updated action'))
    reader.read(path)
    assert generate.call_count == 3
    print(None)


def test_background_readers_claim_one_request_and_remain_nonblocking(tmp_path, monkeypatch):
    """Share cache claims between readers without stalling the first tracked frame.

    Parameters: tmp_path - isolated plan/cache; monkeypatch - blocking fake LLM.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} monkeypatch={monkeypatch}')
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    path = cycle_plan(tmp_path)
    path.write_text('\n'.join(line for line in path.read_text().splitlines() if '| integration |' not in line))
    cache = tmp_path / 'cache.sqlite3'
    entered, release = Event(), Event()
    def generate(action, project):
        """Hold one summary request until two independent readers have polled.

        Parameters: action - code text; project - launch project.
        Returns: the fake feature label.
        """
        print(f'action={action} project={project}')
        entered.set()
        assert release.wait(5)
        print('Parser support')
        return 'Parser support'
    mocked = MagicMock(side_effect=generate)
    monkeypatch.setattr(summaries, 'summarize_code_action', mocked)
    with ThreadPoolExecutor(max_workers=2) as executor:
        one = summaries.WorkflowCodeSummaries(executor=executor, cache_path=cache)
        two = summaries.WorkflowCodeSummaries(executor=ImmediateExecutor(), cache_path=cache)
        try:
            initial = one.read(path)
            assert initial[0]['summary'] == ''
            assert entered.wait(2)
            assert two.read(path)[0]['summary'] == ''
            assert mocked.call_count == 1
        finally:
            release.set()
    assert one.read(path)[0]['summary'] == 'Parser support'
    two.read(path)
    assert two.read(path)[0]['summary'] == 'Parser support'
    assert mocked.call_count == 1
    print(None)


def test_frame_refresh_isolates_missing_invalid_and_second_plan(tmp_path, monkeypatch):
    """Replace initial panels with summaries and isolate a second session on refresh.

    Parameters: tmp_path - isolated plan paths; monkeypatch - offline X11 and LLM.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} monkeypatch={monkeypatch}')
    import kitty_outline_helper as helper
    generate = MagicMock(return_value='Parser support')
    monkeypatch.setattr(summaries, 'summarize_code_action', generate)
    reader = summaries.WorkflowCodeSummaries(executor=ImmediateExecutor(), cache_path=tmp_path / 'cache.sqlite3')
    monkeypatch.setattr(helper, 'read_workflow_code_summaries', reader.read)
    monkeypatch.setattr(helper, 'read_plan_estimate', lambda source: {})
    first = tmp_path / 'tmp' / 'workflow' / 'first.md'
    host = helper.OutlineFrameHost.__new__(helper.OutlineFrameHost)
    host.workflow = MagicMock(spec=None)
    host.workflow_project = ''
    host._workflow_checked_at = 0
    host.set_workflow_project(str(first))
    assert host.workflow.update_spec.call_args.args[0].text() == 'Awaiting plan'
    first.parent.mkdir(parents=True, exist_ok=True)
    first.write_text('not a plan')
    host._refresh_workflow()
    assert host.workflow.update_spec.call_args.args[0].text() == 'Awaiting plan'
    generate.assert_not_called()
    cycle_plan(tmp_path, name='first')
    host._refresh_workflow()
    assert host.workflow.update_spec.call_args.args[0].text().splitlines()[1] == '3 · Parser support'
    other = cycle_plan(tmp_path, name='other')
    host.set_workflow_project(str(other))
    assert generate.call_count == 4
    # A follow-up request keeps the saved plan visible (no stuck awaiting label)
    # and still refuses new LLM generations for the superseded plan.
    from agent_workflow_status import record_workflow_request
    import time
    assert record_workflow_request(other, time.time() + 10)
    host._refresh_workflow()
    refreshed = host.workflow.update_spec.call_args.args[0].text()
    assert refreshed != 'Investigate · Awaiting plan'
    assert refreshed.splitlines()[0].startswith('3.2 Write code')
    assert 'Parser support' not in refreshed
    assert generate.call_count == 4
    print(None)


@pytest.mark.parametrize('stage,description', [('3.1', '3 · Parser support'), ('3.2', '3 · Parser support'), ('3.3', '3 · Parser support')])
def test_current_code_description_avoids_repeating_caption_number(tmp_path, stage, description):
    """Show the current whole feature number during any active substep.

    Parameters: tmp_path - isolated plan; stage - active cycle stage; description - expected second row.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} stage={stage} description={description}')
    progress = read_workflow_progress(cycle_plan(tmp_path, stage=stage))
    rows = ({'number': '3.2', 'summary': 'Parser support', 'status': 'in_progress'},
            {'number': '4.2', 'summary': 'Dispatcher integration', 'status': 'pending'})
    text = WorkflowProgressSpec(progress.tasks, progress.microsteps, code_summaries=rows).text()
    assert text.splitlines() == [
        progress.label, description, *expected_stage_section(progress),
        '', 'Todo:', '4 · Dispatcher integration']
    print(None)
