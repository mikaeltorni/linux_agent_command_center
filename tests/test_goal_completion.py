#!/usr/bin/env python3
"""Tests for goal_completion — the Local/Qwen goal-achieved detection workaround.

These cover the END-hook vs INTERRUPTION-hook differentiation, the conservative
textual fallback used when the marker cannot separate the two, and the prompt
text injected to teach the model the marker discipline.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import goal_completion as gc


# --- Marker (END hook) detection -------------------------------------------

def test_marker_detected_on_final_line():
    """A trailing marker line is the END hook -> achieved."""
    text = "Did the work.\nVerified everything.\n[[GOAL_ACHIEVED]]"
    assert gc.message_has_goal_marker(text) is True


def test_marker_detected_through_markdown_emphasis():
    """Markdown/backtick wrapping around the marker still counts as the hook."""
    assert gc.message_has_goal_marker("done\n**[[GOAL_ACHIEVED]]**") is True
    assert gc.message_has_goal_marker("done\n`goal_achieved`") is True


def test_marker_detected_at_end_of_short_final_answer():
    """Tiny Local answers sometimes put the END hook on the same final line."""
    assert gc.message_has_goal_marker("Hi! [[GOAL_ACHIEVED]]") is True


def test_marker_quoted_in_prose_is_not_the_hook():
    """Quoting the instruction mid-message must not be mistaken for the hook."""
    text = (
        "When I finish I will end with [[GOAL_ACHIEVED]] on its own line.\n"
        "First let me start by editing the file.\n"
        "Now running the tests.\nStill working on the rest of it."
    )
    assert gc.message_has_goal_marker(text) is False
    assert gc.message_has_goal_marker("When done, end with [[GOAL_ACHIEVED]]") is False


def test_marker_absent():
    """No marker anywhere -> not the END hook."""
    assert gc.message_has_goal_marker("partial progress, more to do") is False
    assert gc.message_has_goal_marker("") is False
    assert gc.message_has_goal_marker(None) is False


def test_strip_goal_marker_removes_only_marker_lines():
    """Stripping the hook leaves the rest of the message intact."""
    text = "Summary line.\nDetails here.\n[[GOAL_ACHIEVED]]"
    assert gc.strip_goal_marker(text) == "Summary line.\nDetails here."


# --- Heuristic fallback -----------------------------------------------------

def test_looks_complete_on_strong_completion_phrasing():
    """Clear completion phrasing reads as complete."""
    assert gc.looks_complete("All tests pass. Goal completed in 3 minutes.") is True
    assert gc.looks_complete("Implemented and deployed. Everything is working.") is True


def test_inprogress_phrasing_overrides_completion():
    """An in-progress narration is never treated as complete."""
    assert gc.looks_complete("Task complete for step one. Next, I'll wire the UI.") is False
    assert gc.looks_complete("Done with the parser; still need to add tests.") is False


def test_looks_complete_is_conservative():
    """Neutral progress text is not assumed complete."""
    assert gc.looks_complete("Edited three files and ran the linter.") is False
    assert gc.looks_complete("") is False


# --- Top-level classification ----------------------------------------------

def test_classify_marker_is_achieved():
    """The END hook yields the achieved decision."""
    assert gc.classify_turn_end("work done\n[[GOAL_ACHIEVED]]") == gc.DECISION_ACHIEVED


def test_classify_no_marker_unfinished_continues():
    """An interruption (no hook, unfinished text) requests continuation."""
    assert gc.classify_turn_end("I edited the file. Next I will run tests.") == gc.DECISION_CONTINUE


def test_classify_empty_message_continues():
    """A turn that produced nothing is an interruption."""
    assert gc.classify_turn_end("") == gc.DECISION_CONTINUE
    assert gc.classify_turn_end(None) == gc.DECISION_CONTINUE


def test_classify_heuristic_fallback_when_no_marker():
    """Without the hook, strong completion phrasing falls back to achieved."""
    assert gc.classify_turn_end("All done. Goal completed and verified.") == gc.DECISION_ACHIEVED


def test_classify_heuristic_can_be_disabled():
    """With the heuristic off, only the explicit hook yields achieved."""
    assert (
        gc.classify_turn_end("Goal completed and verified.", allow_heuristic=False)
        == gc.DECISION_CONTINUE
    )


def test_classify_goal_inactive_always_achieved():
    """When goal mode is off, every turn is treated as achieved."""
    assert gc.classify_turn_end("still going", goal_active=False) == gc.DECISION_ACHIEVED
    assert gc.classify_turn_end("", goal_active=False) == gc.DECISION_ACHIEVED


# --- Injected text ----------------------------------------------------------

def test_instruction_block_mentions_marker():
    """The injected instruction teaches the exact END-hook marker."""
    block = gc.goal_instruction_block()
    assert gc.GOAL_ACHIEVED_MARKER in block
    assert "Goal mode" in block


def test_continuation_prompt_restates_marker():
    """The continuation prompt restates the marker discipline."""
    prompt = gc.continuation_prompt()
    assert gc.GOAL_ACHIEVED_MARKER in prompt
    assert "stopped before" in prompt.lower()
