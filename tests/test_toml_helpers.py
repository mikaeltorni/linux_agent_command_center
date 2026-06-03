#!/usr/bin/env python3
"""Tests for toml_helpers.py — pure TOML string manipulation."""

import sys
from pathlib import Path

# Add project root to path so we can import scripts.*
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.toml_helpers import replace_table_section, insert_notify_block


def test_replace_table_section_replaces_existing():
    """replace_table_section should replace an existing TOML section."""
    source = """[profiles.qwen]
model = "old-model"
model_context_window = 163840

[tui]
status_line = ["foo"]
"""
    body = '[profiles.qwen]\nmodel = "new-model"\nmodel_context_window = 65536\n'
    result = replace_table_section(source, "profiles.qwen", body)
    assert "old-model" not in result
    assert "new-model" in result


def test_replace_table_section_adds_missing():
    """replace_table_section should add a new section when it does not exist."""
    source = '[tui]\nstatus_line = ["foo"]\n'
    body = '[profiles.qwen]\nmodel = "new-model"\n'
    result = replace_table_section(source, "profiles.qwen", body)
    assert "profiles.qwen" in result


def test_replace_table_section_accepts_body_without_header():
    """replace_table_section should preserve the TOML table header."""
    source = '[tui]\nstatus_line = ["foo"]\n'
    body = 'model = "new-model"\n'
    result = replace_table_section(source, "profiles.qwen", body)
    assert "[profiles.qwen]" in result
    assert 'model = "new-model"' in result
    assert "\nmodel = \"new-model\"" in result


def test_replace_table_section_replacement_keeps_header_with_body_only():
    """replace_table_section should not demote table keys to the root table."""
    source = """[profiles.qwen]
model = "old-model"

[tui]
status_line = ["foo"]
"""
    body = 'model = "new-model"\n'
    result = replace_table_section(source, "profiles.qwen", body)
    assert "[profiles.qwen]" in result
    assert 'model = "old-model"' not in result
    assert result.index("[profiles.qwen]") < result.index('model = "new-model"')


def test_insert_notify_block_replaces_old():
    """insert_notify_block should replace old notify block with new one."""
    source = (
        "# BEGIN CODEX NOTIFY (generated)\n"
        'notify = ["old-script"]\n'
        "# END CODEX NOTIFY (generated)\n"
        "[tui]\nstatus_line = [\"foo\"]\n"
    )
    new_block = (
        "# BEGIN CODEX NOTIFY (generated)\n"
        'notify = ["new-script"]\n'
        "# END CODEX NOTIFY (generated)\n"
    )
    result = insert_notify_block(source, new_block)
    assert "old-script" not in result
    assert "new-script" in result
    assert "\n(generated)\n" not in result


def test_insert_notify_block_adds_when_missing():
    """insert_notify_block should prepend when no existing block."""
    source = "[tui]\nstatus_line = [\"foo\"]\n"
    new_block = (
        "# BEGIN CODEX NOTIFY (generated)\n"
        'notify = ["new-script"]\n'
        "# END CODEX NOTIFY (generated)\n"
    )
    result = insert_notify_block(source, new_block)
    assert "new-script" in result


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
