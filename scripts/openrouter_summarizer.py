#!/usr/bin/env python3
"""OpenRouter-backed prompt summarization for spoken agent announcements.

This module compresses a long task prompt into a terse feature label (a few
words) using a small, cheap, easily swappable OpenRouter chat model. The label
feeds the agent-finish TTS announcement so completions are spoken as, e.g.,
``"Project agent command center done with persistent dark mode toggle"``.

Design goals:
  * No third-party dependencies — uses ``urllib`` like the rest of the tracker.
  * Degrades safely: a missing API key or a network error never raises; the
    caller simply falls back to the generic announcement wording.
  * Distinguishes the two billing failures the user cares about — rate limits
    (HTTP 429) and exhausted credits (HTTP 402) — so the tracker can play a
    separate spoken warning for each via an otherwise-unused female TTS voice.
  * Caches each successful label on disk keyed by the (model, normalized
    prompt) pair. The Kitty terminal title and the spoken finish announcement
    summarize the *same* prompt in two separate processes (turn start vs. turn
    end); without a shared cache each made its own non-deterministic API call
    and the two could disagree (e.g. "window move crash" vs. "window drag
    crash"). The cache pins one label for both and halves the API traffic.

The model id is intentionally a single constant (overridable via the
``OPENROUTER_SUMMARY_MODEL`` environment variable) so it can be swapped later
without touching call sites.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path
from typing import NamedTuple
from urllib import error, request

try:
    from logging_utils import get_logger
except ModuleNotFoundError:  # Imported as part of the ``scripts`` package.
    from scripts.logging_utils import get_logger

# Module logger. Records cache hits, request lifecycle, and every failure mode
# under the repository ``.log/`` tree. The API key is never logged.
logger = get_logger(__name__)


# --- Configuration ---------------------------------------------------------

# A very new, small, capable and cheap model. Swap freely (or override with the
# OPENROUTER_SUMMARY_MODEL env var) — nothing else depends on this exact id.
DEFAULT_SUMMARY_MODEL = "qwen/qwen3.5-flash-02-23"

# An OpenRouter female voice that is NOT used anywhere else in this project
# (the project already uses af_bella, af_heart, af_sarah and af_sky). af_nova
# is reserved for the API warning sounds so they are unmistakable.
DEFAULT_WARNING_VOICE = "af_nova"

# How long a cached label stays valid. The title is summarized at turn start
# and the announcement at turn end, so the window only needs to outlast a
# single agent turn; six hours covers even very long-running turns while
# bounding how stale a reused label for an identical prompt can get. Override
# with OPENROUTER_SUMMARY_CACHE_TTL (seconds); a value <= 0 disables the cache.
DEFAULT_SUMMARY_CACHE_TTL_SECONDS = 6 * 60 * 60

OPENROUTER_ENDPOINT = "https://openrouter.ai/api/v1/chat/completions"

# Identifying headers OpenRouter recommends for attribution.
_HTTP_REFERER = "https://github.com/mikaeltorni/agent_command_center"
_X_TITLE = "Agent Command Center"

_SYSTEM_PROMPT = (
    "You compress a software task description into a short feature label of "
    "two to five words. Output only the label in plain words. No punctuation, "
    "no quotes, no trailing period."
)


# --- Result types ----------------------------------------------------------

# Outcome status codes returned by summarize_prompt().
STATUS_OK = "ok"
STATUS_RATE_LIMITED = "rate_limited"
STATUS_OUT_OF_CREDITS = "out_of_credits"
STATUS_ERROR = "error"
STATUS_SKIPPED = "skipped"
STATUS_NO_KEY = "no_key"

# Spoken warning text for the two billing failures, keyed by status. Each one
# is deliberately distinct so the two situations sound different.
WARNING_MESSAGES = {
    STATUS_RATE_LIMITED: "Open router rate limited. Prompt summary skipped.",
    STATUS_OUT_OF_CREDITS: "Open router out of credits. Prompt summary skipped.",
}


class SummaryResult(NamedTuple):
    """Outcome of a summarization attempt.

    Attributes:
        status: One of the ``STATUS_*`` constants.
        label: The compressed feature label when ``status`` is ``STATUS_OK``;
            otherwise an empty string.
        detail: Optional human-readable detail (error text or HTTP code) for
            logging; never spoken.
    """

    status: str
    label: str = ""
    detail: str = ""


# --- Configuration helpers -------------------------------------------------

def summary_model() -> str:
    """Return the configured OpenRouter summarization model id."""
    return (os.environ.get("OPENROUTER_SUMMARY_MODEL") or "").strip() or DEFAULT_SUMMARY_MODEL


def warning_voice() -> str:
    """Return the TTS voice id used for OpenRouter warning sounds."""
    return (os.environ.get("OPENROUTER_WARNING_VOICE") or "").strip() or DEFAULT_WARNING_VOICE


def request_timeout() -> float:
    """Return the OpenRouter request timeout in seconds."""
    raw = (os.environ.get("OPENROUTER_SUMMARY_TIMEOUT") or "").strip()
    try:
        value = float(raw)
    except ValueError:
        return 8.0
    return value if value > 0 else 8.0


# --- Label cache -----------------------------------------------------------
#
# Shared on-disk cache so the two call sites that summarize the same prompt —
# the Kitty terminal title (turn start) and the spoken finish announcement
# (turn end) — always render the identical feature label. Both normalize the
# prompt the same way (collapse whitespace), so the same key falls out here.

def summary_cache_ttl() -> float:
    """Return the cache lifetime in seconds (``<= 0`` disables caching)."""
    raw = (os.environ.get("OPENROUTER_SUMMARY_CACHE_TTL") or "").strip()
    if not raw:
        return float(DEFAULT_SUMMARY_CACHE_TTL_SECONDS)
    try:
        return float(raw)
    except ValueError:
        return float(DEFAULT_SUMMARY_CACHE_TTL_SECONDS)


def summary_cache_dir() -> Path:
    """Return the directory holding cached labels.

    Defaults under the tracker state dir so it sits beside the voice cache and
    is cleaned up by the same state lifecycle. ``OPENROUTER_SUMMARY_CACHE_DIR``
    overrides it (the test suite points it at a tmp dir for isolation).
    """
    override = (os.environ.get("OPENROUTER_SUMMARY_CACHE_DIR") or "").strip()
    if override:
        return Path(override).expanduser()
    state_home = (os.environ.get("XDG_STATE_HOME") or "").strip() or str(
        Path.home() / ".local" / "state"
    )
    return Path(state_home) / "codex-agent-tracker" / "summary-cache"


def _summary_cache_path(model: str, prompt: str) -> Path:
    """Return the cache file path for a ``(model, prompt)`` pair."""
    digest = hashlib.sha256(f"{model}\n{prompt}".encode("utf-8")).hexdigest()
    return summary_cache_dir() / f"{digest}.txt"


def read_cached_label(model: str, prompt: str) -> str | None:
    """Return a fresh cached label for ``prompt``, or ``None`` to summarize.

    Never raises: any filesystem problem is treated as a cache miss so the
    caller falls back to a live summarization.
    """
    ttl = summary_cache_ttl()
    if ttl <= 0:
        return None
    try:
        path = _summary_cache_path(model, prompt)
        if not path.is_file():
            return None
        if (time.time() - path.stat().st_mtime) > ttl:
            return None
        label = path.read_text(encoding="utf-8").strip()
        return label or None
    except OSError:
        return None


def write_cached_label(model: str, prompt: str, label: str) -> None:
    """Persist ``label`` for ``prompt`` so the paired call site reuses it.

    Never raises: caching is best-effort and a write failure must not break the
    announcement it supports.
    """
    if not label or summary_cache_ttl() <= 0:
        return
    try:
        path = _summary_cache_path(model, prompt)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(label, encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass


def env_file_candidates() -> list[Path]:
    """Return candidate ``.env`` locations, most specific first.

    Covers both the repo checkout (relative to this source file) and the
    installed service, whose module lives in ``~/.local/bin`` and therefore
    relies on a machine-local secrets file. ``OPENROUTER_ENV_FILE`` overrides
    everything for explicit deployments.

    Returns:
        An ordered list of candidate ``.env`` paths (existence not checked).
    """
    candidates: list[Path] = []
    override = (os.environ.get("OPENROUTER_ENV_FILE") or "").strip()
    if override:
        candidates.append(Path(override).expanduser())
    # Machine-local secrets file the installer can populate (never committed).
    config_home = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    candidates.append(Path(config_home) / "codex-agent-tracker" / "openrouter.env")
    # Repo-relative .env, both when running from scripts/ and one level deeper.
    here = Path(__file__).resolve()
    candidates.append(here.parent.parent / ".env")
    candidates.append(here.parent / ".env")
    return candidates


def load_dotenv(path: Path | None = None) -> None:
    """Load ``KEY=VALUE`` pairs from a ``.env`` file into ``os.environ``.

    Existing environment variables always win, so a value exported by the
    service or shell is never overwritten. Missing files are ignored. When no
    explicit path is given the first existing :func:`env_file_candidates` entry
    is used, so the key resolves whether the tracker runs from the repo or from
    its installed location.

    Args:
        path: Explicit ``.env`` path; defaults to the candidate search.
    """
    paths = [path] if path is not None else env_file_candidates()
    for env_path in paths:
        try:
            text = env_path.read_text(encoding="utf-8")
        except (OSError, ValueError):
            continue
        for raw_line in text.splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            if key.startswith("export "):
                key = key[len("export "):].strip()
            if not key or key in os.environ:
                continue
            os.environ[key] = value.strip().strip('"').strip("'")
        return  # first existing file wins


def api_key() -> str:
    """Return the OpenRouter API key, loading a ``.env`` candidate if needed."""
    key = (os.environ.get("OPENROUTER_API_KEY") or "").strip()
    if key:
        return key
    load_dotenv()
    return (os.environ.get("OPENROUTER_API_KEY") or "").strip()


# --- Label cleanup ---------------------------------------------------------

def clean_label(text: str, *, max_words: int = 8, max_chars: int = 64) -> str:
    """Normalize a model response into a safe, terse spoken feature label.

    Takes the first line, strips wrapping quotes and stray punctuation,
    collapses whitespace, and caps the length so a misbehaving model can never
    produce a runaway announcement.

    Args:
        text: Raw model output.
        max_words: Maximum number of words to keep.
        max_chars: Hard character cap applied after the word cap.

    Returns:
        The cleaned label, or an empty string when nothing usable remains.
    """
    if not text:
        return ""
    # Hybrid reasoning models (e.g. Qwen3) can emit <think>…</think> blocks.
    # Reasoning is disabled in the request, but strip any leakage defensively.
    text = re.sub(r"<think>.*?</think>", " ", text, flags=re.DOTALL | re.IGNORECASE)
    # An unterminated <think> means the rest is reasoning, not the label.
    text = re.sub(r"<think>.*$", " ", text, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r"</?think>", " ", text, flags=re.IGNORECASE)
    first_line = text.strip().splitlines()[0] if text.strip().splitlines() else ""
    # Drop characters that read poorly in speech while keeping word separators.
    stripped = first_line.strip().strip('"').strip("'").strip()
    stripped = re.sub(r"[\"'`*_#]", "", stripped)
    stripped = re.sub(r"[.;:,]+$", "", stripped)
    words = stripped.split()
    if max_words > 0:
        words = words[:max_words]
    label = " ".join(words).strip()
    if len(label) > max_chars:
        label = label[:max_chars].rsplit(" ", 1)[0].strip() or label[:max_chars].strip()
    return label


# --- HTTP failure classification -------------------------------------------

def _classify_http_error(code: int, body: str) -> str:
    """Map an OpenRouter HTTP error to a ``STATUS_*`` code.

    Args:
        code: HTTP status code.
        body: Response body text (used for keyword fallbacks).

    Returns:
        ``STATUS_RATE_LIMITED``, ``STATUS_OUT_OF_CREDITS`` or ``STATUS_ERROR``.
    """
    lowered = (body or "").lower()
    if code == 429 or "rate limit" in lowered or "rate-limit" in lowered:
        return STATUS_RATE_LIMITED
    if code == 402 or "insufficient" in lowered or "out of credit" in lowered or "credits" in lowered or "quota" in lowered:
        return STATUS_OUT_OF_CREDITS
    return STATUS_ERROR


# --- Public API ------------------------------------------------------------

def summarize_prompt(
    prompt: str,
    *,
    model: str | None = None,
    key: str | None = None,
    timeout: float | None = None,
) -> SummaryResult:
    """Compress ``prompt`` into a short feature label via OpenRouter.

    Never raises: every failure mode (no key, network error, bad response,
    billing failure) is reported through the returned ``SummaryResult.status``.

    Args:
        prompt: The task prompt to summarize.
        model: Override the configured model id.
        key: Override the API key (mainly for tests).
        timeout: Override the request timeout in seconds.

    Returns:
        A :class:`SummaryResult` describing the outcome.
    """
    cleaned_prompt = " ".join((prompt or "").split())
    if not cleaned_prompt:
        logger.debug("Summarization skipped: empty prompt")
        return SummaryResult(STATUS_SKIPPED, "", "empty prompt")

    resolved_model = model or summary_model()

    # Reuse a label already computed for this exact prompt so the terminal
    # title and the spoken announcement (summarized in separate processes)
    # never disagree, and the second call avoids a redundant API request.
    cached_label = read_cached_label(resolved_model, cleaned_prompt)
    if cached_label:
        logger.debug("Cache hit for model=%s (%d chars)", resolved_model, len(cleaned_prompt))
        return SummaryResult(STATUS_OK, cached_label, "cache")

    resolved_key = (key or "").strip() or api_key()
    if not resolved_key:
        logger.info("Summarization skipped: no OPENROUTER_API_KEY available")
        return SummaryResult(STATUS_NO_KEY, "", "no OPENROUTER_API_KEY")

    logger.info(
        "Requesting summary from OpenRouter: model=%s, prompt_chars=%d",
        resolved_model,
        len(cleaned_prompt),
    )

    payload = {
        "model": resolved_model,
        "messages": [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": cleaned_prompt},
        ],
        "max_tokens": 40,
        "temperature": 0.1,
        # Disable chain-of-thought on hybrid reasoning models so the response
        # is the label itself, not a truncated <think> block. Ignored by
        # non-reasoning models via OpenRouter's unified reasoning parameter.
        "reasoning": {"enabled": False},
    }
    data = json.dumps(payload).encode("utf-8")
    req = request.Request(OPENROUTER_ENDPOINT, data=data, method="POST")
    req.add_header("Authorization", f"Bearer {resolved_key}")
    req.add_header("Content-Type", "application/json")
    req.add_header("HTTP-Referer", _HTTP_REFERER)
    req.add_header("X-Title", _X_TITLE)

    try:
        with request.urlopen(req, timeout=timeout or request_timeout()) as resp:
            body = resp.read().decode("utf-8", "replace")
    except error.HTTPError as exc:
        try:
            err_body = exc.read().decode("utf-8", "replace")
        except Exception:
            err_body = ""
        status = _classify_http_error(exc.code, err_body)
        logger.warning("OpenRouter HTTP %s -> %s: %s", exc.code, status, err_body[:200])
        return SummaryResult(status, "", f"HTTP {exc.code}: {err_body[:200]}")
    except (error.URLError, TimeoutError, OSError) as exc:
        logger.warning("OpenRouter request failed: %s", exc)
        return SummaryResult(STATUS_ERROR, "", f"request failed: {exc}")

    try:
        parsed = json.loads(body)
        content = parsed["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        logger.warning("OpenRouter returned an unparseable response: %s", exc)
        return SummaryResult(STATUS_ERROR, "", f"bad response: {exc}")

    label = clean_label(content or "")
    if not label:
        logger.warning("OpenRouter response produced an empty label after cleanup")
        return SummaryResult(STATUS_ERROR, "", "empty label")
    write_cached_label(resolved_model, cleaned_prompt, label)
    logger.info("Summary label resolved: %r", label)
    return SummaryResult(STATUS_OK, label, "")


def warning_for_status(status: str) -> tuple[str, str] | None:
    """Return ``(spoken_text, voice)`` for a billing-failure status.

    Args:
        status: A ``STATUS_*`` code from :func:`summarize_prompt`.

    Returns:
        A ``(text, voice)`` pair when ``status`` warrants a spoken warning
        (rate limited or out of credits), otherwise ``None``.
    """
    message = WARNING_MESSAGES.get(status)
    if not message:
        return None
    return message, warning_voice()
