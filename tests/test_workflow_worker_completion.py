"""Public progress and Kitty regressions for delegated read-only checks."""

import os
import time

import pytest

from agent_workflow_status import record_workflow_request
from outline_panel import PanelHost
from test_workflow_resolver import FINISH, START, cycle, displays, plan
from workflow_stage_segments import workflow_payload_stages, workflow_progress_blocks


PARENT = """## Tasks
| 1 | Investigate | complete | - |
| 2 | Plan | in_progress | - |
| 3 | Write code | skipped | Read-only |
## Microsteps
| 1 | Investigate | - | - | Inspect scope | complete | - |
| 2 | Plan | - | - | Review results | in_progress | - |
"""
FEATURES = ('app/runtime', 'app/build', 'app/verification')


def worker(feature, check):
    """Report one delegated review without edits or integration.
    Parameters: feature - assigned key; check - status of the inspection.
    Returns: the worker's seven-row Markdown report.
    """
    print(f'feature={feature} check={check}')
    rows = cycle(feature, START + FINISH, 7).replace('| complete |', '| skipped |')
    result = '## Microsteps\n' + rows.replace(f'Check {feature} | skipped', f'Check {feature} | {check}')
    print('result=<worker report>')
    return result


@pytest.mark.parametrize('prior_workers', [False, True])
def test_read_only_workers_finish_during_planning(plan, prior_workers):
    """Keep the current checks visible through worker, parent and turn transitions.
    Parameters: plan - isolated session plan; prior_workers - include abandoned files from an earlier request.
    Returns: None.
    """
    print(f'plan={plan} prior_workers={prior_workers}')
    agents = plan.with_suffix('.agents')
    agents.mkdir()
    start = time.time() - 60
    if prior_workers:
        plan.write_text(PARENT)
        old = agents / 'S1-old.md'
        old.write_text('## Microsteps\n' + cycle('old/code', START + FINISH, -1)
                       + cycle('old/guide', START + FINISH, 5, 7).replace('Write code', 'Write documentation'))
        for path in (old, plan):
            os.utime(path, (start - 10, start - 10))
    assert record_workflow_request(plan, start, new_plan=True)
    plan.write_text(PARENT)
    paths = [agents / f'S{i}-review.md' for i in range(1, 4)]
    for path, feature in zip(paths, FEATURES):
        path.write_text(worker(feature, 'in_progress'))
    running, payload = displays(plan)
    assert payload['active_subagents'] == 3
    assert {s.owner for s in running.microsteps if s.feature in FEATURES} == {'S1', 'S2', 'S3'}
    for path, feature in zip(paths, FEATURES):
        path.write_text(worker(feature, 'complete'))
    # A continuation retains this plan even though the workers predate the latest turn.
    assert record_workflow_request(plan, time.time() + 1, continuation=True)
    host = PanelHost()
    for finished in (False, True):
        if finished:
            plan.write_text(PARENT.replace('in_progress', 'complete'))
        progress, payload = displays(plan)
        assert progress.stage == ('Complete' if finished else 'Plan')
        assert progress.counts == (payload['completed'], payload['total']) == (4 + finished, 5)
        assert payload.get('active_subagents', 0) == 0
        assert payload['task_complete'] is finished
        for blocks in (workflow_progress_blocks(progress), workflow_payload_stages(payload['segments'])):
            assert [(b.feature, b.status) for b in blocks[2:]] == [(key, 'complete') for key in FEATURES]
            for block in blocks[2:]:
                assert dict(block.steps) == {f'3.{i}': 'complete' if i == 1 else 'skipped' for i in range(7)}
        host.set_workflow_project(str(plan))
        text = host.workflow.spec.text()
        assert 'old/' not in text and 'Todo:' not in text
        for feature in FEATURES:
            assert f'Check {feature}' in text.partition('Completed:')[2]
    if prior_workers:
        assert old.exists()
    print(None)
