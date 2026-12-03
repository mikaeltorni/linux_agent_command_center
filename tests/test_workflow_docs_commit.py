"""Public plan-reader and panel checks for documentation commit progress."""

import pytest

from agent_workflow_status import read_workflow_progress
from kitty_outline_helper import WorkflowProgressSpec


@pytest.mark.parametrize('writing,commit,outer', [
    ('pending', 'pending', 'pending'),
    ('in_progress', 'pending', 'in_progress'),
    ('complete', 'pending', 'in_progress'),
    ('complete', 'in_progress', 'in_progress'),
    ('complete', 'complete', 'complete'),
    ('complete', 'skipped', 'complete'),
    ('skipped', 'skipped', 'skipped'),
])
def test_docs_commit_progress(tmp_path, writing, commit, outer):
    """Expose both docs actions and the current commit without inventing progress.

    Parameters: tmp_path - isolated plan; writing - docs writing status;
        commit - docs commit status; outer - enclosing documentation status.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} writing={writing} commit={commit} outer={outer}')
    plan = tmp_path / 'workflow.md'
    plan.write_text(f'''# Workflow
## Tasks
| Order | Task | Status | Details |
| --- | --- | --- | --- |
| 1 | Establish worktree | complete | isolated |
| 2 | Plan | complete | scoped |
| 3 | Write code | complete | verified |
| 4 | Write documentation | {outer} | README |
## Microsteps
| Step | Phase | Feature | Stage | Action | Status | Evidence |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | Write code | parser | 3.1 | Check public forms | complete | passed |
| 2 | Write code | parser | 3.2 | Implement parser | complete | passed |
| 3 | Write code | parser | 3.3 | Commit parser | complete | abc123 |
| 4 | Write documentation | - | - | Write and verify README.md | {writing} | checked |
| 5 | Write documentation | - | - | Commit documentation | {commit} | docs hash or explicit skip |
''')
    original = plan.read_bytes()
    progress = read_workflow_progress(plan)
    spec = WorkflowProgressSpec(progress.tasks, progress.microsteps)
    text = spec.text()
    if outer != 'skipped':
        assert 'Write and verify README.md' in text
        assert 'Commit documentation' in text
        if writing == 'in_progress':
            assert text.count('Write and verify README.md') == 1
        if writing == 'complete' and commit in {'pending', 'in_progress'}:
            assert '4 Write documentation · Commit documentation · 1 out of 2' in text
        if commit == 'pending':
            assert 'Todo:' in text
        if commit == 'complete':
            assert 'Completed:' in text
        if commit == 'skipped':
            assert 'Skipped: Commit documentation' in text
    else:
        assert 'Todo:' not in text
        assert 'Skipped: Write documentation' in text
    assert progress.counts == (5 + int(writing == 'complete') + int(commit == 'complete'),
                               5 + int(writing != 'skipped') + int(commit != 'skipped'))
    assert plan.read_bytes() == original
    print(None)
