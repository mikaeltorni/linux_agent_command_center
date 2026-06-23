"""Tests for the centralized logging utility (scripts/acc_logging_utils.py).

Covers:
  - Resolution and creation of the repository-root ``.log/`` directory.
  - Handler configuration (file + stream) and idempotent re-configuration.
  - That emitted records are actually written to the per-component log file.
"""

from __future__ import annotations

import importlib
import logging
from pathlib import Path

import acc_logging_utils as logging_utils


def test_log_dir_is_repo_root_dot_log() -> None:
    """The log directory resolves to ``<repo-root>/.log``."""
    expected = Path(logging_utils.__file__).resolve().parent.parent / ".log"
    assert logging_utils.log_directory() == expected


def test_get_logger_creates_log_dir_and_writes(tmp_path, monkeypatch) -> None:
    """``get_logger`` creates the log dir and writes records to its file."""
    log_dir = tmp_path / ".log"
    monkeypatch.setattr(logging_utils, "log_directory", lambda: log_dir)

    logger = logging_utils.get_logger("unit_probe")
    logger.info("hello from the probe")
    for handler in logger.handlers:
        handler.flush()

    log_file = log_dir / "unit_probe.log"
    assert log_dir.is_dir()
    assert log_file.is_file()
    assert "hello from the probe" in log_file.read_text(encoding="utf-8")


def test_get_logger_is_idempotent(tmp_path, monkeypatch) -> None:
    """Calling ``get_logger`` twice does not duplicate handlers."""
    log_dir = tmp_path / ".log"
    monkeypatch.setattr(logging_utils, "log_directory", lambda: log_dir)

    first = logging_utils.get_logger("idem_probe")
    handler_count = len(first.handlers)
    second = logging_utils.get_logger("idem_probe")

    assert first is second
    assert len(second.handlers) == handler_count


def test_log_leveled_maps_textual_levels(tmp_path, monkeypatch) -> None:
    """``log_leveled`` routes named levels to the matching severity."""
    log_dir = tmp_path / ".log"
    monkeypatch.setattr(logging_utils, "log_directory", lambda: log_dir)

    logger = logging_utils.get_logger("leveled_probe", level=logging.DEBUG)
    logging_utils.log_leveled(logger, "warn", "a warning")
    logging_utils.log_leveled(logger, "error", "an error")
    logging_utils.log_leveled(logger, "totally-unknown", "fallback info")
    for handler in logger.handlers:
        handler.flush()

    body = (log_dir / "leveled_probe.log").read_text(encoding="utf-8")
    assert "WARNING  leveled_probe: a warning" in body
    assert "ERROR    leveled_probe: an error" in body
    # Unknown level names fall back to INFO rather than raising.
    assert "INFO     leveled_probe: fallback info" in body


def test_get_logger_records_at_debug_level(tmp_path, monkeypatch) -> None:
    """The configured logger captures debug-level records in its file."""
    log_dir = tmp_path / ".log"
    monkeypatch.setattr(logging_utils, "log_directory", lambda: log_dir)

    logger = logging_utils.get_logger("debug_probe", level=logging.DEBUG)
    logger.debug("detailed trace")
    for handler in logger.handlers:
        handler.flush()

    assert "detailed trace" in (log_dir / "debug_probe.log").read_text(encoding="utf-8")


def test_get_logger_falls_back_when_file_sink_fails(monkeypatch) -> None:
    """A file-sink failure must not make logger creation fail."""

    def raise_os_error() -> Path:
        """Simulate an unavailable repository log directory."""
        raise OSError("no log directory")

    monkeypatch.setattr(logging_utils, "log_directory", raise_os_error)

    logger = logging_utils.get_logger("fallback_probe")

    assert any(isinstance(handler, logging.NullHandler) for handler in logger.handlers)


def test_log_call_records_arguments_and_return_value(tmp_path, monkeypatch) -> None:
    """``log_call`` emits standardized ENTER and EXIT records."""
    log_dir = tmp_path / ".log"
    monkeypatch.setattr(logging_utils, "log_directory", lambda: log_dir)

    logger = logging_utils.get_logger("trace_probe", level=logging.DEBUG)

    @logging_utils.log_call(logger)
    def combine(prefix: str, count: int = 1) -> str:
        """Return a repeated string for trace verification."""
        return prefix * count

    assert combine("ab", count=2) == "abab"
    for handler in logger.handlers:
        handler.flush()

    body = (log_dir / "trace_probe.log").read_text(encoding="utf-8")
    assert "ENTER test_logging_utils.py:test_log_call_records_arguments_and_return_value.<locals>.combine" in body
    assert "prefix='ab'" in body
    assert "count=2" in body
    assert "EXIT test_logging_utils.py:test_log_call_records_arguments_and_return_value.<locals>.combine -> 'abab'" in body
