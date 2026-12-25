#!/usr/bin/env python3
"""Centralized logging utility for Agent Command Center Python scripts.

Every repository-generated Python log file is written under the repository-root
``.log/`` directory (never the repo root, ``data/``, ``/tmp``, or scattered
component folders), in line with the project logging guidelines. ``.log/`` is
already listed in ``.gitignore`` so these runtime artifacts are never committed.

Components:
  - ``log_directory``: Resolve (and is the single source of truth for) the
    repository-root ``.log`` directory path.
  - ``get_logger``: Return a process-wide, idempotently configured logger that
    writes timestamped, level-tagged, structured records to both a per-component
    file under ``.log/`` and stderr.
  - ``log_call``: Decorate observable functions with standardized argument and
    return-value tracing.

Usage:
    from acc_logging_utils import get_logger, log_call

    logger = get_logger(__name__)

    @log_call(logger)
    def run(operation):
        logger.info("started %s", operation)
        return operation()
"""

from __future__ import annotations

import functools
import inspect
import logging
import sys
import threading
import traceback
from contextlib import contextmanager, redirect_stderr
from pathlib import Path
from typing import Any, Callable, Iterator, TextIO, TypeVar

# Records are formatted with an ISO-like timestamp, level, logger name, and
# message so the resulting files are greppable and machine-parseable.
_LOG_FORMAT = "%(asctime)s %(levelname)-8s %(name)s: %(message)s"
_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"
F = TypeVar("F", bound=Callable[..., Any])

# Maps the legacy textual log levels used by this repository's installer scripts
# onto standard-library severities, so the historical ``_log("warn", ...)`` call
# style keeps working while routing through the centralized logger.
_LEVEL_BY_NAME = {
    "verbose": logging.DEBUG,
    "debug": logging.DEBUG,
    "info": logging.INFO,
    "warn": logging.WARNING,
    "warning": logging.WARNING,
    "error": logging.ERROR,
}


# Set while routine stderr traces are dropped, so failures still have a stream.
_preserved_stderr: TextIO | None = None


def failure_stream() -> TextIO:
    """Return the stream that shows failures even while traces are dropped.

    Parameters: none.
    Returns: preserved stderr, or the current stderr outside a dropped scope.
    """
    return sys.stderr if _preserved_stderr is None else _preserved_stderr


def report_failure(message: str) -> None:
    """Show one failure that must stay visible in a long-running monitor.

    Parameters: message - failure text without private content.
    Returns: None.
    """
    print(message, file=failure_stream(), flush=True)


def _report_thread_crash(args: Any) -> None:
    """Show an uncaught worker exception on the failure stream.

    Parameters: args - threading.excepthook arguments.
    Returns: None.
    """
    if args.exc_type is SystemExit:
        return
    name = args.thread.name if args.thread else "unknown"
    details = "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback))
    report_failure(f"Exception in thread {name}:\n{details.rstrip()}")


@contextmanager
def drop_stderr_traces(sink: TextIO) -> Iterator[None]:
    """Send routine stderr prints to a sink while failures stay visible.

    Parameters: sink - stream that receives routine traces.
    Returns: context restoring stderr and the thread crash hook on exit.
    """
    global _preserved_stderr
    previous, hook = _preserved_stderr, threading.excepthook
    _preserved_stderr = failure_stream()
    threading.excepthook = _report_thread_crash
    try:
        with redirect_stderr(sink):
            yield
    finally:
        threading.excepthook = hook
        _preserved_stderr = previous


def log_directory() -> Path:
    """Return the repository-root ``.log`` directory path.

    Returns:
        Path: ``<repo-root>/.log``. This module lives in ``scripts/``, so the
            repository root is its parent's parent. The directory is not created
            here; :func:`get_logger` creates it lazily before writing.
    """
    return Path(__file__).resolve().parent.parent / ".log"


def log_leveled(logger: logging.Logger, level: str, message: str) -> None:
    """Emit ``message`` on ``logger`` using a textual level name.

    Shared replacement for the per-script ``_log(level, msg)`` helpers that
    previously each printed ``[LEVEL] msg`` to stderr. Centralizing it removes
    that duplication and routes installer output into the ``.log/`` files.

    Args:
        logger: Target logger, normally obtained from :func:`get_logger`.
        level: Textual severity ("verbose"/"debug", "info", "warn"/"warning",
            "error"); unrecognized names fall back to ``INFO``.
        message: Already-formatted message text to record.
    """
    logger.log(_LEVEL_BY_NAME.get(level.lower(), logging.INFO), "%s", message)


def _component_file_name(name: str) -> str:
    """Return a safe ``<component>.log`` file name for a logger name.

    Args:
        name: Logger name, typically a module ``__name__`` such as
            ``"scripts.tracker_project_context"`` or ``"__main__"``.

    Returns:
        str: A flat, filesystem-safe file name where dotted module paths are
            collapsed to their final segment (``tracker_project_context.log``) so
            related records from one component land in one predictable file.
    """
    leaf = name.rsplit(".", 1)[-1].strip() or "agent_command_center"
    sanitized = "".join(char if char.isalnum() or char in "-_" else "_" for char in leaf)
    return f"{sanitized}.log"


def get_logger(name: str, level: int = logging.INFO) -> logging.Logger:
    """Return an idempotently configured logger writing under ``.log/``.

    The logger is given exactly one file handler (per-component file under the
    repository-root ``.log`` directory) and one stream handler (stderr). Repeat
    calls for the same ``name`` return the same logger without stacking
    duplicate handlers, so importing modules can call this freely at module
    scope.

    Args:
        name: Logger name, normally the caller's ``__name__``. Used both as the
            standard library logger key and to derive the ``.log/`` file name.
        level: Minimum severity to emit, e.g. ``logging.DEBUG`` for verbose
            runs. Defaults to ``logging.INFO``.

    Returns:
        logging.Logger: The configured logger. ``propagate`` is disabled so the
            root logger cannot double-emit the same record.
    """
    logger = logging.getLogger(name)
    logger.setLevel(level)
    logger.propagate = False

    if getattr(logger, "_agent_command_center_configured", False):
        # Already wired up in this process; only honor a possibly-changed level.
        return logger

    formatter = logging.Formatter(fmt=_LOG_FORMAT, datefmt=_DATE_FORMAT)

    try:
        directory = log_directory()
        directory.mkdir(parents=True, exist_ok=True)
        file_handler: logging.Handler = logging.FileHandler(
            directory / _component_file_name(name), encoding="utf-8"
        )
    except OSError:
        file_handler = logging.NullHandler()
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    stream_handler = logging.StreamHandler(failure_stream())
    stream_handler.setFormatter(formatter)
    logger.addHandler(stream_handler)

    # Sentinel guards against re-adding handlers on subsequent calls.
    logger._agent_command_center_configured = True  # type: ignore[attr-defined]
    return logger


def log_call(logger: logging.Logger, level: int = logging.DEBUG) -> Callable[[F], F]:
    """Trace a function call with standardized enter and exit records.

    Each emitted record includes the wrapped function's ``file:qualname`` and
    logs every bound argument on entry plus the return value on exit. The
    decorator does not log timing or intermediate state; explicit logger calls
    remain responsible for meaningful transitions and boundary failures.

    Args:
        logger: Centralized logger obtained from :func:`get_logger`.
        level: Logging level used for the entry and exit records.

    Returns:
        A decorator for the target callable.
    """

    def decorator(func: F) -> F:
        """Wrap ``func`` with centralized call tracing."""
        location = f"{Path(func.__code__.co_filename).name}:{func.__qualname__}"
        signature = inspect.signature(func)

        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            """Log the bound arguments, call ``func``, then log its result."""
            if not logger.isEnabledFor(level):
                return func(*args, **kwargs)  # large arguments are slow to render
            bound = signature.bind(*args, **kwargs)
            bound.apply_defaults()
            rendered = ", ".join(f"{name}={value!r}" for name, value in bound.arguments.items())
            logger.log(level, "ENTER %s(%s)", location, rendered)
            result = func(*args, **kwargs)
            logger.log(level, "EXIT %s -> %r", location, result)
            return result

        return wrapper  # type: ignore[return-value]

    return decorator
