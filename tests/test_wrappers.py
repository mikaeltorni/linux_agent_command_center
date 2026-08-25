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
        model="qwen3.8-27b", local_provider="lmstudio",
        voice="af_heart", reasoning_effort="high"
    )
    assert 'export CODEX_AGENT_LMSTUDIO_MODEL="${CODEX_AGENT_LMSTUDIO_MODEL:-qwen3.8-27b}"' in body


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


# --- Nested-launch identity leak regression -------------------------------
#
# CODEX_AGENT_RUN_ID is exported *only* by an agent wrapper.  If a wrapper
# starts with one already in its environment it was spawned from inside a
# live agent session (an agent shelling out to `codex`, a build script, a
# test run...).  Before the guard, that child registered itself with the
# tracker using the parent's inherited CODEX_AGENT_LABEL / _MODEL_NAME /
# _PROJECT_NAME and fired a "done" announcement on its own exit a few
# hundred milliseconds later — so TTS repeatedly said things like
# "OpenRouter stealth model, Agent command center, done" while the real
# agent was still working.

GUARD_CONDITION = 'if [ -n "${CODEX_AGENT_RUN_ID:-}" ]; then'
GUARD_EFFECT = "export CODEX_AGENT_SKIP_TRACKER=1 ATTS_SUPPRESS_ANNOUNCEMENTS=1"
RUN_ID_EXPORT = 'export CODEX_AGENT_RUN_ID="$agent_run_id"'

WRAPPER_LIBS = (
    "lib/codex_wrapper.sh",
    "lib/grok_wrapper.sh",
    "lib/qwen_codex.sh",
    "lib/nvidia_codex.sh",
    "lib/openrouter_codex.sh",
)


def _repo_root():
    """Return the repository root directory.

    Returns:
        Path to the project root.
    """
    return Path(__file__).resolve().parent.parent


def test_qwen_wrapper_template_guards_nested_launches():
    """Generated qwen wrapper must skip tracking when nested in an agent."""
    body = generate_wrapper_body(
        index=1, codex_home="/home/test/.codex-qwen",
        npm_prefix="/home/test/.local/codex-qwen",
        model="qwen/qwen3.6-35b-a3b", local_provider="lmstudio",
        voice="af_heart", reasoning_effort="high"
    )

    assert GUARD_CONDITION in body
    assert GUARD_EFFECT in body
    # The guard has to run before we overwrite the inherited run id.
    assert body.index(GUARD_CONDITION) < body.index(RUN_ID_EXPORT)
    # ...and start_agent_tracking must actually honour the skip flag.
    assert '[ "${CODEX_AGENT_SKIP_TRACKER:-0}" != 1 ]' in body


def test_all_wrapper_libs_guard_nested_launches():
    """Every wrapper-emitting lib must inherit the nested-launch guard."""
    root = _repo_root()
    for rel in WRAPPER_LIBS:
        text = (root / rel).read_text(encoding="utf-8")
        # Heredoc bodies escape '$' as '\$'.
        guard = GUARD_CONDITION.replace("$", "\\$")
        export = RUN_ID_EXPORT.replace("$", "\\$")
        assert guard in text, f"{rel} is missing the nested-launch guard"
        assert GUARD_EFFECT in text, f"{rel} is missing the skip-tracker effect"
        assert text.index(guard) < text.index(export), (
            f"{rel} guards after overwriting CODEX_AGENT_RUN_ID"
        )
