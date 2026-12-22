"""Login refresh must not reload or re-enable systemd units needlessly."""
from pathlib import Path
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]


def run_units(body, calls, enabled, active, refresh):
    """Run unit helpers against a recording systemctl stub.

    Parameters: body - shell to run; calls - log path; enabled - is-enabled result;
        active - is-active result; refresh - whether a login refresh is running.
    Returns: mutating systemctl calls in order.
    """
    print(f"body={body!r} calls={calls} enabled={enabled} active={active} refresh={refresh}")
    script = f'''set -euo pipefail
run_as_target() {{
  case "$*" in
    *is-enabled*) return {0 if enabled else 1} ;;
    *is-active*) return {0 if active else 1} ;;
  esac
  printf '%s\\n' "$*" >>"{calls}"
}}
source "{ROOT}/lib/user_units.sh"
{body}
'''
    calls.touch()
    subprocess.run(["bash", "-c", script], check=True,
                   env={"PATH": "/usr/bin:/bin", "ACC_HARNESS_REFRESH_ONLY": str(int(refresh))})
    result = calls.read_text().splitlines()
    print(result)
    return result


def test_refresh_reloads_once_at_the_end(tmp_path):
    """Many reload requests collapse to one, and none when nothing asked.

    Parameters: tmp_path - isolated call log.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    reload = "systemctl --user daemon-reload"
    body = "reload_systemd_daemon; reload_systemd_daemon; echo flush >>{log}; flush_systemd_reload; flush_systemd_reload"
    log = tmp_path / "refresh"
    assert run_units(body.format(log=log), log, True, True, True) == ["flush", reload]
    log = tmp_path / "install"
    assert run_units(body.format(log=log), log, True, True, False) == [reload, reload, "flush"]
    assert run_units("flush_systemd_reload", tmp_path / "idle", True, True, True) == []
    print(None)


@pytest.mark.parametrize("enabled, active, refresh, flag, skipped", [
    (True, True, True, "", True),
    (True, False, True, "", True),
    (True, False, True, "--now", False),
    (True, True, True, "--now", True),
    (False, False, True, "", False),
    (True, True, False, "--now", False),
])
def test_enable_is_skipped_only_for_current_units(tmp_path, enabled, active, refresh, flag, skipped):
    """Missing or stopped units are still repaired; full installs always enable.

    Parameters: tmp_path - call log; enabled, active - unit state; refresh - login
        refresh; flag - running requirement; skipped - expected outcome.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} enabled={enabled} active={active} refresh={refresh} flag={flag} skipped={skipped}")
    seen = run_units(f"user_unit_is_current x.service {flag} || run_as_target enable x", tmp_path / "log",
                     enabled, active, refresh)
    assert seen == ([] if skipped else ["enable x"])
    print(None)
