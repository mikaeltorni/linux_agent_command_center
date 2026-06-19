#!/usr/bin/env python3
"""Tests for persistent catalog-driven LM Studio model selection."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import tempfile


ROOT_DIR = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location(
    "lmstudio_model_selector", ROOT_DIR / "scripts/lmstudio_model_selector.py"
)
MOD = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(MOD)


def test_catalog_contains_nex_and_ornstein_downloads():
    """Verify that catalog contains nex and ornstein downloads."""
    catalog = json.loads(
        (ROOT_DIR / "configs/lmstudio/model-profiles.json").read_text(encoding="utf-8")
    )
    profiles = {profile["id"]: profile for profile in catalog["profiles"]}
    assert profiles["nex-n2-mini"]["command"] == "nex"
    assert profiles["ornstein"]["command"] == "ornstein"
    assert profiles["ornstein"]["model_key"] == "ornstein3.6-35b-a3b"
    assert profiles["ornstein"]["model_path"] == (
        "GestaltLabs/Ornstein3.6-35B-A3B-GGUF/Ornstein3.6-35B-A3B-Q3_K_M.gguf"
    )
    assert profiles["ornstein"]["size_bytes"] == 16764764224
    assert profiles["ornstein"]["sha256"] == (
        "07fad75444252096bf053a4593b3e161583208ee96f9289822b66ce1b5d19cbd"
    )


def test_restore_uses_persisted_profile_then_boot_default():
    """Verify that restore uses persisted profile then boot default."""
    profiles = MOD.load_profiles(ROOT_DIR / "configs/lmstudio/model-profiles.json")
    with tempfile.TemporaryDirectory() as td:
        state_file = Path(td) / "selected-model"
        assert MOD.selected_profile(profiles, None, state_file)["id"] == "nex-n2-mini"
        state_file.write_text("ornstein\n", encoding="utf-8")
        assert MOD.selected_profile(profiles, None, state_file)["id"] == "ornstein"


def test_failed_switch_restores_previous_model(monkeypatch):
    """Verify that failed switch restores previous model."""
    profiles = MOD.load_profiles(ROOT_DIR / "configs/lmstudio/model-profiles.json")
    calls = []

    def fake_run(_lms, *args, check=True):
        """Provide a test double for run."""
        calls.append(args)
        if args[:2] == ("ps", "--json"):
            return MOD.subprocess.CompletedProcess(args, 0, '[{"identifier":"nex-n2-mini"}]', "")
        if args[0] == "load" and "ornstein3.6-35b-a3b" in args:
            return MOD.subprocess.CompletedProcess(args, 1, "", "load failed\n")
        return MOD.subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(MOD, "run_lms", fake_run)
    try:
        MOD.switch_model(profiles[1], profiles, Path("/fake/lms"))
    except RuntimeError:
        pass
    else:
        raise AssertionError("failed target load should raise")

    load_calls = [call for call in calls if call[0] == "load"]
    assert "ornstein3.6-35b-a3b" in load_calls[0]
    assert "nex-n2-mini" in load_calls[1]


def test_load_model_resolves_local_model_key_from_catalog_path(monkeypatch):
    """Verify load uses the local key while preserving the configured API id."""
    profile = {
        "id": "ornstein",
        "model_key": "ornstein3.6-35b-a3b",
        "model_path": "GestaltLabs/Ornstein3.6-35B-A3B-GGUF/Ornstein3.6-35B-A3B-Q3_K_M.gguf",
        "context_length": 131072,
        "gpu": "max",
        "parallel": 1,
        "ttl": 0,
    }
    calls = []

    def fake_run(_lms, *args, check=True):
        """Provide a test double for run."""
        calls.append(args)
        if args[:2] == ("ls", "--json"):
            return MOD.subprocess.CompletedProcess(
                args,
                0,
                json.dumps([
                    {
                        "modelKey": "ornstein3.6-35b-a3b-q3_k_m",
                        "path": profile["model_path"],
                    }
                ]),
                "",
            )
        return MOD.subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(MOD, "run_lms", fake_run)

    MOD.load_model(profile, Path("/fake/lms"))

    load_call = next(call for call in calls if call[0] == "load")
    assert "--identifier" in load_call
    assert load_call[load_call.index("--identifier") + 1] == "ornstein3.6-35b-a3b"
    assert "ornstein3.6-35b-a3b-q3_k_m" in load_call
