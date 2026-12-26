"""Public checks for session-wide skill reads without inspecting instruction bodies."""

from datetime import datetime, timezone
import importlib
import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from agent_workflow_status import read_workflow_progress
from kitty_outline_helper import WorkflowProgressSpec
from test_workflow_feature_cycle import cycle_plan
from test_standalone_install_common import installed_tracker_modules


def record_call(path, call_id, command, *, nested=False, exit_code=0):
    """Append an executed read and its result to an isolated native transcript.

    Parameters: path - transcript file; call_id - tool identifier; command - shell input;
        nested - use the code-mode envelope; exit_code - result status, or None for pending.
    Returns: None.
    """
    print(f'path={path} call_id={call_id} command={command} nested={nested} exit_code={exit_code}')
    call = {'type': 'custom_tool_call' if nested else 'function_call', 'name': 'exec' if nested else 'exec_command',
            'call_id': call_id}
    call['input' if nested else 'arguments'] = (
        'text(await tools.exec_command(' + json.dumps({'cmd': command}) + '));'
        if nested else json.dumps({'cmd': command}))
    with path.open('a') as stream:
        stream.write(json.dumps({'type': 'response_item', 'payload': call}) + '\n')
        if exit_code is not None:
            output = json.dumps({'exit_code': exit_code, 'output': 'contents deliberately omitted'})
            if nested:
                output = repr([{'type': 'input_text', 'text': output}])
            stream.write(json.dumps({'type': 'response_item', 'payload': {
                'type': 'custom_tool_call_output' if nested else 'function_call_output',
                'call_id': call_id, 'output': output}}) + '\n')
    print(None)


def session_fixture(tmp_path, name='first'):
    """Create one exact-account transcript and private workflow assignment.

    Parameters: tmp_path - isolated fixture root; name - session identity.
    Returns: registry entry and transcript path.
    """
    print(f'tmp_path={tmp_path} name={name}')
    home = tmp_path / name / 'codex'
    root = home / 'sessions' / '2026' / '10' / '16'
    root.mkdir(parents=True)
    transcript = root / f'rollout-test-{name}.jsonl'
    transcript.touch()
    project = tmp_path / 'project'
    entry = {'id': name, 'kind': 'codex', 'runtime_session_id': name,
             'project_path': str(project), 'tmux_name': f'acc-{name}',
             'launch_env': {'CODEX_HOME': str(home), 'ACC_WORKFLOW_FILE': str(project / 'tmp' / 'workflow' / f'{name}.md')}}
    result = (entry, transcript)
    print(result)
    return result


def test_session_accumulates_actual_reads_and_survives_restart(tmp_path):
    """Deduplicate successful path reads over prompts, incremental scans and missing old logs.

    Parameters: tmp_path - isolated accounts and durable tracker state.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    import session_skills as skills
    entry, path = session_fixture(tmp_path)
    state = tmp_path / 'state'
    record_call(path, 'one', 'cat /skills/prompt_engineering/SKILL.md', nested=True)
    record_call(path, 'again', 'sed -n "1,200p" /skills/prompt_engineering/SKILL.md')
    assert skills.session_skill_reads([entry], state_dir=state)[0] == ['prompt_engineering']
    with path.open('a') as stream:
        stream.write(json.dumps({'type': 'event_msg', 'payload': {'type': 'user_message', 'message': 'next prompt'}}) + '\n')
    record_call(path, 'two', 'head -100 /skills/skill2/SKILL.md')
    assert skills.session_skill_reads([entry], state_dir=state)[0] == ['prompt_engineering', 'skill2']
    importlib.reload(skills)
    assert skills.session_skill_reads([entry], state_dir=state)[0] == ['prompt_engineering', 'skill2']
    path.unlink()
    assert skills.session_skill_reads([entry], state_dir=state)[0] == ['prompt_engineering', 'skill2']
    assert skills.workflow_skill_reads(entry['launch_env']['ACC_WORKFLOW_FILE'], state_dir=state) == ['prompt_engineering', 'skill2']
    other, other_path = session_fixture(tmp_path, 'other')
    record_call(other_path, 'third', 'cat /skills/skill3/SKILL.md')
    assert skills.session_skill_reads([other], state_dir=state)[0] == ['skill3']
    assert skills.workflow_skill_reads(other['launch_env']['ACC_WORKFLOW_FILE'], state_dir=state) == ['skill3']
    assert skills.workflow_skill_reads(entry['launch_env']['ACC_WORKFLOW_FILE'], state_dir=state) == ['prompt_engineering', 'skill2']
    print(None)


@pytest.mark.parametrize('command', [
    'echo /skills/mentioned/SKILL.md', 'ls /skills/listed/SKILL.md',
    'rg --files /skills/searched/SKILL.md', 'test -f /skills/checked/SKILL.md',
    'cat /skills/example/README.md', 'cat /skills/missing/SKILL.md',
])
def test_mentions_searches_and_failed_reads_do_not_load_skills(tmp_path, command):
    """Reject incidental paths and failed reads while retaining earlier successful evidence.

    Parameters: tmp_path - isolated account; command - non-read or failed-read command.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} command={command}')
    import session_skills as skills
    entry, path = session_fixture(tmp_path)
    record_call(path, 'seed', 'cat /skills/retained/SKILL.md')
    record_call(path, 'rejected', command, exit_code=1 if 'missing' in command else 0)
    with path.open('a') as stream:
        for kind in ('message', 'function_call_output'):
            stream.write(json.dumps({'type': 'response_item', 'payload': {
                'type': kind, 'role': 'assistant', 'content': 'cat /skills/fake/SKILL.md',
                'output': 'cat /skills/fake/SKILL.md'}}) + '\n')
        stream.write('{broken json}\n')
    assert skills.session_skill_reads([entry])[0] == ['retained']
    print(None)


def test_pending_completion_partial_line_and_transcript_replacement(tmp_path):
    """Wait for successful output and retain old names when the transcript rotates.

    Parameters: tmp_path - isolated native transcript and state.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    import session_skills as skills
    entry, path = session_fixture(tmp_path)
    record_call(path, 'pending', 'cat "/skills/space name/SKILL.md"', nested=True, exit_code=None)
    assert skills.session_skill_reads([entry])[0] == []
    output = json.dumps({'type': 'response_item', 'payload': {'type': 'custom_tool_call_output',
        'call_id': 'pending', 'output': json.dumps({'exit_code': 0, 'output': ''})}}) + '\n'
    with path.open('a') as stream:
        stream.write(output[:25])
    assert skills.session_skill_reads([entry])[0] == []
    with path.open('a') as stream:
        stream.write(output[25:])
    assert skills.session_skill_reads([entry])[0] == ['space name']
    path.write_text('')
    record_call(path, 'replacement', 'cat /skills/replacement/skill.md')
    assert skills.session_skill_reads([entry])[0] == ['space name', 'replacement']
    print(None)


def test_snapshot_details_model_and_panel_share_saved_skills(tmp_path, monkeypatch):
    """Publish durable names to the status snapshot, details and actual outline refresh.

    Parameters: tmp_path - isolated native runtime and plan; monkeypatch - offline outline effects.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} monkeypatch={monkeypatch}')
    import session_skills as skills
    import acc_model_status_bar as model
    import kitty_outline_helper as helper
    from acc_cli_windows import format_selected_cli_window_details
    entry, path = session_fixture(tmp_path)
    record_call(path, 'read', 'cat /skills/prompt_engineering/SKILL.md /skills/skill2/SKILL.md')
    snapshot = {'entries': [{'tmux_name': entry['tmux_name'], 'note_id': 'note-first', 'phase': 'RUNNING'}]}
    skills.attach_session_skills(snapshot, [entry])
    assert snapshot['entries'][0]['loaded_skills'] == ['prompt_engineering', 'skill2']
    details = format_selected_cli_window_details([1], [{'display_id': 1, 'note_id': 'note-first', 'tmux_name': entry['tmux_name']}], snapshot)
    assert 'skills=prompt_engineering,skill2' in details
    row = model._agent_row(snapshot['entries'][0], entry, observed_at=datetime.now(timezone.utc), worktree_for=None)
    assert row['loaded_skills'] == ['prompt_engineering', 'skill2']
    monkeypatch.setattr(helper, 'read_workflow_code_summaries', lambda source: ())
    host = helper.OutlineFrameHost.__new__(helper.OutlineFrameHost)
    host.workflow = MagicMock(spec=None)
    host.workflow.spec = None
    host.workflow_project = entry['launch_env']['ACC_WORKFLOW_FILE']
    host._workflow_checked_at = float('-inf')
    host._refresh_workflow()
    assert 'prompt_engineering, skill2' in host.workflow.update_spec.call_args.args[0].text()
    other, unused = session_fixture(tmp_path, 'other')
    host.workflow_project = other['launch_env']['ACC_WORKFLOW_FILE']
    host._workflow_checked_at = float('-inf')
    host._refresh_workflow()
    assert 'prompt_engineering' not in host.workflow.update_spec.call_args.args[0].text()
    print(None)


def test_installer_includes_skill_reader():
    """Deploy the shared reader through both clean-install paths.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    assert {"session_skills.py"} <= installed_tracker_modules()
    print(None)


@pytest.mark.parametrize('command', [
    'cat /skills/retained/SKILL.md > /skills/output/SKILL.md',
    'sed -n /skills/script/SKILL.md /tmp/other.txt',
    'sed -i s/a/b/ /skills/edited/SKILL.md',
    'echo "cat /skills/quoted/SKILL.md"',
])
def test_non_input_paths_are_not_loaded(tmp_path, command):
    """Exclude output targets, sed programs, editing commands and quoted examples.

    Parameters: tmp_path - isolated native session; command - command with a misleading path.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} command={command}')
    import session_skills as skills
    entry, path = session_fixture(tmp_path)
    record_call(path, 'seed', 'cat /skills/retained/SKILL.md')
    record_call(path, 'example', command)
    assert skills.session_skill_reads([entry])[0] == ['retained']
    print(None)


def test_real_nested_envelope_account_isolation_and_legacy_output(tmp_path):
    """Handle the observed Codex envelope without merging accounts or project-wide plans.

    Parameters: tmp_path - independent account homes and tracker state.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    import session_skills as skills
    entry, path = session_fixture(tmp_path)
    with path.open('a') as stream:
        stream.write(json.dumps({'type': 'response_item', 'payload': {'type': 'custom_tool_call',
            'name': 'exec', 'call_id': 'actual', 'input': "const r = await tools.exec_command({cmd:'cat /skills/native/SKILL.md', max_output_tokens:5000}); text(r);"}}) + '\n')
        stream.write(json.dumps({'type': 'response_item', 'payload': {'type': 'custom_tool_call_output',
            'call_id': 'actual', 'output': repr([{'type': 'input_text', 'text': 'Script completed\n'},
                {'type': 'input_text', 'text': json.dumps({'exit_code': 0, 'output': 'redacted instructions'})}])}}) + '\n')
    assert skills.session_skill_reads([entry])[0] == ['native']
    other, other_path = session_fixture(tmp_path, 'account2')
    other['runtime_session_id'] = entry['runtime_session_id']
    other_path.rename(other_path.with_name('rollout-other-first.jsonl'))
    assert skills.session_skill_reads([other])[0] == []
    assert skills.session_skill_reads([entry])[0] == ['native']
    entry['launch_env']['ACC_WORKFLOW_FILE'] = str(tmp_path / 'project' / 'tmp' / 'workflow.md')
    assert skills.session_skill_reads([entry])[0] == ['native']
    assert skills.workflow_skill_reads(entry['launch_env']['ACC_WORKFLOW_FILE']) == []
    print(None)


def test_publisher_tick_saves_skills_in_snapshot(tmp_path, monkeypatch):
    """Exercise the public publisher through persisted details without live agents or windows.

    Parameters: tmp_path - isolated native account and tracker; monkeypatch - offline lifecycle dependencies.
    Returns: None.
    """
    print(f'tmp_path={tmp_path} monkeypatch={monkeypatch}')
    from datetime import datetime, timezone
    import agent_status_publisher as publisher
    entry, path = session_fixture(tmp_path)
    record_call(path, 'one', 'cat /skills/published/SKILL.md')
    status = publisher.AgentStatusEntry(key='first', phase='RUNNING', kind='codex',
        last_activity_at=datetime.now(timezone.utc), tmux_name=entry['tmux_name'], note_id='note-first')
    monkeypatch.setattr(publisher, 'build_agent_status_entries', lambda *args, **kwargs: [status])
    monkeypatch.setattr(publisher, 'attach_task_estimates', lambda *args, **kwargs: None)
    monkeypatch.setattr(publisher, 'publish_model_status_bar', lambda *args, **kwargs: None)
    snapshot = publisher.publish_agent_status_tick({}, [entry], apply_outlines=False, activity_state={})
    assert snapshot['by_note_id']['note-first']['loaded_skills'] == ['published']
    saved = publisher.read_status_snapshot()
    assert saved['by_tmux'][entry['tmux_name']]['loaded_skills'] == ['published']
    print(None)


def test_opencode_v2_skill_tool_reads_from_session_part(tmp_path):
    """Detect native OpenCode v2 skill tool calls and SKILL.md reads in opencode.db.

    Parameters: tmp_path - isolated XDG data and tracker state directory.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    import sqlite3
    import session_skills as skills
    data_home = tmp_path / 'share'
    db_path = data_home / 'opencode' / 'opencode.db'
    db_path.parent.mkdir(parents=True)
    with sqlite3.connect(db_path) as db:
        db.execute(
            'CREATE TABLE session_part ('
            'message_id TEXT, session_id TEXT, ordinal INTEGER, type TEXT, '
            'call_id TEXT, time_created INTEGER, time_updated INTEGER, data TEXT)'
        )
        db.execute(
            'INSERT INTO session_part VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
            (
                'msg-1', 'ses-v2', 1, 'tool', 'call-1', 100, 101,
                json.dumps({'type': 'tool', 'name': 'skill', 'state': {'status': 'completed', 'input': {'id': 'commenting'}}}),
            ),
        )
        db.execute(
            'INSERT INTO session_part VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
            (
                'msg-1', 'ses-v2', 2, 'tool', 'call-2', 102, 103,
                json.dumps({'type': 'tool', 'name': 'read', 'state': {'status': 'completed', 'input': {'filePath': '/home/mk/.config/opencode/skills/workflow/SKILL.md'}}}),
            ),
        )
        db.commit()
    entry = {
        'id': 'oc-1',
        'kind': 'opencode',
        'tmux_name': 'acc-oc-1',
        'runtime_session_id': 'ses-v2',
        'launch_env': {'XDG_DATA_HOME': str(data_home)},
    }
    assert skills.session_skill_reads([entry], state_dir=tmp_path / 'state')[0] == ['commenting', 'workflow']
    print(None)


def test_opencode_v1_messages_keep_reading_order(tmp_path):
    """Read finished skill calls from the older OpenCode tables.

    Parameters: tmp_path - isolated data home and tracker state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    import sqlite3

    import session_skills as skills

    home = tmp_path / "data"
    (home / "opencode").mkdir(parents=True)
    parts = [
        {"tool": "read", "state": {"status": "completed", "input": {"filePath": "/skills/second/SKILL.md"}}},
        {"tool": "skill", "state": {"status": "completed", "input": {"name": "first"}}},
        {"tool": "skill", "state": {"status": "error", "input": {"name": "failed"}}},
        {"tool": "read", "state": {"status": "completed", "input": {"filePath": "/notes/README.md"}}},
    ]
    with sqlite3.connect(home / "opencode" / "opencode.db") as database:
        database.execute("CREATE TABLE message (id TEXT, session_id TEXT)")
        database.execute("CREATE TABLE part (message_id TEXT, time_created INTEGER, data TEXT)")
        database.execute("INSERT INTO message VALUES ('m1', 'old-session')")
        for time, part in zip((2, 1, 3, 4), parts):
            database.execute("INSERT INTO part VALUES ('m1', ?, ?)", (time, json.dumps({"type": "tool", **part})))
    database.close()
    entry = {"kind": "opencode", "runtime_session_id": "old-session", "launch_env": {"XDG_DATA_HOME": str(home)}}
    assert skills.session_skill_reads([entry], state_dir=tmp_path / "state")[0] == ["first", "second"]
    print(None)
