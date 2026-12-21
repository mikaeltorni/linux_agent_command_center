"""acc_afk_indicator.py — dynamic card heights and workflow stage descriptions.

Executed into the indicator namespace after the core formatting helpers.
"""
from workflow_stage_segments import workflow_payload_stage_lines


def card_stage_lines(row, card_width, scale):
    """Format wrapped workflow stage descriptions for one AFK card.

    Parameters: row - published session row; card_width - card pixel width;
        scale - dashboard layout scale.
    Returns: wrapped explanation lines for the row's published workflow stages.
    """
    print(f'row=<redacted> card_width={card_width} scale={scale}')
    workflow = row.get('workflow') if isinstance(row, dict) else None
    line_chars = max(16, int((card_width - 40 * scale) / max(1.0, 5.6 * scale)))
    raw = workflow.get('segments', []) if isinstance(workflow, dict) else []
    result = workflow_payload_stage_lines(raw, line_chars)
    print(result)
    return result


def card_dynamic_height(scale, stage_line_count):
    """Return one card's height including space for stage description lines.

    Parameters: scale - dashboard layout scale; stage_line_count - number of
        wrapped stage description lines drawn inside the card.
    Returns: card pixel height.
    """
    print(f'scale={scale} stage_line_count={stage_line_count}')
    base = int(CARD_HEIGHT * scale)
    result = base if stage_line_count <= 0 else base + stage_line_count * int(13 * scale) + int(10 * scale)
    print(result)
    return result


def dashboard_card_layout(width, scale, max_columns, sections, margin, gap, top, footer_top, heading_height):
    """Lay out variable-height cards in columns and compute page overflow.

    Parameters: width - viewport width; scale - dashboard scale; max_columns -
        widest column count to try; sections - ordered heading and card groups;
        margin - card margin pixels; gap - row and column gap pixels; top - cards
        start y; footer_top - visible bottom edge; heading_height - group heading height.
    Returns: dictionary with columns, card_width, section_tops, card_rows and cards_bottom.
    """
    print(f'width={width} scale={scale} max_columns={max_columns} sections=<redacted> '
          f'margin={margin} gap={gap} top={top} footer_top={footer_top} '
          f'heading_height={heading_height}')
    chosen = {'columns': 1, 'card_width': max(1.0, width - 2 * margin),
              'section_tops': [], 'card_rows': [], 'cards_bottom': top}
    for columns in range(1, max_columns + 1):
        card_width = min((width - margin * 2 - gap * (columns - 1)) / columns, 900 * scale)
        section_tops = []
        card_rows = []
        cards_bottom = top
        for section_index, (label, group) in enumerate(sections):
            section_tops.append(cards_bottom)
            cursor = cards_bottom + (heading_height if label else 0)
            for start in range(0, len(group), columns):
                row_cards = group[start:start + columns]
                lines_by_card = []
                heights = []
                for _workspace, row, _wait_seconds in row_cards:
                    lines = card_stage_lines(row, card_width, scale)
                    lines_by_card.append(lines)
                    heights.append(card_dynamic_height(scale, len(lines)))
                row_height = max(heights) if heights else 0
                for offset, (card, lines, card_height) in enumerate(zip(row_cards, lines_by_card, heights)):
                    _workspace, row, wait_seconds = card
                    x = margin + offset * (card_width + gap)
                    card_rows.append((section_index, start + offset, x, cursor,
                                      card_height, row, wait_seconds, lines))
                cursor += row_height + gap
            cards_bottom = cursor + gap
        if sections:
            cards_bottom -= 2 * gap
        chosen = {'columns': columns, 'card_width': card_width,
                  'section_tops': section_tops, 'card_rows': card_rows,
                  'cards_bottom': cards_bottom}
        if cards_bottom <= footer_top:
            break
    summary = {key: (value if key != 'card_rows' else len(value))
               for key, value in chosen.items()}
    print(summary)
    return chosen


def draw_card_stage_lines(canvas, x, y, card_width, scale, stage_lines):
    """Draw each wrapped stage explanation line below a card's base content.

    Parameters: canvas - Tk drawing surface; x - card left edge; y - card top edge;
        card_width - card pixel width; scale - dashboard layout scale;
        stage_lines - wrapped explanation lines from card_stage_lines.
    Returns: None.
    """
    print(f'canvas={canvas} x={x} y={y} card_width={card_width} scale={scale} '
          f'stage_lines={stage_lines}')
    if stage_lines:
        stage_size = int(10 * scale)
        stage_line_height = int(13 * scale)
        stage_top = y + int(CARD_HEIGHT * scale) + int(1 * scale)
        text_width = max(1, card_width - 40 * scale)
        for line_index, stage_line in enumerate(stage_lines):
            fitted = fit_card_text(canvas, stage_line, text_width, stage_size)
            canvas.create_text(x + 20 * scale, stage_top + line_index * stage_line_height,
                               anchor="nw", text=fitted, fill="#a9bac8",
                               font=("Sans", stage_size), width=text_width)
    print(None)
