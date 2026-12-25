"""Repeated status updates must not reread or rewrite what has not changed."""

from contextlib import closing
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import sqlite3
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import acc_logging_utils
import agent_task_estimation
import session_prompt_cache
import session_prompt_history as history
import session_prompt_history_claude_timing as timing

RUNTIME = "12345678-1234-4321-8765-123456789abc"


def prompt_line(text: str) -> str:
    """Build one submitted prompt.

    Parameters: text - prompt.
    Returns: transcript line.
    """
    print(f"text={text}")
    result = json.dumps({"type": "user", "message": {"role": "user", "content": text}}, ensure_ascii=False) + "\n"
    print(result)
    return result


@pytest.fixture
def transcript(tmp_path, monkeypatch) -> Path:
    """Create an empty Claude transcript in a private home.

    Parameters: tmp_path - test directory; monkeypatch - environment isolation.
    Returns: the transcript.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / ".claude"))
    result = tmp_path / ".claude/projects/repo" / f"{RUNTIME}.jsonl"
    result.parent.mkdir(parents=True)
    result.write_text("")
    print(result)
    return result


def prompts() -> list[str]:
    """Read the prompts of the test session.

    Parameters: none.
    Returns: prompt texts.
    """
    print("parameters=none")
    entry = {"id": "a", "kind": "claude", "runtime_session_id": RUNTIME, "project_path": "/repo"}
    result = [text for text, _ in history._recorded_prompts(entry)]
    print(result)
    return result


def test_growing_transcript_is_followed(transcript) -> None:
    """Appended prompts are found, and unfinished or damaged lines are safe.

    Parameters: transcript - empty transcript.
    Returns: None.
    """
    print(f"transcript={transcript}")
    transcript.write_text(prompt_line("one") + "damaged\n" + prompt_line("zwei ü"), encoding="utf-8")
    assert prompts() == ["one", "zwei ü"]
    whole = prompt_line("three")
    with transcript.open("a", encoding="utf-8") as stream:
        stream.write(whole[:20])
        stream.flush()
        assert prompts() == ["one", "zwei ü"]
        stream.write(whole[20:])
        stream.flush()
        assert prompts() == ["one", "zwei ü", "three"]
    print(None)


@pytest.mark.parametrize("text", ["new", "a much longer first prompt than there was before"])
def test_rewritten_transcript_is_read_again(transcript, text) -> None:
    """A file replaced in place does not keep its old prompts.

    Parameters: transcript - empty transcript; text - replacement prompt.
    Returns: None.
    """
    print(f"transcript={transcript} text={text}")
    transcript.write_text(prompt_line("one") + prompt_line("two"))
    assert prompts() == ["one", "two"]
    transcript.write_text(prompt_line(text) + prompt_line("last"))
    assert prompts() == [text, "last"]
    print(None)


def test_callers_cannot_change_remembered_prompts(transcript) -> None:
    """The returned list belongs to its caller.

    Parameters: transcript - empty transcript.
    Returns: None.
    """
    print(f"transcript={transcript}")
    transcript.write_text(prompt_line("one"))
    calls = []
    read = lambda files: calls.append(files) or ["y"]
    session_prompt_cache.unchanged_items("test", [transcript], read).clear()
    assert session_prompt_cache.unchanged_items("test", [transcript], read) == ["y"] and len(calls) == 1
    transcript.write_text(prompt_line("one") * 2)
    assert session_prompt_cache.unchanged_items("test", [transcript], read) == ["y"] and len(calls) == 2
    print(None)


def test_latest_model_follows_the_transcript(transcript) -> None:
    """The remembered model is replaced once a newer reply arrives.

    Parameters: transcript - empty transcript.
    Returns: None.
    """
    print(f"transcript={transcript}")
    row = {"id": "a", "kind": "claude", "runtime_session_id": RUNTIME, "project_path": "/repo"}
    assert timing.claude_live_selectors(row) == ("", "")
    for model in ("claude-opus-5-6", "claude-sonnet-5-6"):
        with transcript.open("a") as stream:
            stream.write(json.dumps({"type": "assistant", "effort": "High",
                                     "message": {"role": "assistant", "model": model}}) + "\n")
        assert timing.claude_live_selectors(row) == (model, "high")
    print(None)


def test_status_update_opens_the_history_once(tmp_path, monkeypatch) -> None:
    """All sessions of an update share one native request, and each is measured.

    Parameters: tmp_path - state directory; monkeypatch - request counter.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    requests = []
    call = agent_task_estimation.acc_native.call
    monkeypatch.setattr(agent_task_estimation.acc_native, "call",
                        lambda *args, **fields: requests.append(args[1]) or call(*args, **fields))
    rows = []
    for number in range(5):
        plan = tmp_path / f"plan{number}.md"
        plan.write_text(f"## Tasks\n| 1 | Write code | in_progress | x |\n"
                        f"## Microsteps\n| 1 | Write code | Work {number} | in_progress | - |\n", encoding="utf-8")
        rows.append({"id": f"id{number}", "tmux_name": f"acc-{number}", "kind": "codex",
                     "launch_env": {"ACC_WORKFLOW_FILE": str(plan)}})
    monkeypatch.setattr(agent_task_estimation, "workflow_source",
                        lambda row: Path(row["launch_env"]["ACC_WORKFLOW_FILE"]))
    snapshot = {"entries": [{"tmux_name": row["tmux_name"], "run_active": True} for row in rows]}
    now = datetime(2026, 12, 1, tzinfo=timezone.utc)
    agent_task_estimation.attach_task_estimates(snapshot, rows, state_dir=tmp_path / "state", now=now)
    assert requests.count("task_time") == 1
    with closing(sqlite3.connect(tmp_path / "state" / "task_time_history.sqlite3")) as database:
        assert database.execute("SELECT count(*) FROM observations").fetchone()[0] == 5
    assert len(snapshot["workflow_estimates"]) == 5
    print(None)


def test_unusable_history_is_an_os_error(tmp_path) -> None:
    """The status publisher only survives errors of the file system.

    Parameters: tmp_path - folder where the database file cannot be opened.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    (tmp_path / "task_time_history.sqlite3").mkdir()
    with pytest.raises(OSError):
        agent_task_estimation.TaskTimeHistory(tmp_path).record_completed("task", seconds=10, units=1)
    print(None)


def test_disabled_call_logging_does_not_render_arguments() -> None:
    """Large arguments are not turned into text that nobody keeps.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")

    class Costly:
        """An argument that must not be rendered."""

        def __repr__(self) -> str:
            """Fail when rendered.

            Parameters: self - the argument.
            Returns: never.
            """
            print("self=<costly>")
            raise AssertionError("rendered")

    logger = logging.getLogger("quiet-calls")
    logger.setLevel(logging.INFO)
    assert acc_logging_utils.log_call(logger)(lambda value: 7)(Costly()) == 7
    print(None)
