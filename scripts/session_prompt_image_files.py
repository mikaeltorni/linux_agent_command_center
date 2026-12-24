"""Turn recorded prompt attachments into private image files a desktop viewer can open."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from acc_logging_utils import report_failure
from session_prompt_antigravity import antigravity_launch_images
from session_prompt_images import IMAGE_CONTEXT_HEADER, image_reference_texts, split_image_appendix

_MAX_IMAGE_BYTES = 50 * 1024 * 1024
_TAG_PATH = re.compile(r'\bpath="([^"]+)"')
_REFERENCE_PATH = re.compile(r"(?:~/|/).*", re.DOTALL)


def _image_extension(data: bytes) -> str:
    """Identify a supported picture from its leading bytes.

    Parameters: data - complete file content.
    Returns: matching file extension, or empty for anything that is not a picture.
    """
    print(f"data=<redacted length={len(data)}>", file=sys.stderr)
    result = ""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        result = ".png"
    elif data.startswith(b"\xff\xd8\xff"):
        result = ".jpg"
    elif data.startswith((b"GIF87a", b"GIF89a")):
        result = ".gif"
    elif data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        result = ".webp"
    elif data.startswith(b"BM"):
        result = ".bmp"
    print(result, file=sys.stderr)
    return result


def _source_bytes(source: str) -> bytes:
    """Load one recorded attachment without using the network.

    Parameters: source - base64 data URL, file URL or absolute local path.
    Returns: attachment content, or empty when it is unavailable or oversized.
    """
    print(f"source=<redacted length={len(source)}>", file=sys.stderr)
    result = b""
    try:
        if source.startswith("data:"):
            header, _, payload = source.partition(",")
            if header.endswith(";base64"):
                result = base64.b64decode(payload)
        else:
            path = Path(unquote(urlparse(source).path) if source.startswith("file://") else source).expanduser()
            if path.is_absolute() and path.is_file() and path.stat().st_size <= _MAX_IMAGE_BYTES:
                result = path.read_bytes()
    except (OSError, RuntimeError, ValueError, binascii.Error) as error:
        report_failure(f"attachment unavailable: {type(error).__name__}")
    if len(result) > _MAX_IMAGE_BYTES:
        result = b""
    print(f"bytes={len(result)}", file=sys.stderr)
    return result


def viewable_images(sources: list[str], cache_dir: Path) -> list[str]:
    """Save available attachments as private content-addressed files.

    Parameters: sources - recorded attachments in prompt order; cache_dir - private image cache.
    Returns: absolute paths of the attachments that are readable pictures.
    """
    print(f"sources={len(sources)} cache_dir={cache_dir}", file=sys.stderr)
    result = []
    for source in sources:
        data = _source_bytes(source) if source else b""
        extension = _image_extension(data)
        if not extension:
            continue
        path = cache_dir / f"{hashlib.sha256(data).hexdigest()}{extension}"
        try:
            if not path.is_file():
                cache_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
                # Atomic: the overlay and the popup can export the same image together.
                descriptor, temporary = tempfile.mkstemp(dir=cache_dir)
                with os.fdopen(descriptor, "wb") as output:
                    output.write(data)
                os.replace(temporary, path)
        except OSError as error:
            report_failure(f"image cache unavailable: {type(error).__name__}")
            continue
        result.append(str(path))
    print(f"images={len(result)}", file=sys.stderr)
    return result


def turns_with_viewable_images(turns: list[dict[str, Any]], cache_dir: Path) -> list[dict[str, Any]]:
    """Replace internal attachment sources with viewable file paths.

    Parameters: turns - discussion rows with optional image_sources; cache_dir - private image cache.
    Returns: rows with images set only where a picture is available.
    """
    print(f"turns={len(turns)} cache_dir={cache_dir}", file=sys.stderr)
    result = []
    for turn in turns:
        row = {key: value for key, value in turn.items() if key != "image_sources"}
        if images := viewable_images(turn.get("image_sources") or [], cache_dir):
            row["images"] = images
        result.append(row)
    print(f"turns={len(result)}", file=sys.stderr)
    return result


def text_image_sources(text: str) -> list[str]:
    """Read attachment paths written into prompt text by ACC or a harness.

    Parameters: text - raw prompt before display cleaning.
    Returns: referenced local image paths in order.
    """
    print(f"text=<redacted length={len(text)}>", file=sys.stderr)
    _, appendix = split_image_appendix(text)
    result = []
    if appendix:
        for line in appendix.splitlines():
            entry = line.removeprefix("- ")
            result.append(json.loads(entry) if entry.startswith('"') else entry.removeprefix("@").strip("'"))
    else:
        for reference in image_reference_texts(text):
            if reference.startswith("<"):
                match = _TAG_PATH.search(reference)
                path = match[1] if match else ""
            else:
                match = _REFERENCE_PATH.search(reference)
                path = match[0].rstrip("'") if match else ""
            if path:
                result.append(path)
    print(f"sources={len(result)}", file=sys.stderr)
    return result


def prompt_image_sources(text: str, native: list[str]) -> list[str]:
    """Choose the attachments to show beside one prompt.

    Parameters: text - raw prompt before display cleaning; native - sources recorded with it.
    Returns: available native sources, otherwise paths referenced by the text.
    """
    print(f"text=<redacted length={len(text)}> native={len(native)}", file=sys.stderr)
    result = [source for source in native if source] or text_image_sources(text)
    print(f"sources={len(result)}", file=sys.stderr)
    return result


def launch_image_sources(entry: dict[str, Any]) -> list[str]:
    """Read images attached when ACC launched a session.

    Parameters: entry - registry row with its saved launch command.
    Returns: image paths from launch options or the generated prompt appendix.
    """
    print(f"session_id={entry.get('id')}", file=sys.stderr)
    result = list(antigravity_launch_images(entry))
    command = entry.get("launch_command")
    if not result and isinstance(command, list):
        tokens = [str(token) for token in command]
        for index, token in enumerate(tokens):
            if token == "--":
                break
            if token == "--image" and index + 1 < len(tokens):
                result.append(tokens[index + 1])
        if not result:
            for token in tokens:
                if IMAGE_CONTEXT_HEADER in token:
                    result.extend(text_image_sources(token))
    print(f"sources={len(result)}", file=sys.stderr)
    return result
