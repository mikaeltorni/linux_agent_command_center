"""Session summary mutations and the command that the outline helper runs to save a title."""
import contextlib
import json
import sys
from pathlib import Path
import acc_native
from acc_logging_utils import get_logger, report_failure
from agent_activity_age import TASK_COLORS
from tracker_sessions import (
    patch_sessions, session_window_title, apply_session_window_title,
    state_dir, store_task_category, _feature_label_path,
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
    changed = patch_sessions([{'id': session_id, 'set': {'summary': normalized[:180]}}], root)
    if not changed:
        raise ValueError('Unknown session')
    updated = changed[0]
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
