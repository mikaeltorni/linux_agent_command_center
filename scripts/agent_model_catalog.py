#!/usr/bin/env python3
"""Model catalogs and flag resolution for Agent Command Center launchers."""

from __future__ import annotations

import re
import sys
import os
from dataclasses import dataclass
from functools import cached_property

COMMIT_DEFAULT_MODELS = {
    "codex": "gpt-6-astra",
    "claude": "claude-haiku-4-5-20251001",
}

# No-flag defaults when the runtime's model env var is unset. Kinds not listed
# here keep an empty fallback so the native CLI can apply its own config.
DEFAULT_MODELS = {
    "codex": "gpt-6.1-terra",
    "grok": "grok-4.6",
}

@dataclass(frozen=True)
class ReasoningEffort:
    """Own one effort name, compositional suffix, and operator description."""

    name: str
    suffix: str
    description: str

    @cached_property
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

# Runtime profiles own command families and native selector conventions.
@dataclass(frozen=True)
class HarnessSelectors:
    """Own a harness's catalog, frontend family, native flags and effort mapping."""

    catalog: str
    commands: tuple[str, ...]
    efforts: tuple[str, ...]
    model_flag: str = "-m"
    effort_flag: str = "-c"
    effort_destination: str = "reasoning_effort"
    effort_aliases: tuple[tuple[str, str], ...] = ()


# Alternate-provider selectors keep the shared GPT choices apart from Codex accounts.
CODEX_COMPAT_CATALOG = "codex_compat"

HARNESS_SELECTORS = {
    "codex": HarnessSelectors("codex", ("ca", "cx", "cr", "cra", "cac"), EFFORT_LADDER[:4]),
    "claude": HarnessSelectors("claude", ("cca", "ccr", "ccra", "ccc"), EFFORT_LADDER[:5], "--model", "--effort"),
    "grok": HarnessSelectors("grok", ("ga", "gr", "gra", "gac"), EFFORT_LADDER[:4], effort_flag="--reasoning-effort"),
    "openrouter": HarnessSelectors(
        CODEX_COMPAT_CATALOG, ("oa", "ora", "oac"), EFFORT_LADDER[:4]
    ),
    "nvidia": HarnessSelectors(
        CODEX_COMPAT_CATALOG, ("na", "nr", "nra", "nac"), EFFORT_LADDER
    ),
    "qwen": HarnessSelectors("qwen", ("qa", "qr", "qra", "qac"), EFFORT_LADDER[:4]),
    "cline": HarnessSelectors("cline", ("cla", "clr", "clra", "clac"), EFFORT_LADDER[:4], "--model", "--thinking"),
    "opencode": HarnessSelectors("opencode", ("oca", "ocr", "ocac"), ("high", "max"), "--model", "--variant", "opencode_variant", (("xhigh", "max"),)),
}
KIND_EFFORTS = {kind: spec.efforts for kind, spec in HARNESS_SELECTORS.items()}


def effort_specs() -> tuple[ReasoningEffort, ...]:
    """Expose the current effort registry to parsers and reference consumers.

    Parameters: none.
    Returns: effort definitions in strength order.
    """
    print("parameters=none", file=sys.stderr)
    print(REASONING_EFFORTS, file=sys.stderr)
    return REASONING_EFFORTS


def normalize_reasoning_effort(value: str | None) -> str | None:
    """Normalize an effort flag, suffix or name without restricting unknown tiers.

    Parameters: value - requested effort spelling or None.
    Returns: canonical effort, unknown literal, or None for empty input.
    """
    print(f"value={value}", file=sys.stderr)
    normalized = (value or "").strip()
    for spec in effort_specs():
        if normalized in {spec.name, spec.suffix, *spec.flags}:
            print(spec.name, file=sys.stderr)
            return spec.name
    result = normalized or None
    print(result, file=sys.stderr)
    return result

# Effort applied when the user passes no -l/-m/-h/-xh flag at all.
DEFAULT_EFFORTS: dict[str, str] = {
    "codex": "high",
    "grok": "medium",
}


def supported_efforts(kind: str, model: str) -> tuple[str, ...]:
    """Return the reasoning efforts ``model`` accepts under ``kind``.

    Parameters: kind - runtime key; model - upstream model id or catalog alias.
    Returns: supported tiers weakest first, empty for nonreasoning runtimes/models.
    """
    print(f"kind={kind} model={model}", file=sys.stderr)
    profile = HARNESS_SELECTORS.get(kind)
    catalog = profile.catalog if profile else kind
    resolved = resolve_model_flag(catalog, model) or model
    specs = model_specs(catalog)
    for spec in specs:
        if spec.resolved_id == resolved and spec.efforts is not None:
            print(spec.efforts, file=sys.stderr)
            return spec.efforts
    result = profile.efforts if profile else ()
    print(result, file=sys.stderr)
    return result


def resolve_effort(kind: str, model: str, effort: str) -> str:
    """Clamp ``effort`` to the strongest tier ``model`` supports.

    Parameters: kind - runtime key; model - model id or alias; effort - requested tier.
    Returns: supported effort, or an empty string when reasoning is disabled.
    """
    print(f"kind={kind} model={model} effort={effort}", file=sys.stderr)
    allowed = supported_efforts(kind, model)
    if not allowed or not effort:
        print("", file=sys.stderr)
        return ""
    profile = HARNESS_SELECTORS.get(kind)
    effort = dict(profile.effort_aliases).get(effort, effort) if profile else effort
    if effort in allowed:
        print(effort, file=sys.stderr)
        return effort
    ladder = tuple(spec.name for spec in effort_specs())
    try:
        wanted = ladder.index(effort)
    except ValueError:
        print(allowed[-1], file=sys.stderr)
        return allowed[-1]
    for candidate in reversed(allowed):
        if ladder.index(candidate) <= wanted:
            print(candidate, file=sys.stderr)
            return candidate
    print(allowed[0], file=sys.stderr)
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

    @cached_property
    def spellings(self) -> tuple[str, ...]:
        """Expose aliases and exact ids from this model definition once.

        Parameters: self - model specification.
        Returns: distinct nonempty selector spellings.
        """
        print(f"self={object.__repr__(self)}", file=sys.stderr)
        result = tuple(dict.fromkeys(value for value in (self.flag, self.model, *self.aliases) if value))
        print(result, file=sys.stderr)
        return result

    @property
    def resolved_id(self) -> str:
        """Resolve a configured model each time without caching environment state.

        Parameters: self - model specification.
        Returns: current upstream id, empty for the native configured default.
        """
        print(f"self={object.__repr__(self)}", file=sys.stderr)
        result = os.environ.get(self.model_env, self.model).strip() if self.model_env else self.model
        print(result, file=sys.stderr)
        return result


# OpenRouter/NVIDIA keep these GPT selectors; account-backed Codex uses the first four.
_CODEX_MODEL_SPECS = (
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
        "max supported",
        aliases=("luna",),
        efforts=EFFORT_LADDER[:5],
    ),
    ModelSpec(
        "gpt-6.1-terra",
        "gpt-6.1-terra",
        "GPT-6.1 Terra",
        "default model; visual reasoning and computer use; high by default, max supported",
        aliases=("terra",),
        efforts=EFFORT_LADDER[:5],
    ),
    ModelSpec(
        "gpt-5.5",
        "gpt-5.5",
        "GPT-5.5",
        "recommended",
        efforts=EFFORT_LADDER[:4],
    ),
    ModelSpec("gpt-5.4", "gpt-5.4", "GPT-5.4", efforts=EFFORT_LADDER[:4]),
    ModelSpec(
        "gpt-5.4-mini",
        "gpt-5.4-mini",
        "GPT-5.4 Mini",
        efforts=EFFORT_LADDER[:4],
    ),
    ModelSpec(
        "gpt-5.3-codex-spark",
        "gpt-5.3-codex-spark",
        "GPT-5.3 Codex Spark",
        "ChatGPT Pro research preview",
        efforts=EFFORT_LADDER[:4],
    ),
)

MODEL_CATALOGS: dict[str, tuple[ModelSpec, ...]] = {
    "qwen": (ModelSpec("local", "", "Configured Local model", aliases=("qwen",), model_env="QWEN_CODEX_LMSTUDIO_MODEL"),),
    "cline": (ModelSpec("cline", "", "Configured Cline model", model_env="CLINE_MODEL"),),
    "opencode": (ModelSpec("opencode", "", "Configured OpenCode model", model_env="OPENCODE_MODEL"),),
    "codex": _CODEX_MODEL_SPECS[:4],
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
MODEL_FLAG_COMMAND_KINDS = {
    command: spec.catalog
    for spec in HARNESS_SELECTORS.values()
    for command in spec.commands
}

def model_specs(kind: str) -> tuple[ModelSpec, ...]:
    """Return the model specifications accepted by one runtime or selector catalog.

    Parameters: kind - runtime or internal selector-catalog key.
    Returns: model specifications, or an empty tuple for an unknown key.
    """
    print(f"kind={kind}", file=sys.stderr)
    if kind == CODEX_COMPAT_CATALOG:
        result = _CODEX_MODEL_SPECS
    else:
        result = MODEL_CATALOGS.get(kind, ())
    print(result, file=sys.stderr)
    return result


def resolve_model_flag(kind: str, value: str) -> str | None:
    """Resolve a model spelling through its catalog and optional runtime selector.

    Parameters: kind - catalog key; value - model id, flag or alias.
    Returns: model id (empty for the native configured default), or None if unknown.
    """
    print(f"kind={kind} value={value}", file=sys.stderr)
    normalized = value.lstrip("-")
    for spec in model_specs(kind):
        if normalized in spec.spellings:
            result = spec.resolved_id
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
    for effort in sorted(effort_specs(), key=lambda item: len(item.suffix), reverse=True):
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
