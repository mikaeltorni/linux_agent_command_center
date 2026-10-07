#!/usr/bin/env python3
"""Model catalogs and flag resolution for Agent Command Center launchers."""

from __future__ import annotations

import re
import sys
import os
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

@dataclass(frozen=True)
class ReasoningEffort:
    """Own one effort name, compositional suffix, and operator description."""

    name: str
    suffix: str
    description: str

    @property
    def flags(self) -> tuple[str, ...]:
        """Return the compatible short and long option spellings.

        Parameters: self - effort specification.
        Returns: deduplicated single-dash and double-dash flags.
        """
        print(f"self={object.__repr__(self)}", file=sys.stderr)
        result = tuple(dict.fromkeys((f"-{self.suffix}", f"-{self.name}", f"--{self.name}")))
        print(result, file=sys.stderr)
        return result


# Weakest first: consumers derive ordering and syntax from these definitions.
REASONING_EFFORTS = (
    ReasoningEffort("low", "l", "fastest, least reasoning"),
    ReasoningEffort("medium", "m", "balanced speed and depth"),
    ReasoningEffort("high", "h", "deeper reasoning"),
    ReasoningEffort("xhigh", "xh", "very deep reasoning"),
    ReasoningEffort("max", "max", "maximum reasoning tier"),
    ReasoningEffort("ultra", "ultra", "strongest reasoning tier"),
)
EFFORT_LADDER = tuple(effort.name for effort in REASONING_EFFORTS)

# Provider-wide effort ladders used when a model has no narrower override.
# Runtimes omitted here do not expose reasoning through ``launch_agent``.
KIND_EFFORTS: dict[str, tuple[str, ...]] = {
    "codex": EFFORT_LADDER[:4],
    "qwen": EFFORT_LADDER[:4],
    "openrouter": EFFORT_LADDER[:4],
    "nvidia": EFFORT_LADDER,
    "claude": EFFORT_LADDER[:5],
    "cline": EFFORT_LADDER[:4],
    "grok": EFFORT_LADDER[:4],
    "opencode": ("high", "max"),
}

# Effort applied when the user passes no -l/-m/-h/-xh flag at all.
DEFAULT_EFFORTS: dict[str, str] = {
    "codex": "xhigh",
    "grok": "medium",
}


def supported_efforts(kind: str, model: str) -> tuple[str, ...]:
    """Return the reasoning efforts ``model`` accepts under ``kind``.

    Parameters: kind - runtime key; model - upstream model id or catalog alias.
    Returns: supported tiers weakest first, empty for nonreasoning runtimes/models.
    """
    print(f"kind={kind} model={model}", file=sys.stderr)
    resolved = resolve_model_flag(kind, model) or model
    specs = model_specs(kind)
    for spec in specs:
        if spec.model == resolved and spec.efforts is not None:
            print(spec.efforts, file=sys.stderr)
            return spec.efforts
    result = KIND_EFFORTS.get(kind, ())
    print(result, file=sys.stderr)
    return result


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
    # None inherits provider support; () explicitly disables reasoning.
    efforts: tuple[str, ...] | None = None
    model_env: str = ""


MODEL_CATALOGS: dict[str, tuple[ModelSpec, ...]] = {
    "qwen": (ModelSpec("local", "", "Configured Local model", aliases=("qwen",), model_env="QWEN_CODEX_LMSTUDIO_MODEL"),),
    "cline": (ModelSpec("cline", "", "Configured Cline model", model_env="CLINE_MODEL"),),
    "opencode": (ModelSpec("opencode", "", "Configured OpenCode model", model_env="OPENCODE_MODEL"),),
    "codex": (
        ModelSpec(
            "gpt-6-astra",
            "gpt-6-astra",
            "GPT-6 Astra",
            "newest flagship; max reasoning + ultra",
            aliases=("astra", "6", "gpt-6"),
            efforts=EFFORT_LADDER,
        ),
        ModelSpec(
            "gpt-6.1-sol",
            "gpt-6.1-sol",
            "GPT-6.1 Sol",
            "max reasoning",
            aliases=("sol", "gpt-6-sol"),
            efforts=EFFORT_LADDER[:5],
        ),
        ModelSpec(
            "gpt-6-luna",
            "gpt-6-luna",
            "GPT-6 Luna",
            "default model; xhigh by default, max supported",
            aliases=("luna",),
            efforts=EFFORT_LADDER[:5],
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
            efforts=(),
        ),
        ModelSpec(
            "grok",
            "grok-4.7",
            "Grok 4.7",
            "xAI API coding model",
            aliases=("grok47", "grok-4.7", "grok-47"),
            efforts=EFFORT_LADDER[:4],
        ),
        ModelSpec(
            "grok46",
            "grok-4.6",
            "Grok 4.6",
            "default xAI API coding model",
            aliases=("grok-4.6", "grok-46"),
            efforts=EFFORT_LADDER[:4],
        ),
        ModelSpec(
            "grok45",
            "grok-4.5",
            "Grok 4.5",
            aliases=("grok-4.5", "grok-45"),
            efforts=EFFORT_LADDER[:3],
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
    "cr": "codex",
    "cra": "codex",
    "oa": "codex",
    "ora": "codex",
    "oac": "codex",
    "na": "codex",
    "nr": "codex",
    "nra": "codex",
    "nac": "codex",
    "cca": "claude",
    "ccr": "claude",
    "ccra": "claude",
    "ccc": "claude",
    "qa": "qwen",
    "qr": "qwen",
    "qra": "qwen",
    "qac": "qwen",
    "cla": "cline",
    "clr": "cline",
    "clra": "cline",
    "clac": "cline",
    "oca": "opencode",
    "ocr": "opencode",
    "ocac": "opencode",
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
    """Resolve a model spelling through its catalog and optional runtime selector.

    Parameters: kind - catalog key; value - model id, flag or alias.
    Returns: model id (empty for the native configured default), or None if unknown.
    """
    print(f"kind={kind} value={value}", file=sys.stderr)
    normalized = value.lstrip("-")
    for spec in model_specs(kind):
        if normalized in {spec.flag, spec.model, *spec.aliases}:
            result = os.environ.get(spec.model_env, spec.model).strip() if spec.model_env else spec.model
            print(result, file=sys.stderr)
            return result
    print(None, file=sys.stderr)
    return None


def resolve_model_effort_flag(kind: str, value: str) -> tuple[str, str] | None:
    """Compose an existing model spelling with a reasoning suffix.

    Parameters: kind - model catalog key; value - bare or single-dash selector.
    Returns: exact model and effort, or None for a non-selector.
    """
    print(f"kind={kind} value={value}", file=sys.stderr)
    normalized = value.removeprefix("-")
    # Exact model spellings win over a possible suffix interpretation.
    if resolve_model_flag(kind, normalized) is not None:
        print(None, file=sys.stderr)
        return None
    for effort in sorted(REASONING_EFFORTS, key=lambda item: len(item.suffix), reverse=True):
        if normalized.endswith(effort.suffix):
            model = resolve_model_flag(kind, normalized[:-len(effort.suffix)])
            if model is not None:
                result = model, effort.name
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
