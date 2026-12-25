#!/usr/bin/env python3
"""
generate_model_catalog.py — Write the Codex model-catalog.json used for TUI
reasoning-level shortcuts.

Components:
  - load_defaults(defaults_py_path): Parse defaults.py and return config dict.
  - _get(key, fallback="", defaults=None): Retrieve env var or default value.
  - build_model_catalog(base_model, context_window): Create the model entry dict.
  - write_model_catalog(codex_home, base_model, context_window): Write JSON file.
  - main(): CLI entry point.

Usage (called from bash):
  python3 generate_model_catalog.py <codex_home> <lmstudio_model_name>
"""

import json
import os
import sys
from pathlib import Path

try:
    from acc_logging_utils import get_logger, log_leveled
except ModuleNotFoundError:  # Imported as part of the ``scripts`` package.
    from scripts.acc_logging_utils import get_logger, log_leveled

logger = get_logger(__name__)


# ── Defaults loading ────────────────────────────────────────────────────────

def load_defaults(defaults_py_path: str | Path) -> dict:
    """Load configuration defaults from configs/lmstudio/defaults.py.

    Args:
        defaults_py_path: Path to defaults.py.

    Returns:
        A dict of {varname: value} parsed from the defaults file.
    """
    defaults_py_path = Path(defaults_py_path).resolve()
    _DEFAULTS: dict = {}

    try:
        source = defaults_py_path.read_text(encoding="utf-8")
        _DEFAULTS["__file__"] = str(defaults_py_path)
        exec(source, _DEFAULTS)
        parsed_defaults = _DEFAULTS.get("defaults")
        if isinstance(parsed_defaults, dict):
            _DEFAULTS.update(parsed_defaults)
    except OSError as exc:
        if os.environ.get("CODEX_MODEL_CATALOG_WARN_MISSING_DEFAULTS") == "1":
            log_leveled(logger, "warn", f"Could not read defaults file {defaults_py_path}: {exc}")
    except Exception as exc:
        log_leveled(logger, "error", f"Error executing defaults.py: {exc}")

    return _DEFAULTS


def resolve_defaults_py_path() -> Path:
    """Resolve LM Studio defaults for Agent Command Center model catalogs.

    Returns:
        Path to configs/lmstudio/defaults.py. This repository is canonical;
        installer checkout defaults are retained only as a compatibility
        fallback for older layouts.
    """
    candidates = [Path(__file__).resolve().parent.parent / "configs" / "lmstudio" / "defaults.py"]
    installer_dir = os.environ.get("INSTALLATION_SCRIPTS_DIR", "")
    if installer_dir:
        candidates.append(Path(installer_dir) / "configs" / "lmstudio" / "defaults.py")
    target_home = os.environ.get("TARGET_HOME", "")
    if target_home:
        candidates.append(Path(target_home) / "projects" / "installation_scripts" / "configs" / "lmstudio" / "defaults.py")

    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return candidates[0]


def _get(key: str, fallback: str = "", defaults: dict | None = None) -> str:
    """Return env[key] if set, else the default value.

    Args:
        key: Environment variable name to check first.
        fallback: Fallback string if env var is not set.
        defaults: Optional pre-loaded defaults dict.

    Returns:
        The environment variable value or the fallback string.
    """
    val = os.environ.get(key)
    if val is not None:
        return val
    if defaults is not None:
        return defaults.get(key, fallback)
    return fallback


# ── Model catalog building ──────────────────────────────────────────────────

# Short TUI labels for known agent defaults (slug stays canonical).
_KNOWN_DISPLAY_NAMES: dict[str, str] = {
    "qwen4-35b-a3b": "Qwen4 35B A3B",
    "stealth/ox-alpha": "Ox Alpha",
    "nvidia/nemotron-3-super-120b-a12b:free": "Nemotron 3 Super (free)",
}


def catalog_display_name(base_model: str) -> str:
    """Return a short human label for the Codex model catalog / status bar.

    Args:
        base_model: Canonical model id (e.g. ``stealth/ox-alpha``).

    Returns:
        A compact display name. Known free agent defaults use a fixed short
        label; other ids keep a title-cased form of the slug.
    """
    known = _KNOWN_DISPLAY_NAMES.get(base_model)
    if known:
        return known
    free = base_model.endswith(":free")
    core = base_model[: -len(":free")] if free else base_model
    if "/" in core:
        core = core.split("/", 1)[1]
    label = core.replace("-", " ").replace("_", " ").title()
    if free:
        label = f"{label} (free)"
    return label


def build_model_catalog(
    base_model: str,
    context_window: int = 131072,
) -> dict:
    """Build a model entry dict for the Codex model-catalog.json.

    Parameters: base_model - model identifier without quant suffix; context_window - context window size in tokens.
    Returns: single model entry dict suitable for the models list of model-catalog.json.

    Example:
        >>> entry = build_model_catalog("qwen4-35b-a3b", 131072)
        >>> "slug" in entry and entry["context_window"] == 131072
        True
    """
    print(f"base_model={base_model} context_window={context_window}", file=sys.stderr)
    display_name = catalog_display_name(base_model)

    entry = {
        "slug": base_model,
        "display_name": display_name,
        "description": "Model catalog entry for the Codex TUI",
        "default_reasoning_level": "high",
        "supported_reasoning_levels": [
            {"effort": "low", "description": "Fast responses with lighter reasoning"},
            {"effort": "medium", "description": "Balances speed and reasoning depth for everyday tasks"},
            {"effort": "high", "description": "Greater reasoning depth for complex problems"},
        ],
        "shell_type": "shell_command",
        "visibility": "list",
        "supported_in_api": True,
        "priority": 0,
        "additional_speed_tiers": [],
        "service_tiers": [],
        "availability_nux": None,
        "upgrade": None,
        "base_instructions": "",
        "supports_reasoning_summaries": True,
        "default_reasoning_summary": "detailed",
        "support_verbosity": False,
        "apply_patch_tool_type": "freeform",
        "web_search_tool_type": "text",
        "truncation_policy": {"mode": "tokens", "limit": 10000},
        "supports_parallel_tool_calls": True,
        "supports_streaming": True,
        "supports_function_calling": True,
        "supports_image_detail_original": True,
        "context_window": context_window,
        "max_context_window": context_window,
        "effective_context_window_percent": 95,
        "experimental_supported_tools": [],
        "input_modalities": ["text", "image"],
        "supports_search_tool": False,
    }
    print(entry, file=sys.stderr)
    return entry


def write_model_catalog(
    codex_home: str | Path,
    base_model: str,
    context_window: int = 131072,
) -> Path:
    """Write the model-catalog.json file to the specified codex home directory.

    Parameters: codex_home - Codex configuration directory; base_model - model identifier without quant suffix; context_window - context window size in tokens.
    Returns: path to the written catalog file.
    """
    print(f"codex_home={codex_home} base_model={base_model} context_window={context_window}", file=sys.stderr)
    codex_home = Path(codex_home)
    out_path = codex_home / "model-catalog.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    model_entry = build_model_catalog(base_model, context_window)
    catalog = {"models": [model_entry]}

    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(catalog, f, indent=2)

    log_leveled(logger, "info", f"Catalog updated: {len(catalog['models'])} models written to {out_path}")
    print(out_path, file=sys.stderr)
    return out_path


# ── CLI entry point ─────────────────────────────────────────────────────────

def main() -> int:
    """CLI entry point for generate_model_catalog.py.

    Parameters: none; reads codex_home and lmstudio_model from sys.argv and QWEN_CODEX_CONTEXT_WINDOW from the environment.
    Returns: 0 on success, 1 on error.
    """
    print("parameters=none", file=sys.stderr)
    if len(sys.argv) != 3:
        print(f"Usage: {sys.argv[0]} <codex_home> <lmstudio_model>", file=sys.stderr)
        print(1, file=sys.stderr)
        return 1

    codex_home = Path(sys.argv[1])
    lmstudio_model = sys.argv[2]

    _DEFAULTS = load_defaults(resolve_defaults_py_path())

    # Strip any quant suffix (e.g. @q3_k_s) — LM Studio API model IDs omit it.
    base_model = lmstudio_model.split("@")[0]

    context_window_str = os.environ.get(
        "QWEN_CODEX_CONTEXT_WINDOW",
        _get("QWEN_CODEX_CONTEXT_WINDOW", "131072", _DEFAULTS),
    )
    try:
        context_window = int(context_window_str)
    except ValueError:
        context_window = 131072

    try:
        write_model_catalog(codex_home, base_model, context_window)
        print(0, file=sys.stderr)
        return 0
    except Exception as exc:
        log_leveled(logger, "error", f"Error writing model catalog: {exc}")
        print(1, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
