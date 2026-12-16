#!/usr/bin/env python3
"""sanitize_commit_msg.py — Normalize AI co-author trailers in commit messages.

Components:
  - sanitize_commit_message(text): Pure function returning a cleaned message.
  - main(argv): commit-msg hook entry point; rewrites the message file in place.

Installed into ``~/.git-hooks/`` alongside the generated ``commit-msg`` wrapper
by ``lib/git_identity.sh``. It enforces a single canonical Claude co-author
trailer and strips OpenAI/Codex attribution and AI marketing footers so the
author identity and trailers committed to real projects stay correct.

Usage:
  python3 sanitize_commit_msg.py <commit-msg-file>
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

CANONICAL_CLAUDE_TRAILER = "Co-Authored-By: Claude <noreply@anthropic.com>"

_CLAUDE_COAUTHOR_RE = re.compile(r"^Co-Authored-By:\s*.*(Claude|Anthropic).*$", re.I)
_OPENAI_COAUTHOR_RE = re.compile(r"^Co-Authored-By:\s*.*(OpenAI|Codex).*$", re.I)
_VIBE_COAUTHOR_RE = re.compile(r"^Co-Authored-By:\s*.*(Mistral|Vibe).*$", re.I)
_GENERATED_OPENAI_RE = re.compile(r"^Generated with .*?(OpenAI|Codex).*$", re.I)
_GENERATED_CLAUDE_RE = re.compile(r"^Generated with .*?Claude.*$", re.I)
_GENERATED_VIBE_RE = re.compile(r"^Generated (?:by|with) .*?(Mistral|Vibe).*$", re.I)
_CLAUDE_SESSION_RE = re.compile(r"^Claude-Session:\s*.*$", re.I)


def sanitize_commit_message(text: str) -> str:
    """Return ``text`` with AI attribution trailers normalized.

    Any Claude/Anthropic co-author line is collapsed to a single canonical
    ``Co-Authored-By: Claude <noreply@anthropic.com>`` trailer (regardless of
    the email it carried, so a private or wrong address never lands in a real
    commit). OpenAI/Codex and Mistral/Vibe co-author trailers, AI "Generated
    by/with" footers, and ``Claude-Session`` links are removed entirely.

    Parameters: text - the raw commit message contents.
    Returns: the cleaned commit message, terminated by a single trailing newline.
    """
    print(f"text={text}")
    out: list[str] = []
    saw_claude = False

    for line in text.splitlines():
        stripped = line.strip()

        if _CLAUDE_COAUTHOR_RE.match(stripped):
            if not saw_claude:
                out.append(CANONICAL_CLAUDE_TRAILER)
                saw_claude = True
            continue
        if _OPENAI_COAUTHOR_RE.match(stripped):
            continue
        if _VIBE_COAUTHOR_RE.match(stripped):
            continue
        if _GENERATED_OPENAI_RE.match(stripped):
            continue
        if _GENERATED_CLAUDE_RE.match(stripped):
            continue
        if _GENERATED_VIBE_RE.match(stripped):
            continue
        if _CLAUDE_SESSION_RE.match(stripped):
            continue

        out.append(line)

    result = "\n".join(out).rstrip() + "\n"
    print(result)
    return result


def main(argv: list[str] | None = None) -> int:
    """Rewrite the commit message file named on the command line.

    Parameters: argv - optional argument list; defaults to sys.argv[1:] with the commit message file path as the first argument.
    Returns: 0 on success, 2 when the message-file argument is missing.
    """
    print(f"argv={argv}")
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        print("usage: sanitize_commit_msg.py <commit-msg-file>", file=sys.stderr)
        result = 2
        print(result)
        return result

    path = Path(args[0])
    path.write_text(sanitize_commit_message(path.read_text(encoding="utf-8")), encoding="utf-8")
    result = 0
    print(result)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
