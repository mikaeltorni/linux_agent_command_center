"""Claude sessions waiting for background agents must stay RUNNING."""

from datetime import datetime, timedelta, timezone

import pytest

from agent_phase_resolve import pane_completed_footer, pane_turn_in_progress
from agent_status_publisher import build_agent_status_entries
from agent_work_history import WorkHistory

NOW = datetime(2026, 12, 23, 1, 0, tzinfo=timezone.utc)
RULE = "─" * 80
FINISHED = "✻ Cooked for 3m 56s · done 1:37 AM"


def claude_pane(marker: str, agents: int, draft: str = "") -> str:
    """Build a Claude screen with its background-agent list below the composer.

    Parameters: marker - turn status line; agents - listed agents; draft - composer text.
    Returns: captured terminal text.
    """
    print(f"marker={marker} agents={agents} draft={draft}")
    rows = "".join(f"  ◯ general-purpose  Running task {index}\n" for index in range(agents))
    listing = f"\n  ● main\n{rows}" if agents else ""
    result = (
        f"  Four repos are merged.\n\n{marker}\n\n{RULE}\n❯\u00a0{draft}\n{RULE}\n"
        "  Opus 5.6 · low | 89.4k/1.0M (22%) | +0/-0 | $52.43\n"
        f"  ⏵⏵ bypass permissions on · 9 background tasks · ↓ to manage\n{listing}"
    )
    print(result)
    return result


def waiting(count: int) -> str:
    """Return Claude's wait line for a number of background agents.

    Parameters: count - agents still running.
    Returns: the status line Claude paints.
    """
    print(f"count={count}")
    result = f"✻ Waiting for {count} background agent{'' if count == 1 else 's'} to finish"
    print(result)
    return result


@pytest.mark.parametrize("agents", [1, 5, 6, 12, 40])
def test_background_agent_wait_is_in_progress(agents):
    """Recognize the wait however many agents are listed under the composer.

    Parameters: agents - number of running agents.
    Returns: None.
    """
    print(f"agents={agents}")
    pane = claude_pane(waiting(agents), agents)
    assert pane_turn_in_progress(pane) is True
    assert pane_completed_footer(pane) == ""
    print(None)


@pytest.mark.parametrize(
    "pane",
    [
        claude_pane(f"{waiting(5)}\n\n{FINISHED}", 0),
        claude_pane(f"{waiting(5)}\n\n{FINISHED}", 12),
        claude_pane("● It printed: Waiting for 5 background agents to finish", 0),
        claude_pane(waiting(5) + "\nolder transcript" * 20, 5),
    ],
    ids=["finished", "finished-with-list", "prose", "old-history"],
)
def test_other_text_is_not_a_background_agent_wait(pane):
    """Keep finished turns, quoted prose and old history from reading as running.

    Parameters: pane - captured terminal text.
    Returns: None.
    """
    print(f"pane={pane}")
    assert pane_turn_in_progress(pane) is False
    print(None)


@pytest.mark.parametrize("glyph", ["◯", "○"])
@pytest.mark.parametrize("overflow", [[], ["  ↓ 11 more"], ["  ↑ 3 more", "  ↓ 8 more"]])
@pytest.mark.parametrize(("marker", "running"), [
    ("✻ Waiting for 16 background agents to finish", True),
    ("✽ Booping… (1m 6s · ↓ 3.6k tokens · thought for 1s)", True),
    (FINISHED, False),
])
def test_shortened_agent_list_keeps_the_turn_status_visible(glyph, overflow, marker, running):
    """Read the status line above a long draft and a list Claude cut short.

    Parameters: glyph - hollow circle before each agent; overflow - rows counting hidden agents; marker - turn status line; running - whether work continues.
    Returns: None.
    """
    print(f"glyph={glyph} overflow={overflow} marker={marker} running={running}")
    rows = [f"  {glyph} general-purpose  Task {index}  6m 18s · ↓ 52.2k tokens" for index in range(5)]
    draft = "\n".join(f"draft line {index}" for index in range(5))
    listing = "\n".join(["  ● main", *overflow[:-1], *rows, *overflow[-1:]])
    pane = f"{claude_pane(marker, 0, draft)}\n\n{listing}\n"
    assert pane_turn_in_progress(pane) is running
    assert bool(pane_completed_footer(pane)) is not running
    print(None)


@pytest.mark.parametrize("draft", ["", "keep going until all repos are merged"])
@pytest.mark.parametrize("ended_ago", [2, 600])
def test_stop_hook_does_not_finish_a_background_agent_wait(tmp_path, ended_ago, draft):
    """Publish RUNNING after the Stop hook, then DONE once Claude paints its finish.

    Parameters: tmp_path - isolated tracker directory; ended_ago - seconds since the
        Stop hook; draft - composer text.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} ended_ago={ended_ago} draft={draft}")
    ended = NOW - timedelta(seconds=ended_ago)
    state = {"agents": {"run": {
        "token": "run", "kind": "claude", "feature_key": "wait", "active_turn": False,
        "active_started_at": (ended - timedelta(minutes=5)).isoformat(),
        "active_completed_at": ended.isoformat(),
    }}}
    registry = [{"id": "session", "kind": "claude", "tmux_name": "acc-claude-wait",
                 "launch_env": {"ACC_FEATURE_KEY": "wait"}}]
    history = WorkHistory(path=tmp_path / "work_history.json")
    activity = {}

    def publish(seconds, pane):
        """Run one poll through the public entry builder.

        Parameters: seconds - time after NOW; pane - captured terminal text.
        Returns: published status entry.
        """
        print(f"seconds={seconds} pane={pane}")
        entry = build_agent_status_entries(
            state, registry, now=NOW + timedelta(seconds=seconds),
            capture_pane=lambda _: pane, tmux_has_session=lambda _: True,
            work_history=history, activity_state=activity, tmux_session_starts=lambda: {},
        )[0]
        print(entry)
        return entry

    for seconds in (0, 4, 400):
        entry = publish(seconds, claude_pane(waiting(5), 5, draft))
        assert (entry.phase, entry.phase_reason) == ("RUNNING", "in-flight-footer")
    finished = publish(404, claude_pane(FINISHED, 0))
    assert finished.phase == "DONE"
    print(None)


def test_visible_draft_does_not_end_a_background_agent_wait():
    """Keep RUNNING when the draft is visible because no agent list is shown.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    pane = f"{waiting(2)}\n{RULE}\n❯\u00a0keep going\n{RULE}\n  ⏵⏵ bypass permissions on"
    ended = NOW - timedelta(seconds=30)
    state = {"agents": {"run": {
        "token": "run", "kind": "claude", "feature_key": "wait", "active_turn": False,
        "active_started_at": (ended - timedelta(minutes=5)).isoformat(),
        "active_completed_at": ended.isoformat(),
    }}}
    registry = [{"id": "session", "kind": "claude", "tmux_name": "acc-claude-wait",
                 "launch_env": {"ACC_FEATURE_KEY": "wait"}}]
    entry = build_agent_status_entries(
        state, registry, now=NOW, capture_pane=lambda _: pane, tmux_has_session=lambda _: True,
        work_history=WorkHistory(), activity_state={},
        tmux_session_starts=lambda: {},
    )[0]
    assert (entry.phase, entry.phase_reason) == ("RUNNING", "in-flight-footer")
    print(None)
