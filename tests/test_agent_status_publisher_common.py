"""Shared helpers, fixtures, and constants for the test_agent_status_publisher test modules.

Split out of tests/test_agent_status_publisher.py, which remains a thin facade re-exporting
these names alongside the per-area test modules.
"""

from __future__ import annotations
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock
import pytest
import agent_status_publisher as publisher
from agent_phase_resolve import PHASE_ATTN, PHASE_DONE, PHASE_DRAFT, PHASE_INTERRUPTED, PHASE_RUNNING, PHASE_STOPPED, codex_footer_elapsed_seconds, live_text_box_draft_text, live_text_box_has_draft, live_text_box_present, pane_has_active_goal, pane_turn_completed, pane_turn_in_progress
from agent_activity_age import GOAL_TIMER_RGB, RUN_TIMER_RGB, activity_ages_for_entries
from agent_status_publisher import AgentStatusEntry, apply_outlines_from_entries, activity_content_lines, build_agent_status_entries, build_status_snapshot, is_agent_write_change, log_phase_transitions, pane_write_fingerprint, publish_agent_status_tick, publisher_runtime_metadata, read_status_snapshot, snapshot_path, update_pane_activity, write_status_snapshot
from stale_pane_monitor import INTERRUPTED_RUN_PHASE, STOPPED_RUN_PHASE

@pytest.fixture(autouse=True)
def _isolate_rate_limit_poller(monkeypatch):
    """Keep status tests independent of whichever account is blocked live."""
    monkeypatch.setattr(publisher, "read_rate_limit_status", lambda: {})


def _now() -> datetime:
    return datetime(2026, 7, 23, 12, 0, 0, tzinfo=timezone.utc)


def _realistic_sticky_prompt_scroll_pair() -> tuple[str, str]:
    """Ordinary in-app scroll: fixed empty prompt, different body near the box.

    Sticky-prompt TUIs keep ``│ >`` at the bottom while history above it is
    replaced. The line(s) immediately above the box change — unlike fixtures that
    artificially freeze a shared live tail.
    """
    at_bottom = (
        "• Earlier turn summary about the scheduler design\n"
        "• Follow-up with the concrete file list\n"
        "• Latest agent reply near the bottom of the thread\n"
        "│ > \n"
    )
    scrolled_up = (
        "• Ancient scrollback from the start of the session\n"
        "• Mid-thread tool result the user scrolled back to\n"
        "• Earlier turn summary about the scheduler design\n"
        "│ > \n"
    )
    return at_bottom, scrolled_up


def _grok_pane(draft: str = "", *, placeholder: bool = False) -> str:
    """Build a realistic Grok pane capture around its live input box.

    Grok closes the input box with a *labelled* bottom border that carries the
    model/approval status inline (``╰─── Grok 4.5 (high) · always-approve ─╯``)
    rather than a bare rule, which is the shape that regressed draft detection.

    Args:
        draft: Body to place after the prompt glyph; empty means an idle box.
        placeholder: Render Grok's empty-box placeholder instead of a draft.

    Returns:
        Pane text with history, the input box, and the trailing hint bar.
    """
    body = "Build anything" if placeholder else draft
    return (
        "     ◆ session_start  [hooks: 2]\n"
        "     ◆ stop  [hooks: 1]\n"
        "\n"
        "  ╭────────────────────────────────────────────────────────╮\n"
        f"  │ ❯ {body}".rstrip() + "                                  │\n"
        "  ╰──────────────────────── Grok 4.5 (high) · always-approve ─╯\n"
        "\n"
        "  Shift+Tab:mode  │  Ctrl+x:shortcuts\n"
    )


def _claude_pane(body: str = "") -> str:
    """Build a realistic Claude Code pane capture around its live input box.

    Args:
        body: Text rendered after the prompt glyph — either a typed draft or
            one of Claude's grey empty-box hints.

    Returns:
        Pane text with history, the input box, and the trailing shortcut bar.
    """
    rule = "─" * 141
    return (
        "  ⎿  Tip: Use Plan Mode to prepare for a complex request before making"
        " changes. Press shift+tab twice to enable.\n"
        "\n"
        f"{rule}\n"
        f"❯ {body}".rstrip() + "\n"
        f"{rule}\n"
        "  Opus 5 (1M context) · high | 68.2k/1.0M (7%) | +181/-14 | $8.53\n"
        "  ⏵⏵ bypass permissions on (shift+tab to cycle) · ← for agents\n"
    )


def _claude_working_pane(spinner_line: str, draft: str = "") -> str:
    """Build a Claude Code pane whose footer carries a spinner line.

    Args:
        spinner_line: Footer line to render under the transcript.
        draft: Optional body typed into the input box.

    Returns:
        Pane text with transcript, spinner footer, input box, and status bar.
    """
    return (
        "● Let me do a fast triage so my recommendation is actually informed.\n"
        "\n"
        "● Running 2 shell commands…\n"
        "  ⎿  $ cd /home/mk/projects/phrase_automation && git log --oneline\n"
        "\n"
        f"{spinner_line}\n"
        "\n"
        "─────────────────────────────────────────────────────────\n"
        f"❯ {draft}".rstrip() + "\n"
        "─────────────────────────────────────────────────────────\n"
        "  Opus 5 (1M context) · medium | 102.4k/1.0M (10%) | $37.78\n"
        "  ⏵⏵ bypass permissions on (shift+tab to cycle) · ← for agents\n"
    )


def _codex_working_pane(footer: str, body: str = "") -> str:
    """Build a Codex-family pane with a footer line and input box body.

    Args:
        footer: Footer line rendered above the input box.
        body: Body rendered after the input box's ``›`` glyph.

    Returns:
        Pane text shaped like a live Codex session capture.
    """
    return (
        "\n"
        "─────────────────────────────────────────────────────────\n"
        "\n"
        "• The endpoint is still actively rate-limited: a direct read now\n"
        "  returns HTTP 429 with Retry-After: 303 seconds.\n"
        "\n"
        f"{footer}\n"
        "\n"
        "\n"
        f"› {body}".rstrip() + "\n"
        "\n"
        "  gpt-6-astra high · Context 28% left · +54 -7 · 1.02M used\n"
    )


def _grok_working_pane(footer: str, draft: str = "") -> str:
    """Build a Grok CLI pane with a footer line and input box body.

    Grok renders its own TUI: the transcript quotes the verb without a spinner
    (``┃  ◆ Thinking…``), the live footer carries the braille spinner and the
    turn's elapsed counter, and the input box closes with the model written into
    its bottom border.

    Args:
        footer: Footer line rendered between the transcript and the input box.
        draft: Text typed after the input box's ``❯`` glyph.

    Returns:
        Pane text shaped like a live Grok session capture.
    """
    return (
        "      Load at 02:40 is not overloaded (73% idle). Next I’ll inspect the\n"
        "      input capture and the audit flood.                        2:46 AM\n"
        "\n"
        "      ◆ Run Capture present-tense lag snapshot: units, ps, top  [hooks: 1]\n"
        "\n"
        "   ┃  ◆ Thinking…\n"
        "   ┃\n"
        "   ┃  The logs paint a clear picture: the lag lines up with the detach.\n"
        "\n"
        f"{footer}\n"
        "\n"
        "   ╭────────────────────────────────────────────────────────────────╮\n"
        f"   │ ❯ {draft}".rstrip() + "                                    │\n"
        "   ╰──────────────────── Grok 4.6 (high) · always-approve ─╯\n"
        "\n"
        "   Shift+Tab:mode  │  Ctrl+c:cancel  │  Ctrl+x:shortcuts\n"
    )


def _codex_registry_row() -> dict:
    """Return one live codex registry row linked to note ``n1``."""
    return {
        "id": "s1",
        "kind": "codex",
        "tmux_name": "acc-codex-s1",
        "launch_env": {
            "ACC_FEATURE_KEY": "fk",
            "KBW_IN_PROGRESS_NOTE_ID": "n1",
        },
    }


def save_work(path: Path, name: str, since: datetime | None, last: datetime) -> None:
    """Write the work times that an earlier monitor left for one terminal.

    Parameters: path - history file; name - terminal; since - start of its open run; last - last work.
    Returns: None.
    """
    print(f"path={path} name={name} since={since} last={last}")
    path.parent.mkdir(parents=True, exist_ok=True)
    row = {"working_since": since.isoformat() if since else "", "last_worked_at": last.isoformat()}
    path.write_text(json.dumps({"sessions": {name: row}}))
    print(None)


def saved_work(path: Path, name: str) -> dict:
    """Read one terminal's saved work times.

    Parameters: path - history file; name - terminal.
    Returns: its row with ISO texts.
    """
    print(f"path={path} name={name}")
    result = json.loads(path.read_text())["sessions"][name]
    print(result)
    return result


def _restore_history(tmp_path: Path, worked: datetime) -> Path:
    """Save a history in which the test terminal last worked at one time.

    Parameters: tmp_path - tracker state directory; worked - last work.
    Returns: the history file.
    """
    print(f"tmp_path={tmp_path} worked={worked}")
    result = tmp_path / "agent_work_history.json"
    save_work(result, "acc-codex-s1", None, worked)
    print(result)
    return result


VIBE_PICKER = (
    "■ Asking 2 questions\n\n"
    "⠋⠁ User input required… (39m25s Esc/Ctrl+C to interrupt)\n"
    "┌──────────────────────────────────────────────┐\n"
    "│ Which interface would you prefer?            │\n"
    "│ Enter select  Esc cancel                     │\n"
    "└──────────────────────────────────────────────┘\n"
)


ANTIGRAVITY_PICKER = (
    "Question\n──────────\nQuestion 1/1: Which name should be used when the key is\n"
    "not configured?\n\n> 1. (Recommended) Task\n  2. Project\n  3. Prompt\n  4. Agent\n  5. Write-in...\n\n"
    "  ↑/↓ Navigate · enter Select · esc Skip\nesc to cancel           accept-edits · Gemini Neon · medium\n"
)


def assert_question_speech(spawn, pane_lookup, name, project):
    """Check both clarification calls and their exact workspace context.

    Parameters: spawn - speech mock; pane_lookup - tmux mock; name - asking session; project - expected path.
    Returns: None.
    """
    print(f"spawn={spawn} pane_lookup={pane_lookup} name={name} project={project}")
    assert [call.args[0] for call in pane_lookup.call_args_list] == [
        ["tmux", "display-message", "-p", "-t", f"={name}:", "#{pane_id}"],
    ] * 2
    for call, pane in zip(spawn.call_args_list, ("%37", "")):
        assert call.kwargs["env"].get("TMUX_PANE", "") == pane
        assert call.kwargs["env"].get("TMUX")
        assert "WINDOWID" not in call.kwargs["env"]
        command = call.args[0]
        assert Path(command[0]).name == "agent-tts"
        assert command[1] == "clarify"
        assert command[command.index("--voice") + 1] == "test-voice"
        assert command[command.index("--project-name") + 1] == "Sample"
        assert command[command.index("--project-path") + 1] == project
    print(None)


def _antigravity_pools_quota(base_epoch: float) -> dict:
    """Build poller quota with budget in the generic 5h window but not Claude/GPT.

    Parameters: base_epoch - epoch seconds the reset deadlines are counted from.
    Returns: quota document whose "Claude/GPT 5h" pool is exhausted while the
        generic "5h" window still has budget.
    """
    print(f"base_epoch={base_epoch}")
    result = {"clis": {"antigravity": {"enabled": True, "windows": [
        {"label": "5h", "used_percent": 73.0, "resets_at": base_epoch + 10_000},
        {"label": "week", "used_percent": 20.0, "resets_at": base_epoch + 500_000},
        {"label": "Claude/GPT 5h", "used_percent": 100.0, "resets_at": int(base_epoch) + 12_000},
        {"label": "Claude/GPT week", "used_percent": 50.0, "resets_at": base_epoch + 600_000},
    ]}}}
    print(result)
    return result
