"""Session summary mutations and inline editor operations."""
from pathlib import Path
from tracker_sessions import (
    locked_registry, session_window_title, apply_session_window_title,
    list_sessions, state_dir, _feature_label_path,
)


def rename_summary(session_id: str, summary: str, *, root: Path | None = None) -> dict:
    """Persist a replacement summary and apply its composed window title.

    Parameters: session_id - stable ACC id; summary - replacement description;
        root - optional isolated tracker state directory.
    Returns: the updated session record.
    """
    print(f'session_id={session_id} summary={summary} root={root}')
    normalized = ' '.join(''.join(c for c in summary if c.isprintable()).split())
    if not normalized:
        raise ValueError('Summary cannot be blank')
    with locked_registry(root) as document:
        entry = document['sessions'].get(session_id)
        if entry is None:
            raise ValueError('Unknown session')
        entry['summary'] = normalized[:180]
        updated = dict(entry)
    env = updated.get('launch_env') or {}
    feature_key = str(env.get('CODEX_AGENT_FEATURE_KEY') or '')
    if feature_key:
        path = _feature_label_path(root or state_dir(), str(updated.get('project_path') or ''), feature_key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(updated['summary'] + '\n', encoding='utf-8')
    apply_session_window_title(str(updated['tmux_name']), session_window_title(updated))
    result = {key: updated[key] for key in ("id", "summary", "tmux_name")}
    print(result)
    return result


def session_for_outline(note_id: str, *, root: Path | None = None) -> dict | None:
    """Resolve the outline's stable identity without matching ambiguous titles.

    Parameters: note_id - outline identity; root - optional tracker state root.
    Returns: its registered session or None.
    """
    print(f'note_id={note_id} root={root}')
    matches = [entry for entry in list_sessions(root=root) if note_id in (
        str(entry.get('id') or ''), str(entry.get('tmux_name') or ''),
        str((entry.get('launch_env') or {}).get('PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID') or ''),
    )]
    result = ({key: matches[0][key] for key in ('id', 'summary', 'tmux_name')}
              if len(matches) == 1 else None)
    print(result)
    return result


class SummaryEditor:
    """Hold the edited description independently of terminal input."""
    def __init__(self, session_id: str, initial: str):
        """Start an editor for a stable session identity.

        Parameters: self - editor; session_id - ACC id; initial - starting text.
        Returns: None.
        """
        print(f'self={object.__repr__(self)} session_id={session_id} initial={initial}')
        self.session_id = session_id
        self.value = initial
        print(None)

    def key(self, symbol: str, text: str) -> tuple[str, str]:
        """Apply a decoded key and report whether editing should finish.

        Parameters: self - editor; symbol - X11 key name; text - decoded text.
        Returns: action and current draft.
        """
        print(f'self={object.__repr__(self)} symbol={symbol} text={text}')
        if symbol in ('Return', 'KP_Enter'):
            result = ('save', self.value)
        else:
            if symbol == 'BackSpace':
                self.value = self.value[:-1]
            elif text and text.isprintable():
                self.value = (self.value + text)[:180]
            result = ('edit', self.value)
        print(result)
        return result
