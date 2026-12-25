"""Retain observed native skill-file reads, without inspecting instruction text.

Only recognized file reads with native success evidence count. A file path identifies its skill directory; availability, conversation
mentions and injected instruction bodies are deliberately not evidence of use.
"""

from __future__ import annotations

import ast
import fcntl
import hashlib
import json
import os
import re
import shlex
import sqlite3
import tempfile
import threading
from contextlib import closing
from pathlib import Path
from typing import Any

from scan_pass import once_per_pass
from session_worktree import _claude_session_files, _grok_session_files, _session_files

_LOCK = threading.RLock()
# Size and time of each transcript this process has checked to its end.
_SCANNED_TRANSCRIPTS: dict[str, tuple[int, int, int]] = {}
_NATIVE_READ_HOMES = {
    'claude': ('CLAUDE_CONFIG_DIR', '.claude'),
    'cline': ('CLINE_HOME', '.cline'),
    'grok': ('GROK_HOME', '.grok'),
    'opencode': ('XDG_DATA_HOME', '.local/share'),
}
_READERS = {'cat', 'head', 'tail', 'sed', 'bat', 'less', 'more'}
_JS_COMMAND = re.compile(r'\btools\.exec_command\s*\(\s*\{\s*(?:"cmd"|\'cmd\'|cmd)\s*:\s*("(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|`[^`]*`)')


def _storage(state_dir: Path | None) -> Path:
    """Locate durable per-session observations in the tracker state.

    Parameters: state_dir - explicit state root, or None for the configured root.
    Returns: skill observation directory.
    """
    print(f'state_dir={state_dir}')
    result = (state_dir or Path(os.environ.get('ACC_TRACKER_STATE_DIR',
              str(Path.home() / '.local/state/codex-agent-tracker')))) / 'session-skills'
    print(result)
    return result


def _key(value: str) -> str:
    """Encode an identity into a safe stable storage basename.

    Parameters: value - complete session or workflow identity.
    Returns: hexadecimal digest.
    """
    print(f'value={value}')
    result = hashlib.sha256(value.encode()).hexdigest()
    print(result)
    return result


def _load(path: Path) -> dict:
    """Read optional observation metadata while tolerating missing or damaged state.

    Parameters: path - saved observation file.
    Returns: decoded metadata dictionary, or an empty dictionary.
    """
    print(f'path={path}')
    try:
        data = json.loads(path.read_text())
        result = data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        result = {}
    print(result)
    return result


def _save(path: Path, data: dict) -> None:
    """Atomically replace changed metadata without touching an unchanged cache.

    Parameters: path - observation destination; data - complete metadata.
    Returns: None.
    """
    print(f'path={path} data={data}')
    if _load(path) != data:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as stream:
                temporary = Path(stream.name)
                json.dump(data, stream)
                stream.write('\n')
            os.replace(temporary, path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
    print(None)


def require_session_scope(entry: dict) -> tuple[str, str, str] | None:
    """Accept an exact native runtime and its account or data home.

    Parameters: entry - registry metadata for one session.
    Returns: kind, home and runtime identity, or None when not observable.
    """
    print(f'entry={entry}')
    kind = str(entry.get('kind') or '').strip()
    runtime = str(entry.get('runtime_session_id') or '').strip()
    env = entry.get('launch_env')
    home = str(env.get('CODEX_HOME') or Path.home() / '.codex') if isinstance(env, dict) else str(Path.home() / '.codex')
    if kind in _NATIVE_READ_HOMES:
        variable, default = _NATIVE_READ_HOMES[kind]
        native_env = env if isinstance(env, dict) else {}
        home = str(native_env.get(variable) or (native_env.get('CODEX_HOME') if kind == 'grok' else '')
                   or (os.environ.get(variable) if kind == 'claude' else '') or Path.home() / default)
    result = ((kind, str(Path(home).expanduser()), runtime)
              if (kind in _NATIVE_READ_HOMES or kind in {'codex', 'qwen', 'openrouter', 'nvidia', 'api'}) and runtime
              and all(char.isalnum() or char in '-_' for char in runtime) else None)
    print(result)
    return result


def _reader_operands(segment: list[str]) -> list[str]:
    """Separate file operands from reader options, sed programs and redirections.

    Parameters: segment - shell tokens for one simple command.
    Returns: tokens representing files passed to a recognized reader.
    """
    print(f'segment={segment}')
    result = []
    reader = Path(segment[0]).name if segment else ''
    if reader in _READERS and not (reader == 'sed' and any(token.startswith('-i') for token in segment[1:])):
        script_seen = reader != 'sed'
        skip = False
        for token in segment[1:]:
            if skip:
                skip = False
                continue
            if token in {'>', '>>', '2>', '2>>', '>&'}:
                skip = True
            elif token in {'-e', '--expression', '-f', '--file'} and reader == 'sed':
                skip, script_seen = True, True
            elif token in {'-n', '--lines', '-c', '--bytes'} and reader in {'head', 'tail'}:
                skip = True
            elif token.startswith('-'):
                if reader == 'sed' and (token.startswith(('-e', '-f', '--expression=', '--file='))):
                    script_seen = True
            elif token in {'<', '<<', '<<<'}:
                continue
            elif not script_seen:
                script_seen = True
            else:
                result.append(token)
    print(result)
    return result


def _command_skills(command: str) -> list[str]:
    """Parse direct shell-reader operands into skill directory names.

    Parameters: command - raw shell command from an executed tool input.
    Returns: unique skill directory names from recognized file reads.
    """
    print(f'command={command}')
    names = []
    # Split shell syntax before recognizing commands; never search arbitrary
    # output, echo operands, comments or source files for instruction phrases.
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=';&|<>\n')
        lexer.whitespace = ' \t\r'
        lexer.whitespace_split = True
        tokens = list(lexer)
    except ValueError:
        print([])
        return []
    segments, current = [], []
    for token in tokens:
        if token and all(char in ';&|\n' for char in token):
            segments.append(current)
            current = []
        else:
            current.append(token)
    segments.append(current)
    for segment in segments:
        for token in _reader_operands(segment):
            path = Path(token)
            if path.name.lower() == 'skill.md' and path.parent.name and not any(char in token for char in '$`*?'):
                name = path.parent.name
                if name not in names:
                    names.append(name)
    print(names)
    return names


def parse_skill_call(payload: dict) -> list[str]:
    """Parse structured native tool inputs and static code-mode shell commands.

    Parameters: payload - one native tool call, without conversation or output text.
    Returns: ordered skill names named as reader operands.
    """
    print(f'payload={object.__repr__(payload)}')
    name = str(payload.get('name') or '').split('.')[-1]
    result = []
    if payload.get('type') == 'function_call':
        try:
            args = json.loads(payload.get('arguments') or '{}')
        except (ValueError, TypeError):
            args = {}
        if isinstance(args, dict) and name in {'exec_command', 'shell_command', 'shell'}:
            command = args.get('cmd', args.get('command', ''))
            if isinstance(command, list):
                command = command[-1] if len(command) >= 3 and command[-2] == '-lc' else shlex.join(command)
            if isinstance(command, str):
                result = _command_skills(command)
        elif isinstance(args, dict) and name == 'read_file':
            path = str(args.get('path') or args.get('file_path') or '')
            result = _command_skills('cat ' + shlex.quote(path))
    elif payload.get('type') == 'custom_tool_call' and name == 'exec':
        for match in _JS_COMMAND.finditer(str(payload.get('input') or '')):
            literal = match.group(1)
            try:
                command = (literal[1:-1] if literal.startswith('`') and '${' not in literal
                           else json.loads(literal) if literal.startswith('"') else ast.literal_eval(literal))
            except (ValueError, SyntaxError):
                continue
            result.extend(_command_skills(command))
    result = list(dict.fromkeys(result))
    print(result)
    return result


def _successful_output(output: Any) -> bool:
    """Read command status metadata without matching returned instruction contents.

    Parameters: output - native tool result envelope.
    Returns: True when the recorded command statuses all prove success.
    """
    print(f'output={object.__repr__(output)}')
    statuses = []
    value = output
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            try:
                value = ast.literal_eval(value)
            except (ValueError, SyntaxError):
                match = re.search(r'Process exited with code (\d+)', value)
                result = bool(match and match.group(1) == '0')
                print(result)
                return result
    if isinstance(value, dict):
        if 'exit_code' in value:
            statuses.append(value['exit_code'] == 0)
    elif isinstance(value, list):
        for item in value:
            if isinstance(item, dict) and item.get('type') in {'text', 'input_text'}:
                text = str(item.get('text') or '')
                try:
                    metadata = json.loads(text)
                except ValueError:
                    continue
                if isinstance(metadata, dict) and 'exit_code' in metadata:
                    statuses.append(metadata['exit_code'] == 0)
    result = bool(statuses and all(statuses))
    print(result)
    return result


def _skill_path_name(value: object) -> str:
    """Identify a skill from a native file-read operand.

    Parameters: value - provider-reported file path.
    Returns: skill directory name or an empty string.
    """
    print(f'value={value}')
    path = Path(value) if isinstance(value, str) else Path()
    result = path.parent.name if path.name.lower() == 'skill.md' else ''
    print(result)
    return result


def _observe_native_record(record: dict, provider: str, pending: dict, names: list) -> None:
    """Pair native Claude or Grok file-read calls with their outcomes.

    Parameters: record - native transcript item; provider - runtime kind;
        pending - file-local outstanding tool ids; names - confirmed names.
    Returns: None.
    """
    print(f'record={object.__repr__(record)} provider={provider} pending={pending} names={names}')
    if provider == 'claude':
        message = record.get('message')
        if isinstance(message, dict) and isinstance(message.get('content'), list):
            for part in message['content']:
                if not isinstance(part, dict):
                    continue
                args = part.get('input')
                if (message.get('role') == 'assistant' and part.get('type') == 'tool_use'
                        and part.get('name') == 'Read' and isinstance(part.get('id'), str)
                        and isinstance(args, dict)):
                    if name := _skill_path_name(args.get('file_path')):
                        pending[part['id']] = name
                elif message.get('role') == 'user' and part.get('type') == 'tool_result':
                    call_id = part.get('tool_use_id')
                    name = pending.pop(call_id, '') if isinstance(call_id, str) else ''
                    if name and not part.get('is_error') and 'content' in part and name not in names:
                        names.append(name)
    else:
        params = record.get('params')
        update = params.get('update') if isinstance(params, dict) else record.get('update')
        if isinstance(update, dict) and update.get('sessionUpdate') in {'tool_call', 'tool_call_update'}:
            call_id = update.get('toolCallId')
            if isinstance(call_id, str):
                args = update.get('rawInput')
                if update.get('kind') == 'read' and isinstance(args, dict):
                    if name := _skill_path_name(args.get('target_file')):
                        pending[call_id] = name
                status = update.get('status')
                if status in ('completed', 'failed'):
                    name = pending.pop(call_id, '')
                    if name and status == 'completed' and name not in names:
                        names.append(name)
    print(None)


def _opencode_snapshot_skills(db: sqlite3.Connection, runtime: str) -> list[str]:
    """Read completed OpenCode v2 and legacy v1 skill invocations and SKILL.md reads.

    Parameters: db - read-only SQLite connection to opencode.db; runtime - validated OpenCode session id.
    Returns: ordered skill names or SKILL.md paths observed for this session.
    """
    print(f'db={db} runtime={runtime}')
    result: list[str] = []
    queries = (
        (
            "SELECT COALESCE("
            "CASE WHEN json_extract(data, '$.name') = 'skill' "
            "THEN COALESCE(json_extract(data, '$.state.input.id'), json_extract(data, '$.state.input.name')) END, "
            "CASE WHEN json_extract(data, '$.name') = 'read' "
            "AND lower(json_extract(data, '$.state.input.filePath')) LIKE '%/skill.md' "
            "THEN json_extract(data, '$.state.input.filePath') END"
            ") FROM session_part WHERE session_id = ? "
            "AND json_extract(data, '$.type') = 'tool' "
            "AND json_extract(data, '$.state.status') = 'completed' "
            "ORDER BY time_created, ordinal"
        ),
        (
            "SELECT COALESCE("
            "CASE WHEN json_extract(p.data, '$.tool') = 'skill' "
            "THEN COALESCE(json_extract(p.data, '$.state.input.name'), json_extract(p.data, '$.state.input.id')) END, "
            "CASE WHEN json_extract(p.data, '$.tool') = 'read' "
            "AND lower(json_extract(p.data, '$.state.input.filePath')) LIKE '%/skill.md' "
            "THEN json_extract(p.data, '$.state.input.filePath') END"
            ") FROM message AS m JOIN part AS p ON p.message_id = m.id "
            "WHERE m.session_id = ? "
            "AND json_extract(p.data, '$.type') = 'tool' "
            "AND json_extract(p.data, '$.state.status') = 'completed' "
            "ORDER BY p.time_created, p.rowid"
        ),
    )
    for sql in queries:
        try:
            for (value,) in db.execute(sql, (runtime,)):
                if isinstance(value, str) and value.strip():
                    result.append(value.strip())
        except sqlite3.OperationalError:
            continue
    print(result)
    return result


def _snapshot_skill_paths(provider: str, home: str, runtime: str) -> list:
    """Read the exact Cline or OpenCode snapshot for completed skill loads and file reads.

    Parameters: provider - runtime kind; home - native data directory;
        runtime - validated native session id.
    Returns: skill names or file paths from successful native tool results.
    """
    print(f'provider={provider} home={home} runtime={runtime}')
    result = []
    try:
        if provider == 'cline':
            path = Path(home) / 'data/sessions' / runtime / f'{runtime}.messages.json'
            document = json.loads(path.read_text(encoding='utf-8'))
            messages = document.get('messages', []) if isinstance(document, dict) else []
            for message in messages if isinstance(messages, list) else []:
                if not isinstance(message, dict) or message.get('role') != 'user':
                    continue
                parts = message.get('content')
                if not isinstance(parts, list):
                    continue
                for part in parts:
                    if (isinstance(part, dict) and part.get('type') == 'tool_result'
                            and part.get('name') == 'read_files' and not part.get('is_error')
                            and isinstance(part.get('content'), list)):
                        result.extend(item.get('query') for item in part['content']
                                      if isinstance(item, dict) and item.get('success') is True)
        else:
            path = Path(home) / 'opencode/opencode.db'
            if path.is_file():
                with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=0.1)) as db:
                    result = _opencode_snapshot_skills(db, runtime)
    except (OSError, ValueError, sqlite3.Error):
        pass
    print(result)
    return result


def _scan_transcript(path: Path, state: dict, provider: str = 'codex') -> None:
    """Consume complete appended records and merge confirmed reads into durable state.

    Parameters: path - exact native rollout; state - mutable names, pending calls and offsets; provider - transcript format.
    Returns: None.
    """
    print(f'path={path} state={state} provider={provider}')
    files = state.setdefault('files', {})
    pending = (state.setdefault('pending', {}) if provider == 'codex' else
               state.setdefault('native_pending', {}).setdefault(str(path), {}))
    names = state.setdefault('names', [])
    try:
        stat = path.stat()
        previous = files.get(str(path), {})
        signature = (stat.st_ino, stat.st_size, stat.st_mtime_ns)
        if previous.get('offset') == stat.st_size and _SCANNED_TRANSCRIPTS.get(str(path)) == signature:
            print(None)
            return
        offset = previous.get('offset', 0)
        if previous.get('inode') != stat.st_ino or stat.st_size < offset:
            offset = 0
        with path.open('rb') as stream:
            prefix_size = previous.get('prefix_size', 0)
            if prefix_size and hashlib.sha256(stream.read(prefix_size)).hexdigest() != previous.get('prefix'):
                offset = 0
            if offset == 0 and provider != 'codex':
                pending.clear()
            stream.seek(offset)
            while True:
                start = stream.tell()
                line = stream.readline()
                if not line or not line.endswith(b'\n'):
                    stream.seek(start)
                    break
                try:
                    record = json.loads(line)
                except (ValueError, UnicodeError):
                    continue
                if provider != 'codex':
                    if isinstance(record, dict):
                        _observe_native_record(record, provider, pending, names)
                    continue
                payload = record.get('payload', record) if isinstance(record, dict) else None
                if not isinstance(payload, dict):
                    continue
                kind, call_id = payload.get('type'), payload.get('call_id')
                if kind in {'function_call', 'custom_tool_call'} and call_id:
                    candidates = parse_skill_call(payload)
                    if candidates:
                        pending[call_id] = candidates
                elif kind in {'function_call_output', 'custom_tool_call_output'} and call_id in pending:
                    if _successful_output(payload.get('output')):
                        for name in pending[call_id]:
                            if name not in names:
                                names.append(name)
                    pending.pop(call_id, None)
            offset = stream.tell()
            prefix_size = min(offset, 256)
            stream.seek(0)
            files[str(path)] = {'inode': stat.st_ino, 'offset': offset, 'prefix_size': prefix_size,
                                'prefix': hashlib.sha256(stream.read(prefix_size)).hexdigest()}
            _SCANNED_TRANSCRIPTS[str(path)] = signature
    except OSError:
        pass
    print(None)


def _skill_read_key(entry: dict, *, state_dir: Path | None = None) -> tuple:
    """Identify the session whose skill reads are requested.

    Parameters: entry - exact registry row; state_dir - tracker root override.
    Returns: hashable session, account and state identity.
    """
    print(f'entry={entry.get("id")} state_dir={state_dir}')
    result = (require_session_scope(entry), entry.get('id'), entry.get('project_path'), state_dir)
    print(result)
    return result


@once_per_pass(_skill_read_key)
def session_skill_reads(entry: dict, *, state_dir: Path | None = None) -> list[str]:
    """Accumulate successful explicit reads across one native session's entire lifetime.

    Parameters: entry - exact session registry row; state_dir - tracker root override.
    Returns: unique skill directory names in first-observed order.
    """
    print(f'entry={object.__repr__(entry)} state_dir={state_dir}')
    scope = require_session_scope(entry)
    if scope is None:
        print([])
        return []
    root = _storage(state_dir)
    key = _key(json.dumps(scope))
    root.mkdir(parents=True, exist_ok=True)
    with _LOCK, (root / '.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        target = root / f'{key}.json'
        state = _load(target)
        provider, home, runtime = scope
        if provider == 'claude':
            for path in _claude_session_files(runtime, home):
                _scan_transcript(path, state, provider)
        elif provider == 'grok':
            for path in _grok_session_files(runtime, home):
                if path.parent.name == runtime and path.name == 'updates.jsonl':
                    _scan_transcript(path, state, provider)
        elif provider in {'cline', 'opencode'}:
            names = state.setdefault('names', [])
            for item in _snapshot_skill_paths(provider, home, runtime):
                name = _skill_path_name(item) or (item if provider == 'opencode' and '/' not in item and '\\' not in item else '')
                if name and name not in names:
                    names.append(name)
        else:
            for path in reversed(_session_files(runtime, home)):
                if not path.stem.endswith('-' + runtime):
                    continue
                _scan_transcript(path, state)
        names = state.get('names', [])
        if state:
            _save(target, state)
        # Only a session-private assigned source may associate a panel with
        # skills. A project-wide fallback would borrow another session's list.
        from agent_workflow_status import assigned_workflow_path

        source = assigned_workflow_path(entry, state_dir)
        if source is not None:
            _save(root / f'workflow-{_key(str(source))}.json', {'session': key, 'names': names})
    result = list(names)
    print(result)
    return result


def workflow_skill_reads(source: str, *, state_dir: Path | None = None) -> list[str]:
    """Read skill names associated with this exact session-private workflow panel.

    Parameters: source - assigned plan filename; state_dir - tracker root override.
    Returns: observed names, or an empty list for an unknown source.
    """
    print(f'source={source} state_dir={state_dir}')
    result = _load(_storage(state_dir) / f'workflow-{_key(source)}.json').get('names', []) if source else []
    print(result)
    return result


def attach_session_skills(snapshot: dict, registry_rows: list[dict], *, state_dir: Path | None = None) -> None:
    """Publish saved skills on status rows used by the details view.

    Parameters: snapshot - mutable status document; registry_rows - exact runtime owners;
        state_dir - tracker root override.
    Returns: None.
    """
    print(f'snapshot={object.__repr__(snapshot)} registry_rows={object.__repr__(registry_rows)} state_dir={state_dir}')
    owners = {str(row.get('tmux_name') or ''): row for row in registry_rows if row.get('tmux_name')}
    for row in snapshot.get('entries', []):
        owner = owners.get(str(row.get('tmux_name') or ''))
        row['loaded_skills'] = session_skill_reads(owner, state_dir=state_dir) if owner else []
    print(None)
