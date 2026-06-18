#!/usr/bin/env python3
"""Tests for the OpenRouter prompt summarizer.

These tests never hit the network: every HTTP interaction is stubbed so the
billing-failure classification, label cleanup, and safe-fallback behavior are
exercised deterministically and offline.
"""

from __future__ import annotations

import io
import json
from urllib import error

import openrouter_summarizer as summ


def _fake_urlopen_returning(payload: dict):
    """Build a urlopen stub that yields a JSON response body.

    Args:
        payload: The decoded JSON body the fake response should return.

    Returns:
        A callable matching ``urllib.request.urlopen`` that returns a context
        manager whose ``read()`` yields the encoded payload.
    """

    class _Resp:
        """Minimal context-manager response wrapping a fixed JSON body."""

        def __enter__(self):
            """Enter the context manager and return the response itself."""
            return self

        def __exit__(self, *exc):
            """Exit the context manager without suppressing exceptions."""
            return False

        def read(self):
            """Return the encoded JSON payload bytes."""
            return json.dumps(payload).encode("utf-8")

    def _urlopen(req, timeout=None):
        """Return the canned response regardless of request or timeout."""
        return _Resp()

    return _urlopen


def _http_error(code: int, body: str) -> error.HTTPError:
    """Construct an ``HTTPError`` whose ``read()`` returns ``body``."""
    return error.HTTPError(
        url="https://openrouter.ai/api/v1/chat/completions",
        code=code,
        msg="error",
        hdrs=None,
        fp=io.BytesIO(body.encode("utf-8")),
    )


def test_clean_label_strips_punctuation_quotes_and_caps_words():
    """clean_label should yield a terse, speech-safe label."""
    assert summ.clean_label('"Persistent dark mode toggle."') == "Persistent dark mode toggle"
    assert summ.clean_label("Fix queue race condition\nextra line") == "Fix queue race condition"
    assert summ.clean_label("one two three four five six seven eight nine", max_words=4) == "one two three four"
    assert summ.clean_label("   ") == ""


def test_clean_label_strips_reasoning_think_tags():
    """Leaked <think> reasoning blocks must never reach the spoken label."""
    assert summ.clean_label("<think>let me consider</think>HTTP client retry") == "HTTP client retry"
    assert summ.clean_label("</think>Persistent dark mode toggle") == "Persistent dark mode toggle"
    assert summ.clean_label("<think>only reasoning, no answer") == ""


def test_summarize_prompt_skips_empty_prompt():
    """An empty prompt should be skipped without any network call."""
    assert summ.summarize_prompt("   ").status == summ.STATUS_SKIPPED


def test_summarize_prompt_reports_missing_key(monkeypatch):
    """A missing API key should report STATUS_NO_KEY, never raise."""
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setattr(summ, "load_dotenv", lambda path=None: None)
    result = summ.summarize_prompt("add a dark mode toggle")
    assert result.status == summ.STATUS_NO_KEY
    assert result.label == ""


def test_summarize_prompt_returns_cleaned_label_on_success(monkeypatch):
    """A successful response should yield a cleaned feature label."""
    payload = {"choices": [{"message": {"content": '"Persistent dark mode toggle"'}}]}
    monkeypatch.setattr(summ.request, "urlopen", _fake_urlopen_returning(payload))
    result = summ.summarize_prompt("add a dark mode toggle", key="test-key")
    assert result.status == summ.STATUS_OK
    assert result.label == "Persistent dark mode toggle"


def test_summarize_prompt_classifies_rate_limit(monkeypatch):
    """HTTP 429 should be classified as a rate limit."""

    def _raise(req, timeout=None):
        """Raise a 429 HTTPError to simulate a rate limit."""
        raise _http_error(429, '{"error":"rate limit exceeded"}')

    monkeypatch.setattr(summ.request, "urlopen", _raise)
    assert summ.summarize_prompt("x", key="k").status == summ.STATUS_RATE_LIMITED


def test_summarize_prompt_classifies_out_of_credits(monkeypatch):
    """HTTP 402 should be classified as out of credits."""

    def _raise(req, timeout=None):
        """Raise a 402 HTTPError to simulate exhausted credits."""
        raise _http_error(402, '{"error":"insufficient credits"}')

    monkeypatch.setattr(summ.request, "urlopen", _raise)
    assert summ.summarize_prompt("x", key="k").status == summ.STATUS_OUT_OF_CREDITS


def test_summarize_prompt_classifies_credit_keyword_without_code(monkeypatch):
    """A credit-related message on a generic error code should map to credits."""

    def _raise(req, timeout=None):
        """Raise a 400 HTTPError carrying a credit-exhaustion message."""
        raise _http_error(400, '{"error":"You are out of credits"}')

    monkeypatch.setattr(summ.request, "urlopen", _raise)
    assert summ.summarize_prompt("x", key="k").status == summ.STATUS_OUT_OF_CREDITS


def test_summarize_prompt_network_error_is_generic_error(monkeypatch):
    """A transport error should map to STATUS_ERROR, never raise."""

    def _raise(req, timeout=None):
        """Raise a URLError to simulate a network failure."""
        raise error.URLError("no route to host")

    monkeypatch.setattr(summ.request, "urlopen", _raise)
    assert summ.summarize_prompt("x", key="k").status == summ.STATUS_ERROR


def test_warning_for_status_only_for_billing_failures():
    """Warnings should exist for the two billing failures and nothing else."""
    assert summ.warning_for_status(summ.STATUS_OK) is None
    assert summ.warning_for_status(summ.STATUS_ERROR) is None
    rate = summ.warning_for_status(summ.STATUS_RATE_LIMITED)
    credits = summ.warning_for_status(summ.STATUS_OUT_OF_CREDITS)
    assert rate is not None and credits is not None
    assert rate[0] != credits[0]  # distinct spoken text per failure
    assert rate[1] == credits[1] == summ.DEFAULT_WARNING_VOICE


def test_warning_voice_is_unused_female_voice():
    """The warning voice must not collide with voices used elsewhere."""
    already_used = {"af_bella", "af_heart", "af_sarah", "af_sky"}
    assert summ.DEFAULT_WARNING_VOICE.startswith("af_")  # female (American)
    assert summ.DEFAULT_WARNING_VOICE not in already_used


def test_summary_model_default_and_override(monkeypatch):
    """The model id should default to the constant and honor the env override."""
    monkeypatch.delenv("OPENROUTER_SUMMARY_MODEL", raising=False)
    assert summ.summary_model() == summ.DEFAULT_SUMMARY_MODEL
    monkeypatch.setenv("OPENROUTER_SUMMARY_MODEL", "vendor/new-model")
    assert summ.summary_model() == "vendor/new-model"
