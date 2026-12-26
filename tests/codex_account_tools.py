"""Account actions for tests: the tracker's functions plus direct calls to the native ones."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from codex_accounts import *  # noqa: E402,F401,F403
from codex_accounts import _ask  # noqa: E402


def create_instance(*, label="", open_login=False, spawn_terminal=None):
    """Create an account through the native library.

    Parameters: label - optional name; open_login - must stay False, the command covers terminals;
        spawn_terminal - accepted and unused.
    Returns: its public row.
    """
    print(f"label={label} open_login={open_login} spawn_terminal={spawn_terminal}", file=sys.stderr)
    assert not open_login, "use run_instance_command to open a login terminal"
    result = _ask("create", label=label)
    print(result, file=sys.stderr)
    return result


def move_instance(from_id, to_id):
    """Renumber an account.

    Parameters: from_id - present number; to_id - new number.
    Returns: its public row.
    """
    print(f"from_id={from_id} to_id={to_id}", file=sys.stderr)
    result = _ask("move", **{"from": from_id, "to": to_id})
    print(result, file=sys.stderr)
    return result


def remove_instance(instance_id, *, keep_home=False):
    """Remove an account.

    Parameters: instance_id - account number; keep_home - whether its directory stays.
    Returns: its former public row.
    """
    print(f"instance_id={instance_id} keep_home={keep_home}", file=sys.stderr)
    result = _ask("remove", id=instance_id, keep_home=keep_home)
    print(result, file=sys.stderr)
    return result


def configure_codex_priority(instance_id):
    """Read, set or clear the preferred account.

    Parameters: instance_id - account number, "clear", or None to read it.
    Returns: the preferred account, 0 without one.
    """
    print(f"instance_id={instance_id}", file=sys.stderr)
    if instance_id is None:
        result = preferred_codex_instance()  # noqa: F405
    else:
        result = _ask("prefer", id=0 if instance_id == "clear" else instance_id)
    print(result, file=sys.stderr)
    return result


def instance_table(capsys):
    """Read what ``acc ca instance list`` shows.

    Parameters: capsys - pytest output capture.
    Returns: the table text.
    """
    print(f"capsys={capsys}", file=sys.stderr)
    capsys.readouterr()
    assert run_instance_command(["list"]) == 0  # noqa: F405
    result = capsys.readouterr().out
    print(result, file=sys.stderr)
    return result
