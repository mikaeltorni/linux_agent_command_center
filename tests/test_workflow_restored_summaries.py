"""Public regressions for captions and asynchronous restored-window summaries."""

import json
from concurrent.futures import Future
from unittest.mock import MagicMock


import tracker_sessions
from agent_status_publisher import AgentStatusEntry, apply_outlines_from_entries
from datetime import datetime, timezone
from test_workflow_feature_cycle import cycle_plan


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
