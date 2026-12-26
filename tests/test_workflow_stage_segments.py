"""Public checks for consolidated equal-width workflow stage segments."""

from pathlib import Path


from workflow_stage_segments import workflow_stage_segments
from test_standalone_install_common import installed_tracker_modules


STAGE_COPY = {
    'Investigate': 'Inspect code and logs; reproduce the issue',
    'Plan': 'Choose the change, scope and verification checks',
    'Establish worktree': 'Create an isolated task checkout',
    'Write code': '✓ Tests · ✓ Implementation · ✓ Commit',
    'Write documentation': 'Update, verify and commit the README',
}
STAGE_MARKERS = {
    'complete': '✓',
    'in_progress': '▶',
    'pending': '○',
    'skipped': '⊘',
}


def expected_stage_section(progress):
    """Build the expanded panel's stage block from independent expected copy.

    Parameters: progress - measured workflow progress.
    Returns: blank separator, Stages heading, and one labeled line per stage.
    """
    print(f'progress=<{len(progress.microsteps)} actions>')
    lines = ['', 'Stages:']
    for stage in workflow_stage_segments(progress):
        description = STAGE_COPY[stage.phase]
        if stage.phase == 'Write code':
            labels = []
            for key, name in [('3.1', 'Tests'), ('3.2', 'Implementation'), ('3.3', 'Commit')]:
                statuses = {row.status for row in progress.microsteps if row.stage == key}
                if statuses:
                    symbol = next(mark for status, mark in [('in_progress', '▶'), ('pending', '○'),
                                                            ('complete', '✓'), ('skipped', '⊘')]
                                  if status in statuses)
                    labels.append(f'{symbol} {name}')
            description = ' · '.join(labels) or 'Write tests, code, test and commit each feature'
        marker = STAGE_MARKERS[stage.status]
        lines.append(f'{marker} {stage.label} · {description}')
    print(lines)
    return lines


def multi_repo_plan(tmp_path, skipped_stage=False):
    """Save a two-repository plan with repeated setup and feature cycles.

    Parameters: tmp_path - isolated project root; skipped_stage - omit later
        code stages as explicitly skipped.
    Returns: the absolute session-plan path.
    """
    print(f'tmp_path={tmp_path} skipped_stage={skipped_stage}')
    code_status = 'skipped' if skipped_stage else 'complete'
    source = '''# Workflow
## Goal
Repair both repositories consistently
## Tasks
| Order | Task | Status | Details |
| --- | --- | --- | --- |
| 1 | Investigate | complete | inspected both repositories |
| 2 | Plan | complete | scoped both fixes |
| 3 | Establish worktree | complete | isolated both checkouts |
| 4 | Write code | complete | delivered both features |
| 5 | Write documentation | complete | updated the README |
## Microsteps
| Step | Phase | Feature | Stage | Action | Status | Evidence |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | Investigate | - | - | Inspect first repository | complete | logs read |
| 2 | Plan | - | - | Scope first repository | complete | checks chosen |
| 3 | Establish worktree | - | - | Isolate first repository | complete | checkout linked |
| 4 | Write code | first/repo | 3.1 | Exercise first feature | complete | observed |
| 5 | Write code | first/repo | 3.2 | Implement first feature | complete | observed |
| 6 | Write code | first/repo | 3.3 | Commit first feature | complete | observed |
| 7 | Write code | second/repo | 3.1 | Exercise second feature | complete | observed |
| 8 | Write code | second/repo | 3.2 | Implement second feature | complete | observed |
| 9 | Write code | second/repo | 3.3 | Commit second feature | complete | observed |
| 10 | Investigate | - | - | Inspect second repository | complete | logs read |
| 11 | Plan | - | - | Scope second repository | complete | checks chosen |
| 12 | Establish worktree | - | - | Isolate second repository | complete | checkout linked |
| 13 | Write code | second/repo | 3.1 | Exercise a later feature | complete | observed |
| 14 | Write code | second/repo | 3.2 | Defer code work | {code_status} | recorded |
| 15 | Write code | second/repo | 3.3 | Defer commit work | {code_status} | recorded |
| 16 | Write code | second/repo | 3.1 | Exercise another feature | complete | observed |
| 17 | Write code | second/repo | 3.2 | Implement another feature | complete | observed |
| 18 | Write code | second/repo | 3.3 | Commit another feature | complete | observed |
| 19 | Write documentation | - | - | Verify both READMEs | complete | checked |
| 20 | Write documentation | - | - | Commit both READMEs | complete | delivered |
'''.format(code_status=code_status)
    path = tmp_path / 'tmp' / 'workflow' / 'stages.md'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source)
    print(path)
    return path


def test_installers_deploy_stage_segment_module():
    """Include the shared stage segment module in both tracker installations.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    assert {"workflow_stage_segments.py"} <= installed_tracker_modules()
    print(None)
