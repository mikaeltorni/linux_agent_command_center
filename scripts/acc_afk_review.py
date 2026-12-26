"""acc_afk_indicator.py - unpushed and unreviewed change details on AFK cards"""

import acc_native


SEPARATOR_COLOR = "#5f7f93"


def change_count(value):
    """Accept a non-negative whole count from a published document.

    Parameters: value - decoded JSON field.
    Returns: the count, or None when it is unusable.
    """
    print(f"value={value}")
    count = acc_native.call(None, "afk_review", action="change_count", value=value)
    result = None if count is None else int(count)
    print(result)
    return result


def attach_review_stats(entries, summaries):
    """Join review totals to the sessions whose worktree list they describe.

    Parameters: entries - agent rows, updated in place; summaries - totals by tmux name.
    Returns: None.
    """
    print(f"entries={len(entries)} summaries={len(summaries)}")
    updated = acc_native.call(
        None, "afk_review", action="attach", entries=entries, summaries=summaries
    )
    entries[:] = updated
    print(None)


def review_segments(row, commit_label="unreviewed commit"):
    """Build the colored change details shown by the taskbar tooltip.

    Parameters: row - joined agent row; commit_label - singular commit wording, empty to omit commits.
    Returns: groups of (text, color) pairs; empty when nothing is pending.
    """
    print(f"row={row.get('tmux_name')} commit_label={commit_label}")
    native = acc_native.call(
        None, "afk_review", action="segments", row=row, commit_label=commit_label
    )
    groups = [[(text, color) for text, color in group] for group in native]
    print(groups)
    return groups


def draw_review_details(canvas, row, x, y, width, scale):
    """Draw one line of change details, shortening the commit wording to fit.

    Parameters: canvas - drawing surface; row - joined agent row; x, y - top left; width - room; scale - card scale.
    Returns: None.
    """
    print(f"row={row.get('tmux_name')} x={x} y={y} width={width} scale={scale}")
    size = int(11 * scale)
    space = measure_card_text(canvas, " ", size, True)
    for commit_label in ("unreviewed commit", "commit", ""):
        pieces = []
        offset = 0
        for group in review_segments(row, commit_label):
            if pieces:
                group = [("·", SEPARATOR_COLOR), *group]
            for text, color in group:
                pieces.append((offset, text, color))
                offset += measure_card_text(canvas, text, size, True) + space
        if offset - space <= width:
            break
    for offset, text, color in pieces:
        canvas.create_text(x + offset, y, anchor="nw", text=text, fill=color,
                           font=("Sans", size, "bold"), tags="review-details")
    print(None)
