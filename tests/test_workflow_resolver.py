"""Measure integrated feature cycles across the tracker, Kitty and taskbar."""

import pytest

from acc_model_status_bar import agent_workflow_payload
from agent_task_estimation import _timing_actions
from agent_workflow_status import read_workflow_progress
from outline_panel import PanelHost
from workflow_stage_segments import workflow_progress_blocks, workflow_payload_stages

START = ['Prepare', 'Check', 'Implement', 'Test']
FINISH = ['Docs', 'Commit', 'Resolver']
FIX = ['Debug', 'Repair', 'Test']
HEADER = """## Tasks
| 1 | Investigate | complete | - |
| 2 | Plan | complete | - |
| 3 | Write code | in_progress | - |
## Microsteps
"""


@pytest.fixture
def plan(tmp_path):
    """Allocate a private plan in the supported project workflow directory.
    Parameters: tmp_path - isolated project.
    Returns: the absolute plan path.
    """
    print(f'tmp_path={tmp_path}')
    path = tmp_path / 'tmp/workflow/session.md'
    path.parent.mkdir(parents=True)
    print(path)
    return path


def displays(plan):
    """Read the same session through the tracker and native taskbar publisher.
    Parameters: plan - saved session plan.
    Returns: parsed workflow and published status.
    """
    print(f'plan={plan}')
    row = {'id': 'session', 'project_path': str(plan.parents[2]), 'launch_env': {'ACC_WORKFLOW_FILE': str(plan)}}
    result = read_workflow_progress(plan), agent_workflow_payload(row)
    print('result=<workflow and status>')
    return result


def cycle(key, actions, active, offset=0):
    """Build consecutive feature rows around one active step.
    Parameters: key - module and feature; actions - ordered work; active - current index; offset - preceding rows.
    Returns: Markdown microsteps.
    """
    print(f'key={key} actions={actions} active={active} offset={offset}')
    rows = []
    for index, action in enumerate(actions):
        status = 'complete' if index < active else 'in_progress' if index == active else 'pending'
        rows.append(f'| {index + offset + 1} | Write code | {key} | 3.{index} | {action} {key} | {status} | - |')
    result = '\n'.join(rows) + '\n'
    print(result)
    return result


@pytest.mark.parametrize('middle, active, label', [
    ([], 4, 'Write documentation'), ([], 5, 'Commit'), ([], 6, 'Resolver'),
    (FIX, 4, 'Debug'), (FIX, 9, 'Resolver'),
    (FINISH + FIX, 7, 'Debug'), (FINISH + FIX, 10, 'Write documentation'),
    (FINISH + FIX + FIX, 15, 'Resolver'), (FINISH + FIX + FINISH + FIX, 18, 'Resolver'),
])
def test_feature_stages(plan, middle, active, label):
    """Keep local test failures and integration retries inside the same feature.
    Parameters: plan - isolated session plan; middle - repair rounds; active - stage index; label - expected caption.
    Returns: None.
    """
    print(f'plan={plan} middle={middle} active={active} label={label}')
    actions = START + middle + FINISH
    plan.write_text(HEADER + cycle('api/export', START + FINISH, 7) + cycle('web/export', actions, active, 7))
    progress, payload = displays(plan)
    caption = f'4.{active} {label} · {active + 7} out of {len(actions) + 7}'
    assert payload['label'] == progress.label == caption
    for blocks in (workflow_progress_blocks(progress), workflow_payload_stages(payload['segments'])):
        assert [b.phase for b in blocks] == ['Investigate', 'Plan', 'Write code', 'Write code']
        assert [(b.feature, len(b.steps)) for b in blocks[2:]] == [('api/export', 7), ('web/export', len(actions))]
        assert blocks[-1].steps[active] == (f'3.{active}', 'in_progress')
        assert blocks[-1].description.count('✗ Resolver') == middle.count('Resolver')
        assert blocks[-1].description.count('✗ Testing') == middle.count('Debug') - middle.count('Resolver')
    history = [a['owner'] for a in _timing_actions(progress) if a['feature'] == 'web/export']
    assert history.count('Write code/resolver') == history.count('Write code/docs') == actions.count('Resolver')
    host = PanelHost()
    host.set_workflow_project(str(plan))
    assert host.workflow.spec.text(False) == caption
    details = ' '.join(host.workflow.spec.text().split())
    assert details.count('✗ Resolver') == middle.count('Resolver')
    assert details.count('✗ Testing') == middle.count('Debug') - middle.count('Resolver')
    assert '4 · web · Implement web/export' in details
    print(None)


def test_parent_integrates_worker(plan):
    """Keep parent integration and repairs visible over a completed worker file.
    Parameters: plan - isolated session plan.
    Returns: None.
    """
    print(f'plan={plan}')
    agents = plan.with_suffix('.agents')
    agents.mkdir()
    worker = cycle('api/export', START + FINISH, 7).replace('Resolver api/export | complete', 'Resolver api/export | skipped')
    (agents / 'api.md').write_text('## Microsteps\n' + worker)
    for actions, active, status in [(START + FINISH, 6, 'pending'), (START + FINISH, 6, 'in_progress'),
                                    (START + FINISH + FIX + FINISH, 12, 'in_progress')]:
        parent = cycle('api/export', actions, active).replace('in_progress', status)
        plan.write_text(HEADER + parent)
        progress, payload = displays(plan)
        assert payload['label'] == progress.label == f'3.{active} Resolver · {active} out of {active + 1}'
        assert len(payload['segments']) == 3
        assert payload['segments'][-1]['steps'][f'3.{active}'] == status
    print(None)


def test_worker_keeps_original_block(plan):
    """Preserve the parent's module order and pending resolver while a worker tests.
    Parameters: plan - isolated session plan.
    Returns: None.
    """
    print(f'plan={plan}')
    agents = plan.with_suffix('.agents')
    agents.mkdir()
    api = cycle('api/export', START + FINISH, -1)
    web = cycle('web/export', START + FINISH, -1, 7)
    plan.write_text(HEADER + api + web)
    worker = cycle('api/export', START + FIX + FINISH, 6).replace('Resolver api/export | pending', 'Resolver api/export | skipped')
    (agents / 'api.md').write_text('## Microsteps\n' + worker)
    progress, payload = displays(plan)
    assert payload['label'] == progress.label == '3.6 Run tests · 6 out of 17'
    assert payload['segments'][2]['feature'] == 'api/export'
    assert payload['segments'][2]['steps']['3.9'] == 'pending'
    print(None)


def test_parallel_owners(plan, monkeypatch):
    """Show owners inside active steps and return integration to the parent.
    Parameters: plan - isolated session plan; monkeypatch - stub desktop resources.
    Returns: None.
    """
    print(f"plan={plan} monkeypatch={monkeypatch}")
    from unittest.mock import MagicMock
    from types import SimpleNamespace
    from test_afk_indicator_common import _load_afk_module
    afk = _load_afk_module("owner_cards")
    monkeypatch.setattr(afk, "provider_icon", lambda *args: None)
    monkeypatch.setattr(afk.tkfont, "Font", lambda **kwargs: SimpleNamespace(measure=lambda text: len(text)*8))
    agents = plan.with_suffix(".agents")
    agents.mkdir()
    actions = START + FINISH
    plan.write_text(HEADER.replace("Plan | complete", "Plan | in_progress").replace("code | in_progress", "code | pending"))
    assert displays(plan)[1]["segments"][1]["owner"] == "A1"
    for name, key, active in [("S2-api", "api/export", 1), ("S1-web", "web/export", 4)]:
        (agents / (name + ".md")).write_text("## Microsteps\n" + cycle(key, actions, active))
    for active, expected in [(-1, ["S2", "S1"]), (6, ["A1", "S1"]), (7, ["S1"])]:
        plan.write_text(HEADER + cycle("api/export", actions, active) + cycle("web/export", actions, -1, 7))
        payload = displays(plan)[1]
        assert [s["owner"] for s in payload["segments"] if "owner" in s] == expected
        canvas = MagicMock()
        afk.draw_dashboard(canvas, {"entries": [{"phase": "RUNNING", "kind": "codex", "workflow": payload}]}, (1600, 900))
        labels = [c for c in canvas.create_text.call_args_list if c.kwargs.get("tags") == "workflow-owner"]
        assert [c.kwargs["text"] for c in labels] == expected
        for label in labels:
            x, y = label.args
            assert any(a < x < b and top < y < bottom for a, top, b, bottom in
                       (r.args for r in canvas.create_rectangle.call_args_list if r.kwargs.get("tags") == "workflow-pulse"))
    (agents / "S1-web.md").rename(agents / "legacy.md")
    assert displays(plan)[1]["segments"][-1]["owner"] == "S1"
    assert afk.owner_color("#37d3be", 0) != afk.owner_color("#37d3be", 1.5)
    print(None)


def test_dotted_antigravity_steps(plan):
    """Show each saved stage when Antigravity puts its number in Step.
    Parameters: plan - isolated tracked session.
    Returns: None.
    """
    print(f'plan={plan}')
    header = HEADER + """| Step | Phase | Feature | Stage | Action | Status | Evidence |
| --- | --- | --- | --- | --- | --- | --- |
| 1.1 | Investigate | issue | Investigate | Inspect | complete | - |
| 1.2 | Investigate | issue | Investigate | Reproduce | complete | - |
| 2.1 | Plan | patch | Plan | Scope | complete | - |
"""
    stages = ['Worktree', 'Checks', 'Code', 'Testing', 'Docs', 'Commit', 'Resolver']
    actions = ['Create branch', 'Reproduce', 'Implement', 'Run tests', 'Review docs', 'Commit', 'Merge and verify']
    host = PanelHost()
    for active, title in [(3, 'Run tests'), (6, 'Resolver')]:
        rows = []
        for index, (stage, action) in enumerate(zip(stages, actions)):
            state = 'complete' if index < active else 'in_progress' if index == active else 'pending'
            rows.append(f'| 3.{index} | Write code | patch | {stage} | {action} | {state} | - |')
        content = header + '\n'.join(rows) + '\n'
        plan.write_text(content)
        progress, payload = displays(plan)
        host.set_workflow_project(str(plan))
        caption = f'3.{active} {title} · {active} out of 7'
        assert host.workflow.spec.text(False) == payload['label'] == progress.label == caption, active
        assert [s.step for s in progress.microsteps] == list(range(1, 11))
        assert progress.microsteps[-1].evidence == '-'
        block = payload['segments'][-1]
        assert progress.microsteps[-1].feature == 'patch' and block['owner'] == 'A1'
        assert len(block['steps']) == 7 and block['steps'][f'3.{active}'] == 'in_progress'
        assert plan.read_text() == content
    plan.write_text(content + rows[-1] + '\n' + rows[1].replace('3.1', '3.01') + '\n'
                    + rows[1].replace('3.1', '3.8').replace('Checks', 'Unknown') + '\n')
    assert len(displays(plan)[0].microsteps) == 10
    # A handover can leave integer IDs and a second feature using the same stage.
    plan.write_text(content + '| 1 | Write code | peer | 3.0 | Prepare | pending | - |\n'
                    + '| 3.1 | Write code | peer | Checks | Inspect | pending | - |\n')
    progress, payload = displays(plan)
    assert len(set(s.step for s in progress.microsteps)) == len(progress.microsteps) == 12
    assert progress.microsteps[-2].step == 1
    assert payload['segments'][-1]['steps'] == {'3.0': 'pending', '3.1': 'pending'}
    print(None)
