"""Shared stand-ins for the agent tracker's locked state and launch side effects."""

from contextlib import contextmanager
import sys


def locked_state_stub(state):
    """Build a lock-free replacement for the tracker's ``locked_state``.

    Parameters: state - mutable tracker state yielded, uncopied, by every use.
    Returns: a zero-argument context manager factory.
    """
    # Diagnostics use stderr because callers capture and assert on stdout.
    print("state=<test state>", file=sys.stderr)

    @contextmanager
    def fake_locked_state():
        """Yield the caller's state without filesystem access or locks.

        Parameters: none.
        Returns: a context yielding the shared test state.
        """
        print("parameters=none", file=sys.stderr)
        yield state
        print(None, file=sys.stderr)

    print("result=<locked state stub>", file=sys.stderr)
    return fake_locked_state


@contextmanager
def empty_locked_state():
    """Yield a fresh tracker state without agents on every use.

    Parameters: none.
    Returns: a context yielding a new empty agent state.
    """
    print("parameters=none", file=sys.stderr)
    yield {"agents": {}}
    print(None, file=sys.stderr)


def stub_agent_launch(tracker, monkeypatch, captured):
    """Neutralize launch side effects and capture the resulting launch call.

    Parameters: tracker - loaded tracker module; monkeypatch - scoped patches;
        captured - dictionary updated with the launch kind, prompt and options.
    Returns: None.
    """
    print("tracker=<module> monkeypatch=<fixture> captured=<dict>", file=sys.stderr)
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda *a, **k: None)
    monkeypatch.setattr(tracker, "summarized_prompt_title", lambda *a, **k: "title")
    monkeypatch.setattr(tracker, "inject_programming_instructions", lambda prompt, path, **kwargs: prompt)
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda kind, prompt, **kwargs: captured.update(kind=kind, prompt=prompt, **kwargs) or 0,
    )
    print(None, file=sys.stderr)
