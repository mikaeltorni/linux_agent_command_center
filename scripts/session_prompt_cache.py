"""Remember prompts already read from transcripts, so a refresh reads only changed files."""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Callable, Iterable

MAX_FILES = 256

_versions: dict[tuple[str, ...], tuple[Any, list[Any]]] = {}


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


def _trim(cache: dict[Any, Any]) -> None:
    """Forget the least recently used files beyond the limit.

    Parameters: cache - readings, oldest use first.
    Returns: None.
    """
    print(f"cache={len(cache)}", file=sys.stderr)
    while len(cache) > MAX_FILES:
        del cache[next(iter(cache))]
    print(None, file=sys.stderr)
