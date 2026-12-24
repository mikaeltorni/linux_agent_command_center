"""Public checks for feature labels on recorded edited worktrees."""

import subprocess

import agent_status_publisher as publisher


def linked_worktree(tmp_path, name):
    """Create a repository with one linked task worktree.

    Parameters: tmp_path - isolated directory; name - repository name.
    Returns: the linked worktree root.
    """
    print(f'tmp_path={tmp_path} name={name}')
    repo, linked = tmp_path / name, tmp_path / f'{name}-task'
    subprocess.run(['git', 'init', '-q', str(repo)], check=True)
    subprocess.run(['git', '-C', str(repo), '-c', 'user.name=Test', '-c', 'user.email=test@example.com',
                    'commit', '-qm', 'base', '--allow-empty'], check=True)
    subprocess.run(['git', '-C', str(repo), 'worktree', 'add', '-qb', 'task', str(linked)], check=True)
    print(linked)
    return linked


def test_snapshot_publishes_the_feature_of_each_worktree(tmp_path, monkeypatch):
    """Publish labels from parent, subagent and archived plans without changing the path list.

    Parameters: tmp_path - isolated Git and plan directory; monkeypatch - environment isolation.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} monkeypatch={monkeypatch}')
    monkeypatch.setenv('ACC_TRACKER_STATE_DIR', str(tmp_path / 'state'))
    first, second, plain = (linked_worktree(tmp_path, name) for name in ('app', 'web', 'plain'))
    plan = tmp_path / 'state' / 'workflow' / 'tracked.md'
    (plan.parent / 'tracked.agents').mkdir(parents=True)
    plan.write_text(f'## Edited worktrees\n- `{first}` | app/export\n- {first} | app/import\n- `{plain}`\n')
    (plan.parent / 'tracked.agents' / 'web.md').write_text(f'## Edited worktrees\n- {second} | web/menu\n')
    launch = {'id': 'tracked', 'kind': 'claude', 'tmux_name': 'acc-claude-tracked',
              'project_path': str(tmp_path / 'app'), 'launch_env': {'ACC_WORKFLOW_FILE': str(plan)}}
    expected = {str(first): 'app/export, app/import', str(second): 'web/menu'}
    for archived in (False, True):
        if archived:
            plan.rename(plan.with_name('tracked.123.previous.md'))
            (plan.parent / 'tracked.agents').rename(plan.parent / 'tracked.123.previous.agents')
            plan.write_text('# Workflow\n')
        entry, = publisher.build_agent_status_entries(
            {'agents': {}}, [launch], tmux_has_session=lambda _: True,
            capture_pane=lambda _: '', tmux_session_starts=lambda: {})
        row = entry.as_dict()
        assert row['review_worktrees'] == sorted(map(str, (first, second, plain)))
        assert row['review_worktree_features'] == expected
    print(None)
