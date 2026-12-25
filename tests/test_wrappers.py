"""Tests that every generated agent launcher guards nested launches."""

from pathlib import Path

# --- Nested-launch identity leak regression -------------------------------
#
# ACC_RUN_ID is exported *only* by an agent wrapper.  If a wrapper
# starts with one already in its environment it was spawned from inside a
# live agent session (an agent shelling out to `codex`, a build script, a
# test run...).  Before the guard, that child registered itself with the
# tracker using the parent's inherited ACC_LABEL / _MODEL_NAME /
# _PROJECT_NAME and fired a "done" announcement on its own exit a few
# hundred milliseconds later — so TTS repeatedly said things like
# "OpenRouter stealth model, Agent command center, done" while the real
# agent was still working.

GUARD_CONDITION = 'if [ -n "${ACC_RUN_ID:-}" ]; then'
GUARD_EFFECT = "export ACC_SKIP_TRACKER=1 ATTS_SUPPRESS_ANNOUNCEMENTS=1"
RUN_ID_EXPORT = 'export ACC_RUN_ID="$agent_run_id"'

WRAPPER_LIBS = (
    "lib/codex_wrapper.sh",
    "lib/grok_wrapper.sh",
    "lib/qwen_codex.sh",
    "lib/nvidia_codex.sh",
    "lib/openrouter_codex.sh",
)


def _repo_root():
    """Find the repository root.

    Parameters: none.
    Returns: Path to the project root.
    """
    print("parameters=none")
    root = Path(__file__).resolve().parent.parent
    print(root)
    return root


def test_all_wrapper_libs_guard_nested_launches():
    """Every wrapper-emitting lib must inherit the nested-launch guard.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    root = _repo_root()
    for rel in WRAPPER_LIBS:
        text = (root / rel).read_text(encoding="utf-8")
        # Heredoc bodies escape '$' as '\$'.
        guard = GUARD_CONDITION.replace("$", "\\$")
        export = RUN_ID_EXPORT.replace("$", "\\$")
        assert guard in text, f"{rel} is missing the nested-launch guard"
        assert GUARD_EFFECT in text, f"{rel} is missing the skip-tracker effect"
        assert text.index(guard) < text.index(export), (
            f"{rel} guards after overwriting ACC_RUN_ID"
        )
    print(None)
