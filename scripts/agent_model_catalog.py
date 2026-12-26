#!/usr/bin/env python3
"""Model catalogs and flag resolution for Agent Command Center launchers."""

from __future__ import annotations

import re
import sys
import os
from dataclasses import dataclass
from functools import cached_property

try:
    from codex_model_definitions import CODEX_ACCOUNT_MODEL_COUNT, CODEX_MODELS, PERSISTENT_EFFORT, PERSISTENT_MODEL
except ModuleNotFoundError:
    from scripts.codex_model_definitions import CODEX_ACCOUNT_MODEL_COUNT, CODEX_MODELS, PERSISTENT_EFFORT, PERSISTENT_MODEL

OPENCODE_DEEPSEEK_FLASH_FREE_MODEL = "opencode/deepseek-v4.1-flash-free"


def strip_free_marker(text: str) -> str:
    """Drop the free-tier word from a model name so stats never display it.

    Parameters: text - raw model id or display label, optionally with a ":free"/"-free" suffix or "(free)" marker.
    Returns: the name without any standalone "free" token, with dangling separators trimmed.
    """
    print(f"text={text}", file=sys.stderr)
    value = re.sub(r"\(\s*free\s*\)", " ", str(text or ""), flags=re.IGNORECASE)
    tokens = re.findall(r"[A-Za-z0-9]+|[^A-Za-z0-9]+", value)
    result = "".join(token for token in tokens if not (token[0].isalnum() and token.casefold() == "free"))
    result = re.sub(r"^[^A-Za-z0-9]+|[^A-Za-z0-9]+$", "", result)
    print(result, file=sys.stderr)
    return result


def is_public_repo_only_model(model_id: str | None) -> bool:
    """Return whether a model trains on user code and is restricted to public repositories.

    Parameters: model_id - provider/model identifier, optionally including a #variant suffix.
    Returns: True when the model must only launch in verified public repositories.
    """
    print(f"model_id={model_id}", file=sys.stderr)
    base = (model_id or "").strip().split("#", 1)[0].strip().casefold()
    result = (
        base == OPENCODE_DEEPSEEK_FLASH_FREE_MODEL
        or (base.startswith("opencode/") and base.endswith("-free"))
    )
    print(result, file=sys.stderr)
    return result


# No-flag defaults when the runtime's model env var is unset. Kinds not listed
# here keep an empty fallback so the native CLI can apply its own config.
DEFAULT_MODELS = {
    "codex": PERSISTENT_MODEL,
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

# Vibe's interactive picker aliases can differ from the provider's model ids.
# The last field is the model's vision capability from Mistral's model catalog:
# without it the env overlay leaves supports_images unset and Vibe offers the
# active model no images.
VIBE_MODELS = (
    ("-m5f", "Mistral 5 Flash", "mistral-5-0-flash", "mistral-5-0-flash", ("low", "high", "max"), True),
    ("-m5n", "Mistral 5 Nano", "mistral-5-0-nano", "mistral-5-0-nano", ("low", "high", "max"), True),
    ("-ml4", "Mistral Large 4", "mistral-large-4-0-3", "mistral-large-4-0", ("low", "medium", "high"), True),
    ("-53", "GLM-5.3", "glm-5-3", "zai-glm-5-3", ("low", "high", "max"), False),
    ("-53f", "GLM-5.3 Flash", "zai-glm-5-3-flash", "zai-glm-5-3-flash", ("low", "high", "max"), True),
)

# Vibe's default active model is the first catalog row (Mistral 5 Flash), so a
# thinking flag without a model flag applies to it instead of failing.
VIBE_DEFAULT_MODEL = VIBE_MODELS[0]
VIBE_DEFAULT_EFFORT = "high"


def vibe_model_preset(model: str | None) -> tuple | None:
    """Resolve a Vibe model spelling to its catalog row.

    Parameters: model - raw Vibe model id, provider id, alias, flag, or label text.
    Returns: the matching VIBE_MODELS row, or None when the value is unknown.
    """
    print(f"model={model}", file=sys.stderr)
    value = str(model or "").strip()
    folded = value.casefold()
    result = None
    for row in VIBE_MODELS:
        flag, label, alias, provider_id, _levels, _vision = row
        # The label slug covers undated ids such as mistral-5-flash.
        spellings = {
            item.casefold()
            for item in (flag, flag.lstrip("-"), label, label.replace(" ", "-"), alias, provider_id)
            if item
        }
        if folded in spellings or folded == label.replace("-", " ").casefold():
            result = row
            break
    print(result, file=sys.stderr)
    return result


def vibe_model_environment(model: str | None, effort: str | None) -> dict[str, str]:
    """Build the native interactive Vibe model, thinking and image-support overrides.

    Parameters: model - explicit Vibe alias; effort - requested thinking level.
        Without a model, the VIBE_ACTIVE_MODEL override or the default model
        (Mistral 5 Flash) receives the thinking flag.
    Returns: overrides for the Vibe process and tracked session, including the
    model's SUPPORTS_IMAGES flag so vision-capable models receive image input.
    """
    print(f"model={model} effort={effort}", file=sys.stderr)
    result = {"VIBE_ACTIVE_MODEL": model} if model else {}
    if effort:
        selected = model or os.environ.get("VIBE_ACTIVE_MODEL") or VIBE_DEFAULT_MODEL[2]
        preset = vibe_model_preset(selected)
        if preset is None:
            flags = ", ".join(row[0] for row in VIBE_MODELS)
            raise ValueError(f"Vibe thinking flags require {flags} or the corresponding model alias")
        flag, label, alias, provider_id, levels, supports_images = preset
        if effort not in levels:
            raise ValueError(f"{label} ({flag}) supports {', '.join(levels)} thinking")
        # Vibe validates a model's identity fields before merging this overlay.
        # SUPPORTS_IMAGES keeps the overlay a complete entry: without it the
        # merged model reports supports_images=None and Vibe offers no images.
        prefix = f"VIBE_MODELS__{alias}__"
        result.update({
            "VIBE_ACTIVE_MODEL": alias,
            prefix + "ALIAS": alias,
            prefix + "NAME": provider_id,
            prefix + "PROVIDER": "mistral",
            prefix + "THINKING": effort,
            prefix + "SUPPORTS_IMAGES": "true" if supports_images else "false",
        })
    print(result, file=sys.stderr)
    return result


def vibe_launch_selection(model: str | None, effort: str | None, continuing: bool) -> tuple[str | None, str | None]:
    """Choose the model and thinking level for a Vibe launch.

    Parameters: model - explicit model or None; effort - explicit thinking level or None;
        continuing - whether an existing conversation is being resumed.
    Returns: the model and effort, with the default model at high thinking for a
        new session that selects neither a model nor VIBE_ACTIVE_MODEL.
    """
    print(f"model={model} effort={effort} continuing={continuing}", file=sys.stderr)
    selected = model or os.environ.get("VIBE_ACTIVE_MODEL")
    if not continuing and not effort:
        if not selected:
            model, effort = VIBE_DEFAULT_MODEL[2], VIBE_DEFAULT_EFFORT
        elif vibe_model_preset(selected) == VIBE_DEFAULT_MODEL:
            effort = VIBE_DEFAULT_EFFORT
    result = (model, effort)
    print(result, file=sys.stderr)
    return result


def vibe_model_label(model: str | None) -> str | None:
    """Map a Vibe model id, alias, launcher flag or label to its catalog label.

    Vibe keeps its interactive picker aliases separate from MODEL_CATALOGS so
    launcher argv parsing is untouched; this helper only resolves display text.

    Parameters: model - raw Vibe model id, alias, flag, or label text.
    Returns: the catalog display label when the value matches a known Vibe model, else None.
    """
    print(f"model={model}", file=sys.stderr)
    preset = vibe_model_preset(model)
    result = preset[1] if preset is not None else None
    print(result, file=sys.stderr)
    return result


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
    "antigravity": HarnessSelectors("antigravity", ("aa", "ag"), ("low", "medium", "high", "xhigh"), "--model", "--effort"),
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
    "opencode": HarnessSelectors(
        "opencode",
        ("oca", "ocr", "ocac"),
        ("low", "high", "max"),
        "--model",
        "--variant",
        "opencode_variant",
        (("medium", "max"), ("xhigh", "max"), ("ultra", "max")),
    ),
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


# Labels shown by the Codex TUI, including its spelling for no explicit effort.
CODEX_STATUS_EFFORTS = (
    "default", "minimal", "low", "medium", "high", "xhigh", "max", "ultra", "persistent",
)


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
    "codex": "medium",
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
    """Resolve a fixed tier or preserve the native Codex Persistent mode.

    Parameters: kind - runtime key; model - model id or alias; effort - requested tier.
    Returns: supported fixed tier or Persistent mode, or an empty string when reasoning is disabled.
    """
    print(f"kind={kind} model={model} effort={effort}", file=sys.stderr)
    if kind == "codex" and model == PERSISTENT_MODEL and effort == PERSISTENT_EFFORT:
        print(PERSISTENT_EFFORT, file=sys.stderr)
        return PERSISTENT_EFFORT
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


# Catalog data is independent of selector and effort parsing mechanics.
_CODEX_MODEL_SPECS = tuple(
    ModelSpec(model, model, label, note, aliases, EFFORT_LADDER[:effort_count])
    for model, label, note, aliases, effort_count in CODEX_MODELS
)

# Native model slugs from agy models. The medium variant is the plain alias.
ANTIGRAVITY_MODELS = (
    ModelSpec("neon", "gemini-4-neon-medium", "Gemini 4 Neon", efforts=EFFORT_LADDER[:4]),
    ModelSpec("carb", "gemini-4-carbon-medium", "Gemini 4 Carbon", efforts=EFFORT_LADDER[:3]),
    ModelSpec("hydo", "gemini-4-hydrogen-medium", "Gemini 4 Hydrogen", efforts=EFFORT_LADDER[:4]),
    ModelSpec("opus", "claude-opus-5-5-medium", "Claude Opus 5.5", aliases=("opus55", "55", "opus-5-5", "claude-opus-5-5"), efforts=EFFORT_LADDER[:3]),
    ModelSpec("sonnet", "claude-sonnet-5-5-medium", "Claude Sonnet 5.5", efforts=EFFORT_LADDER[:3]),
    ModelSpec("orchn", "gemini-pro-orchestrator-neon", "Orchestrator (Neon)", efforts=()),
    ModelSpec("orchestrator", "gemini-pro-orchestrator", "Orchestrator (Carbon)", efforts=()),
    ModelSpec("orcha", "gemini-pro-orchestrator-argon", "Orchestrator (Argon)", efforts=()),
)

MODEL_CATALOGS: dict[str, tuple[ModelSpec, ...]] = {
    "antigravity": ANTIGRAVITY_MODELS,
    "vibe": tuple(
        ModelSpec(flag.lstrip("-"), alias, label, efforts=levels)
        for flag, label, alias, _provider, levels, _vision in VIBE_MODELS
    ),
    "qwen": (ModelSpec("local", "", "Configured Local model", aliases=("qwen",), model_env="QWEN_CODEX_LMSTUDIO_MODEL"),),
    "cline": (ModelSpec("cline", "", "Configured Cline model", model_env="CLINE_MODEL"),),
    "opencode": (
        ModelSpec(
            "deepseek-flash",
            OPENCODE_DEEPSEEK_FLASH_FREE_MODEL,
            "DeepSeek V4.1 Flash",
            "free; public repositories only",
            aliases=("dsf", "ds-flash", "deepseek-v4.1-flash", "deepseek-v4.1-flash-free", "flash"),
        ),
        ModelSpec("opencode", "", "Configured OpenCode model", model_env="OPENCODE_MODEL"),
    ),
    "codex": _CODEX_MODEL_SPECS[:CODEX_ACCOUNT_MODEL_COUNT],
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
        ModelSpec("opus-5.6", "claude-opus-5-6", "Claude Opus 5.6", aliases=("opus",)),
        ModelSpec(
            "opus-5",
            "opus[1m]",
            "Claude Opus 5",
            "1M context",
            aliases=("opus5", "claude-opus-5"),
        ),
        ModelSpec("sonnet-5.6", "claude-sonnet-5-6", "Claude Sonnet 5.6", aliases=("sonnet",)),
        ModelSpec(
            "sonnet-5",
            "sonnet-5[1m]",
            "Claude Sonnet 5",
            "1M context",
            aliases=("sonnet5", "claude-sonnet-5"),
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
    suffixes = sorted(((suffix, effort) for effort in effort_specs() for suffix in {effort.suffix, effort.name}), key=lambda item: len(item[0]), reverse=True)
    for suffix, effort in suffixes:
        if normalized.endswith(suffix):
            model = resolve_model_flag(kind, normalized[:-len(suffix)])
            if model is not None:
                result = model, effort.name
                print(result, file=sys.stderr)
                return result
    print(None, file=sys.stderr)
    return None


def split_model_effort(kind: str | None, model: str | None) -> tuple[str, str]:
    """Split a trailing reasoning-effort tier off a catalog model id.

    Antigravity folds the tier into the native slug (``gemini-4-neon-high``)
    while other harnesses pass it as a separate flag; display code uses this
    to show the model label and the effort badge separately for every harness.
    Parameters: kind - provider catalog key; model - model id, alias, or label.
    Returns: (base model id, effort tier) with an empty tier when no known tier suffix is present.
    """
    print(f"kind={kind} model={model}", file=sys.stderr)
    value = str(model or "").strip()
    provider = str(kind or "").lower()
    folded = value.casefold()
    for spec in model_specs(provider):
        stem = spec.model
        # Drop the spec's own trailing tier (e.g. -medium) to reach the variant stem.
        for tier in sorted(EFFORT_LADDER, key=len, reverse=True):
            if stem.casefold().endswith(f"-{tier}"):
                stem = stem[: -(len(tier) + 1)]
                break
        for tier in EFFORT_LADDER:
            if folded == f"{stem}-{tier}":
                result = (spec.model, tier)
                print(result, file=sys.stderr)
                return result
    result = (value, "")
    print(result, file=sys.stderr)
    return result


_SPOKEN_ACRONYMS = {"gpt": "GPT", "api": "API", "xs": "XS"}


def _space_model_label(label: str) -> str:
    """Space the words in a model label while retaining version punctuation.

    Parameters: label - model label.
    Returns: space-separated model label.
    """
    print(f"label={label}", file=sys.stderr)
    words = [part for part in re.split(r"[\s-]+", label.strip()) if part]
    result = " ".join(words)
    print(result, file=sys.stderr)
    return result


# Vendor words that add nothing when spoken aloud: the launcher already says
# which agent is talking, so "Claude Opus 5, done" becomes just "Opus 5, done".
_SPOKEN_VENDOR_PREFIXES = {"claude": "Claude"}


def _drop_vendor_prefix(kind: str, spoken: str) -> str:
    """Strip the redundant vendor word from a spoken model name.

    Only affects speech; menu and status-bar labels keep the full name.

    Parameters: kind - provider; spoken - speech label.
    Returns: label without redundant vendor.
    """
    print(f"kind={kind} spoken={spoken}", file=sys.stderr)
    prefix = _SPOKEN_VENDOR_PREFIXES.get(kind)
    if not prefix:
        print(spoken, file=sys.stderr)
        return spoken
    remainder = spoken.removeprefix(f"{prefix} ").strip()
    print(remainder or spoken, file=sys.stderr)
    return remainder or spoken


def model_metadata_label(kind: str, model_id: str) -> str:
    """Humanize a model selector for tracker metadata.

    Parameters: kind - provider; model_id - selected model ID or alias.
    Returns: human-readable model name with dotted versions.
    """
    print(f"kind={kind} model_id={model_id}", file=sys.stderr)
    normalized = (model_id or "").strip()
    if not normalized:
        print("", file=sys.stderr)
        return ""
    bare = normalized.removesuffix("[1m]")
    base, _tier = split_model_effort(kind, normalized)
    base_bare = base.removesuffix("[1m]")
    for spec in MODEL_CATALOGS.get(kind, ()):
        if {normalized, bare, base, base_bare} & {spec.model, spec.model.removesuffix("[1m]"), spec.flag, *spec.aliases}:
            result = _drop_vendor_prefix(kind, _space_model_label(spec.label))
            print(result, file=sys.stderr)
            return result
    if kind == "vibe":
        vibe_label = vibe_model_label(normalized) or vibe_model_label(bare)
        if vibe_label:
            result = _drop_vendor_prefix(kind, _space_model_label(vibe_label))
            print(result, file=sys.stderr)
            return result
    name = strip_free_marker(normalized.rsplit("/", 1)[-1])
    words = [part for part in re.split(r"[-_]+", name) if part]
    spoken = " ".join(
        _SPOKEN_ACRONYMS.get(word.lower(), word[:1].upper() + word[1:] if word[:1].isalpha() else word)
        for word in words
    )
    result = _drop_vendor_prefix(kind, _space_model_label(spoken or normalized))
    print(result, file=sys.stderr)
    return result


def pronounce_decimal_points(text: str) -> str:
    """Spell out periods between digits for speech.

    Parameters: text - text to send to the speech engine.
    Returns: speech text with numeric periods pronounced as point.
    """
    print(f"text={text}", file=sys.stderr)
    result = re.sub(r"(?<=\d)\.(?=\d)", " point ", text)
    print(result, file=sys.stderr)
    return result


def spoken_model_name(kind: str, model_id: str) -> str:
    """Return a model name formatted for speech.

    Parameters: kind - provider; model_id - selected model ID or alias.
    Returns: speech-ready model name.
    """
    print(f"kind={kind} model_id={model_id}", file=sys.stderr)
    result = pronounce_decimal_points(model_metadata_label(kind, model_id))
    print(result, file=sys.stderr)
    return result


def display_model(kind: str | None, model: str | None) -> str:
    """Resolve model metadata to a visual label, including older speech labels.

    Parameters: kind - provider; model - model ID, visual label, or saved speech label.
    Returns: catalog display label or original model text with dotted versions restored.
    """
    print(f"kind={kind} model={model}", file=sys.stderr)
    value = re.sub(r"(?<=\d)\s+point\s+(?=\d)", ".", str(model or "").strip(), flags=re.IGNORECASE)
    result = value
    provider = str(kind or "").lower()
    if provider == "vibe":
        vibe_label = vibe_model_label(value)
        if vibe_label:
            vibe_label = strip_free_marker(vibe_label)
            print(vibe_label, file=sys.stderr)
            return vibe_label
    base, tier = split_model_effort(provider, value)
    folded = base.casefold()
    if tier:
        result = base
    for spec in MODEL_CATALOGS.get(provider, ()):
        if folded in {item.casefold() for item in (spec.label, *spec.spellings)} or (
            folded == _drop_vendor_prefix(provider, spec.label.replace("-", " ")).casefold()
        ):
            result = spec.label
            break
    result = strip_free_marker(result)
    print(result, file=sys.stderr)
    return result


def format_model_list(kind: str, command: str) -> str:
    """Render the supported model flags for a launcher command.
    Parameters: kind - provider; command - launcher name.
    Returns: formatted model list.
    """
    print(f"kind={kind} command={command}", file=sys.stderr)
    specs = model_specs(kind)
    lines = [f"{command} models:"]
    for spec in specs:
        note = f" [{spec.note}]" if spec.note else ""
        lines.append(f"  -{spec.flag:<30} {spec.model}{note}")
    result = "\n".join(lines)
    print(result, file=sys.stderr)
    return result
