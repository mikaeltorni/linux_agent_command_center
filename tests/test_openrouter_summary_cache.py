#!/usr/bin/env python3
"""Tests for the OpenRouter summary cache helper module."""

from __future__ import annotations

import os
import time

import openrouter_summary_cache as cache
import openrouter_summarizer as summ


def test_summary_cache_round_trips_label(monkeypatch, tmp_path):
    """write_cached_label and read_cached_label should round-trip a fresh label."""
    monkeypatch.setenv("OPENROUTER_SUMMARY_CACHE_DIR", str(tmp_path / "summary-cache"))

    cache.write_cached_label("model-a", "prompt text", "Prompt label")

    assert cache.read_cached_label("model-a", "prompt text") == "Prompt label"
    assert cache.read_cached_label("model-a", "other prompt") is None


def test_summary_cache_ttl_zero_disables_read_and_write(monkeypatch, tmp_path):
    """A non-positive TTL should disable both cache reads and writes."""
    monkeypatch.setenv("OPENROUTER_SUMMARY_CACHE_DIR", str(tmp_path / "summary-cache"))
    monkeypatch.setenv("OPENROUTER_SUMMARY_CACHE_TTL", "0")

    cache.write_cached_label("model-a", "prompt text", "Prompt label")

    assert cache.read_cached_label("model-a", "prompt text") is None
    assert not list((tmp_path / "summary-cache").glob("*.txt"))


def test_summary_cache_expired_entry_is_ignored(monkeypatch, tmp_path):
    """Entries older than the configured TTL should behave as cache misses."""
    monkeypatch.setenv("OPENROUTER_SUMMARY_CACHE_DIR", str(tmp_path / "summary-cache"))
    monkeypatch.setenv("OPENROUTER_SUMMARY_CACHE_TTL", "1")
    cache.write_cached_label("model-a", "prompt text", "Prompt label")

    cached_file = next((tmp_path / "summary-cache").glob("*.txt"))
    old_timestamp = time.time() - 10
    os.utime(cached_file, (old_timestamp, old_timestamp))

    assert cache.read_cached_label("model-a", "prompt text") is None


def test_summary_cache_dir_defaults_under_xdg_state(monkeypatch, tmp_path):
    """The default cache directory should live under the tracker state tree."""
    monkeypatch.delenv("OPENROUTER_SUMMARY_CACHE_DIR", raising=False)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))

    assert cache.summary_cache_dir() == tmp_path / "state" / "codex-agent-tracker" / "summary-cache"


def test_summarizer_reexports_cache_helpers_for_compatibility():
    """openrouter_summarizer should keep old cache helper names importable."""
    assert summ.DEFAULT_SUMMARY_CACHE_TTL_SECONDS == cache.DEFAULT_SUMMARY_CACHE_TTL_SECONDS
    assert summ.summary_cache_ttl is cache.summary_cache_ttl
    assert summ.summary_cache_dir is cache.summary_cache_dir
    assert summ.read_cached_label is cache.read_cached_label
    assert summ.write_cached_label is cache.write_cached_label
