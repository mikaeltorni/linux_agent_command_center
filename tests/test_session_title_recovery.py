"""Public regressions for a throttled mt_stack launch and late title recovery."""

import pytest
import subprocess
from pathlib import Path

import tracker_sessions as sessions
from acc_model_status_bar import build_model_status_payload
from tracker_project_context import window_title_description

REPORTED_PROMPT = (
    "/goal just like this repo, lets make a new one called mt_stack that we will gradually "
    "add stuff from installation_scripts that are public one. It should have fully funcitonal "
    "installer, also make sure that the repos inside it are independently working too for each "
    "of the usecases like that they are not dependent on the private repos at all. fix all stuff "
    "like this. Also each of the repos should have the selection menu installer too. add SIMPLE "
    "instructions to the agents.md explaining how we are slowly migrating stuff outside of that "
    "and when instructed to transfer a repo to this one, it should fill these conditions for sure. "
    "mt_stack repo should have the MIT license on the first commits and the disclaimer BEFORE "
    "adding any stuff just like some of my public repos same stuff add them there properly. dont "
    "push that repo yet, just transfer the current public repos like programming prompts and codex "
    "claudecode installation etc, you know, scan it, to there. not the ones that are not related "
    "to linux installations either. Also codex fork is part of it describe what it has unique too."
)


@pytest.mark.parametrize("cached", [False, True])
def test_rescan_recovers_late_summary_and_keeps_taskbar_identity(tmp_path, monkeypatch, cached):
    """Recover the original launch through rescan and the public taskbar publisher.

    Parameters: tmp_path - isolated tracker state; monkeypatch - isolated desktop probes;
        cached - whether the later successful AI result has arrived.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} cached={cached}")
    project = str(tmp_path / "installation_scripts")
    fallback = REPORTED_PROMPT.removeprefix('/goal ')[:120]
    entry = sessions.record_session(
        kind="codex", project_path=project, project_name="Installation scripts",
        summary=fallback, tmux_name="acc-codex-mt-stack", session_id="mt-stack",
        launch_env={"CODEX_AGENT_FEATURE_KEY": "launch-mt-stack"},
        copy_prompt=REPORTED_PROMPT, root=tmp_path,
    )
    monkeypatch.setattr(sessions, "remember_session_monitors", lambda *a, **k: 0)
    monkeypatch.setattr(sessions, "_session_worktree_path", lambda row: str(tmp_path / "mt_stack_feat-public-linux-stack"))
    titles = []
    for tick in range(3):
        if cached and tick == 1:
            cache = sessions._feature_label_path(tmp_path, project, "launch-mt-stack")
            cache.parent.mkdir(parents=True)
            cache.write_text("Public repo migration\n")
        sessions.rescan_live_session_titles(
            root=tmp_path, is_live=lambda name: True,
            read_title=lambda name: titles[-1] if titles else "original truncated title...",
            write_title=lambda name, title: titles.append(title),
        )
    persisted = sessions.get_session(entry['id'], root=tmp_path)
    assert persisted['summary'] == ("Public repo migration" if cached else fallback)
    payload = build_model_status_payload(
        [{"kind": "codex", "phase": "RUNNING", "tmux_name": entry['tmux_name']}],
        [persisted], codex_instance_count=1,
    )
    row = payload['providers'][0]['agents'][0]
    assert row['title'] == ("Public repo migration" if cached else fallback)
    assert titles[-1].startswith(row['title'] + ' - '), (titles[-1], row['title'])
    assert titles[-1].endswith('mt_stack_feat-public-linux-stack')
    assert payload['total_running'] == 1
    assert persisted['copy_prompt'] == REPORTED_PROMPT
    print(None)


def test_summary_recovery_preserves_a_concurrent_manual_edit(tmp_path, monkeypatch):
    """Recheck registry ownership after reading the cache and before mutation.

    Parameters: tmp_path - isolated state; monkeypatch - simulated concurrent edit.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    sessions.record_session(
        kind='codex', project_path='/project', project_name='project', summary='(codex)',
        tmux_name='acc-concurrent', session_id='concurrent',
        launch_env={'CODEX_AGENT_FEATURE_KEY': 'launch-concurrent'}, root=tmp_path,
    )

    def read_after_edit(project_path, feature_key, root=None):
        """Simulate F2 completing while the title rescan reads its cached label.

        Parameters: project_path - requested project; feature_key - requested scope;
            root - isolated registry root.
        Returns: earlier generated AI label.
        """
        print(f"project_path={project_path} feature_key={feature_key} root={root}")
        with sessions.locked_registry(root) as document:
            document['sessions']['concurrent']['summary'] = 'My chosen title'
        result = 'Late AI title'
        print(result)
        return result

    monkeypatch.setattr(sessions, 'read_feature_label', read_after_edit)
    monkeypatch.setattr(sessions, 'remember_session_monitors', lambda *a, **k: 0)
    titles = []
    sessions.rescan_live_session_titles(
        root=tmp_path, is_live=lambda name: True, read_title=lambda name: '',
        write_title=lambda name, title: titles.append(title),
    )
    assert sessions.get_session('concurrent', root=tmp_path)['summary'] == 'My chosen title'
    assert titles[0].startswith('My chosen title - ')
    print(None)


def test_title_recovery_modules_install_into_a_clean_home(tmp_path):
    """Exercise both existing deployment paths twice without live side effects.

    Parameters: tmp_path - clean installation destination.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    root = Path(__file__).resolve().parents[1]
    for installer in ['lib/codex_agent_tracker.sh', 'scripts/install_standalone.sh']:
        lines = [line for line in (root / installer).read_text().splitlines()
                 if 'install -D' in line and any(
                     f'"$bin_dir/{name}"' in line
                     for name in ['tracker_sessions.py', 'acc_model_status_bar.py'])]
        assert len(lines) == 2, installer
        script = 'run_as_target() { "$@"; }\n' + '\n'.join(lines + lines)
        subprocess.run(['bash', '-c', script], check=True, env={
            'PATH': '/usr/bin:/bin', 'SCRIPT_DIR': str(root),
            'scripts_source': str(root / 'scripts'), 'bin_dir': str(tmp_path / 'bin'),
        })
        for name in ['tracker_sessions.py', 'acc_model_status_bar.py']:
            assert (tmp_path / 'bin' / name).read_bytes() == (root / 'scripts' / name).read_bytes()
    print(None)


@pytest.mark.parametrize("summary, feature_key, live", [
    ("User supplied title", "launch-mt-stack", True),
    ("(codex)", "", True),
    (REPORTED_PROMPT.removeprefix('/goal ')[:120], "launch-mt-stack", False),
])
def test_recovery_preserves_custom_unscoped_and_inactive_sessions(tmp_path, monkeypatch, summary, feature_key, live):
    """Do not overwrite custom titles or borrow labels from other sessions.

    Parameters: tmp_path - isolated state; monkeypatch - desktop isolation;
        summary - existing title; feature_key - optional session scope; live - session liveness.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} summary={summary} feature_key={feature_key} live={live}")
    project = str(tmp_path / 'project')
    sessions.record_session(
        kind='codex', project_path=project, project_name='project', summary=summary,
        tmux_name='acc-codex-control', session_id='control', copy_prompt=REPORTED_PROMPT,
        launch_env={'CODEX_AGENT_FEATURE_KEY': feature_key}, root=tmp_path,
    )
    cache = sessions._feature_label_path(tmp_path, project, feature_key)
    cache.parent.mkdir(parents=True)
    cache.write_text('Other cached title\n')
    monkeypatch.setattr(sessions, 'remember_session_monitors', lambda *a, **k: 0)
    sessions.rescan_live_session_titles(
        root=tmp_path, is_live=lambda name: live, read_title=lambda name: '',
        write_title=lambda *a: None,
    )
    assert sessions.get_session('control', root=tmp_path)['summary'] == summary
    print(None)


def test_long_description_is_stable_across_window_and_taskbar(tmp_path):
    """Use one repeatable description for long manual and fallback titles.

    Parameters: tmp_path - isolated project path.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    raw = 'A long title with meaningful words ' * 9
    description = window_title_description(raw)
    assert window_title_description(description) == description
    entry = {'summary': raw, 'project_path': str(tmp_path), 'kind': 'codex', 'tmux_name': 'acc-test'}
    title = sessions.session_window_title(entry)
    payload = build_model_status_payload(
        [{'kind': 'codex', 'phase': 'RUNNING', 'tmux_name': 'acc-test'}], [entry], codex_instance_count=1,
    )
    published = payload['providers'][0]['agents'][0]['title']
    assert title.startswith(published + ' - '), (title, published)
    print(None)


@pytest.mark.parametrize('limit', [120, 200, 255])
def test_existing_title_lengths_still_resolve_to_the_same_session(tmp_path, monkeypatch, limit):
    """Keep focused actions working during the transition from legacy short titles.

    Parameters: tmp_path - isolated registry; monkeypatch - deterministic title builder;
        limit - previously published title length.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} limit={limit}")
    sessions.record_session(
        kind='codex', project_path='/project', project_name='project', summary='Long task',
        tmux_name='acc-long', session_id='long', root=tmp_path,
    )
    composed = 'Long task - ' + 'worktree' * 40
    monkeypatch.setattr(sessions, 'session_window_title', lambda entry: composed)
    published = composed[:limit - 3] + '...'
    assert sessions.resolve_transfer_session_by_window_title(published, root=tmp_path)['id'] == 'long'
    assert sessions.resolve_transfer_session_by_window_title('Unrelated terminal', root=tmp_path) is None
    assert sessions.resolve_transfer_session_by_window_title('', root=tmp_path) is None
    print(None)
