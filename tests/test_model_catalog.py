#!/usr/bin/env python3
"""Tests for generate_model_catalog.py — simulation only, no system changes."""

import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path("scripts").resolve()))
from importlib.util import spec_from_file_location, module_from_spec

ROOT_DIR = Path(__file__).resolve().parent.parent

mc = spec_from_file_location("generate_model_catalog", "./scripts/generate_model_catalog.py")
mod = module_from_spec(mc)
mod.__file__ = str(Path("./scripts/generate_model_catalog.py").resolve())
mc.loader.exec_module(mod)


def test_build_model_catalog_contains_required_keys():
    """build_model_catalog should return a dict with all required keys."""
    entry = mod.build_model_catalog("qwen/qwen3.6-35b-a3b", 163840)
    required_keys = [
        "slug", "display_name", "description", "default_reasoning_level",
        "supported_reasoning_levels", "context_window", "max_context_window",
        "supports_streaming", "supports_function_calling",
    ]
    for key in required_keys:
        assert key in entry, f"Missing key: {key}"


def test_build_model_catalog_slug_is_as_provided():
    """build_model_catalog slug should be exactly as provided (no stripping)."""
    # Note: quant suffix stripping is done in main(), not build_model_catalog()
    entry = mod.build_model_catalog("model@q3_k_s", 65536)
    assert entry["slug"] == "model@q3_k_s"


def test_build_model_catalog_context_window():
    """build_model_catalog should set context_window correctly."""
    entry = mod.build_model_catalog("test-model", 262144)
    assert entry["context_window"] == 262144
    assert entry["max_context_window"] == 262144


def test_build_model_catalog_display_name():
    """build_model_catalog display_name should be title-cased."""
    entry = mod.build_model_catalog("qwen/qwen3.6-35b-a3b", 163840)
    assert "Qwen" in entry["display_name"]


def test_openrouter_free_ultra_catalog_label():
    """Free Ultra default gets a short TUI/status label, not the raw slug title-case."""
    entry = mod.build_model_catalog("stealth/ox-alpha", 131072)
    assert entry["slug"] == "stealth/ox-alpha"
    assert entry["display_name"] == "Ox Alpha"
    assert mod.catalog_display_name("stealth/ox-alpha") == (
        "Ox Alpha"
    )


def test_qwen4_default_catalog_label_and_128k_context():
    """Default Qwen4 catalog entry uses 131072 context and clean display name.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    entry = mod.build_model_catalog("qwen4-35b-a3b")
    assert entry["slug"] == "qwen4-35b-a3b"
    assert entry["display_name"] == "Qwen4 35B A3B"
    assert entry["context_window"] == 131072
    assert entry["max_context_window"] == 131072
    assert mod.catalog_display_name("qwen4-35b-a3b") == "Qwen4 35B A3B"
    print(None)


def test_write_model_catalog_creates_file():
    """write_model_catalog should create a valid JSON file."""
    with tempfile.TemporaryDirectory() as td:
        codex_home = Path(td) / ".codex"
        out_path = mod.write_model_catalog(codex_home, "test-model", 163840)

        assert out_path.exists()
        data = json.loads(out_path.read_text())
        assert "models" in data
        assert len(data["models"]) == 1
        assert data["models"][0]["slug"] == "test-model"
        assert data["models"][0]["context_window"] == 163840


def test_write_model_catalog_creates_parent_dirs():
    """write_model_catalog should create parent directories if missing."""
    with tempfile.TemporaryDirectory() as td:
        codex_home = Path(td) / "deep" / "nested" / ".codex"
        out_path = mod.write_model_catalog(codex_home, "test-model", 16384)
        assert codex_home.exists()
        assert out_path.exists()


def test_load_defaults_with_mock_file():
    """load_defaults should parse a simple Python file with constants."""
    with tempfile.NamedTemporaryFile(suffix=".py", mode="w", delete=False) as f:
        f.write('QWEN_CODEX_CONTEXT_WINDOW = "65536"\n')
        path = Path(f.name)

    defaults = mod.load_defaults(path)
    assert defaults.get("QWEN_CODEX_CONTEXT_WINDOW") == "65536"


def test_get_env_overrides_default():
    """_get should return env var value when set."""
    os.environ["TEST_KEY"] = "from-env"
    result = mod._get("TEST_KEY", "fallback", {"FOO": "bar"})
    assert result == "from-env"
    del os.environ["TEST_KEY"]


def test_resolve_defaults_prefers_acc_checkout_when_installer_missing():
    """Agent Command Center should carry its own LM Studio defaults."""
    previous_installer = os.environ.pop("INSTALLATION_SCRIPTS_DIR", None)
    previous_home = os.environ.pop("TARGET_HOME", None)
    try:
        defaults_path = mod.resolve_defaults_py_path()
    finally:
        if previous_installer is not None:
            os.environ["INSTALLATION_SCRIPTS_DIR"] = previous_installer
        if previous_home is not None:
            os.environ["TARGET_HOME"] = previous_home

    assert defaults_path == ROOT_DIR / "configs" / "lmstudio" / "defaults.py"
    assert defaults_path.is_file()


def test_resolve_defaults_prefers_acc_checkout_over_installer_env():
    """Installer defaults should be only a compatibility fallback."""
    with tempfile.TemporaryDirectory() as td:
        installer_defaults = Path(td) / "configs" / "lmstudio"
        installer_defaults.mkdir(parents=True)
        (installer_defaults / "defaults.py").write_text("QWEN_CODEX_CONTEXT_WINDOW = '1'\n", encoding="utf-8")

        previous_installer = os.environ.get("INSTALLATION_SCRIPTS_DIR")
        os.environ["INSTALLATION_SCRIPTS_DIR"] = td
        try:
            defaults_path = mod.resolve_defaults_py_path()
        finally:
            if previous_installer is None:
                os.environ.pop("INSTALLATION_SCRIPTS_DIR", None)
            else:
                os.environ["INSTALLATION_SCRIPTS_DIR"] = previous_installer

    assert defaults_path == ROOT_DIR / "configs" / "lmstudio" / "defaults.py"


if __name__ == "__main__":
    tests = [t for name, t in sorted(globals().items()) if name.startswith("test_") and callable(t)]
    passed = failed = 0
    for test_fn in tests:
        try:
            test_fn()
            print(f"  PASS: {test_fn.__doc__}")
            passed += 1
        except Exception as e:
            print(f"  FAIL: {test_fn.__doc__} — {e}")
            failed += 1
    print(f"\nResults: {passed} passed, {failed} failed")
    sys.exit(failed)
