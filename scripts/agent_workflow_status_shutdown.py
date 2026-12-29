"""scripts/agent_workflow_status.py — shutdown slice.
"""
from __future__ import annotations


import fcntl
import json
import subprocess
import sys
from pathlib import Path




def system_shutdown_in_progress() -> bool:
    """Read system shutdown state without requesting any system action.

    Parameters: none.
    Returns: whether logind or the system manager confirms shutdown.
    """
    print("parameters=none", file=sys.stderr)
    queries = (
        (["busctl", "--system", "get-property", "org.freedesktop.login1",
          "/org/freedesktop/login1", "org.freedesktop.login1.Manager", "PreparingForShutdown"], "b true"),
        (["systemctl", "--system", "is-system-running"], "stopping"),
    )
    for command, expected in queries:
        try:
            response = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                      stderr=subprocess.DEVNULL, text=True, timeout=1, check=False)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if response.stdout.strip() == expected:
            print(True, file=sys.stderr)
            return True
    print(False, file=sys.stderr)
    return False


def _shutdown_journal_bounds(output: str) -> tuple[int, int]:
    """Find the most recent shutdown interval in ordered journal records.

    Parameters: output - JSON lines selected for shutdown start, target and journal stop.
    Returns: logind start and latest confirmed shutdown time in nanoseconds.
    """
    print(f'output={output}', file=sys.stderr)
    shutdown_boot = None
    started_ns = ended_ns = 0
    for line in output.splitlines():
        record = json.loads(line)
        record_boot = record.get('_BOOT_ID')
        if not record_boot:
            continue
        at_ns = int(record['__REALTIME_TIMESTAMP']) * 1000
        if record.get('SHUTDOWN'):
            shutdown_boot = record_boot
            started_ns, ended_ns = at_ns, 0
        elif record_boot == shutdown_boot:
            if record.get('UNIT') == 'shutdown.target' and at_ns >= started_ns:
                ended_ns = at_ns
            elif ended_ns and record.get('MESSAGE_ID') == JOURNAL_STOP_MESSAGE_ID:
                ended_ns = max(ended_ns, at_ns)
    result = (started_ns, ended_ns)
    print(result, file=sys.stderr)
    return result


def previous_shutdown_interrupted(completed_ns: int, boot_ns: int) -> bool:
    """Check whether an interrupted turn ended during the prior system shutdown.

    Parameters: completed_ns - interruption epoch in nanoseconds; boot_ns - current boot epoch.
    Returns: whether the interruption falls between shutdown start and the last confirmed shutdown event.
    """
    print(f"completed_ns={completed_ns} boot_ns={boot_ns}", file=sys.stderr)
    result = False
    try:
        response = subprocess.run(
            ["journalctl", "--system", "--boot=-1", "--quiet", "--no-pager", "--output=json",
             "--output-fields=SHUTDOWN,UNIT,MESSAGE_ID", "--lines=8", "_SYSTEMD_UNIT=systemd-logind.service",
             "_UID=0", "SHUTDOWN=reboot", "SHUTDOWN=poweroff", "SHUTDOWN=power-off",
             "SHUTDOWN=halt", "SHUTDOWN=kexec", "SHUTDOWN=soft-reboot",
             "+", "_PID=1", "UNIT=shutdown.target", "JOB_TYPE=start", "JOB_RESULT=done",
             "+", "_UID=0", "_SYSTEMD_UNIT=systemd-journald.service", f"MESSAGE_ID={JOURNAL_STOP_MESSAGE_ID}"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, timeout=1, check=False,
        )
        if response.returncode == 0:
            started_ns, ended_ns = _shutdown_journal_bounds(response.stdout)
            result = 0 < started_ns <= completed_ns <= ended_ns < boot_ns
    except (OSError, ValueError, TypeError, AttributeError, KeyError, subprocess.TimeoutExpired):
        pass
    print(result, file=sys.stderr)
    return result


def workflow_ended_during_shutdown(completion: dict, requested_ns: int, boot_ns: int) -> bool:
    """Check shutdown evidence for the current workflow request's saved interruption.

    Parameters: completion - saved end checkpoint; requested_ns - owning request epoch;
        boot_ns - current boot epoch, with all times in nanoseconds.
    Returns: whether the matching request ended during shutdown before this boot.
    """
    print(f"completion={completion} requested_ns={requested_ns} boot_ns={boot_ns}", file=sys.stderr)
    ended_ns = completion.get("completed_at_ns", 0)
    result = (
        completion.get("requested_at_ns") == requested_ns
        and completion.get("outcome") == "Interrupted"
        and 0 < requested_ns <= ended_ns < boot_ns
        and (completion.get("shutdown_interrupted") is True
             or previous_shutdown_interrupted(ended_ns, boot_ns))
    )
    print(result, file=sys.stderr)
    return result


def reopen_vibe_workflow(
    row: dict, requested_ns: int, turn_id: str, completion: dict, state_dir: Path,
) -> bool:
    """Remove the superseded shutdown checkpoint for a verified native Vibe replay.

    Parameters: row - registered Vibe session; requested_ns - saved request epoch;
        turn_id - replayed native turn; completion - previously confirmed shutdown end;
        state_dir - directory for the workflow display update.
    Returns: whether the replay still owns the request and its older end was cleared.
    """
    print(f"row={object.__repr__(row)} requested_ns={requested_ns} turn_id={turn_id} "
          f"completion={completion} state_dir={state_dir}", file=sys.stderr)
    plan = workflow_request_source(row)
    result = False
    if row.get("kind") == "vibe" and plan is not None and completion.get("outcome") == "Interrupted":
        try:
            with plan.with_suffix(".request.lock").open("a") as lock:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
                request = read_workflow_request(plan)
                if (requested_ns == request.get("requested_at_ns") == completion.get("requested_at_ns")
                        and turn_id == request.get("turn_id")
                        and completion == read_workflow_completion(plan)):
                    plan.with_suffix(".completion.json").unlink()
                    result = True
        except OSError:
            pass
    if result:
        try:
            from acc_model_status_bar import publish_workflow_request
            publish_workflow_request(row, state_dir=state_dir)
        except (OSError, ValueError, TypeError):
            pass
    print(result, file=sys.stderr)
    return result
