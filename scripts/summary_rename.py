"""Session summary mutations and the command that the outline helper runs to save a title."""
import contextlib
import json
import sys
from pathlib import Path
from task_category import is_valid_category, resolve_session_category
from tracker_sessions import (
    locked_registry, session_window_title, apply_session_window_title,
    state_dir, _feature_label_path,
)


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
    if category is not None and not is_valid_category(category):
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
        from kitty_background_logo import push_session_logo
        push_session_logo(updated, category=resolved_category)
    except Exception as exc:  # noqa: BLE001 - UI push must never break a rename
        print(f'logo rename push skipped: {exc}')
    result = {key: updated[key] for key in ("id", "summary", "tmux_name")}
    result['category'] = resolved_category
    result['category_source'] = category_source
    print(result)
    return result


def main() -> int:
    """Save the title that the outline helper sends as JSON on standard input.

    Parameters: none.
    Returns: 0 after a JSON answer with the category and who chose it.
    """
    print("parameters=none", file=sys.stderr)
    request = json.load(sys.stdin)
    # Called functions report on standard output, which must hold only the answer.
    with contextlib.redirect_stdout(sys.stderr):
        saved = rename_summary(request["session"], request["title"], category=request.get("category") or None)
    print(json.dumps({"category": saved["category"], "category_source": saved["category_source"]}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
