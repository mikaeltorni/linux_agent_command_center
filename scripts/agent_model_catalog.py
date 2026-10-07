#!/usr/bin/env python3
"""Model catalogs and flag resolution for Agent Command Center launchers."""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass

try:
    from acc_logging_utils import get_logger
except ModuleNotFoundError:  # Imported as part of the ``scripts`` package.
    from scripts.acc_logging_utils import get_logger

logger = get_logger(__name__)

COMMIT_DEFAULT_MODELS = {
    "codex": "gpt-6-astra",
    "claude": "claude-haiku-4-5-20251001",
}

# No-flag defaults when the runtime's model env var is unset. Kinds not listed
# here keep an empty fallback so the native CLI can apply its own config.
DEFAULT_MODELS = {
    "codex": "gpt-6-luna",
    "grok": "grok-4.6",
}

# Reasoning-effort ladder, weakest first. Used to clamp a requested effort down
# to the strongest tier a model actually accepts.
EFFORT_LADDER: tuple[str, ...] = ("low", "medium", "high", "xhigh", "max", "ultra")

# Provider-wide effort ladders used when a model has no narrower override.
# Runtimes omitted here do not expose reasoning through ``launch_agent``.
KIND_EFFORTS: dict[str, tuple[str, ...]] = {
    "codex": EFFORT_LADDER[:4],
    "qwen": EFFORT_LADDER[:4],
    "openrouter": EFFORT_LADDER[:4],
    "nvidia": EFFORT_LADDER,
    "claude": EFFORT_LADDER[:5],
    "cline": EFFORT_LADDER[:4],
}

# Codex models above the common xhigh ceiling. Models absent here use the
# provider-wide ladder, keeping newly introduced model ids conservative.
MODEL_MAX_EFFORTS: dict[str, dict[str, str]] = {
    "codex": {
        "gpt-6-astra": "ultra",
        "gpt-6.1-sol": "max",
        "gpt-6-luna": "max",
    },
}

# Efforts each model accepts on ``--reasoning-effort``. Grok 4.6 and 4.7 expose
# xhigh; Composer is not a reasoning model and rejects the flag entirely.
MODEL_EFFORTS: dict[str, dict[str, tuple[str, ...]]] = {
    "grok": {
        "grok-4.7": ("low", "medium", "high", "xhigh"),
        "grok-4.6": ("low", "medium", "high", "xhigh"),
        "grok-4.5": ("low", "medium", "high"),
        "grok-composer-2.5-fast": (),
    },
}

# Effort applied when the user passes no -l/-m/-h/-xh flag at all.
DEFAULT_EFFORTS: dict[str, str] = {
    "codex": "xhigh",
    "grok": "medium",
}


def supported_efforts(kind: str, model: str) -> tuple[str, ...]:
    """Return the reasoning efforts ``model`` accepts under ``kind``.

    Args:
        kind: Agent kind key, e.g. ``"grok"``.
        model: Resolved upstream model id, or an alias from the catalog.

    Returns:
        Ordered efforts weakest-first. Empty when the model takes no effort
        flag; unknown models fall back to the kind's default ladder so a new
        upstream id does not silently lose the flag.
    """
    resolved = resolve_model_flag(kind, model) or model
    table = MODEL_EFFORTS.get(kind, {})
    if resolved in table:
        return table[resolved]
    maximum = MODEL_MAX_EFFORTS.get(kind, {}).get(resolved)
    if maximum:
        return EFFORT_LADDER[: EFFORT_LADDER.index(maximum) + 1]
    default = DEFAULT_MODELS.get(kind, "")
    if default in table:
        return table[default]
    return KIND_EFFORTS.get(kind, ())


def resolve_effort(kind: str, model: str, effort: str) -> str:
    """Clamp ``effort`` to the strongest tier ``model`` supports.

    Args:
        kind: Agent kind key.
        model: Resolved upstream model id, or an alias.
        effort: Requested effort, e.g. ``"xhigh"``.

    Returns:
        The usable effort string, or ``""`` when the model takes no effort flag
        (the caller must then omit ``--reasoning-effort`` entirely).
    """
    allowed = supported_efforts(kind, model)
    if not allowed or not effort:
        return ""
    if effort in allowed:
        return effort
    try:
        wanted = EFFORT_LADDER.index(effort)
    except ValueError:
        return allowed[-1]
    for candidate in reversed(allowed):
        if EFFORT_LADDER.index(candidate) <= wanted:
            return candidate
    return allowed[0]


@dataclass(frozen=True)
class ModelSpec:
    """Describe one launcher flag and the exact upstream model it selects."""

    flag: str
    model: str
    label: str
    note: str = ""
    aliases: tuple[str, ...] = ()


MODEL_CATALOGS: dict[str, tuple[ModelSpec, ...]] = {
    "codex": (
        ModelSpec(
            "gpt-6-astra",
            "gpt-6-astra",
            "GPT-6 Astra",
            "newest flagship; max reasoning + ultra",
            aliases=("astra", "6", "gpt-6"),
        ),
        ModelSpec(
            "gpt-6.1-sol",
            "gpt-6.1-sol",
            "GPT-6.1 Sol",
            "max reasoning",
            aliases=("sol", "gpt-6-sol"),
        ),
        ModelSpec(
            "gpt-6-luna",
            "gpt-6-luna",
            "GPT-6 Luna",
            "default model; xhigh by default, max supported",
            aliases=("luna",),
        ),
        ModelSpec("gpt-5.5", "gpt-5.5", "GPT-5.5", "recommended"),
        ModelSpec("gpt-5.4", "gpt-5.4", "GPT-5.4"),
        ModelSpec("gpt-5.4-mini", "gpt-5.4-mini", "GPT-5.4 Mini"),
        ModelSpec(
            "gpt-5.3-codex-spark",
            "gpt-5.3-codex-spark",
            "GPT-5.3 Codex Spark",
            "ChatGPT Pro research preview",
        ),
    ),
    "claude": (
        ModelSpec(
            "fable-5",
            "fable[1m]",
            "Claude Fable 5",
            "1M context",
            aliases=("fable", "fable5", "claude-fable-5"),
        ),
        ModelSpec(
            "mythos-5",
            "claude-mythos-5",
            "Claude Mythos 5",
            "Project Glasswing limited availability",
        ),
        ModelSpec(
            "mythos-preview",
            "claude-mythos-preview",
            "Claude Mythos Preview",
            "Project Glasswing invitation only",
        ),
        ModelSpec(
            "opus-5",
            "opus[1m]",
            "Claude Opus 5",
            "1M context",
            aliases=("opus", "opus5", "claude-opus-5"),
        ),
        ModelSpec(
            "sonnet-5",
            "sonnet-5[1m]",
            "Claude Sonnet 5",
            "1M context",
            aliases=("sonnet", "sonnet5", "claude-sonnet-5"),
        ),
        ModelSpec(
            "sonnet-4.6",
            "sonnet-4-6[1m]",
            "Claude Sonnet 4.6",
            "1M context",
            aliases=("sonnet4.6", "claude-sonnet-4-6"),
        ),
        ModelSpec(
            "haiku-4.5",
            "claude-haiku-4-5-20251001",
            "Claude Haiku 4.5",
            aliases=("haiku",),
        ),
    ),
    "grok": (
        ModelSpec(
            "comp",
            "grok-composer-2.5-fast",
            "Grok Composer 2.5",
            "Fast coding model",
        ),
        ModelSpec(
            "grok",
            "grok-4.7",
            "Grok 4.7",
            "xAI API coding model",
            aliases=("grok47", "grok-4.7", "grok-47"),
        ),
        ModelSpec(
            "grok46",
            "grok-4.6",
            "Grok 4.6",
            "default xAI API coding model",
            aliases=("grok-4.6", "grok-46"),
        ),
        ModelSpec(
            "grok45",
            "grok-4.5",
            "Grok 4.5",
            aliases=("grok-4.5", "grok-45"),
        ),
    ),
}


# Which model catalog a launcher front-end accepts single-dash flags from. This
# is the single source of truth shared by the dispatcher's argv normalization and
# the ``acc help`` reference, so both always agree.
MODEL_FLAG_COMMAND_KINDS: dict[str, str] = {
    "ca": "codex",
    "cx": "codex",
    "cac": "codex",
    "oa": "codex",
    "na": "codex",
    "cca": "claude",
    "ccc": "claude",
    "ga": "grok",
    "gr": "grok",
    "gra": "grok",
    "gac": "grok",
}


def model_specs(kind: str) -> tuple[ModelSpec, ...]:
    """Return model specifications for one agent runtime.

    Single-model runtimes (e.g. ``openrouter``) have no flag catalog, so an
    unknown kind yields an empty tuple instead of raising ``KeyError``.
    """
    return MODEL_CATALOGS.get(kind, ())


def resolve_model_flag(kind: str, value: str) -> str | None:
    """Resolve a friendly single-dash flag to an exact upstream model ID."""
    normalized = value.lstrip("-")
    for spec in model_specs(kind):
        if normalized in {spec.flag, *spec.aliases}:
            return spec.model
    logger.debug("No %s model matched flag %r", kind, value)
    return None


def resolve_model_effort_flag(kind: str, value: str) -> tuple[str, str] | None:
    """Compose an existing model spelling with a reasoning suffix.

    Parameters: kind - model catalog key; value - bare or single-dash selector.
    Returns: exact model and effort, or None for a non-selector.
    """
    print(f"kind={kind} value={value}", file=sys.stderr)
    normalized = value.removeprefix("-")
    suffixes = {"low": "l", "medium": "m", "high": "h", "xhigh": "xh", "max": "max", "ultra": "ultra"}
    # Exact model spellings win over a possible suffix interpretation.
    if resolve_model_flag(kind, normalized):
        print(None, file=sys.stderr)
        return None
    for effort in reversed(EFFORT_LADDER):
        suffix = suffixes[effort]
        if normalized.endswith(suffix):
            model = resolve_model_flag(kind, normalized[:-len(suffix)])
            if model:
                result = model, effort
                print(result, file=sys.stderr)
                return result
    print(None, file=sys.stderr)
    return None


_SPOKEN_ACRONYMS = {"gpt": "GPT", "api": "API", "xs": "XS"}


def _tts_ready_label(label: str) -> str:
    """Return a label shaped for fast, natural TTS pronunciation."""
    words = [part for part in re.split(r"[\s-]+", label.strip()) if part]
    return " ".join(words).replace(".", " point ")


# Vendor words that add nothing when spoken aloud: the launcher already says
# which agent is talking, so "Claude Opus 5, done" becomes just "Opus 5, done".
_SPOKEN_VENDOR_PREFIXES = {"claude": "Claude"}


def _drop_vendor_prefix(kind: str, spoken: str) -> str:
    """Strip the redundant vendor word from a spoken model name.

    Only affects speech; menu and status-bar labels keep the full name.

    Args:
        kind: Launcher kind the model belongs to (e.g. "claude").
        spoken: TTS-ready model name, possibly vendor-prefixed.

    Returns:
        The spoken name without its leading vendor word, unless that word
        is the entire name.
    """
    prefix = _SPOKEN_VENDOR_PREFIXES.get(kind)
    if not prefix:
        return spoken
    remainder = spoken.removeprefix(f"{prefix} ").strip()
    return remainder or spoken


def spoken_model_name(kind: str, model_id: str) -> str:
    """Return the full spoken model name used in TTS announcements."""
    normalized = (model_id or "").strip()
    if not normalized:
        return ""
    bare = normalized.removesuffix("[1m]")
    for spec in MODEL_CATALOGS.get(kind, ()):
        if {normalized, bare} & {spec.model, spec.model.removesuffix("[1m]"), spec.flag, *spec.aliases}:
            return _drop_vendor_prefix(kind, _tts_ready_label(spec.label))
    name = normalized.rsplit("/", 1)[-1].removesuffix(":free")
    words = [part for part in re.split(r"[-_]+", name) if part]
    spoken = " ".join(
        _SPOKEN_ACRONYMS.get(word.lower(), word[:1].upper() + word[1:] if word[:1].isalpha() else word)
        for word in words
    )
    return _drop_vendor_prefix(kind, _tts_ready_label(spoken or normalized))


def format_model_list(kind: str, command: str) -> str:
    """Render the supported model flags for a launcher command."""
    specs = model_specs(kind)
    lines = [f"{command} models:"]
    for spec in specs:
        note = f" [{spec.note}]" if spec.note else ""
        lines.append(f"  -{spec.flag:<30} {spec.model}{note}")
    return "\n".join(lines)
