"""Public regressions for captions and asynchronous restored-window summaries."""

import json
from concurrent.futures import Future
from pathlib import Path
from unittest.mock import MagicMock

import pytest

import kitty_outline_helper as helper
import tracker_sessions
import workflow_code_summaries as summaries
from agent_workflow_status import read_workflow_progress
from agent_status_publisher import AgentStatusEntry, apply_outlines_from_entries
from datetime import datetime, timezone
from test_workflow_code_summaries import ImmediateExecutor
from test_workflow_feature_cycle import cycle_plan
from test_workflow_stage_segments import expected_stage_section


class DeferredExecutor:
    """Allow cache jobs to finish between independent terminal frame polls."""

    def __init__(self):
        """Create a deterministic background task queue.

        Parameters: self - executor.
        Returns: None.
        """
        print(f'self={object.__repr__(self)}')
        self.jobs = []
        print(None)

    def submit(self, operation, *args):
        """Queue one cache operation without executing it inside the frame refresh.

        Parameters: self - executor; operation - summary/cache task; args - task inputs.
        Returns: unresolved future.
        """
        print(f'self={object.__repr__(self)} operation={operation} args={args}')
        future = Future()
        self.jobs.append((future, operation, args))
        print(future)
        return future

    def finish(self):
        """Complete all queued operations between simulated refresh frames.

        Parameters: self - executor.
        Returns: None.
        """
        print(f'self={object.__repr__(self)}')
        for future, operation, args in self.jobs:
            if not future.done():
                future.set_result(operation(*args))
        print(None)


@pytest.mark.parametrize('stage,title', [('3.1', 'Write tests'), ('3.2', 'Write code'), ('3.3', 'Commit')])
@pytest.mark.parametrize('second,major', [(False, 3), (True, 4)])
def test_caption_omits_internal_feature_identifier(tmp_path, stage, title, second, major):
    """Show only numbered action and progress rather than redundant feature IDs.

    Parameters: tmp_path - independent plan; stage - selected action; title - action name;
        second - whether later feature is active; major - displayed feature number.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} stage={stage} title={title} second={second} major={major}')
    path = cycle_plan(tmp_path, stage=stage, second=second)
    source = path.read_text().replace('parser', 'F1').replace('integration', 'F2')
    path.write_text(source)
    progress = read_workflow_progress(path)
    done = (3 if second else 0) + int(stage[-1]) - 1
    expected = f'{major}.{stage[-1]} {title} · {done} out of 6'
    assert progress.label == expected
    assert helper.WorkflowProgressSpec(progress.tasks, progress.microsteps).text().splitlines() == [
        expected, *expected_stage_section(progress)]
    assert [s.feature for s in progress.microsteps if s.stage == '3.2'] == ['F1', 'F2']
    assert path.read_text() == source
    print(None)


def test_restored_frames_keep_cached_summaries_between_other_sessions(tmp_path, monkeypatch):
    """Restore multiple real panel sources and retain their descriptions on every poll.

    Parameters: tmp_path - isolated plans/cache; monkeypatch - offline summary/X11 substitutes.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} monkeypatch={monkeypatch}')
    paths = [cycle_plan(tmp_path, name='first'), cycle_plan(tmp_path, second=True, name='second')]
    generated = MagicMock(return_value='Parser support')

    def summarize_fixture(action, project):
        """Count summary requests for the plans created in this test.

        Parameters: action - requested description; project - plan's project root.
        Returns: fixture summary for owned plans or an empty result.
        """
        print(f'action={action} project={project}')
        result = generated(action, project) if Path(project) == tmp_path else ''
        print(result)
        return result

    monkeypatch.setattr(summaries, 'summarize_code_action', summarize_fixture)
    cache = tmp_path / 'cache.sqlite3'
    original = {path: path.read_bytes() for path in paths}
    initial = summaries.WorkflowCodeSummaries(executor=ImmediateExecutor(), cache_path=cache)
    for path in paths:
        assert len(initial.read(path)) == 2
    assert generated.call_count == 4
    generated.reset_mock()
    executor = DeferredExecutor()
    restored = summaries.WorkflowCodeSummaries(executor=executor, cache_path=cache)
    monkeypatch.setattr(helper, 'read_workflow_code_summaries', restored.read)
    monkeypatch.setattr(helper, 'read_plan_estimate', lambda source: {})
    hosts = []
    for path in paths:
        host = helper.OutlineFrameHost.__new__(helper.OutlineFrameHost)
        host.workflow = MagicMock(spec=None)
        host.workflow_project = ''
        host._workflow_checked_at = 0
        host.set_workflow_project(str(path))
        hosts.append(host)
    executor.finish()
    # Alternate windows in both orders after jobs resolve, matching the actual
    # helper's geometry loop. No sleeps or synchronous cache substitutions.
    for order in (hosts, list(reversed(hosts)), hosts):
        for host in order:
            host._workflow_checked_at = float('-inf')
            host._refresh_workflow()
            spec = host.workflow.update_spec.call_args.args[0]
            assert 'Parser support' in spec.text()
            if host.workflow_project == str(paths[1]):
                assert 'Completed:\n3 · Parser support' in spec.text()
        executor.finish()
    assert len(executor.jobs) == 4
    generated.assert_not_called()
    # A changed action drops only that source's obsolete revision, leaving the
    # other window visible. Existing descriptions survive without a new LLM call.
    paths[0].write_text(paths[0].read_text().replace('| parser | 3.2 | Update parser \\| dispatch',
                                                  '| parser | 3.2 | Updated parser support'))
    hosts[0]._workflow_checked_at = float('-inf')
    hosts[0]._refresh_workflow()
    hosts[1]._workflow_checked_at = float('-inf')
    hosts[1]._refresh_workflow()
    assert 'Parser support' in hosts[1].workflow.update_spec.call_args.args[0].text()
    executor.finish()
    assert generated.call_count == 1
    assert paths[1].read_bytes() == original[paths[1]]
    print(None)


def test_followup_cycle_updates_existing_feature_summary(tmp_path, monkeypatch):
    """Accept a complete focused repair cycle without suppressing all summaries.

    Parameters: tmp_path - isolated workflow; monkeypatch - offline summarizer.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} monkeypatch={monkeypatch}')
    path = cycle_plan(tmp_path, second=True)
    reader = summaries.WorkflowCodeSummaries(executor=ImmediateExecutor())
    generated = MagicMock(side_effect=lambda action, project: action)
    monkeypatch.setattr(summaries, 'summarize_code_action', generated)
    assert len(reader.read(path)) == 2
    source = path.read_text()
    for i, stage in enumerate(('3.1', '3.2', '3.3')):
        source += f'| {8+i} | Write code | parser | {stage} | Repair parser edge case | pending | followup |\n'
    path.write_text(source)
    rows = reader.read(path)
    assert [(row['number'], row['summary']) for row in rows] == [
        ('3.2', 'Repair parser edge case'), ('4.2', 'Update parser | dispatch')]
    assert rows[0]['status'] == 'pending'
    assert generated.call_count == 3
    assert path.read_text() == source
    print(None)


def test_restoration_routes_private_plan_and_retains_child_environment(tmp_path, monkeypatch):
    """Pass saved workflow metadata through session restoration and outline routing.

    Parameters: tmp_path - independent registry/project; monkeypatch - fake native/tmux effects.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} monkeypatch={monkeypatch}')
    project = tmp_path / 'project'
    plan = cycle_plan(project, name='first')
    root = tmp_path / 'state'
    tracker_sessions.record_session(kind='codex', project_path=str(project), project_name='project',
        summary='Saved task', tmux_name='acc-codex-first', session_id='first',
        launch_env={'ACC_WORKFLOW_FILE': str(plan)}, launch_command=['/bin/codex', '/goal Initial prompt'],
        runtime_session_id='runtime-first', tracker_executable='/bin/agent-command-center', root=root)
    create = MagicMock(return_value=0)
    monkeypatch.setattr(tracker_sessions, 'tmux_has_session', lambda name: False)
    monkeypatch.setattr(tracker_sessions, 'create_tmux_agent_session', create)
    assert tracker_sessions.restore_session('first', root=root)
    argv = create.call_args.args[2]
    assert json.loads(argv[argv.index('--env-json') + 1])['ACC_WORKFLOW_FILE'] == str(plan)
    assert '--cd' in argv and 'resume' in argv and 'runtime-first' in argv
    row = tracker_sessions.get_session('first', root=root)
    syncer = MagicMock()
    entry = AgentStatusEntry(key='restored', phase='DONE', last_activity_at=datetime.now(timezone.utc),
                            kind='codex', tmux_name='acc-codex-first', project_path=str(project))
    apply_outlines_from_entries([entry], outline_sync=syncer, registry_rows=[row])
    assert syncer.sync.call_args.kwargs['workflow_projects'] == {'acc-codex-first': str(plan)}
    assert row['launch_env']['ACC_WORKFLOW_FILE'] == str(plan)
    print(None)
