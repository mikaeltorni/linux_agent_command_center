#!/usr/bin/env python3
"""Tests for update_codex_config.py — simulation only, no system changes."""

import os
import sys
import tempfile
from pathlib import Path

# Add project root to path so we can import scripts.*
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from importlib.util import spec_from_file_location, module_from_spec

uc = spec_from_file_location("update_codex_config", "scripts/update_codex_config.py")
mod = module_from_spec(uc)
# Pass __file__ so the module can resolve its own path correctly
mod.__file__ = str(Path("scripts/update_codex_config.py").resolve())
uc.loader.exec_module(mod)


def test_replace_table_section_replaces_existing():
    """replace_table_section should replace an existing TOML section."""
    source = """[profiles.qwen]
model = "old-model"
model_context_window = 163840

[tui]
status_line = ["foo"]
"""
    body = '[profiles.qwen]\nmodel = "new-model"\nmodel_context_window = 65536\n'
    result = mod.replace_table_section(source, "profiles.qwen", body)
    assert "old-model" not in result
    assert "new-model" in result


def test_replace_table_section_adds_missing():
    """replace_table_section should add a new section when it does not exist."""
    source = '[tui]\nstatus_line = ["foo"]\n'
    body = '[profiles.qwen]\nmodel = "new-model"\n'
    result = mod.replace_table_section(source, "profiles.qwen", body)
    assert "profiles.qwen" in result


def test_remove_legacy_generated_fragments_removes_notify_block():
    """remove_legacy_generated_fragments should remove old generated notify blocks."""
    source = (
        "# BEGIN CODEX NOTIFY (generated)\n"
        'notify = ["old-script"]\n'
        "# END CODEX NOTIFY (generated)\n"
        "[tui]\nstatus_line = [\"foo\"]\n"
    )
    result = mod.remove_legacy_generated_fragments(source)
    assert "old-script" not in result
    assert "notify =" not in result
    assert "[tui]" in result


def test_remove_legacy_generated_fragments_removes_qwen_profile():
    """remove_legacy_generated_fragments should remove old qwen profile blocks."""
    source = '[profiles.qwen]\nmodel = "old"\n\n[tui]\nstatus_line = ["foo"]\n'
    result = mod.remove_legacy_generated_fragments(source)
    assert "[profiles.qwen]" not in result
    assert 'model = "old"' not in result
    assert "[tui]" in result


def test_build_config_returns_supported_user_sections():
    """build_config should return supported main Codex config sections."""
    with tempfile.TemporaryDirectory() as td:
        home = Path(td) / "home"
        config = mod.build_config(
            home=home,
            provider="lmstudio",
            model="test-model",
            ctx="163840",
            compact="16000",
            effort="high",
        )
    assert "tui" in config
    assert "profiles_qwen" not in config
    assert "notify_block" not in config


def test_build_config_does_not_write_local_model_profile():
    """Main Codex config should not receive qwen profile keys."""
    with tempfile.TemporaryDirectory() as td:
        home = Path(td) / "home"
        config = mod.build_config(
            home=home,
            provider="lmstudio",
            model="test-model",
            ctx="163840",
            compact="16000",
            effort="high",
        )

    assert "profiles_qwen" not in config
    assert "lmstudio" not in "".join(config.values())


def test_inline_defaults_has_expected_keys():
    """_DEFAULTS should contain all canonical default keys."""
    expected_keys = [
        "LMSTUDIO_CODING_AGENT_MODEL",
        "LMSTUDIO_CODING_AGENT_CONTEXT",
        "QWEN_CODEX_AUTO_COMPACT_TOKEN_LIMIT",
        "QWEN_CODEX_REASONING_EFFORT",
        "QWEN_CODEX_LOCAL_PROVIDER",
    ]
    for key in expected_keys:
        assert key in mod._DEFAULTS, f"Missing key: {key}"


def test_inline_defaults_has_correct_values():
    """_DEFAULTS should have the correct canonical default values."""
    assert mod._DEFAULTS["LMSTUDIO_CODING_AGENT_MODEL"] == "qwen3.8-27b"
    assert mod._DEFAULTS["QWEN_CODEX_LOCAL_PROVIDER"] == "lmstudio"
    assert mod._DEFAULTS["LMSTUDIO_CODING_AGENT_CONTEXT"] == "131072"
    assert mod._DEFAULTS["QWEN_CODEX_AUTO_COMPACT_TOKEN_LIMIT"] == "114688"
    assert mod._DEFAULTS["QWEN_CODEX_REASONING_EFFORT"] == "medium"


def test_main_removes_legacy_notify_and_unsupported_local_model_keys():
    """main() should remove generated notify and qwen profile blocks from ~/.codex."""
    saved_env = os.environ.copy()
    try:
        with tempfile.TemporaryDirectory() as td:
            home = Path(td) / "home"
            home.mkdir()
            os.environ["TARGET_HOME"] = str(home)
            cfg_path = home / ".codex" / "config.toml"
            cfg_path.parent.mkdir(parents=True)
            cfg_path.write_text(
                """# BEGIN CODEX NOTIFY (generated)
notify = ["python3", "/tmp/notify_agent.py"]
# END CODEX NOTIFY (generated)

[profiles.qwen]
model = "qwen3.8-27b"

[projects."/repo"]
trust_level = "trusted"
""",
                encoding="utf-8",
            )
            for key in (
                "LMSTUDIO_MODEL",
                "LMSTUDIO_CONTEXT",
                "LMSTUDIO_AUTOCOMPACT",
                "CODEX_LOCAL_PROVIDER",
            ):
                os.environ.pop(key, None)

            assert mod.main() == 0

            written = cfg_path.read_text(encoding="utf-8")
            assert "[profiles.qwen]" not in written
            assert "notify =" not in written
            assert "notify_agent.py" not in written
            assert '[projects."/repo"]' in written
            assert "[tui]" in written
    finally:
        os.environ.clear()
        os.environ.update(saved_env)


def test_write_config_removes_legacy_headerless_qwen_block():
    """write_config should clean up old generated keys written without a table header."""
    with tempfile.TemporaryDirectory() as td:
        home = Path(td) / "home"
        cfg_path = home / ".codex" / "config.toml"
        cfg_path.parent.mkdir(parents=True)
        cfg_path.write_text(
            """[projects."/repo"]
trust_level = "trusted"
oss_provider = ""
model = ""
model_context_window         = 0
model_auto_compact_token_limit = 0
approval_policy = "never"
sandbox_mode = "danger-full-access"
model_reasoning_effort = "high"
model_reasoning_summary = "detailed"
model_supports_reasoning_summaries = false
model_catalog_json = "/home/mk/.codex/model-catalog.json"

[tui]
status_line = ["old"]
""",
            encoding="utf-8",
        )

        mod.write_config(
            cfg_path=cfg_path,
            home=home,
            provider="lmstudio",
            model="test-model",
            ctx="163840",
            compact="16000",
            effort="high",
        )

        written = cfg_path.read_text(encoding="utf-8")
        project_block = written.split("[projects.\"/repo\"]", 1)[1].split("[", 1)[0]
        assert "oss_provider" not in project_block
        assert "[profiles.qwen]" not in written
        assert 'model = "test-model"' not in written


def test_write_config_removes_legacy_notify_block_before_tables():
    """write_config should remove legacy generated notify hooks before TOML tables."""
    with tempfile.TemporaryDirectory() as td:
        home = Path(td) / "home"
        cfg_path = home / ".codex" / "config.toml"
        cfg_path.parent.mkdir(parents=True)
        cfg_path.write_text(
            """# BEGIN CODEX NOTIFY (generated)
notify = ["python3", "/tmp/notify_agent.py"]
# END CODEX NOTIFY (generated)

[projects."/repo"]
trust_level = "trusted"

[tui]
status_line = ["old"]
""",
            encoding="utf-8",
        )

        mod.write_config(cfg_path=cfg_path, home=home)

        written = cfg_path.read_text(encoding="utf-8")
        assert "CODEX NOTIFY" not in written
        assert "notify =" not in written
        # The legacy notify block is gone; the projects table is the first table
        # (the full-auto root keys are upserted above all tables).
        assert written.index('[projects."/repo"]') < written.index("[tui]")
        assert "[tui]" in written


def test_write_config_sets_full_auto_root_keys():
    """write_config should default bare codex to full-auto via root-level keys."""
    with tempfile.TemporaryDirectory() as td:
        home = Path(td) / "home"
        cfg_path = home / ".codex" / "config.toml"
        cfg_path.parent.mkdir(parents=True)

        mod.write_config(cfg_path=cfg_path, home=home)

        written = cfg_path.read_text(encoding="utf-8")
        assert 'approval_policy = "never"' in written
        assert 'sandbox_mode = "danger-full-access"' in written
        # Root keys must precede any table to stay in the document root table.
        assert written.index("approval_policy") < written.index("[tui]")


def test_write_config_full_auto_root_keys_are_idempotent():
    """Re-running write_config should not duplicate the full-auto root keys."""
    with tempfile.TemporaryDirectory() as td:
        home = Path(td) / "home"
        cfg_path = home / ".codex" / "config.toml"
        cfg_path.parent.mkdir(parents=True)

        mod.write_config(cfg_path=cfg_path, home=home)
        mod.write_config(cfg_path=cfg_path, home=home)

        written = cfg_path.read_text(encoding="utf-8")
        assert written.count('approval_policy = "never"') == 1
        assert written.count('sandbox_mode = "danger-full-access"') == 1


def test_get_env_overrides_default():
    """_get should return env var value when set."""
    os.environ["TEST_KEY"] = "from-env"
    result = mod._get("TEST_KEY", "fallback", {"FOO": "bar"})
    assert result == "from-env"
    del os.environ["TEST_KEY"]


def test_get_fallback_when_env_not_set():
    """_get should return fallback when env var is not set."""
    result = mod._get("NONEXISTENT_KEY", "fallback-value", {"FOO": "bar"})
    assert result == "fallback-value"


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
