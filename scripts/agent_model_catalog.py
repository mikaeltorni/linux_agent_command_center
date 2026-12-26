#!/usr/bin/env python3
"""Model catalogs and flag resolution for Agent Command Center launchers."""

from __future__ import annotations

import sys
import os
from dataclasses import dataclass
from functools import cached_property

try:
    from acc_native import call
    from codex_model_definitions import CODEX_ACCOUNT_MODEL_COUNT, CODEX_MODELS, PERSISTENT_EFFORT, PERSISTENT_MODEL
except ModuleNotFoundError:
    from scripts.acc_native import call
    from scripts.codex_model_definitions import CODEX_ACCOUNT_MODEL_COUNT, CODEX_MODELS, PERSISTENT_EFFORT, PERSISTENT_MODEL

OPENCODE_DEEPSEEK_FLASH_FREE_MODEL = "opencode/deepseek-v4.1-flash-free"


def _launch_options(model, effort, continuing):
    """Snapshot Vibe settings without forwarding unrelated environment values.
    Parameters: model - explicit selection; effort - thinking level; continuing - resume mode.
    Returns: native launch fields.
    """
    print(f"model={model} effort={effort} continuing={continuing}", file=sys.stderr)
    result = dict(model=model, effort=effort, continuing=continuing,
                  active=os.environ.get("VIBE_ACTIVE_MODEL"), default_effort=VIBE_DEFAULT_EFFORT)
    print(result, file=sys.stderr)
    return result


def _catalog(action, kind="", value=None, **options):
    """Send current launcher definitions to the native model resolver.
    Parameters: action - catalog operation; kind - provider; value - input text; options - operation fields.
    Returns: decoded resolver result.
    """
    print(f"action={action} kind={kind} value=<input> options={sorted(options)}", file=sys.stderr)
    profile = HARNESS_SELECTORS.get(kind)
    catalog = kind
    if profile and action in ("supported", "resolve"):
        catalog = profile.catalog
        options.update(defaults=profile.efforts, aliases=profile.effort_aliases)
    specs = model_specs(catalog) if catalog and action not in ("preset", "launch", "environment") else ()
    models = [
        dict(flag=row.flag, model=row.model, label=row.label, note=row.note,
             spellings=row.spellings, resolved=row.resolved_id, efforts=row.efforts)
        for row in specs
    ]
    tiers = [dict(name=t.name, suffix=t.suffix, flags=t.flags) for t in REASONING_EFFORTS]
    result = call(None, "model_catalog", action=action, kind=kind or "", value=str(value or ""),
                  provider_catalog=kind in MODEL_CATALOGS, models=models,
                  tiers=tiers, presets=VIBE_MODELS if kind == "vibe" else (), **options)
    print(f"result={type(result).__name__}", file=sys.stderr)
    return result


def strip_free_marker(text: str) -> str:
    """Drop the free-tier word from a model name so stats never display it.

    Parameters: text - raw model id or display label, optionally with a ":free"/"-free" suffix or "(free)" marker.
    Returns: the name without any standalone "free" token, with dangling separators trimmed.
    """
    print(f"text={text}", file=sys.stderr)
    result = _catalog("clean", value=text)
    print(result, file=sys.stderr)
    return result


def is_public_repo_only_model(model_id: str | None) -> bool:
    """Return whether a model trains on user code and is restricted to public repositories.

    Parameters: model_id - provider/model identifier, optionally including a #variant suffix.
    Returns: True when the model must only launch in verified public repositories.
    """
    print(f"model_id={model_id}", file=sys.stderr)
    result = _catalog("public_only", value=model_id)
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
    index = _catalog("preset", "vibe", model)
    result = VIBE_MODELS[index] if index is not None else None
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
    reply = _catalog("environment", "vibe", model, launch=_launch_options(model, effort, False))
    if "Err" in reply:
        raise ValueError(reply["Err"])
    result = reply["Ok"]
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
    result = tuple(_catalog("launch", "vibe", model, launch=_launch_options(model, effort, continuing)))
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
    result = _catalog("normalize", value=value)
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
    result = tuple(_catalog("supported", kind, model))
    print(result, file=sys.stderr)
    return result


def resolve_effort(kind: str, model: str, effort: str) -> str:
    """Resolve a fixed tier or preserve the native Codex Persistent mode.

    Parameters: kind - runtime key; model - model id or alias; effort - requested tier.
    Returns: supported fixed tier or Persistent mode, or an empty string when reasoning is disabled.
    """
    print(f"kind={kind} model={model} effort={effort}", file=sys.stderr)
    result = _catalog("resolve", kind, model, effort=effort or "", persistent=(PERSISTENT_MODEL, PERSISTENT_EFFORT))
    print(result, file=sys.stderr)
    return result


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
    print(f"kind={kind} value=<selector>", file=sys.stderr)
    result = _catalog("flag", kind, value)
    print(result, file=sys.stderr)
    return result


def resolve_model_effort_flag(kind: str, value: str) -> tuple[str, str] | None:
    """Compose an existing model spelling with a reasoning suffix.

    Parameters: kind - model catalog key; value - bare or single-dash selector.
    Returns: exact model and effort, or None for a non-selector.
    """
    print(f"kind={kind} value=<selector>", file=sys.stderr)
    match = _catalog("combined", kind, value)
    result = tuple(match) if match is not None else None
    print(result, file=sys.stderr)
    return result


def split_model_effort(kind: str | None, model: str | None) -> tuple[str, str]:
    """Split a trailing reasoning-effort tier off a catalog model id.

    Antigravity folds the tier into the native slug (``gemini-4-neon-high``)
    while other harnesses pass it as a separate flag; display code uses this
    to show the model label and the effort badge separately for every harness.
    Parameters: kind - provider catalog key; model - model id, alias, or label.
    Returns: (base model id, effort tier) with an empty tier when no known tier suffix is present.
    """
    print(f"kind={kind} model={model}", file=sys.stderr)
    result = tuple(_catalog("split", str(kind or "").lower(), model))
    print(result, file=sys.stderr)
    return result


def model_metadata_label(kind: str, model_id: str) -> str:
    """Humanize a model selector for tracker metadata.

    Parameters: kind - provider; model_id - selected model ID or alias.
    Returns: human-readable model name with dotted versions.
    """
    print(f"kind={kind} model_id={model_id}", file=sys.stderr)
    result = _catalog("metadata", kind, model_id)
    print(result, file=sys.stderr)
    return result


def pronounce_decimal_points(text: str) -> str:
    """Spell out periods between digits for speech.

    Parameters: text - text to send to the speech engine.
    Returns: speech text with numeric periods pronounced as point.
    """
    print("text=<speech>", file=sys.stderr)
    result = _catalog("pronounce", value=text)
    print("result=<speech>", file=sys.stderr)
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
    result = _catalog("display", str(kind or "").lower(), model)
    print(result, file=sys.stderr)
    return result


def format_model_list(kind: str, command: str) -> str:
    """Render the supported model flags for a launcher command.
    Parameters: kind - provider; command - launcher name.
    Returns: formatted model list.
    """
    print(f"kind={kind} command={command}", file=sys.stderr)
    result = _catalog("list", kind, command)
    print(result, file=sys.stderr)
    return result
