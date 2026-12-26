"""Session summary mutations and inline editor operations."""
import sys
from pathlib import Path
import acc_native
from acc_logging_utils import get_logger, report_failure
from agent_activity_age import TASK_COLORS
from tracker_sessions import (
    locked_registry, session_window_title, apply_session_window_title,
    list_sessions, state_dir, store_task_category, _feature_label_path,
)

logger = get_logger(__name__)


def resolve_session_category(root: Path, entry: dict, name: str, category: str | None) -> tuple[str, str]:
    """Choose and save the category of a renamed session.

    Parameters: root - tracker state directory; entry - updated session record;
        name - new title; category - explicit pick, or None to classify the title.
    Returns: the category and its source: manual, title, ai or fallback.
    """
    print(f'root={root} session_id={entry.get("id")} category={category}', file=sys.stderr)
    source = 'title' if category is None else 'manual'
    chosen = category.strip().lower() if category else acc_native.call(
        logger, 'task_category', action='title', name=name)
    if not chosen:
        try:
            from session_prompt_history import prompts_for_session
            prompts = [str(prompt) for prompt in prompts_for_session(entry) or []]
        except Exception as exc:  # noqa: BLE001 - a rename must work without the history
            report_failure(f'Prompt history unavailable: {exc}')
            prompts = []
        chosen, source = acc_native.call(
            logger, 'task_category', action='pick', name=name, prompts=prompts)
    env = entry.get('launch_env') or {}
    feature_key = str(env.get('ACC_FEATURE_KEY') or env.get('CODEX_AGENT_FEATURE_KEY') or '')
    store_task_category(root, str(entry.get('project_path') or ''), feature_key, chosen)
    print((chosen, source), file=sys.stderr)
    return chosen, source


def rename_summary(session_id: str, summary: str, *, category: str | None = None, root: Path | None = None) -> dict:
    """Persist a replacement summary, resolve its category, and apply the title.

    Parameters: session_id - stable ACC id; summary - replacement description;
        category - explicit category pick, or None to let the AI classify the
            new title with the session's prompt history (local fallback);
        root - optional isolated tracker state directory.
    Returns: the updated session record plus ``category`` and ``category_source``.
    """
    print(f'session_id={session_id} summary={summary} category={category} root={root}')
    normalized = ' '.join(''.join(c for c in summary if c.isprintable()).split())
    if not normalized:
        raise ValueError('Summary cannot be blank')
    if category is not None and category.strip().lower() not in TASK_COLORS:
        raise ValueError(f'Unknown category: {category}')
    with locked_registry(root) as document:
        entry = document['sessions'].get(session_id)
        if entry is None:
            raise ValueError('Unknown session')
        entry['summary'] = normalized[:180]
        updated = dict(entry)
    env = updated.get('launch_env') or {}
    feature_key = str(env.get('ACC_FEATURE_KEY') or '')
    if feature_key:
        path = _feature_label_path(root or state_dir(), str(updated.get('project_path') or ''), feature_key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(updated['summary'] + '\n', encoding='utf-8')
    resolved_category, category_source = resolve_session_category(
        root or state_dir(), updated, normalized, category,
    )
    apply_session_window_title(str(updated['tmux_name']), session_window_title(updated))
    try:
        # Push the new title/category into the taskbar payload at once instead
        # of waiting for the next publisher tick (best effort; the tick follows).
        from acc_model_status_bar import publish_task_rename
        publish_task_rename(updated, category=resolved_category, state_dir=root or state_dir())
    except Exception as exc:  # noqa: BLE001 - UI push must never break a rename
        print(f'taskbar rename push skipped: {exc}')
    try:
        # Recolor this terminal's logo now; a full publisher tick takes seconds.
        from kitty_background_logo_push import push_session_logo
        push_session_logo(updated, category=resolved_category)
    except Exception as exc:  # noqa: BLE001 - UI push must never break a rename
        print(f'logo rename push skipped: {exc}')
    result = {key: updated[key] for key in ("id", "summary", "tmux_name")}
    result['category'] = resolved_category
    result['category_source'] = category_source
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
        str((entry.get('launch_env') or {}).get('KBW_IN_PROGRESS_NOTE_ID') or ''),
    )]
    result = ({key: matches[0][key] for key in ('id', 'summary', 'tmux_name')}
              if len(matches) == 1 else None)
    print(result)
    return result


def word_left(value: str, cursor: int) -> int:
    """Return the start of the current or previous whitespace-delimited word.

    Parameters: value - draft text; cursor - current caret offset.
    Returns: the caret offset at the word start.
    """
    print(f'value={value} cursor={cursor}')
    while cursor > 0 and value[cursor - 1].isspace():
        cursor -= 1
    while cursor > 0 and not value[cursor - 1].isspace():
        cursor -= 1
    print(cursor)
    return cursor


def word_right(value: str, cursor: int) -> int:
    """Return the start of the next whitespace-delimited word.

    Parameters: value - draft text; cursor - current caret offset.
    Returns: the caret offset past the current word and any following spaces.
    """
    print(f'value={value} cursor={cursor}')
    end = len(value)
    while cursor < end and not value[cursor].isspace():
        cursor += 1
    while cursor < end and value[cursor].isspace():
        cursor += 1
    print(cursor)
    return cursor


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
        self.cursor = len(initial)
        self.anchor = None
        self.category = ''
        print(None)

    def selection(self) -> tuple[int, int] | None:
        """Return the active selection range, if any.

        Parameters: self - editor.
        Returns: (low, high) caret bounds, or None when nothing is selected.
        """
        print(f'self={object.__repr__(self)}')
        if self.anchor is None or self.anchor == self.cursor:
            result = None
        else:
            result = (min(self.anchor, self.cursor), max(self.anchor, self.cursor))
        print(result)
        return result

    def _move(self, target: int, *, select: bool) -> None:
        """Move the caret, extending or clearing the selection.

        Parameters: self - editor; target - new caret offset; select - whether
            Shift held during the move extends the selection.
        Returns: None.
        """
        print(f'self={object.__repr__(self)} target={target} select={select}')
        if select:
            if self.anchor is None:
                self.anchor = self.cursor
            self.cursor = target
        else:
            self.anchor = None
            self.cursor = target
        print(None)

    def _delete_selection(self) -> None:
        """Remove the active selection and place the caret at its start.

        Parameters: self - editor.
        Returns: None.
        """
        print(f'self={object.__repr__(self)}')
        selected = self.selection()
        if selected is not None:
            low, high = selected
            self.value = self.value[:low] + self.value[high:]
            self.cursor = low
            self.anchor = None
        print(None)

    def key(self, symbol: str, text: str) -> tuple[str, str]:
        """Apply a decoded key and report whether editing should finish.

        Thin wrapper delegating to _key_impl.
        Parameters: self, symbol, text.
        Returns: the _key_impl result.
        """
        print(f"self={self}, symbol={symbol}, text={text}", file=sys.stderr)
        _result = self._key_impl(symbol, text)
        print(_result, file=sys.stderr)
        return _result

    def _key_impl(self, symbol: str, text: str) -> tuple[str, str]:
        """Apply a decoded key and report whether editing should finish.

        Alt+1..Alt+9 picks (or re-press clears) the task category without
        editing the draft.

        Parameters: self - editor; symbol - X11 key name with Ctrl/Alt/Shift
            prefixes; text - decoded text.
        Returns: action ('save', 'cancel', 'edit' or 'category') and current draft.
        """
        print(f'self={object.__repr__(self)} symbol={symbol} text={text}')
        modifiers = set()
        base = symbol.lower()
        for prefix in ('ctrl+', 'alt+', 'shift+'):
            if prefix in base:
                modifiers.add(prefix[:-1])
                base = base.replace(prefix, '')
        if base in ('return', 'kp_enter'):
            result = ('save', self.value)
        elif base == 'escape':
            result = ('cancel', self.value)
        elif base in ('left', 'right', 'home', 'end') or (
            'ctrl' in modifiers and base in ('a', 'e')
        ) or ('alt' in modifiers and base in ('b', 'f')):
            word_jump = ('ctrl' in modifiers or 'alt' in modifiers) and base in ('left', 'right', 'b', 'f')
            if base in ('left', 'b'):
                target = word_left(self.value, self.cursor) if word_jump else max(0, self.cursor - 1)
            elif base in ('right', 'f'):
                target = word_right(self.value, self.cursor) if word_jump else min(len(self.value), self.cursor + 1)
            elif base in ('home', 'a'):
                target = 0
            else:
                target = len(self.value)
            self._move(target, select='shift' in modifiers)
            result = ('edit', self.value)
        elif base == 'backspace' or ('ctrl' in modifiers and base == 'w'):
            if self.selection() is not None:
                self._delete_selection()
            elif 'ctrl' in modifiers:
                start = word_left(self.value, self.cursor)
                self.value = self.value[:start] + self.value[self.cursor:]
                self.cursor = start
            elif self.cursor:
                self.value = self.value[:self.cursor - 1] + self.value[self.cursor:]
                self.cursor -= 1
            result = ('edit', self.value)
        elif base == 'delete':
            if self.selection() is not None:
                self._delete_selection()
            elif 'ctrl' in modifiers:
                end = word_right(self.value, self.cursor)
                self.value = self.value[:self.cursor] + self.value[end:]
            elif self.cursor < len(self.value):
                self.value = self.value[:self.cursor] + self.value[self.cursor + 1:]
            result = ('edit', self.value)
        elif 'ctrl' in modifiers and base == 'u':
            if self.selection() is not None:
                self._delete_selection()
            else:
                self.value = self.value[self.cursor:]
                self.cursor = 0
            result = ('edit', self.value)
        elif 'ctrl' in modifiers and base == 'k':
            if self.selection() is not None:
                self._delete_selection()
            else:
                self.value = self.value[:self.cursor]
            result = ('edit', self.value)
        elif 'alt' in modifiers and 'ctrl' not in modifiers and base in tuple(str(digit) for digit in range(1, 10)):
            picked = acc_native.call(logger, 'task_category', action='hotkey', digit=int(base))
            if picked:
                self.category = '' if self.category == picked else picked
                result = ('category', self.value)
            else:
                result = ('edit', self.value)
        elif text and text.isprintable() and 'ctrl' not in modifiers and 'alt' not in modifiers:
            self._delete_selection()
            available = 180 - len(self.value)
            inserted = text[:available]
            self.value = self.value[:self.cursor] + inserted + self.value[self.cursor:]
            self.cursor += len(inserted)
            result = ('edit', self.value)
        else:
            result = ('edit', self.value)
        print(result)
        return result

    def render(self) -> str:
        """Render the live draft with an insertion caret and selection bounds.

        Parameters: self - editor.
        Returns: draft text with its current caret and selection markers.
        """
        print(f'self={object.__repr__(self)}')
        selected = self.selection()
        if selected is None:
            result = self.value[:self.cursor] + '▏' + self.value[self.cursor:]
        else:
            low, high = selected
            if self.cursor <= low:
                result = self.value[:low] + '▏▌' + self.value[low:high] + '▐' + self.value[high:]
            else:
                result = self.value[:low] + '▌' + self.value[low:high] + '▐▏' + self.value[high:]
        print(result)
        return result
