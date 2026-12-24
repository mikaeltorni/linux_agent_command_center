"""Turn a styled tmux capture into plain text without suggested composer text.

Agent CLIs draw autocomplete suggestions and placeholder hints as faint text
after the cursor. A plain capture drops that styling, so a suggestion looks
typed. Reading the style tells them apart without knowing any wording.
"""
from __future__ import annotations

import re

# Styling (SGR), other control sequences, OSC sequences such as hyperlinks, and
# the shift characters tmux writes around line-drawing cells.
_ESCAPE_RE = re.compile(
    r"\x1b\[(?P<sgr>[0-9;:]*)m"
    r"|\x1b\[[0-?]*[ -/]*[@-~]"
    r"|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"
    r"|[\x0e\x0f]"
)
_PROMPT_RE = re.compile(r"^\s*[›❯>](?:\s|$)")
_RULE_RE = re.compile(r"^\s*[─━╌═╭╮╰╯┌┐└┘-]{3,}")

_FAINT = "f"
_CURSOR = "c"
_NORMAL = "n"


def _next_style(params: str, faint: bool, inverse: bool) -> tuple[bool, bool]:
    """Apply one SGR sequence to the faint and inverse attributes.

    Parameters: params - text between ``ESC[`` and ``m``; faint - current faint
        state; inverse - current inverse state.
    Returns: the updated ``(faint, inverse)`` pair.
    """
    print(f"params={params!r} faint={faint} inverse={inverse}")
    codes = params.split(";")
    index = 0
    while index < len(codes):
        code = codes[index]
        if code in {"38", "48", "58"}:
            # Colour arguments follow; a 2 among them does not mean faint.
            mode = codes[index + 1] if index + 1 < len(codes) else ""
            index += {"5": 3, "2": 5}.get(mode, 1)
            continue
        if code in {"", "0"}:
            faint = inverse = False
        elif code == "2":
            faint = True
        elif code == "22":
            faint = False
        elif code == "7":
            inverse = True
        elif code == "27":
            inverse = False
        index += 1
    result = (faint, inverse)
    print(result)
    return result


def _plain_lines_with_styles(styled: str) -> list[tuple[str, str]]:
    """Split a styled capture into plain lines and one style mark per character.

    Parameters: styled - output of ``tmux capture-pane -e``.
    Returns: ``(text, marks)`` per line; styles carry over line breaks as in tmux.
    """
    print(f"styled=<pane redacted, {len(styled)} characters>")
    faint = inverse = False
    result = []
    for line in styled.split("\n"):
        text = marks = ""
        position = 0
        for escape in _ESCAPE_RE.finditer(line):
            chunk = line[position:escape.start()]
            text += chunk
            marks += (_FAINT if faint else _CURSOR if inverse else _NORMAL) * len(chunk)
            position = escape.end()
            if escape["sgr"] is not None:
                faint, inverse = _next_style(escape["sgr"], faint, inverse)
        chunk = line[position:]
        text += chunk
        marks += (_FAINT if faint else _CURSOR if inverse else _NORMAL) * len(chunk)
        result.append((text, marks))
    print(f"<{len(result)} lines redacted>")
    return result


def _ghost_start(text: str, marks: str) -> int:
    """Find where trailing suggested text begins on one line.

    Parameters: text - plain line; marks - style mark per character.
    Returns: index of the first suggested character, or the line length if none.
    """
    print(f"text=<redacted, {len(text)} characters> marks={marks}")
    result = len(text)
    end = len(text.rstrip())
    start = end
    while start and (marks[start - 1] == _FAINT or text[start - 1].isspace()):
        start -= 1
    if _FAINT in marks[start:end]:
        # The block cursor sits on the first suggested character.
        if start and marks[start - 1] == _CURSOR and marks[start] == _FAINT:
            start -= 1
        result = start
    print(result)
    return result


def plain_text_without_suggestion(styled: str) -> str:
    """Remove styling, and the faint suggestion in the bottom input box.

    Parameters: styled - output of ``tmux capture-pane -e``.
    Returns: plain pane text; faint text outside the input box is kept.
    """
    print(f"styled=<pane redacted, {len(styled)} characters>")
    lines = _plain_lines_with_styles(styled)
    plain = [text for text, _marks in lines]
    prompt = next(
        (index for index in range(len(plain) - 1, -1, -1) if _PROMPT_RE.match(plain[index])),
        None,
    )
    if prompt is not None:
        for index in range(prompt, len(lines)):
            text, marks = lines[index]
            if not text.strip() or _RULE_RE.match(text):
                break
            start = _ghost_start(text, marks)
            # A long suggestion wraps onto lines that are faint throughout.
            if index > prompt and text[:start].strip():
                break
            if start == len(text):
                break
            plain[index] = text[:start]
    result = "\n".join(plain)
    print(f"<pane redacted, {len(result)} characters>")
    return result
