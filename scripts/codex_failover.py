#!/usr/bin/env python3
"""Schedule console failover against the taskbar poller's verified CLI logins.

The taskbar publishes each source account's destination and trigger. The
read-only console badge and the automatic switch use the same schedule.
CX-to-CX transfers retain the exact native conversation and pane via account
retargeting. Provider changes use the regular ACC transfer command, which
captures the source transcript and starts a provider-branded receiver in the
same worktree.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path
from subprocess import DEVNULL, TimeoutExpired, run as run_transfer_command
from typing import Any, Callable, Mapping

from codex_account_instances import preferred_codex_instance, selected_instance_id
from rate_limit_timer import (
    KIND_IDENTITY_TAGS, KIND_TO_CLI, available_cli_instances, instance_entry,
    codex_quota_account_id, codex_weekly_quota, codex_weekly_restrictions, credit_blocked, cx_priority_fallback, read_status, select_window,
    provider_handoff_quota_exhausted, target_cli_tag, timer_for_kind,
)

# The taskbar groups these registry fields by the account in launch_env.
# Retargeting also discards obsolete per-console opt-outs and rotation flags.
FAILOVER_FIELD = "codex_failover_target"
CLI_FAILOVER_FIELD = "cli_failover_target"
FAILOVER_ON_5H_FIELD = "cli_failover_on_5h"
ACCOUNT_ROUTE_FIELDS = (
    FAILOVER_FIELD, CLI_FAILOVER_FIELD, FAILOVER_ON_5H_FIELD,
    "codex_failover_off", "codex_failover_forever",
)
_FAILED_TRANSFER_RETRY_SECONDS = 60
CX_PRIORITY_RESET_SECONDS = 300
# Keep an observed reset pair across a poller refresh that replaces the earlier
# quota window before the preferred account's own deadline.
_priority_waits: dict[tuple[Path, str, str], int] = {}
_failed_transfers: dict[tuple[Path, str, str, str], float] = {}


def state_root(state_dir: Path | None = None) -> Path:
    """Return the tracker state root, honoring the shared env precedence.

    Parameters: state_dir - optional explicit root override (tests).
    Returns: ``AGENT_COMMAND_CENTER_STATE_DIR``, else
        ``CODEX_AGENT_TRACKER_STATE_DIR``, else
        ``~/.local/state/codex-agent-tracker``.
    """
    print(f"state_dir={state_dir}")
    if state_dir is not None:
        result = Path(state_dir)
        print(result)
        return result
    root = (
        os.environ.get("AGENT_COMMAND_CENTER_STATE_DIR")
        or os.environ.get("CODEX_AGENT_TRACKER_STATE_DIR")
        or ""
    ).strip()
    result = Path(root) if root else Path.home() / ".local/state/codex-agent-tracker"
    print(result)
    return result


def session_failover_target(row: Mapping[str, Any]) -> int | str:
    """Return the failover target instance id stored on one registry row.

    Parameters: row - one ACC session registry entry.
    Returns: the target badge tag or legacy Codex id, or 0 when no target is stored.
    """
    print(f"row={object.__repr__(row)}")
    tag = row.get(CLI_FAILOVER_FIELD)
    if isinstance(tag, str) and tag:
        print(tag)
        return tag
    try:
        result = int(str(row.get(FAILOVER_FIELD) or "0").strip() or "0")
    except (TypeError, ValueError):
        result = 0
    if result < 0:
        result = 0
    print(result)
    return result


def current_instance_of_row(row: Mapping[str, Any]) -> int:
    """Resolve the Codex account recorded for a launch.

    Parameters: row - one ACC session registry entry.
    Returns: the pinned account or account matching a legacy launch home,
        or 0 when there is no recorded binding.
    """
    print(f"row={object.__repr__(row)}")
    if str(row.get("kind") or "").strip().lower() != "codex":
        print(0)
        return 0
    launch_env = row.get("launch_env") or {}
    if not isinstance(launch_env, Mapping):
        print(0)
        return 0
    explicit = str(launch_env.get("ACC_CODEX_INSTANCE") or "").strip()
    if explicit.isascii() and explicit.isdecimal():
        result = int(explicit)
        print(result)
        return result
    home = str(launch_env.get("CODEX_HOME") or "").strip()
    result = 0
    if home:
        from codex_account_instances import load_registry

        result = next(
            (int(account["id"]) for account in load_registry()["instances"] if account.get("home") == home),
            0,
        )
    print(result)
    return result


def outline_id_for_row(row: Mapping[str, Any]) -> str:
    """Return the outline identity (note id or tmux name) of one registry row.

    Parameters: row - one ACC session registry entry.
    Returns: the launch env's in-progress note id, else the tmux session
        name, else an empty string.
    """
    print(f"row={object.__repr__(row)}")
    launch_env = row.get("launch_env") or {}
    note_id = ""
    if isinstance(launch_env, dict):
        note_id = str(
            launch_env.get("PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID") or ""
        ).strip()
    result = note_id or str(row.get("tmux_name") or "").strip()
    print(result)
    return result


def current_cli_tag(row: Mapping[str, Any]) -> str:
    """Resolve the live identity used for the row's quota and banner.

    Parameters: row - one ACC registry entry.
    Returns: the current account badge, or an empty string for unsupported kinds.
    """
    print(f"row={object.__repr__(row)}")
    kind = str(row.get("kind") or "").strip().lower()
    tag = ""
    if kind == "codex":
        instance = current_instance_of_row(row)
        if instance > 0:
            tag = f"CX{instance}"
    elif kind in KIND_TO_CLI:
        tag = f"{KIND_IDENTITY_TAGS[kind]}1"
    print(tag)
    return tag


def _taskbar_schedule(
    row: Mapping[str, Any], current: str, status: Mapping[str, Any], eligible: set[str],
) -> tuple[int | str, bool, bool]:
    """Read the exact source tile, distinguishing Off from an older poller.

    Parameters: row - registry binding; current - source badge; status - poller snapshot;
        eligible - verified destinations outside the weekly restriction.
    Returns: destination (zero for Off), five-hour trigger and whether legacy routing applies.
    """
    print(f"row={object.__repr__(row)} current={current} status={object.__repr__(status)} eligible={eligible}")
    kind = row.get("kind")
    clis = status.get("clis")
    cli = clis.get(KIND_TO_CLI.get(kind)) if isinstance(clis, Mapping) else None
    off = (0, False, False)
    if not current or not isinstance(cli, Mapping) or cli.get("enabled") is not True:
        print(off)
        return off
    source = int(current[2:])
    account = instance_entry(cli, source)
    if kind == "codex" and codex_quota_account_id(cli, account) != source:
        print(off)
        return off
    if "failover_target" not in account:
        # A partial refresh must not resurrect stale console settings.
        if any(isinstance(peer, Mapping) and "failover_target" in peer for peer in cli.get("instances") or ()):
            print(off)
            return off
        result = session_failover_target(row), row.get(FAILOVER_ON_5H_FIELD) is True, True
    else:
        raw = account["failover_target"]
        tag = target_cli_tag(raw) if type(raw) in (str, int) else ""
        target = raw if tag != current and tag in eligible else 0
        result = target, account.get("failover_on_5h") is True, False
    print(result)
    return result


def failover_targets_by_outline_id(
    registry_rows: list[Mapping[str, Any]],
    *,
    status: Mapping[str, Any] | None = None,
    now: float | None = None,
) -> dict[str, int | str]:
    """Map console badges to their account schedule, including explicit Off.

    Redirects away from a 5h-failover-limited Codex destination to another
    available Codex instance when one exists, or omits the badge target when
    no alternative is available.

    Parameters: registry_rows - current session registry rows; status - optional poller snapshot;
        now - optional reference epoch for five-hour reserve checks.
    Returns: outline ids mapped to scheduled or redirected targets, omitting disabled routes.
    """
    print(f"registry_rows={object.__repr__(registry_rows)} status={object.__repr__(status)} now={now}")
    document = read_status() if status is None else status
    moment = time.time() if now is None else now
    candidates = available_cli_instances(document)
    eligible = set(candidates)
    blocked = {
        tag for tag, (kind, instance) in candidates.items()
        if instance_blocked(instance, document, now=moment, kind=kind)
    }
    preferred = target_cli_tag(preferred_codex_instance())
    preferred = preferred if preferred in eligible else ""
    codex_cli = (document.get("clis") or {}).get("codex") if isinstance(document, Mapping) else None
    result: dict[str, int | str] = {}
    for row in registry_rows:
        if not isinstance(row, Mapping):
            continue
        current = current_cli_tag(row)
        target, allow_5h, _ = _taskbar_schedule(row, current, document, eligible)
        if target and current:
            target_tag = target_cli_tag(target)
            if target_tag in candidates and candidates[target_tag][0] == "codex" and isinstance(codex_cli, Mapping):
                receiver = instance_entry(codex_cli, candidates[target_tag][1])
                low_route = allow_5h and current.startswith("CX")
                if (low_route or receiver.get("failover_on_5h") is True) and low_five_hour(
                    receiver, moment, incoming=True
                ):
                    redirect = _redirect_from_5h_limited_target(
                        current, target_tag, low_route, candidates, eligible - blocked,
                        preferred, document, moment,
                    )
                    if not redirect:
                        continue
                    target = candidates[redirect][1] if current.startswith("CX") else redirect
            outline_id = outline_id_for_row(row)
            if outline_id:
                result[outline_id] = target
    print(result)
    return result


def _redirect_from_5h_limited_target(
    current: str,
    target_tag: str,
    low_route: bool,
    candidates: Mapping[str, tuple[str, int]],
    ready: set[str],
    preferred: str,
    quota: Mapping[str, Any],
    now: float,
) -> str:
    """Choose another available Codex instance when the scheduled target hits its 5h failover limit.

    Parameters: current - source badge; target_tag - 5h-limited scheduled Codex badge;
        low_route - whether the source enables 5h routing; candidates - verified logins;
        ready - eligible non-blocked badges; preferred - preferred Codex badge or empty;
        quota - poller snapshot; now - reference epoch.
    Returns: the redirected Codex badge, or an empty string when no peer is available.
    """
    print(
        f"current={current} target_tag={target_tag} low_route={low_route} "
        f"candidates={candidates} ready={ready} preferred={preferred} "
        f"quota={object.__repr__(quota)} now={now}"
    )
    codex_cli = (quota.get("clis") or {}).get("codex") or {}
    peers = []
    for tag in ready:
        if tag in {current, target_tag}:
            continue
        kind, instance = candidates[tag]
        if kind != "codex":
            continue
        peer = instance_entry(codex_cli, instance)
        if (low_route or peer.get("failover_on_5h") is True) and low_five_hour(peer, now, incoming=True):
            continue
        peers.append((instance, tag))
    result = ""
    if peers:
        if preferred and any(tag == preferred for _, tag in peers):
            result = preferred
        else:
            result = min(peers)[1]
    print(result)
    return result


def low_five_hour(account: Mapping[str, Any], now: float, *, incoming: bool = False) -> bool:
    """Check the active five-hour reserve, including its boundary for incoming work.
    Parameters: account - exact poller snapshot; now - epoch seconds; incoming - check a new transfer.
    Returns: whether the reserve applies.
    """
    print(f"account={account} now={now} incoming={incoming}")
    result = any(
        isinstance(window, Mapping) and window.get("label") in ("5h", "rolling")
        and type(window.get("used_percent")) in (float, int)
        and (95 < window["used_percent"] <= 100 or (incoming and window["used_percent"] == 95))
        and type(window.get("resets_at")) in (float, int) and window["resets_at"] > now
        for window in account.get("windows") or ()
    )
    print(result)
    return result


def instance_blocked(
    instance: int,
    status: Mapping[str, Any] | None,
    *,
    now: float | None = None,
    kind: str = "codex",
    model: str = "",
) -> bool:
    """Check the account's own poller row for an active quota or credit block.

    Parameters: instance - account id; status - optional poller snapshot;
        now - reference epoch; kind - ACC runtime kind; model - source model id or label.
    Returns: whether the account is confirmed to be blocked.
    """
    print(f"instance={instance} status={object.__repr__(status)} now={now} kind={kind} model={model}")
    document = read_status() if status is None else status
    clis = document.get("clis")
    cli = clis.get(KIND_TO_CLI.get(kind)) if isinstance(clis, Mapping) else None
    blocked = False
    if isinstance(cli, Mapping) and cli.get("enabled") is not False:
        scoped = instance_entry(cli, instance)
        exact = kind != "codex" or codex_quota_account_id(cli, scoped) == instance
        if exact and not scoped.get("stale") and scoped.get("authenticated") is not False:
            timer = timer_for_kind(kind, instance=instance, status=document, now=now, model=model)
            blocked = timer is not None and timer.exhausted
    print(blocked)
    return blocked


def _cx_reset_at(
    tag: str, candidates: Mapping[str, tuple[str, int]], quota: Mapping[str, Any], now: float
) -> int:
    """Get the account's effective reset from its verified quota windows.

    Parameters: tag - candidate badge; candidates - verified accounts; quota - poller snapshot;
        now - reference epoch, optionally before a just-completed rollover.
    Returns: the last blocking reset or the next healthy reset, or zero if unknown.
    """
    print(f"tag={tag} candidates={candidates} quota={object.__repr__(quota)} now={now}", file=sys.stderr)
    instance = candidates[tag][1]
    account = instance_entry(quota.get("clis", {}).get("codex", {}), instance)
    if credit_blocked(account.get("credits")):
        print(0, file=sys.stderr)
        return 0
    windows = account.get("windows")
    if not isinstance(windows, list):
        print(0, file=sys.stderr)
        return 0
    readings = [selected for window in windows if (selected := select_window([window], now))]
    blocked = [int(float(window["resets_at"])) for window, left in readings if left == 0]
    healthy = [int(float(window["resets_at"])) for window, _ in readings]
    result = max(blocked) if blocked else min(healthy, default=0)
    print(result, file=sys.stderr)
    return result


def _weekly_floor_candidates(
    candidates: Mapping[str, tuple[str, int]], quota: Mapping[str, Any], now: float,
) -> dict[str, float]:
    """Collect measured weekly balances for permitted floor fallback accounts.

    Parameters: candidates - verified logins; quota - poller snapshot; now - tick epoch.
    Returns: fallback badges mapped to remaining weekly percentages.
    """
    print(f"candidates={candidates} quota={object.__repr__(quota)} now={now}", file=sys.stderr)
    weekly = codex_weekly_quota(quota, now)
    result = {tag: weekly[instance][0] for tag, (kind, instance) in candidates.items()
              if kind == "codex" and instance in {1, 3} and instance in weekly}
    print(result, file=sys.stderr)
    return result


def _weekly_floor_destination(
    candidates: Mapping[str, tuple[str, int]],
    blocked: set[str],
    quota: Mapping[str, Any],
    now: float,
) -> str:
    """Choose the runnable CX1 or CX3 account with the most weekly quota left.

    Parameters: candidates - verified destination accounts; blocked - ineligible badge tags;
        quota - poller snapshot; now - reference epoch.
    Returns: the fullest account's badge tag, or empty when no measured account can run.
    """
    print(f"candidates={candidates} blocked={blocked} quota={object.__repr__(quota)} now={now}", file=sys.stderr)
    balances = _weekly_floor_candidates(candidates, quota, now)
    ranked = [(left, -candidates[tag][1], tag) for tag, left in balances.items() if tag not in blocked]
    result = max(ranked, default=(0.0, 0, ""))[2]
    print(result, file=sys.stderr)
    return result


def preferred_cx_launch() -> int:
    """Choose a launch-only override for a bare CX command.

    Parameters: none.
    Returns: preferred CX id when appropriate, or zero to keep the launch default.
    """
    print("parameters=none", file=sys.stderr)
    preferred = preferred_codex_instance()
    quota = read_status()
    now = time.time()
    restricted = codex_weekly_restrictions(quota, now=now)
    if not preferred and not restricted:
        print(0, file=sys.stderr)
        return 0
    candidates = available_cli_instances(quota)
    current = selected_instance_id()
    current_tag = f"CX{current}"
    if current in restricted:
        blocked = {tag for tag, (kind, instance) in candidates.items()
                   if kind == "codex" and instance_blocked(instance, quota, now=now)}
        blocked.update(f"CX{instance}" for instance in restricted)
        destination = _weekly_floor_destination(candidates, blocked, quota, now)
        result = candidates[destination][1] if destination else 0
        print(result, file=sys.stderr)
        return result
    priority_tag = f"CX{preferred}"
    result = 0
    if priority_tag in candidates:
        resets = {
            tag: _cx_reset_at(tag, candidates, quota, now)
            for tag in candidates if tag.startswith("CX")
        }
        ready = [
            tag for tag in resets
            if not instance_blocked(candidates[tag][1], quota, now=now)
        ]
        if ready:
            destination = current_tag if current_tag in ready else ready[0]
            if priority_tag in ready and (current_tag not in ready or (
                resets[priority_tag] and resets[current_tag]
                and abs(resets[priority_tag] - resets[current_tag]) <= CX_PRIORITY_RESET_SECONDS
            )):
                destination = priority_tag
        else:
            timed = [tag for tag in resets if resets[tag]]
            destination = min(timed, key=resets.__getitem__, default=current_tag)
            if (resets[priority_tag] and destination in resets
                    and resets[priority_tag] - resets[destination] <= CX_PRIORITY_RESET_SECONDS):
                destination = priority_tag
        if destination != current_tag:
            result = candidates[destination][1]
    print(result, file=sys.stderr)
    return result


def _cx_priority_destination(
    current: str, destination: str, preferred: str, candidates: Mapping[str, tuple[str, int]],
    blocked: set[str], quota: Mapping[str, Any], now: float, root: Path,
) -> str:
    """Resolve competing CX destinations and hold briefly for a nearby preferred reset.

    Parameters: current - blocked source badge; destination - runnable alternate;
        preferred - verified preferred badge; candidates - verified accounts; blocked - blocked badges;
        quota - poller snapshot; now - reference epoch; root - tracker state root.
    Returns: the selected destination, or empty to wait for the preferred reset.
    """
    print(f"current={current} destination={destination} preferred={preferred} candidates={candidates} "
          f"blocked={blocked} quota={object.__repr__(quota)} now={now} root={root}", file=sys.stderr)
    if not preferred or not current.startswith("CX") or not destination.startswith("CX") or destination == preferred:
        print(destination, file=sys.stderr)
        return destination
    priority_reset = _cx_reset_at(preferred, candidates, quota, now)
    other_reset = _cx_reset_at(destination, candidates, quota, now - CX_PRIORITY_RESET_SECONDS)
    near = bool(priority_reset and other_reset and abs(priority_reset - other_reset) <= CX_PRIORITY_RESET_SECONDS)
    result = destination
    if preferred not in blocked and near:
        result = preferred
    elif preferred in blocked and priority_reset > now:
        key = (root, preferred, destination)
        # A healthy account with a reset in the future already has quota.
        # Only wait on its behalf when its exhausted window just rolled over.
        if (near and other_reset <= now) or _priority_waits.get(key) == priority_reset:
            result = ""
    print(result, file=sys.stderr)
    return result


def _observe_cx_resets(
    preferred: str, candidates: Mapping[str, tuple[str, int]], blocked: set[str],
    quota: Mapping[str, Any], now: float, root: Path,
) -> None:
    """Remember nearby exhausted-account resets before their windows roll over.

    Parameters: preferred - verified preference; candidates - verified accounts; blocked - blocked badges;
        quota - poller snapshot; now - reference epoch; root - tracker state root.
    Returns: None.
    """
    print(f"preferred={preferred} candidates={candidates} blocked={blocked} "
          f"quota={object.__repr__(quota)} now={now} root={root}", file=sys.stderr)
    for key, deadline in list(_priority_waits.items()):
        if deadline <= now or (key[0] == root and key[1] != preferred):
            del _priority_waits[key]
    if preferred in blocked:
        reset_at = _cx_reset_at(preferred, candidates, quota, now)
        for tag in blocked:
            if tag != preferred and tag.startswith("CX"):
                other_reset = _cx_reset_at(tag, candidates, quota, now)
                if other_reset and 0 <= reset_at - other_reset <= CX_PRIORITY_RESET_SECONDS:
                    _priority_waits[(root, preferred, tag)] = reset_at
    print(None, file=sys.stderr)


def _reload_queued_turn(session_id: str) -> bool:
    """Re-arm a pending quota retry on the exact thread validated by retarget.

    Parameters: session_id - ACC registry id of the waiting console.
    Returns: whether the attached pane resumed with an automatic retry.
    """
    print(f"session_id={session_id}")
    from tracker_sessions import get_session, restore_session

    runtime_id = (get_session(session_id) or {}).get("runtime_session_id")
    result = bool(runtime_id) and restore_session(
        session_id, runtime_session_id=runtime_id, replace_live=True, retry_queued_turn=True,
    )
    print(result)
    return result


def _default_retarget(session_id: str, target: int, *, queued: bool = False) -> int:
    """Run the existing manual ``ca instance retarget`` path for one session.

    Parameters: session_id - ACC registry id; target - destination instance;
        queued - whether to continue an interrupted rate-limit wait.
    Returns: the retarget command's exit status.
    """
    print(f"session_id={session_id} target={target} queued={queued}")
    from codex_account_instances import run_instance_command

    result = run_instance_command(
        ["retarget", str(target), "--session", session_id],
        reload_session_fn=_reload_queued_turn if queued else None,
    )
    print(result)
    return result


def _transfer_to_cli(session_id: str, kind: str, instance: int, root: Path) -> int:
    """Launch the existing transcript-based transfer against the chosen CLI.

    Parameters: session_id - source ACC id; kind - receiver runtime kind;
        instance - destination account number; root - tracker state root.
    Returns: the existing ACC transfer command's process status.
    """
    print(f"session_id={session_id} kind={kind} instance={instance} root={root}")
    from worktree_transfer import HARNESS_TO_KIND

    harness = next(name for name, runtime in HARNESS_TO_KIND.items() if runtime == kind)
    command = [
        sys.executable, str(Path(__file__).with_name("codex-agent-tracker")),
        "transfer", "--source-session", session_id, "--harness", harness,
    ]
    if kind == "codex":
        command.extend(["--codex-instance", str(instance)])
    try:
        # Empty prompt and no compaction require captured context without an
        # additional provider call. The transfer command owns source cleanup.
        result = run_transfer_command(
            command, stdin=DEVNULL, check=False, timeout=45,
            env={
                **os.environ,
                "AGENT_COMMAND_CENTER_STATE_DIR": str(root),
                "CODEX_AGENT_TRACKER_STATE_DIR": str(root),
            },
        ).returncode
    except (OSError, TimeoutExpired):
        result = 1
    print(result)
    return result


def _scheduled_destination(current: str, target: str, ready: set[str]) -> str:
    """Select only a verified, runnable alternative to the source.

    Parameters: current - source badge; target - scheduled badge; ready - available destinations.
    Returns: the scheduled badge or an empty string while waiting.
    """
    print(f"current={current} target={target} ready={ready}")
    result = target if target != current and target in ready else ""
    print(result)
    return result


def _live_failover_source(tmux_name: str, current: str) -> bool:
    """Verify the exact source pane and its live Codex account before handoff.

    Parameters: tmux_name - registered tmux session name; current - expected source CLI tag.
    Returns: whether the pane is live and, for Codex, runs on the expected account.
    """
    print(f"tmux_name={tmux_name} current={current}")
    from tracker_sessions import _environ_from_pid

    try:
        pane = subprocess.run(
            ["tmux", "display-message", "-p", "-t", f"={tmux_name}:",
             "#{session_name} #{pane_dead} #{pane_pid}"],
            capture_output=True, text=True, timeout=1, check=False,
        )
    except (OSError, TimeoutExpired):
        print(False)
        return False
    fields = pane.stdout.split()
    if pane.returncode or len(fields) != 3 or fields[:2] != [tmux_name, "0"]:
        print(False)
        return False
    if not current.startswith("CX"):
        print(True)
        return True
    # A registry-only retarget can leave an older account running in the pane.
    # Check the native process binding, which is inherited from the real launch.
    pids = [fields[2]]
    while pids:
        pid = pids.pop()
        proc = Path("/proc") / pid
        try:
            executable = (proc / "exe").readlink().name
            if executable in {"codex", "codex-native"} or executable.startswith("codex-"):
                env = _environ_from_pid(int(pid))
                instance = current_instance_of_row({"kind": "codex", "launch_env": env})
                if instance:
                    result = f"CX{instance}" == current
                    print(result)
                    return result
            pids.extend((proc / "task" / pid / "children").read_text().split())
        except OSError:
            continue
    print(False)
    return False


def _earlier_reset_destination(
    current: str, scheduled: str, rotate: bool, candidates: Mapping[str, tuple[str, int]],
    blocked: set[str], eligible: set[str], quota: Mapping[str, Any], now: float, queued_until: float,
) -> str:
    """Find a permitted Codex reset strictly before both source wait deadlines.

    Parameters: current - source badge; scheduled - authorized target; rotate - allow other accounts;
        candidates - verified logins; blocked - exhausted badges; eligible - unrestricted badges;
        quota - poller snapshot; now - tick epoch; queued_until - pending pane deadline or zero.
    Returns: earliest eligible badge or an empty string to keep waiting.
    """
    print(f"current={current} scheduled={scheduled} rotate={rotate} candidates={candidates} "
          f"blocked={blocked} eligible={eligible} quota={object.__repr__(quota)} now={now} queued_until={queued_until}")
    result = ""
    if current.startswith("CX") and current in blocked:
        best = min(queued_until, _cx_reset_at(current, candidates, quota, now))
        for tag in candidates:
            if (tag == current or tag not in eligible or tag not in blocked
                    or not tag.startswith("CX") or (not rotate and tag != scheduled)):
                continue
            reset = _cx_reset_at(tag, candidates, quota, now)
            if now < reset < best or (result and reset == best and tag == scheduled):
                result, best = tag, reset
    print(result)
    return result


def auto_failover_once(
    registry_rows: list[Mapping[str, Any]],
    *,
    quota: Mapping[str, Any] | None = None,
    now: float | None = None,
    root: Path | None = None,
    tmux_has_session: Callable[[str], bool] | None = None,
    retarget_fn: Callable[[str, int], int] | None = None,
    queued_resets: Mapping[str, float] | None = None,
    still_queued: Callable[[str], bool] | None = None,
) -> list[dict[str, Any]]:
    """Run failover for live consoles with a saved or inherited destination.

    Thin wrapper delegating to _auto_failover_once_impl.
    Parameters: registry_rows, quota, now, root, tmux_has_session, retarget_fn, queued_resets, still_queued.
    Returns: the _auto_failover_once_impl result.
    """
    print(f"registry_rows={registry_rows}, quota={quota}, now={now}, root={root}, tmux_has_session={tmux_has_session}, retarget_fn={retarget_fn}, queued_resets={queued_resets}, still_queued={still_queued}", file=sys.stderr)
    _result = _auto_failover_once_impl(registry_rows, quota=quota, now=now, root=root, tmux_has_session=tmux_has_session, retarget_fn=retarget_fn, queued_resets=queued_resets, still_queued=still_queued)
    print(_result, file=sys.stderr)
    return _result

def _auto_failover_once_impl(
    registry_rows: list[Mapping[str, Any]],
    *,
    quota: Mapping[str, Any] | None = None,
    now: float | None = None,
    root: Path | None = None,
    tmux_has_session: Callable[[str], bool] | None = None,
    retarget_fn: Callable[[str, int], int] | None = None,
    queued_resets: Mapping[str, float] | None = None,
    still_queued: Callable[[str], bool] | None = None,
) -> list[dict[str, Any]]:
    """Run failover for live consoles with a saved or inherited destination.

    A published taskbar schedule always wins, including Off. Only older
    pollers without schedule fields need the registry copy of a route.

    Parameters: registry_rows - running or confirmed pending source rows; quota - optional
        status document; now - reference epoch; root - optional state root;
        tmux_has_session - injectable liveness probe; retarget_fn - injectable
        native CX retarget runner; queued_resets - confirmed pending deadlines by tmux name;
        still_queued - optional fresh pane check before switching.
    Returns: attempted switch records with session id, source, destination and status.
    """
    print(
        f"registry_rows={object.__repr__(registry_rows)} quota={object.__repr__(quota)} now={now} "
        f"root={root} tmux_has_session={tmux_has_session} retarget_fn={retarget_fn} "
        f"queued_resets={queued_resets} still_queued={still_queued}"
    )
    from tracker_sessions import TRANSFERRED_SOURCE_SESSION_TAG, get_session

    document = read_status() if quota is None else quota
    candidates = available_cli_instances(document)
    moment = time.time() if now is None else now
    registry_root = state_root(root)
    preference_root = registry_root if root is not None else None
    restricted = {f"CX{instance}" for instance in
                  codex_weekly_restrictions(document, now=moment, state_dir=registry_root)}
    eligible = set(candidates) - restricted
    preferred = target_cli_tag(preferred_codex_instance(preference_root))
    preferred = preferred if preferred in candidates and preferred not in restricted else ""
    performed: list[dict[str, Any]] = []
    pending = [
        row for row in registry_rows if isinstance(row, Mapping)
        and row.get("kind") in KIND_TO_CLI
        and TRANSFERRED_SOURCE_SESSION_TAG not in (row.get("session_tags") or ())
    ]
    for key, failed_at in list(_failed_transfers.items()):
        if moment - failed_at >= _FAILED_TRANSFER_RETRY_SECONDS:
            del _failed_transfers[key]
    if not candidates or (not pending and not preferred):
        print(performed)
        return performed
    blocked = {
        tag for tag, (kind, instance) in candidates.items()
        if instance_blocked(instance, document, now=moment, kind=kind)
    }
    _observe_cx_resets(preferred, candidates, blocked, document, moment, registry_root)
    floor_destination = (
        _weekly_floor_destination(candidates, blocked | restricted, document, moment)
        if restricted else ""
    )
    if tmux_has_session is None:
        # Skip closed bookmarks in bulk before checking the exact process binding.
        from stale_pane_monitor import list_live_acc_tmux_names

        live_names = set(list_live_acc_tmux_names(pending))
        pending = [row for row in pending if row.get("tmux_name") in live_names]
    for row in pending:
        session_id = str(row.get("id") or "")
        tmux_name = str(row.get("tmux_name") or "")
        current = current_cli_tag(row)
        if not session_id or not tmux_name or not current:
            continue
        source_kind = str(row["kind"])
        source_account = int(current[2:])
        scheduled, allow_5h, legacy = _taskbar_schedule(row, current, document, eligible)
        if not scheduled:
            continue
        target_tag = target_cli_tag(scheduled)
        priority_fallback = bool(preferred and legacy and target_tag == current)
        low_route = allow_5h and current.startswith("CX") and target_tag.startswith("CX")
        destination = _scheduled_destination(current, target_tag, eligible - blocked)
        if not low_route and current in restricted:
            destination = floor_destination
        elif not low_route and legacy:
            if priority_fallback:
                destination = cx_priority_fallback(current, preferred, candidates, blocked | restricted)
            destination = _cx_priority_destination(
                current, destination, preferred, candidates, blocked | restricted, document, moment, registry_root
            )
        # Check the final runnable target even if the sender only switches on exhaustion.
        # A queued move below waits for a new window before resuming.
        if destination and candidates[destination][0] == "codex":
            receiver = instance_entry(document["clis"]["codex"], candidates[destination][1])
            if (low_route or receiver.get("failover_on_5h") is True) and low_five_hour(
                receiver, moment, incoming=True
            ):
                destination = _redirect_from_5h_limited_target(
                    current, destination, low_route, candidates, eligible - blocked,
                    preferred, document, moment,
                )
                if not destination:
                    continue
        queued_until = (queued_resets or {}).get(tmux_name, 0)
        if not low_route and not destination and queued_until > moment:
            sources = candidates
            exhausted = blocked
            allowed = eligible
            if current in restricted:
                # The weekly floor removes even the source from the destination catalog.
                if not instance_blocked(source_account, document, now=moment):
                    continue
                sources = {**candidates, current: (source_kind, source_account)}
                exhausted = blocked | {current}
                allowed = eligible.intersection(_weekly_floor_candidates(candidates, document, moment))
            destination = _earlier_reset_destination(
                current, target_tag, priority_fallback,
                sources, exhausted, allowed, document, moment, queued_until,
            )
        if not destination:
            continue
        kind, instance = candidates[destination]
        native = current.startswith("CX") and kind == "codex"
        if native:
            early = low_route and current in candidates and low_five_hour(
                instance_entry(document["clis"]["codex"], source_account), moment,
            )
            if not early and current not in blocked and current not in restricted and (
                current in candidates or not instance_blocked(source_account, document, now=moment)
            ):
                continue
        else:
            env = row.get("launch_env") or {}
            model = str(row.get("observed_model") or env.get("CODEX_AGENT_MODEL_NAME") or "")
            if not provider_handoff_quota_exhausted(
                document, source_kind, source_account, model, moment, allow_5h,
            ):
                continue
        retry_key = (registry_root, session_id, current, destination)
        if retry_key in _failed_transfers:
            continue
        live = (tmux_has_session(tmux_name) if tmux_has_session is not None
                else _live_failover_source(tmux_name, current))
        if not live:
            continue
        if root is not None:
            latest = get_session(session_id, root=registry_root)
            if (not latest or latest.get("tmux_name") != tmux_name
                    or current_cli_tag(latest) != current
                    or any(latest.get(key) != row.get(key) for key in ACCOUNT_ROUTE_FIELDS)
                    or TRANSFERRED_SOURCE_SESSION_TAG in (latest.get("session_tags") or ())):
                continue
        queued = queued_until > moment
        if queued and still_queued is not None and not still_queued(tmux_name):
            continue
        if native:
            if retarget_fn:
                status = retarget_fn(session_id, instance)
            elif queued:
                status = _default_retarget(session_id, instance, queued=True)
            else:
                status = _default_retarget(session_id, instance)
        else:
            status = _transfer_to_cli(session_id, kind, instance, registry_root)
        if status != 0:
            _failed_transfers[retry_key] = moment
        performed.append({
            "session_id": session_id,
            "from_instance": int(current[2:]) if native else current,
            "to_instance": instance if native else destination,
            "status": status,
        })
    print(performed)
    return performed
