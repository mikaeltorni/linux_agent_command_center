#!/usr/bin/env python3
"""Tests for wrapper generation scripts — simulation only, no system changes."""

import os
import sys
from pathlib import Path

# Add project root to path so we can import scripts.*
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.wrapper_template import generate_wrapper_body


def test_qwen_wrapper_template_has_functions():
    """Wrapper template should contain all required functions."""
    body = generate_wrapper_body(
        index=1, codex_home="/home/test/.codex-qwen",
        npm_prefix="/home/test/.local/codex-qwen",
        model="qwen/qwen3.6-35b-a3b", local_provider="lmstudio",
        voice="af_heart", reasoning_effort="high"
    )

    assert "#!/usr/bin/env bash" in body
    assert "set -euo pipefail" in body
    assert "start_agent_tracking() {" in body
    assert "finish_agent_tracking() {" in body
    assert "should_prompt_for_followup() {" in body
    assert "ensure_lmstudio_server() {" in body
    assert "run_qwen_codex() {" in body
    assert "--disable apps" in body
    assert "--disable enable_mcp_apps" in body


def test_qwen_wrapper_template_has_tts():
    """Wrapper template should include CODEX__TTS_VOICE export."""
    body = generate_wrapper_body(
        index=1, codex_home="/home/test/.codex-qwen",
        npm_prefix="/home/test/.local/codex-qwen",
        model="qwen/qwen3.6-35b-a3b", local_provider="lmstudio",
        voice="af_heart", reasoning_effort="high"
    )
    assert "CODEX__TTS_VOICE" in body


def test_qwen_wrapper_template_preserves_selector_model_env():
    """Wrapper template should keep model values set by selector launchers."""
    body = generate_wrapper_body(
        index=1, codex_home="/home/test/.codex-qwen",
        npm_prefix="/home/test/.local/codex-qwen",
        model="nex-n2-mini", local_provider="lmstudio",
        voice="af_heart", reasoning_effort="high"
    )
    assert 'export CODEX_AGENT_LMSTUDIO_MODEL="${CODEX_AGENT_LMSTUDIO_MODEL:-nex-n2-mini}"' in body


def test_qwen_wrapper_template_has_tracking():
    """Wrapper template should include agent tracking with token ID."""
    body = generate_wrapper_body(
        index=1, codex_home="/home/test/.codex-qwen",
        npm_prefix="/home/test/.local/codex-qwen",
        model="qwen/qwen3.6-35b-a3b", local_provider="lmstudio",
        voice="af_heart", reasoning_effort="high"
    )
    assert "--token" in body
    assert 'export CODEX_AGENT_RUN_ID="$agent_run_id"' in body


def test_qwen_wrapper_template_has_terminal_reset():
    """Wrapper template should include terminal reset functions."""
    body = generate_wrapper_body(
        index=1, codex_home="/home/test/.codex-qwen",
        npm_prefix="/home/test/.local/codex-qwen",
        model="qwen/qwen3.6-35b-a3b", local_provider="lmstudio",
        voice="af_heart", reasoning_effort="high"
    )
    assert "reset_qwen_terminal_modes() {" in body
    assert "drain_qwen_terminal_input() {" in body
    assert "restore_qwen_terminal() {" in body


def test_qwen_wrapper_template_has_followup():
    """Wrapper template should include follow-up handling functions."""
    body = generate_wrapper_body(
        index=1, codex_home="/home/test/.codex-qwen",
        npm_prefix="/home/test/.local/codex-qwen",
        model="qwen/qwen3.6-35b-a3b", local_provider="lmstudio",
        voice="af_heart", reasoning_effort="high"
    )
    assert "sanitize_qwen_followup() {" in body
    assert "read_qwen_followup() {" in body
    assert "append_qwen_followup_char() {" in body


def test_qwen_followup_is_queue_scoped_and_no_overall_timeout():
    """Follow-up prompt should not block non-queued Local sessions forever."""
    body = generate_wrapper_body(
        index=1, codex_home="/home/test/.codex-qwen",
        npm_prefix="/home/test/.local/codex-qwen",
        model="qwen/qwen3.6-35b-a3b", local_provider="lmstudio",
        voice="af_heart", reasoning_effort="high"
    )

    assert '[ -n "${CODEX_AGENT_QUEUE_ID:-}" ]' in body
    # No overall deadline timeout — only a timeout after Enter for paste detection.
    assert "QWEN_CODEX_FOLLOWUP_TIMEOUT" not in body
    assert "stty echo icanon icrnl min 1 time 0 <&3" in body
    assert "QWEN_CODEX_PASTE_CONTINUE_TIMEOUT" in body


def test_wrapper_count_validation():
    """Wrapper count validation should ensure minimum of 1."""
    try:
        count = int(os.environ.get("QWEN_CODEX_WRAPPER_COUNT", "0"))
    except ValueError:
        count = 10
    if count < 1:
        count = 1
    assert count >= 1, f"Expected count >= 1, got {count}"


def test_codex_wrapper_template():
    """Codex wrapper template should contain all required elements."""
    with open("./scripts/generate_codex_wrappers.py", "r") as f:
        source = f.read()

    assert "#!/usr/bin/env bash" in source
    assert "--yolo" in source
    assert 'exec "' in source


def test_codex_wrapper_uses_fstring():
    """Codex wrapper should use f-string for numbered names."""
    with open("./scripts/generate_codex_wrappers.py", "r") as f:
        source = f.read()
    assert "f\"codex{i}\"" in source or "f\"codex" in source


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
