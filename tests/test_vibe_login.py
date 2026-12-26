"""Public ACC login checks with a simulated Chrome executable."""
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from rust_tools import tool_path

TRACKER = Path(__file__).resolve().parents[1] / "scripts/codex-agent-tracker"


@pytest.mark.parametrize("program", ["standalone", "python"])
def test_vibe_login(tmp_path, program):
    """Check setup, persistence, refresh and failed authentication through ACC.
    Parameters: tmp_path - isolated home and executable directory; program - public tracker entrypoint.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} program={program}")
    env = dict(os.environ, HOME=str(tmp_path), PATH=str(tmp_path) + ":" + os.environ["PATH"],
               ACC_TRACKER_STATE_DIR=str(tmp_path), ACC_VIBE_ADMIN_WORKSPACE_ID="ws-test",
               ACC_VIBE_ADMIN_USAGE="1")
    env.pop("PYTEST_CURRENT_TEST", None)
    if program == "standalone":
        env["ACC_TRACKER_NATIVE_ONLY"] = "1"
    chrome = tmp_path / "google-chrome"
    chrome.write_text("""#!/bin/bash
echo "$@" >> "$HOME/calls"
for arg in "$@"; do
  case "$arg" in --user-data-dir=*) profile=${arg#*=} ;; esac
done
[[ "$profile" = "$HOME/.local/share/agent-command-center/vibe-chrome" ]] || exit 8
if [[ "$*" == *--new-window* ]]; then
  mkdir -p "$profile/Default"
  touch "$profile/Default/Preferences"
elif [[ "$*" == *--dump-dom* && -f "$profile/Default/Preferences" ]]; then
  cat "$HOME/response"
else
  exit 9
fi
""")
    chrome.chmod(0o700)
    cli = [str(tool_path("acc-tracker"))] if program == "standalone" else [sys.executable, str(TRACKER)]
    assert subprocess.run(cli + ["vibe-login", "extra"], env=env).returncode == 2
    assert subprocess.run(cli + ["vibe-login"], env={**env, "ACC_VIBE_ADMIN_USAGE": "0"}).returncode == 1
    assert not (tmp_path / "calls").exists()
    cache = tmp_path / "vibe_admin_usage.json"
    cache.write_text(json.dumps({"daily": {"2026-12-11": 19}, "fetched_day": "2099-01-01"}))
    group = {"usageType": "vibe", "billingGroup": "input", "value": 321,
             "timeBucket": "2026-12-12T12:00:00Z"}
    response = tmp_path / "response"
    response.write_text("<html><pre>" + json.dumps({"result": {"data": {"json": {"groups": [group]}}}}) + "</pre></html>")
    assert subprocess.run(cli + ["vibe-login"], env=env).returncode == 0
    expected = {"2026-12-11": 19, "2026-12-12": 321}
    assert json.loads(cache.read_text())["daily"] == expected
    profile = tmp_path / ".local/share/agent-command-center/vibe-chrome"
    assert profile.stat().st_mode & 0o777 == 0o700
    calls = (tmp_path / "calls").read_text().splitlines()
    assert len(calls) == 2 and "--new-window" in calls[0]
    assert "https://admin.mistral.ai/organization/workspaces/ws-test/usage" in calls[0]
    assert "--headless" in calls[1] and "usage.costTimeseries" in calls[1]
    refresh = [tool_path("acc-vibe-usage"), "--refresh", "--force"]
    with (profile / ".acc-lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        saved = cache.read_bytes()
        assert subprocess.run(refresh, env=env).returncode == 1
        assert cache.read_bytes() == saved
    response.write_text("<html>Sign in</html>")
    assert subprocess.run(refresh, env=env).returncode == 1
    state = json.loads(cache.read_text())
    assert state["login_required"] and state["daily"] == expected
    assert len((tmp_path / "calls").read_text().splitlines()) == 3
    print(None)


def test_vibe_login_help(tmp_path):
    """Check both help forms without opening Chrome.
    Parameters: tmp_path - isolated home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    env = dict(os.environ, HOME=str(tmp_path), ACC_TRACKER_STATE_DIR=str(tmp_path))
    for topic in ([], ["vibe-login"]):
        help_text = subprocess.check_output([sys.executable, str(TRACKER), "help", *topic], env=env, text=True)
        assert "vibe-login" in help_text and "Chrome" in help_text, topic
        if not topic:
            assert "the 5-minute admin.mistral.ai" in help_text and "ACC_VIBE_ADMIN_USAGE" in help_text
    print(None)
