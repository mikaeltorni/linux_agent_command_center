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

Usage:
    from logging_utils import get_logger

    logger = get_logger(__name__)
    logger.info("started %s", operation)
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

# Records are formatted with an ISO-like timestamp, level, logger name, and
# message so the resulting files are greppable and machine-parseable.
_LOG_FORMAT = "%(asctime)s %(levelname)-8s %(name)s: %(message)s"
_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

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

    directory = log_directory()
    directory.mkdir(parents=True, exist_ok=True)
    file_handler = logging.FileHandler(directory / _component_file_name(name), encoding="utf-8")
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    stream_handler = logging.StreamHandler(sys.stderr)
    stream_handler.setFormatter(formatter)
    logger.addHandler(stream_handler)

    # Sentinel guards against re-adding handlers on subsequent calls.
    logger._agent_command_center_configured = True  # type: ignore[attr-defined]
    return logger
