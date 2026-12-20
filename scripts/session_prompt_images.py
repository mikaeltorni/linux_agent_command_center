"""Turn attached-image launch context and prompt placeholders into visible markers."""

from __future__ import annotations

import re
import sys

IMAGE_CONTEXT_HEADER = (
    "The user-provided image attachments below are part of this task. Before solving it, "
    "inspect every path below with your image or file-reading tool:"
)
_IMAGE_PATH_ENTRY = re.compile(r"""- (?:@(?:'[^'\n]+'|/\S+)|"(?:[^"\\]|\\.)+")""")
_TRAILING_IMAGE_MARKERS = re.compile(
    r"((?:🖼\s*\d+(?:,\d+)*)(?:\s+🖼\s*\d+(?:,\d+)*)*)\s*$"
)
_PROMPT_IMAGE_MARKERS = re.compile(r"\s*🖼\s*\d+(?:,\d+)*")
_IMAGE_REFERENCE = re.compile(
    r"(?i)\bimage\s+file:\s*(?:file://)?(?:/|~/)[^\s]*?\.(?:png|jpe?g|gif|webp|bmp)(?=\s|$|[A-Za-z])"
    r"|<image\b[^>]*>.*?</image\s*>"
    r"|<image\b[^>]*/?>"
    r"|\[Image\s+#?(\d+)\](?::\s*(?:file://)?(?:/|~/)[^\s]*?\.(?:png|jpe?g|gif|webp|bmp)(?=\s|$|[A-Za-z]))?"
    r"|@(?:'[^']*?\.(?:png|jpe?g|gif|webp|bmp)'|(?:/|~/)[^\s]*?\.(?:png|jpe?g|gif|webp|bmp)(?=\s|$|[A-Za-z]))"
)


def compact_context_images(text: str) -> str:
    """Replace image attachment references with numbered inline image markers.

    Matches the reference shapes a session context text can carry:
    ``image file: <path>`` (Codex goal objectives), ``<image …>…</image>``
    and standalone ``<image …>`` tags (Codex/Vibe image attachments),
    ``[Image #N]`` or OpenCode ``[Image N]`` placeholders with an optional
    ``: <path>`` suffix, and ``@``-mentions of image files (Vibe prompts).

    Parameters: text - goal or prompt text containing optional image references.
    Returns: readable text with adjacent image references grouped in order.
    """
    print(f"text=<redacted length={len(text)}>", file=sys.stderr)
    matches = list(_IMAGE_REFERENCE.finditer(text))
    parts = []
    previous_end = 0
    previous_marker = False
    for count, match in enumerate(matches, 1):
        number = int(match.group(1)) if match.group(1) else count
        between = text[previous_end:match.start()]
        if previous_marker and not between.strip():
            parts[-1] += f",{number}"
        else:
            parts.append(between)
            parts.append(f"🖼 {number}")
        previous_end = match.end()
        previous_marker = True
    tail = text[previous_end:]
    if matches and tail and not tail[0].isspace() and tail[0].isalnum():
        tail = " " + tail
    parts.append(tail)
    result = "".join(parts)
    print(f"result=<redacted length={len(result)}>", file=sys.stderr)
    return result


def compact_context_preview(text: str, limit: int = 240) -> str:
    """Compact one status preview and retain any trailing image marker within the limit.

    Parameters: text - goal or prompt preview source; limit - maximum returned characters.
    Returns: whitespace-normalized text with image references compacted and bounded.
    """
    print(f"text=<redacted length={len(text)}> limit={limit}", file=sys.stderr)
    compacted = " ".join(compact_context_images(text).split())
    if len(compacted) <= limit:
        result = compacted
    else:
        match = _TRAILING_IMAGE_MARKERS.search(compacted)
        if not match:
            result = compacted[:limit]
        else:
            tail = match.group(1)
            if len(tail) >= limit:
                result = tail[:limit]
            else:
                prefix = compacted[:match.start()].rstrip()
                room = limit - len(tail) - 1
                result = (
                    f"{prefix[:room].rstrip()} {tail}"
                    if room > 0 and prefix else tail[:limit]
                )
    print(f"result=<redacted length={len(result)}>", file=sys.stderr)
    return result


def history_prompt_identity(text: str) -> str:
    """Normalize a prompt for matching the saved launch prompt against transcript turns.

    Parameters: text - cleaned user prompt possibly containing image markers.
    Returns: prompt text with image markers removed and outer whitespace trimmed.
    """
    print(f"text=<redacted length={len(text)}>", file=sys.stderr)
    result = _PROMPT_IMAGE_MARKERS.sub("", text).strip()
    print(f"result=<redacted length={len(result)}>", file=sys.stderr)
    return result


def appendix_image_marker(paths: str) -> str:
    """Build the numbered image marker for validated trailing appendix path lines.

    Parameters: paths - newline-separated path entry lines from an image appendix.
    Returns: inline image marker such as ``🖼 1`` or grouped numbers.
    """
    print(f"paths=<redacted length={len(paths)}>", file=sys.stderr)
    count = len(paths.splitlines()) if paths else 0
    result = f"🖼 {','.join(str(number) for number in range(1, count + 1))}" if count else ""
    print(result, file=sys.stderr)
    return result


def split_image_appendix(text: str) -> tuple[str, str]:
    """Separate a valid trailing launch image appendix from the authored prompt.

    Parameters: text - extracted user prompt possibly ending in an image appendix.
    Returns: prompt text before the appendix and the validated path lines, or empty paths.
    """
    print(f"text=<redacted length={len(text)}>", file=sys.stderr)
    prefix = f"{IMAGE_CONTEXT_HEADER}\n"
    if text.startswith(prefix):
        before, paths = "", text.removeprefix(prefix)
    else:
        before, _, paths = text.rpartition(f"\n\n{prefix}")
    if paths and all(_IMAGE_PATH_ENTRY.fullmatch(line) for line in paths.splitlines()):
        result = (before.rstrip(), paths)
    else:
        result = (text, "")
    print(f"before=<redacted length={len(result[0])}> paths=<redacted length={len(result[1])}>", file=sys.stderr)
    return result
