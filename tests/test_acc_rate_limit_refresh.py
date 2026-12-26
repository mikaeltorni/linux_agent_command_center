"""Public regressions for refreshing harness usage and Codex instances."""

from __future__ import annotations

import importlib.util
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TRACKER = ROOT / "scripts" / "codex-agent-tracker"


def load_tracker_module():
    """Load the public ACC dispatcher for isolated command checks.

    Parameters: none.
    Returns: the loaded tracker module.
    """
    print("parameters=none")
    sys.path.insert(0, str(ROOT / "scripts"))
    loader = SourceFileLoader("codex_agent_tracker_refresh_test", str(TRACKER))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    print(module)
    return module


@pytest.mark.parametrize("argv", [["s", "extra"], ["s", "-nn", "extra"], ["not-a-command"]])
def test_bad_commands(monkeypatch, argv):
    """Reject malformed commands before launching anything.
    Parameters: monkeypatch - process fixture; argv - malformed command.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} argv={argv}")
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker.subprocess, "run", lambda *a, **kw: pytest.fail("launched a process"))
    with pytest.raises(SystemExit) as error:
        tracker.main(argv)
    assert error.value.code == 2
    print(None)


@pytest.mark.parametrize("argv,parts", [
    ([], ["usage:"]),
    (["help", "s"], ["every configured rate-limit harness", "idle windows", "skip rolling",
                     "unverified windows are deferred", "acc s -nn", "acc s --automatic"]),
])
def test_refresh_help(monkeypatch, capsys, argv, parts):
    """Explain refresh without running any probes.
    Parameters: monkeypatch - process fixture; capsys - captured output; argv - help command; parts - required text.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} capsys={capsys} argv={argv} parts={parts}")
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker.subprocess, "run", lambda *a, **kw: pytest.fail("launched a process"))
    assert tracker.main(argv) == 0
    output = capsys.readouterr().out.lower()
    for part in parts:
        assert part in output, part
    print(None)


@pytest.mark.parametrize("args", [[], ["-nn"], ["--automatic"]])
def test_refresh_dispatch(monkeypatch, args):
    """Pass the selected refresh mode to the native command and return its error.
    Parameters: monkeypatch - process fixture; args - public options.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} args={args}")
    tracker = load_tracker_module()
    calls = []
    monkeypatch.setattr(tracker.subprocess, "run", lambda cmd, **kw: calls.append(cmd)
                        or tracker.subprocess.CompletedProcess(cmd, 1))
    assert tracker.main(["s", *args]) == 1
    assert len(calls) == 1
    assert Path(calls[0][0]).name == "acc-tracker"
    assert calls[0][1:] == (["s", "--automatic"] if "--automatic" in args else ["s"])
    print(None)
