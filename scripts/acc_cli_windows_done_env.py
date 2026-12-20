"""scripts/acc_cli_windows.py — done_env slice.
"""
from __future__ import annotations

import os
import re
import tempfile
from collections.abc import Iterable, Mapping
from pathlib import Path




DONE_ENV_NAME = "ACC_CLI_WINDOW_DONE"
CLI_WINDOW_ACTIVE_FILENAME = "cli_window_active.json"
_DONE_EXPORT = re.compile(rf"^export {DONE_ENV_NAME}=(.*)$")


def cli_window_env_path(env_file: Path | str | None = None) -> Path | None:
    """Return the runtime env file that records finished CLI instances.

    Parameters: env_file - explicit env file, or None to use
        ACC_CLI_WINDOW_ENV_FILE and then the sourced tracker env.

    Returns: the env file path, or None when a test must not touch the user's file.
    """
    print(f"env_file={env_file}")
    if env_file is not None and str(env_file).strip():
        path = Path(env_file)
        print(path)
        return path
    override = os.environ.get("ACC_CLI_WINDOW_ENV_FILE", "").strip()
    if override:
        path = Path(override)
        print(path)
        return path
    if os.environ.get("PYTEST_CURRENT_TEST"):
        print(None)
        return None
    path = Path.home() / ".config" / "codex-agent-tracker" / "env"
    print(path)
    return path


def _unquote_env_value(value: str) -> str:
    """Remove one pair of quotes and restore escaped single quotes.

    Parameters: value - the raw right-hand side of an export line.

    Returns: the stored text.
    """
    print(f"value={value}")
    text = str(value or "").strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in {"'", '"'}:
        text = text[1:-1]
    text = text.replace("'\\''", "'")
    print(text)
    return text


def parse_done_instance_ids(text: str | None) -> tuple[str, ...]:
    """Read finished instance ids from one env file body.

    Parameters: text - env file text that may contain ACC_CLI_WINDOW_DONE.

    Returns: finished instance ids from the last export, in first-seen order.
    """
    print(f"text={text}")
    chosen = ""
    for line in str(text or "").splitlines():
        match = _DONE_EXPORT.match(line.strip())
        if match:
            chosen = match.group(1)
    raw = _unquote_env_value(chosen)
    found: list[str] = []
    seen: set[str] = set()
    for part in raw.split(","):
        item = part.strip()
        if item and item not in seen:
            seen.add(item)
            found.append(item)
    result = tuple(found)
    print(result)
    return result


def _format_done_export(instance_ids: Iterable[str]) -> str:
    """Format the finished-instance export line.

    Parameters: instance_ids - instance ids to store, in order.

    Returns: one single-quoted shell export line.
    """
    print(f"instance_ids={instance_ids}")
    joined = ",".join(str(item) for item in instance_ids)
    quoted = "'" + joined.replace("'", "'\\''") + "'"
    line = f"export {DONE_ENV_NAME}={quoted}"
    print(line)
    return line


def _rewrite_env_text(text: str, instance_ids: Iterable[str]) -> str:
    """Replace the finished-instance export and keep every other line.

    Parameters: text - current env file body; instance_ids - ids to store.

    Returns: the rewritten env file body.
    """
    print(f"text={text} instance_ids={instance_ids}")
    export_line = _format_done_export(instance_ids)
    kept = [
        line for line in str(text or "").splitlines()
        if not _DONE_EXPORT.match(line.strip())
    ]
    while kept and kept[-1] == "":
        kept.pop()
    kept.append(export_line)
    body = "\n".join(kept) + "\n"
    print(body)
    return body


def _replace_text_file(path: Path, body: str) -> None:
    """Atomically replace one text file.

    Parameters: path - destination file; body - full new text.

    Returns: None.
    """
    print(f"path={path} body={body}")
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        "w",
        encoding="utf-8",
        dir=str(path.parent),
        prefix=f".{path.name}.",
        delete=False,
    )
    try:
        with handle:
            handle.write(body)
        os.replace(handle.name, path)
    except OSError:
        try:
            os.unlink(handle.name)
        except OSError:
            pass
        raise
    print(None)
