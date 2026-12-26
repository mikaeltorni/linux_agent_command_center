"""Drive the native window helper against a simulated Wnck desktop."""
import json
import os
from pathlib import Path
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "target/release/acc-afk-windows"


@pytest.fixture(scope="module")
def desktop(tmp_path_factory):
    """Provide an isolated desktop shared library and a bounded helper invocation.
    Parameters: tmp_path_factory - private directory factory.
    Returns: callable that runs the real helper and returns its reply and desktop actions.
    """
    print(f"tmp_path_factory={tmp_path_factory}")
    folder = tmp_path_factory.mktemp("desktop")
    subprocess.run(["cc", "-shared", "-fPIC", str(ROOT / "tests/fixtures/afk_desktop.c"),
                    "-o", str(folder / "libwnck-3.so.0")], check=True, timeout=30)
    tmux = folder / "tmux"
    tmux.write_text("#!/bin/sh\nprintf 'acc-one\\t%s\\n' \"$CLIENT_PID\"\n")
    tmux.chmod(0o755)

    def invoke(phase, mode="", payload="", client=0, reject=False):
        """Exercise a single snapshot, description or restore request.
        Parameters: phase - desktop state; mode - helper selector; payload - input; client - tmux client PID; reject - expect invalid input.
        Returns: decoded reply and logged window actions.
        """
        print(f"phase={phase} mode={mode} payload=<redacted> client={client} reject={reject}")
        env = dict(os.environ, LD_LIBRARY_PATH=str(folder), PATH=str(folder), DISPLAY="",
                   TEST_PHASE=phase, CLIENT_PID=str(client))
        result = subprocess.run([str(HELPER), *([mode] if mode else [])], env=env, input=payload,
                                text=True, capture_output=True, timeout=5)
        assert "secret title" not in result.stdout + result.stderr
        assert (result.returncode != 0) == reject, result.stderr
        actions = [line for line in result.stderr.splitlines() if line.startswith("action ")]
        reply = None if reject else json.loads(result.stdout)
        print(f"reply=<redacted> actions={actions}")
        return reply, actions

    print(invoke)
    return invoke


def test_displaced_windows(desktop):
    """Restore moved apps and maximization, skipping closed, reused, unchanged and panel windows.
    Parameters: desktop - isolated helper invocation.
    Returns: None.
    """
    print(f"desktop={desktop}")
    snapshot, actions = desktop("before")
    assert not actions
    assert set(snapshot) == set("12345689") | {"10"}
    assert snapshot["8"] == [308, "app", [0, 0, 1920, 1080], [100, 400, 800, 600], False, False]
    result, actions = desktop("after", payload=json.dumps(snapshot))
    assert result == {}
    assert actions == [
        "action unmaximize 1", "action frame 1 2000 50 800 600", "action frame 2 2000 100 800 600",
        "action fullscreen 3 0", "action frame 3 2000 150 800 600", "action fullscreen 3 1",
        "action frame 8 100 400 800 600",
        "action frame 9 2000 450 800 600", "action maximize 9",
    ]
    print(None)


def test_helper_describes_and_places(desktop):
    """Identify normal apps and tmux clients, restoring only a present target monitor.
    Parameters: desktop - isolated helper invocation.
    Returns: None.
    """
    print(f"desktop={desktop}")
    with subprocess.Popen(["/bin/cat"], stdin=subprocess.PIPE, env={"WINDOWID": "2"}) as client:
        try:
            description, actions = desktop("login", "describe", client=client.pid)
        finally:
            client.terminate()
    assert not actions
    records = description["windows"]
    assert set(records) == {"1", "2"}
    assert records["2"]["key"] == "tmux:acc-one"
    assert records["1"]["key"] == "app:app/app/"
    assert records["1"]["placement"] == [[100, 100, 800, 600], False, False]
    assert records["1"]["title"] == "6711c18682c05f5c"
    record = {**records["1"], "workspace": 4, "monitor": [1920, 0, 1920, 1080],
              "placement": [[2000, 50, 700, 500], False, False]}
    gone = {**record, "monitor": [9, 9, 9, 9]}
    result, actions = desktop("login", "place", json.dumps({"1": record, "2": gone, "3": record}))
    assert result == ["1"]
    assert actions == ["action workspace 1 4", "action frame 1 2000 50 700 500"]
    # A bad later record must prevent even the first workspace move.
    assert desktop("login", "place", json.dumps({"1": record, "2": {"placement": []}}), reject=True) == (None, [])
    print(None)


@pytest.mark.parametrize("mode,payload", [("", "{"), ("place", ""), ("place", '{"1":{"placement":[]}}')])
def test_bad_request_leaves_windows_alone(desktop, mode, payload):
    """Reject malformed restore requests without side effects.
    Parameters: desktop - helper runner; mode - operation; payload - invalid request.
    Returns: None.
    """
    print(f"desktop={desktop} mode={mode} payload={payload}")
    assert desktop("login", mode, payload, reject=True) == (None, [])
    print(None)
