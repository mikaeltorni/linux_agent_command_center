"""Claude Code finishes must publish the completion that flashes its taskbar tile."""
from datetime import datetime, timedelta, timezone

import pytest

from agent_phase_resolve import pane_completed_footer, pane_turn_in_progress
from agent_status_publisher import build_agent_status_entries
from agent_work_history import WorkHistory

NOW = datetime(2026, 12, 21, 23, 0, tzinfo=timezone.utc)
RULE = "─" * 40
PROMPT = (
    f"\n{RULE}\n❯\u00a0\n{RULE}\n  Opus 5.6 · high | 61.2k/1.0M (15%) | +0/-0 | $1.70\n"
    "  ⏵⏵ bypass permissions on (shift+tab to cycle)\n"
)
WORKING = "● Composing… (48s · ↓ 1.0k tokens)\n" + PROMPT
FINISHED = "✻ Cooked for 3m 56s · done 1:37 AM\n" + PROMPT


@pytest.fixture
def sample(tmp_path):
    """Return a sampler that publishes one Claude row per captured pane.

    Parameters: tmp_path - isolated tracker directory.
    Returns: callable accepting elapsed seconds and pane text.
    """
    print(f"tmp_path={tmp_path}")
    state = {"agents": {"run": {
        "token": "run", "kind": "claude", "feature_key": "flash",
        "active_turn": False, "active_started_at": "",
    }}}
    registry = [{"id": "session", "kind": "claude", "tmux_name": "acc-claude-flash",
                 "launch_env": {"ACC_FEATURE_KEY": "flash"}}]
    history = WorkHistory(path=tmp_path / "work_history.json")
    activity = {}

    def publish(seconds, pane):
        """Publish one poll through the public entry builder.

        Parameters: seconds - elapsed fixture seconds; pane - captured terminal text.
        Returns: published status entry.
        """
        print(f"seconds={seconds} pane={pane}")
        entry = build_agent_status_entries(
            state, registry, now=NOW + timedelta(seconds=seconds),
            capture_pane=lambda _: pane, tmux_has_session=lambda _: True,
            work_history=history, activity_state=activity,
            tmux_session_starts=lambda: {},
        )[0]
        print(entry)
        return entry

    print(publish)
    return publish


def test_claude_finish_after_spinner_publishes_one_completion(sample):
    """A finish keeps one stamp across redraws until the next run starts.

    Parameters: sample - Claude row sampler.
    Returns: None.
    """
    print(f"sample={sample}")
    assert sample(0, WORKING).ready_completed_at is None
    done = sample(4, FINISHED)
    assert (done.phase, done.ready_completed_at) == ("DONE", NOW + timedelta(seconds=4))
    assert sample(40, FINISHED).ready_completed_at == done.ready_completed_at
    assert sample(44, PROMPT).ready_completed_at == done.ready_completed_at
    running = sample(48, WORKING)
    assert (running.phase, running.ready_completed_at) == ("RUNNING", None)
    again = sample(60, FINISHED.replace("3m 56s", "12s"))
    assert again.ready_completed_at == NOW + timedelta(seconds=60)
    print(None)


def test_claude_restored_or_quiet_pane_does_not_flash(sample):
    """Neither an old finish line nor a quiet prompt counts without a seen run.

    Parameters: sample - Claude row sampler.
    Returns: None.
    """
    print(f"sample={sample}")
    for seconds, pane in ((0, FINISHED), (30, PROMPT), (90, FINISHED)):
        assert sample(seconds, pane).ready_completed_at is None, pane
    print(None)


def test_claude_quiet_prompt_after_spinner_does_not_flash(sample):
    """A run that vanishes without a finish line, such as an interrupt, stays silent.

    Parameters: sample - Claude row sampler.
    Returns: None.
    """
    print(f"sample={sample}")
    sample(0, WORKING)
    assert sample(120, PROMPT).ready_completed_at is None
    print(None)


@pytest.mark.parametrize("line", [
    "✻ Cooked for 3m 56s · done 1:37 AM",
    "✻ Sautéed for 18m 15s · done 1:38 AM",
    "✻ Churned for 1h 2m 3s",
    "* Churned for 41s · done 11:39 PM",
])
def test_claude_finish_line_is_recognised(line):
    """Every observed Claude finish shape ends the turn.

    Parameters: line - finish line as Claude paints it.
    Returns: None.
    """
    print(f"line={line}")
    assert pane_completed_footer(line + "\n" + PROMPT) == line
    assert pane_turn_in_progress(line + "\n" + PROMPT) is False
    print(None)


@pytest.mark.parametrize("line", [
    "* Waited for 5s before retrying the request",
    "● Slept for 5s",
    "Cooked for 3m 56s · done 1:37 AM",
    "✻ Cooked for a while",
    "✻ Cooking… (3m 56s · ↓ 1.0k tokens)",
])
def test_claude_prose_and_spinners_are_not_finishes(line):
    """Transcript prose and live spinners never read as a finish.

    Parameters: line - text that only resembles a finish line.
    Returns: None.
    """
    print(f"line={line}")
    assert pane_completed_footer(line + "\n" + PROMPT) == ""
    print(None)
