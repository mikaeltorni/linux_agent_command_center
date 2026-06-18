#!/usr/bin/env python3
"""Model catalogs and flag resolution for Agent Command Center launchers."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from urllib import request


KILO_MODELS_URL = "https://api.kilo.ai/api/gateway/models"
KILO_FALLBACK_SNAPSHOT = "2026-06-12"
COMMIT_DEFAULT_MODELS = {
    "codex": "gpt-5.4-mini",
    "claude": "claude-haiku-4-5-20251001",
    "kilo": "kilo-auto/free",
}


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
        ModelSpec("fable-5", "claude-fable-5", "Claude Fable 5", aliases=("fable", "fable5")),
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
        ModelSpec("opus-4.8", "claude-opus-4-8", "Claude Opus 4.8", aliases=("opus", "opus4.8")),
        ModelSpec("sonnet-4.6", "claude-sonnet-4-6", "Claude Sonnet 4.6", aliases=("sonnet",)),
        ModelSpec(
            "haiku-4.5",
            "claude-haiku-4-5-20251001",
            "Claude Haiku 4.5",
            aliases=("haiku",),
        ),
    ),
    "kilo": (
        ModelSpec("auto-free", "kilo-auto/free", "Auto Free"),
        ModelSpec("nex-n2-pro", "nex-agi/nex-n2-pro:free", "Nex-N2-Pro"),
        ModelSpec(
            "nemotron-3-nano-omni",
            "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
            "Nemotron 3 Nano Omni",
        ),
        ModelSpec(
            "nemotron-3-super",
            "nvidia/nemotron-3-super-120b-a12b:free",
            "Nemotron 3 Super",
        ),
        ModelSpec(
            "nemotron-3-ultra",
            "nvidia/nemotron-3-ultra-550b-a55b:free",
            "Nemotron 3 Ultra",
        ),
        ModelSpec("openrouter-free", "openrouter/free", "OpenRouter Free Router"),
        ModelSpec("owl-alpha", "openrouter/owl-alpha", "Owl Alpha"),
        ModelSpec("laguna-m.1", "poolside/laguna-m.1:free", "Laguna M.1"),
        ModelSpec("laguna-xs.2", "poolside/laguna-xs.2:free", "Laguna XS.2"),
        ModelSpec("step-3.7-flash", "stepfun/step-3.7-flash:free", "Step 3.7 Flash"),
    ),
}


def _is_zero_price(value: object) -> bool:
    """Return whether a Kilo pricing field represents zero cost."""
    try:
        return Decimal(str(value)) == 0
    except (InvalidOperation, TypeError, ValueError):
        return False


def _is_free_agent_model(model: dict) -> bool:
    """Return whether a Kilo model is a zero-cost text agent with tool use."""
    pricing = model.get("pricing") or {}
    architecture = model.get("architecture") or {}
    output_modalities = architecture.get("output_modalities") or []
    parameters = model.get("supported_parameters") or []
    return (
        _is_zero_price(pricing.get("prompt"))
        and _is_zero_price(pricing.get("completion"))
        and "text" in output_modalities
        and "tools" in parameters
    )


def _kilo_flag_for_model(model_id: str) -> str:
    """Build a deterministic launcher flag for a live Kilo model ID."""
    known_flags = {spec.model: spec.flag for spec in MODEL_CATALOGS["kilo"]}
    if model_id in known_flags:
        return known_flags[model_id]
    provider, _, model_name = model_id.partition("/")
    normalized_name = model_name.removesuffix(":free")
    return f"{provider}-{normalized_name}" if provider and normalized_name else model_id.replace("/", "-")


def fetch_live_kilo_free_models(timeout: float = 4.0) -> tuple[ModelSpec, ...]:
    """Fetch the current free, tool-capable text models from Kilo's public API."""
    api_request = request.Request(KILO_MODELS_URL, headers={"User-Agent": "agent-command-center"})
    with request.urlopen(api_request, timeout=timeout) as response:
        payload = json.loads(response.read().decode("utf-8"))
    models = payload.get("data", []) if isinstance(payload, dict) else []
    specs = [
        ModelSpec(
            _kilo_flag_for_model(str(model["id"])),
            str(model["id"]),
            str(model.get("name") or model["id"]),
        )
        for model in models
        if isinstance(model, dict) and model.get("id") and _is_free_agent_model(model)
    ]
    return tuple(sorted(specs, key=lambda spec: spec.flag))


def model_specs(kind: str, refresh_kilo: bool = False) -> tuple[ModelSpec, ...]:
    """Return model specifications for one agent runtime."""
    if kind != "kilo" or not refresh_kilo:
        return MODEL_CATALOGS[kind]
    try:
        live_specs = fetch_live_kilo_free_models()
    except Exception:
        return MODEL_CATALOGS["kilo"]
    return live_specs or MODEL_CATALOGS["kilo"]


def resolve_model_flag(kind: str, value: str, refresh_kilo: bool = False) -> str | None:
    """Resolve a friendly single-dash flag to an exact upstream model ID."""
    normalized = value.lstrip("-")
    for spec in model_specs(kind, refresh_kilo=refresh_kilo):
        if normalized in {spec.flag, *spec.aliases}:
            return spec.model
    return None


_SPOKEN_ACRONYMS = {"gpt": "GPT", "api": "API", "xs": "XS"}


def _tts_ready_label(label: str) -> str:
    """Return a label shaped for fast, natural TTS pronunciation."""
    words = [part for part in re.split(r"[\s-]+", label.strip()) if part]
    return " ".join(words).replace(".", " point ")


def spoken_model_name(kind: str, model_id: str) -> str:
    """Return the full spoken model name used in TTS announcements."""
    normalized = (model_id or "").strip()
    if not normalized:
        return ""
    for spec in MODEL_CATALOGS.get(kind, ()):
        if normalized in {spec.model, spec.flag, *spec.aliases}:
            return _tts_ready_label(spec.label)
    name = normalized.rsplit("/", 1)[-1].removesuffix(":free")
    words = [part for part in re.split(r"[-_]+", name) if part]
    spoken = " ".join(
        _SPOKEN_ACRONYMS.get(word.lower(), word[:1].upper() + word[1:] if word[:1].isalpha() else word)
        for word in words
    )
    return _tts_ready_label(spoken or normalized)


def format_model_list(kind: str, command: str, refresh_kilo: bool = False) -> str:
    """Render the supported model flags for a launcher command."""
    specs = model_specs(kind, refresh_kilo=refresh_kilo)
    heading = f"{command} models"
    if kind == "kilo":
        heading += " (free only)"
    lines = [f"{heading}:"]
    for spec in specs:
        note = f" [{spec.note}]" if spec.note else ""
        lines.append(f"  -{spec.flag:<30} {spec.model}{note}")
    if kind == "kilo" and specs == MODEL_CATALOGS["kilo"]:
        lines.append(f"  Kilo fallback snapshot: {KILO_FALLBACK_SNAPSHOT}")
    return "\n".join(lines)
