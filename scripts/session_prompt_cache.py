"""Remember prompts already read from transcripts, so a refresh reads only new text."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable, Iterable

MAX_FILES = 256
# Bytes compared before continuing, to notice a file rewritten in place.
MARK_BYTES = 256

_appended: dict[tuple[str, str], dict[str, Any]] = {}
_versions: dict[tuple[str, ...], tuple[Any, list[Any]]] = {}


def appended_items(path: Path, name: str, read_record: Callable[[dict[str, Any]], Any]) -> list[Any]:
    """Collect items from a JSON-lines file that normally only grows.

    Parameters: path - transcript; name - kind of item, so callers do not mix;
        read_record - returns the item of a record, or None when it has none.
    Returns: every item in file order.
    """
    print(f"path=<private transcript> name={name} read_record={object.__repr__(read_record)}", file=sys.stderr)
    key = (str(path), name)
    saved = _appended.pop(key, None)
    with path.open("rb") as stream:
        inode = _identity(path)[0]
        if saved is None or saved["inode"] != inode or not _continues(stream, saved):
            saved = {"inode": inode, "offset": 0, "mark": b"", "items": []}
        stream.seek(saved["offset"])
        unfinished = []
        for line in stream:
            items = _line_items(line, read_record)
            if line.endswith(b"\n"):
                saved["items"] += items
                saved["offset"] += len(line)
                saved["mark"] = (saved["mark"] + line)[-MARK_BYTES:]
            else:
                unfinished = items  # read again once its writer has finished the line
    _appended[key] = saved
    _trim(_appended)
    result = saved["items"] + unfinished
    print(f"items={len(result)}", file=sys.stderr)
    return result


def unchanged_items(name: str, files: Iterable[Path], read_all: Callable[[list[Path]], list[Any]]) -> list[Any]:
    """Reuse the items of a group of files until one of them changes.

    Parameters: name - kind of item; files - transcripts; read_all - reads the
        items of the whole group.
    Returns: the items.
    """
    print(f"name={name} files=<private transcripts> read_all={object.__repr__(read_all)}", file=sys.stderr)
    paths = list(files)
    key = (name, *map(str, paths))
    try:
        version = [_identity(path) for path in paths]
    except OSError:
        version = None
    saved = _versions.pop(key, None)
    result = saved[1] if saved is not None and version is not None and saved[0] == version else read_all(paths)
    if version is not None:
        _versions[key] = (version, result)
        _trim(_versions)
    print(f"items={len(result)}", file=sys.stderr)
    return list(result)


def _identity(path: Path) -> tuple[int, int, int]:
    """Identify one version of a file.

    Parameters: path - file.
    Returns: inode, change time and size.
    """
    print("path=<private transcript>", file=sys.stderr)
    info = path.stat()
    result = info.st_ino, info.st_mtime_ns, info.st_size
    print(result, file=sys.stderr)
    return result


def _continues(stream: Any, saved: dict[str, Any]) -> bool:
    """Tell whether the text read before is still in place.

    Parameters: stream - open transcript; saved - earlier reading.
    Returns: False when the file was shortened or rewritten.
    """
    print(f"stream={object.__repr__(stream)} saved=<private prompts>", file=sys.stderr)
    stream.seek(saved["offset"] - len(saved["mark"]))
    result = stream.read(len(saved["mark"])) == saved["mark"]
    print(result, file=sys.stderr)
    return result


def _line_items(line: bytes, read_record: Callable[[dict[str, Any]], Any]) -> list[Any]:
    """Read the item of one transcript line.

    Parameters: line - raw line; read_record - returns its item or None.
    Returns: a list with the item, empty for damaged or other lines.
    """
    print(f"line=<private line> read_record={object.__repr__(read_record)}", file=sys.stderr)
    try:
        record = json.loads(line.decode("utf-8", errors="replace"))
    except json.JSONDecodeError:
        record = None
    item = read_record(record) if isinstance(record, dict) else None
    result = [] if item is None else [item]
    print(f"items={len(result)}", file=sys.stderr)
    return result


def _trim(cache: dict[Any, Any]) -> None:
    """Forget the least recently used files beyond the limit.

    Parameters: cache - readings, oldest use first.
    Returns: None.
    """
    print(f"cache={len(cache)}", file=sys.stderr)
    while len(cache) > MAX_FILES:
        del cache[next(iter(cache))]
    print(None, file=sys.stderr)
