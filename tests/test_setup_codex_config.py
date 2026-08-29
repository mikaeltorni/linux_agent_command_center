#!/usr/bin/env python3
"""Tests for setup_codex_config.py — simulation only, no system changes."""

import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path("scripts").resolve()))
from importlib.util import spec_from_file_location, module_from_spec

sc = spec_from_file_location("setup_codex_config", "scripts/setup_codex_config.py")
mod = module_from_spec(sc)
sc.loader.exec_module(mod)


def test_build_config_returns_dict():
    """build_config should return a dict with all required keys."""
    cfg = mod.build_config(
        profile="qwen",
        home=Path("/home/test"),
        codex_home="/home/test/.codex-qwen"
    )
    assert isinstance(cfg, dict), f"Expected dict, got {type(cfg)}"
    required_keys = [
        "model", "model_context_window", "model_auto_compact_token_limit",
        "model_reasoning_effort", "oss_provider", "profile", "provider"
    ]
    for key in required_keys:
        assert key in cfg, f"Missing key: {key}"


def test_build_config_uses_real_defaults():
    """build_config should populate model/provider from inline defaults."""
    saved_env = os.environ.copy()
    try:
        for key in (
            "LMSTUDIO_MODEL",
            "LMSTUDIO_BOOT_CONTEXT",
            "QWEN_CODEX_AUTO_COMPACT_TOKEN_LIMIT",
            "QWEN_CODEX_LOCAL_PROVIDER",
        ):
            os.environ.pop(key, None)
        cfg = mod.build_config(
            profile="qwen",
            home=Path("/home/test"),
            codex_home="/home/test/.codex-qwen",
        )
    finally:
        os.environ.clear()
        os.environ.update(saved_env)

    assert cfg["model"] == "qwen3.8-27b"
    assert cfg["oss_provider"] == "lmstudio"
    assert cfg["model_context_window"] == 131072
    assert cfg["model_auto_compact_token_limit"] == 114688
    assert cfg["model_reasoning_effort"] == "medium"


def test_build_config_env_override():
    """build_config should respect LMSTUDIO_MODEL env override."""
    os.environ["LMSTUDIO_MODEL"] = "custom-model"
    try:
        cfg2 = mod.build_config(
            profile="qwen",
            home=Path("/home/test"),
            codex_home="/home/test/.codex-qwen"
        )
        assert cfg2["model"] == "custom-model", f'Expected custom-model, got {cfg2["model"]}'
    finally:
        del os.environ["LMSTUDIO_MODEL"]


def test_model_context_window_is_int():
    """model_context_window should be int when numeric."""
    os.environ["LMSTUDIO_BOOT_CONTEXT"] = "65536"
    try:
        cfg3 = mod.build_config(
            profile="qwen",
            home=Path("/home/test"),
            codex_home="/home/test/.codex-qwen"
        )
        assert isinstance(cfg3["model_context_window"], int), \
            f'Expected int, got {type(cfg3["model_context_window"])}'
    finally:
        del os.environ["LMSTUDIO_BOOT_CONTEXT"]


def test_main_prints_valid_json():
    """main() should print valid JSON to stdout."""
    proc = subprocess.run(
        [sys.executable, "scripts/setup_codex_config.py"],
        capture_output=True, text=True
    )
    assert proc.returncode == 0, f"Expected returncode 0, got {proc.returncode}"
    parsed = json.loads(proc.stdout)
    assert isinstance(parsed, dict)


def test_build_config_omits_notify_hook():
    """TTS notify hooks are installed outside this config helper."""
    os.environ["LMSTUDIO_MODEL"] = "test-model"
    try:
        cfg4 = mod.build_config(
            profile="qwen",
            home=Path("/home/test"),
            codex_home="/home/test/.codex-qwen"
        )
        assert "notify" not in cfg4
    finally:
        del os.environ["LMSTUDIO_MODEL"]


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
