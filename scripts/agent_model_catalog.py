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

# Rust assembles the provider tables. Keep the public Python records mutable
# at the registry boundary so installed extensions can supply additional models.
_REGISTRY = call(
    None, "model_catalog", action="definitions", kind="", value="",
    models=[], provider_catalog=False, tiers=[],
    codex=dict(rows=CODEX_MODELS, accounts=CODEX_ACCOUNT_MODEL_COUNT, default_model=PERSISTENT_MODEL),
)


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
DEFAULT_MODELS = _REGISTRY["default_models"]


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


REASONING_EFFORTS = tuple(ReasoningEffort(*tier) for tier in _REGISTRY["tiers"])
EFFORT_LADDER = tuple(_REGISTRY["ladder"])
VIBE_MODELS = tuple(
    (flag, label, alias, provider, tuple(levels), vision)
    for flag, label, alias, provider, levels, vision in _REGISTRY["presets"]
)
VIBE_DEFAULT_MODEL = VIBE_MODELS[0]
VIBE_DEFAULT_EFFORT = _REGISTRY["vibe_default_effort"]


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
    kind: HarnessSelectors(
        catalog, tuple(commands), tuple(levels), model_flag, effort_flag, destination,
        tuple(map(tuple, aliases)),
    )
    for kind, (catalog, commands, levels, model_flag, effort_flag, destination, aliases)
    in _REGISTRY["profiles"].items()
}
KIND_EFFORTS = {kind: tuple(levels) for kind, levels in _REGISTRY["efforts"].items()}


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
DEFAULT_EFFORTS: dict[str, str] = _REGISTRY["default_efforts"]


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


def _model_records(rows):
    """Restore immutable launcher records from native provider rows.
    Parameters: rows - ordered model specifications from the provider registry.
    Returns: model records preserving inherited and disabled effort settings.
    """
    print("rows=<provider definitions>", file=sys.stderr)
    result = tuple(
        ModelSpec(flag, model, label, note, tuple(aliases), None if levels is None else tuple(levels), env)
        for flag, model, label, note, aliases, levels, env in rows
    )
    print(f"result={len(result)} model records", file=sys.stderr)
    return result


_CODEX_MODEL_SPECS = _model_records(_REGISTRY["compatible"])
MODEL_CATALOGS = {kind: _model_records(rows) for kind, rows in _REGISTRY["models"].items()}
ANTIGRAVITY_MODELS = MODEL_CATALOGS["antigravity"]
OPENCODE_DEEPSEEK_FLASH_FREE_MODEL = MODEL_CATALOGS["opencode"][0].model
MODEL_FLAG_COMMAND_KINDS = _REGISTRY["commands"]
del _REGISTRY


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
