"""scripts/acc_help.py — kitty_screen slice.
"""
from __future__ import annotations

import json
import shlex
import subprocess
import sys




def read_kitty_screen_text(pid: int) -> str:
    """Read visible screen text from the active window of a Kitty process.

    Parameters: pid - OS process id of the Kitty instance.
    Returns: visible screen text of the active Kitty window, or an empty string on failure.
    """
    print(f"pid={pid}", file=sys.stderr)
    if not isinstance(pid, int) or pid <= 0:
        print("", file=sys.stderr)
        return ""
    address = f"{_KITTY_LISTEN_PREFIX}-{pid}"
    try:
        ls_proc = subprocess.run(
            ["kitty", "@", "--to", address, "ls"],
            check=False,
            capture_output=True,
            text=True,
            timeout=1.5,
        )
    except (OSError, subprocess.TimeoutExpired):
        print("", file=sys.stderr)
        return ""
    if ls_proc.returncode != 0:
        print("", file=sys.stderr)
        return ""
    try:
        os_windows = json.loads(ls_proc.stdout or "[]")
    except json.JSONDecodeError:
        print("", file=sys.stderr)
        return ""
    if not isinstance(os_windows, list) or not os_windows:
        print("", file=sys.stderr)
        return ""
    chosen_os = next(
        (item for item in os_windows if isinstance(item, dict) and item.get("is_focused")),
        next(
            (item for item in os_windows if isinstance(item, dict) and item.get("is_active")),
            os_windows[0] if isinstance(os_windows[0], dict) else None,
        ),
    )
    if not chosen_os:
        print("", file=sys.stderr)
        return ""
    tabs = [tab for tab in (chosen_os.get("tabs") or []) if isinstance(tab, dict)]
    active_tab = next((tab for tab in tabs if tab.get("is_active")), tabs[0] if tabs else None)
    if not active_tab:
        print("", file=sys.stderr)
        return ""
    windows = [win for win in (active_tab.get("windows") or []) if isinstance(win, dict)]
    active_win = next((win for win in windows if win.get("is_active")), windows[0] if windows else None)
    win_id = active_win.get("id") if active_win else None
    if win_id is None:
        print("", file=sys.stderr)
        return ""
    try:
        text_proc = subprocess.run(
            ["kitty", "@", "--to", address, "get-text", "--match", f"id:{win_id}", "--extent", "screen"],
            check=False,
            capture_output=True,
            text=True,
            timeout=1.5,
        )
    except (OSError, subprocess.TimeoutExpired):
        print("", file=sys.stderr)
        return ""
    result = text_proc.stdout if text_proc.returncode == 0 else ""
    print(f"len={len(result)}", file=sys.stderr)
    return result


def extract_kitty_command_tokens(screen_text: str) -> list[str]:
    """Extract the active command tokens being typed at the bottom of a Kitty screen.

    Parameters: screen_text - visible text captured from a Kitty terminal screen.
    Returns: list of command tokens for the final shell segment, or an empty list.
    """
    print(f"screen_text_len={len(screen_text or '')}", file=sys.stderr)
    lines = [line.rstrip() for line in (screen_text or "").splitlines()]
    while lines and not lines[-1].strip():
        lines.pop()
    if not lines:
        print([], file=sys.stderr)
        return []
    prompt_index = None
    for idx in range(len(lines) - 1, max(-1, len(lines) - 7), -1):
        if _PROMPT_PREFIX_RE.match(lines[idx]):
            prompt_index = idx
            break
    if prompt_index is not None:
        combined = "".join(lines[prompt_index:])
        command_line = _PROMPT_PREFIX_RE.sub("", combined, count=1).strip()
    else:
        command_line = lines[-1].strip()
    if not command_line:
        print([], file=sys.stderr)
        return []
    segments = _SHELL_SEPARATOR_RE.split(command_line)
    active_segment = segments[-1].strip() if segments else ""
    if not active_segment:
        print([], file=sys.stderr)
        return []
    try:
        tokens = shlex.split(active_segment)
    except ValueError:
        tokens = active_segment.split()
    index = 0
    while index < len(tokens) and (
        _ENV_ASSIGNMENT_RE.match(tokens[index]) or tokens[index] in _SHELL_WRAPPERS
    ):
        index += 1
    result = tokens[index:]
    print(result, file=sys.stderr)
    return result
