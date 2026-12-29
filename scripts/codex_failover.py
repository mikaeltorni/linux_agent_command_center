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

import acc_native
from codex_accounts import preferred_codex_instance, selected_instance_id
from rate_limit_timer import (
    KIND_IDENTITY_TAGS, KIND_TO_CLI, available_cli_instances, instance_entry,
    codex_quota_account_id, codex_weekly_quota, codex_weekly_restrictions, credit_blocked, read_status, select_window,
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
# A taskbar click rewrites the route instantly. Wait until the route has
# stayed unchanged this long so a double click can pass an intermediate
# destination without moving the console there.
TRANSFER_SETTLE_SECONDS = 2.0
CX_PRIORITY_RESET_SECONDS = 300
# Keep an observed reset pair across a poller refresh that replaces the earlier
# quota window before the preferred account's own deadline.
_priority_waits: dict[tuple[Path, str, str], int] = {}
_failed_transfers: dict[tuple[Path, str, str, str], float] = {}
# (state root, session id) -> (route signature, epoch it was first seen).
_settling_routes: dict[tuple[Path, str], tuple[tuple, float]] = {}


def _prune_settling_routes(registry_root: Path, keep: set[tuple[Path, str]]) -> None:
    """Drop stale settle timers for sessions no longer waiting to transfer.

    Parameters: registry_root - tracker state root for this tick;
        keep - active (root, session_id) keys still waiting in this tick.
    Returns: None.
    """
    print(f"registry_root={registry_root} keep={len(keep)}", file=sys.stderr)
    for key in [k for k in _settling_routes if k[0] == registry_root and k not in keep]:
        del _settling_routes[key]
    print(None, file=sys.stderr)


def _route_settled(key: tuple[Path, str], signature: tuple, moment: float) -> bool:
    """Report whether one console's transfer route has stayed unchanged long enough.

    Parameters: key - (state root, session id); signature - source, destination and
        schedule fields of the route; moment - current tick epoch.
    Returns: True once the same signature has been seen for TRANSFER_SETTLE_SECONDS.
    """
    print(f"key=<redacted> signature=<redacted> moment={moment}", file=sys.stderr)
    previous = _settling_routes.get(key)
    if previous is None or previous[0] != signature:
        _settling_routes[key] = (signature, moment)
        previous = _settling_routes[key]
    result = moment - previous[1] >= TRANSFER_SETTLE_SECONDS
    print(result, file=sys.stderr)
    return result


def state_root(state_dir: Path | None = None) -> Path:
    """Return the tracker state root, honoring the shared env precedence.

    Parameters: state_dir - optional explicit root override (tests).
    Returns: ``ACC_STATE_DIR``, else
        ``ACC_TRACKER_STATE_DIR``, else
        ``~/.local/state/codex-agent-tracker``.
    """
    print(f"state_dir={state_dir}")
    if state_dir is not None:
        result = Path(state_dir)
        print(result)
        return result
    root = (
        os.environ.get("ACC_STATE_DIR")
        or os.environ.get("ACC_TRACKER_STATE_DIR")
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
    try:
        legacy = int(str(row.get(FAILOVER_FIELD) or "0").strip() or "0")
    except (TypeError, ValueError):
        legacy = 0
    result = acc_native.call(None, "codex_failover", action="snapshot", check="target",
                             tag=row.get(CLI_FAILOVER_FIELD), legacy=legacy)
    print("target=<redacted>")
    return result


def current_instance_of_row(row: Mapping[str, Any]) -> int:
    """Resolve the Codex account recorded for a launch.

    Parameters: row - one ACC session registry entry.
    Returns: the pinned account or account matching a legacy launch home,
        or 0 when there is no recorded binding.
    """
    print(f"row={object.__repr__(row)}")
    launch_env = row.get("launch_env")
    env = launch_env if isinstance(launch_env, Mapping) else {}
    fields = dict(codex=str(row.get("kind") or "").strip().lower() == "codex",
                  explicit=str(env.get("ACC_CODEX_INSTANCE") or "").strip(),
                  home=str(env.get("CODEX_HOME") or "").strip())
    result = acc_native.call(None, "codex_failover", action="snapshot", check="identity", **fields)
    if result is None:
        from codex_accounts import load_registry

        registry = [(str(account.get("home") or ""), account.get("id"))
                    for account in load_registry()["instances"]]
        result = int(acc_native.call(None, "codex_failover", action="snapshot", check="identity",
                                     registry=registry, **fields))
    print("result=<redacted identity>")
    return result


def outline_id_for_row(row: Mapping[str, Any]) -> str:
    """Return the outline identity (note id or tmux name) of one registry row.

    Parameters: row - one ACC session registry entry.
    Returns: the launch env's in-progress note id, else the tmux session
        name, else an empty string.
    """
    print(f"row={object.__repr__(row)}")
    launch_env = row.get("launch_env") or {}
    note = launch_env.get("KBW_IN_PROGRESS_NOTE_ID") if isinstance(launch_env, dict) else None
    result = acc_native.call(None, "codex_failover", action="snapshot", check="outline",
                             note=str(note or ""), pane=str(row.get("tmux_name") or ""))
    print("result=<redacted outline>")
    return result


def current_cli_tag(row: Mapping[str, Any]) -> str:
    """Resolve the live identity used for the row's quota and banner.

    Parameters: row - one ACC registry entry.
    Returns: the current account badge, or an empty string for unsupported kinds.
    """
    print(f"row={object.__repr__(row)}")
    kind = str(row.get("kind") or "").strip().lower()
    tag = acc_native.call(
        None, "codex_failover", action="snapshot", check="badge", codex=kind == "codex",
        instance=current_instance_of_row(row) if kind == "codex" else 0,
        prefix=KIND_IDENTITY_TAGS.get(kind, "") if kind in KIND_TO_CLI else "",
    )
    print("tag=<redacted>")
    return tag


def _taskbar_schedule(
    row: Mapping[str, Any], current: str, status: Mapping[str, Any], eligible: set[str],
) -> tuple[int | str, bool, bool]:
    """Read the exact source tile, distinguishing Off from an older poller.

    Parameters: row - registry binding; current - source badge; status - poller snapshot;
        eligible - verified destinations outside the weekly restriction.
    Returns: destination (zero for Off), five-hour trigger and whether legacy routing applies.
    """
    print("row=<redacted> current=<redacted> status=<redacted> eligible=<redacted>")
    kind = row.get("kind")
    clis = status.get("clis")
    cli = clis.get(KIND_TO_CLI.get(kind)) if isinstance(clis, Mapping) else None
    cli = cli if isinstance(cli, Mapping) else {}
    source = int(current[2:]) if current else 0
    account = instance_entry(cli, source)
    result = tuple(acc_native.call(
        None, "codex_failover", action="snapshot", check="schedule", current=current,
        enabled=cli.get("enabled") is True,
        verified=kind != "codex" or codex_quota_account_id(cli, account) == source,
        published="failover_target" in account, target=account.get("failover_target"),
        peer_schedules=["failover_target" in peer for peer in cli.get("instances") or ()
                        if isinstance(peer, Mapping)],
        early=account.get("failover_on_5h") is True, eligible=sorted(eligible),
        fallback=session_failover_target(row), legacy_early=row.get(FAILOVER_ON_5H_FIELD) is True,
    ))
    print("result=<redacted schedule>")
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
    accounts = _route_accounts(candidates, blocked, set(), document, moment, preferred, None)
    result: dict[str, int | str] = {}
    for row in registry_rows:
        if not isinstance(row, Mapping):
            continue
        current = current_cli_tag(row)
        target, allow_5h, legacy = _taskbar_schedule(row, current, document, eligible)
        if target and current:
            selected = acc_native.call(
                None, "codex_failover", action="route", current=current, preferred=preferred,
                accounts=accounts, scheduled=target, allow_5h=allow_5h, legacy=legacy,
                badge=True, restricted=False, source_blocked=False, source_reset=0,
                queued_until=0, tolerance=CX_PRIORITY_RESET_SECONDS, now=moment,
            )
            outline_id = outline_id_for_row(row)
            if selected and outline_id:
                result[outline_id] = selected
    print(f"targets={len(result)}")
    return result


def _reserve_windows(account: Mapping[str, Any]) -> list[dict]:
    """Project only numeric quota inputs needed for reserve decisions.
    Parameters: account - quota snapshot.
    Returns: relevant window fields without account metadata.
    """
    print("account=<redacted>", file=sys.stderr)
    result = [{key: window.get(key) for key in ("label", "used_percent", "resets_at")}
              for window in account.get("windows") or () if isinstance(window, Mapping)]
    print(f"windows={len(result)}", file=sys.stderr)
    return result


def _route_accounts(candidates, blocked, restricted, quota, now, preferred, root):
    """Project verified readings once for all sessions in a tick.
    Parameters: candidates - logins; blocked - exhausted tags; restricted - weekly exclusions;
        quota - poller snapshot; now - epoch; preferred - priority tag; root - state path or None for badges.
    Returns: routing inputs without session or authentication data.
    """
    print(f"candidates=<redacted> blocked=<redacted> restricted=<redacted> quota=<redacted> "
          f"now={now} preferred=<redacted> root={root}", file=sys.stderr)
    cli = (quota.get("clis") or {}).get("codex") or {}
    balances = _weekly_floor_candidates(candidates, quota, now) if restricted else {}
    result = []
    for tag, (kind, instance) in candidates.items():
        codex = kind == "codex"
        account = instance_entry(cli, instance) if codex else {}
        resets = codex and root is not None
        result.append(dict(
            tag=tag, instance=instance, codex=codex, restricted=tag in restricted,
            blocked=tag in blocked, balance=balances.get(tag), windows=_reserve_windows(account),
            protect=account.get("failover_on_5h") is True,
            reset=_cx_reset_at(tag, candidates, quota, now) if resets else 0,
            previous_reset=_cx_reset_at(tag, candidates, quota, now - CX_PRIORITY_RESET_SECONDS)
            if resets and preferred else 0, remembered=_priority_waits.get((root, preferred, tag)),
        ))
    print(f"accounts={len(result)}", file=sys.stderr)
    return result


def low_five_hour(account: Mapping[str, Any], now: float, *, incoming: bool = False) -> bool:
    """Check the active five-hour reserve, including its boundary for incoming work.
    Parameters: account - exact poller snapshot; now - epoch seconds; incoming - check a new transfer.
    Returns: whether the reserve applies.
    """
    print(f"account=<redacted> now={now} incoming={incoming}")
    result = acc_native.call(None, "codex_failover", action="reserve",
                             windows=_reserve_windows(account), now=now, incoming=incoming)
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
    print(f"instance=<redacted> status=<redacted> now={now} kind={kind} model=<redacted>")
    document = read_status() if status is None else status
    clis = document.get("clis")
    cli = clis.get(KIND_TO_CLI.get(kind)) if isinstance(clis, Mapping) else None
    scoped = instance_entry(cli, instance) if isinstance(cli, Mapping) else {}
    enabled = isinstance(cli, Mapping) and cli.get("enabled") is not False
    verified = kind != "codex" or (
        isinstance(cli, Mapping) and codex_quota_account_id(cli, scoped) == instance
    )
    blocked = False
    if acc_native.call(
        None, "codex_failover", action="snapshot", check="timer", enabled=enabled,
        verified=verified, stale=bool(scoped.get("stale")), authenticated=scoped.get("authenticated") is not False,
    ):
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
    print(f"tag=<redacted> candidates=<redacted> quota=<redacted> now={now}", file=sys.stderr)
    instance = candidates[tag][1]
    account = instance_entry(quota.get("clis", {}).get("codex", {}), instance)
    windows = account.get("windows")
    readings = [selected for window in (windows if isinstance(windows, list) else ())
                if (selected := select_window([window], now))]
    result = acc_native.call(
        None, "codex_failover", action="snapshot", check="reset",
        credit_blocked=credit_blocked(account.get("credits")),
        readings=[(int(float(window["resets_at"])), left == 0) for window, left in readings],
    )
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
    result = acc_native.call(
        None, "codex_failover", action="weekly",
        balances=[(tag, left, candidates[tag][1]) for tag, left in balances.items() if tag not in blocked],
    )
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
        destination = acc_native.call(
            None, "codex_failover", action="launch", current=current_tag, preferred=priority_tag,
            tolerance=CX_PRIORITY_RESET_SECONDS,
            accounts=[
                {"tag": tag, "reset": _cx_reset_at(tag, candidates, quota, now),
                 "blocked": instance_blocked(instance, quota, now=now)}
                for tag, (_, instance) in candidates.items() if tag.startswith("CX")
            ],
        )
        if destination:
            result = candidates[destination][1]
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
    from codex_accounts import run_instance_command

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
                "ACC_STATE_DIR": str(root),
                "ACC_TRACKER_STATE_DIR": str(root),
            },
        ).returncode
    except (OSError, TimeoutExpired):
        result = 1
    print(result)
    return result


def _live_failover_source(tmux_name: str, current: str) -> bool:
    """Verify the exact source pane and its live Codex account before handoff.

    Parameters: tmux_name - registered tmux session name; current - expected source CLI tag.
    Returns: whether the pane is live and, for Codex, runs on the expected account.
    """
    print("tmux_name=<redacted> current=<redacted>")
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
    pane_pid = acc_native.call(
        None, "codex_failover", action="snapshot", check="pane",
        name=tmux_name, output=pane.stdout, status=pane.returncode,
    )
    if not pane_pid:
        print(False)
        return False
    if not current.startswith("CX"):
        print(True)
        return True
    # A registry-only retarget can leave an older account running in the pane.
    # Check the native process binding, which is inherited from the real launch.
    pids = [str(pane_pid)]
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
    Parameters: registry_rows - live rows; quota - snapshot; now - tick epoch; root - state directory;
        tmux_has_session - liveness probe; retarget_fn - switch callback; queued_resets - pane deadlines;
        still_queued - pending turn probe.
    Returns: the _auto_failover_once_impl result.
    """
    print(f"registry_rows={object.__repr__(registry_rows)}, quota={object.__repr__(quota)}, now={now}, root={root}, tmux_has_session={tmux_has_session}, retarget_fn={retarget_fn}, queued_resets={queued_resets}, still_queued={still_queued}", file=sys.stderr)
    _result = _auto_failover_once_impl(registry_rows, quota=quota, now=now, root=root, tmux_has_session=tmux_has_session, retarget_fn=retarget_fn, queued_resets=queued_resets, still_queued=still_queued)
    print(f"attempts={len(_result)}", file=sys.stderr)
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
    A route must stay unchanged for TRANSFER_SETTLE_SECONDS before it runs,
    so repeated taskbar clicks transfer only to the final destination.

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
        f"queued_resets=<redacted> still_queued={still_queued}"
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
        _prune_settling_routes(registry_root, set())
        print(f"attempts={len(performed)}", file=sys.stderr)
        return performed
    blocked = {
        tag for tag, (kind, instance) in candidates.items()
        if instance_blocked(instance, document, now=moment, kind=kind)
    }
    _observe_cx_resets(preferred, candidates, blocked, document, moment, registry_root)
    accounts = _route_accounts(candidates, blocked, restricted, document, moment, preferred, registry_root)
    if tmux_has_session is None:
        # Skip closed bookmarks in bulk before checking the exact process binding.
        from stale_pane_monitor import list_live_acc_tmux_names

        live_names = set(list_live_acc_tmux_names(pending))
        pending = [row for row in pending if row.get("tmux_name") in live_names]
    waiting_settle_keys: set[tuple[Path, str]] = set()
    for row in pending:
        session_id = str(row.get("id") or "")
        tmux_name = str(row.get("tmux_name") or "")
        current = current_cli_tag(row)
        if not session_id or not tmux_name or not current:
            continue
        source_kind = str(row["kind"])
        source_account = int(current[2:])
        scheduled, allow_5h, legacy = _taskbar_schedule(row, current, document, eligible)
        settle_key = (registry_root, session_id)
        if not scheduled:
            _settling_routes.pop(settle_key, None)
            continue
        queued_until = (queued_resets or {}).get(tmux_name, 0)
        source_blocked = current in blocked or (
            current not in candidates and source_kind == "codex"
            and instance_blocked(source_account, document, now=moment)
        )
        source_reset = 0
        if source_blocked and queued_until > moment and source_kind == "codex":
            sources = {**candidates, current: (source_kind, source_account)}
            source_reset = _cx_reset_at(current, sources, document, moment)
        destination = acc_native.call(
            None, "codex_failover", action="route", current=current, preferred=preferred,
            accounts=accounts, scheduled=scheduled, allow_5h=allow_5h, legacy=legacy,
            badge=False, restricted=current in restricted, source_blocked=source_blocked,
            source_reset=source_reset, queued_until=queued_until, tolerance=CX_PRIORITY_RESET_SECONDS,
            now=moment,
        )
        if not destination:
            _settling_routes.pop(settle_key, None)
            continue
        kind, instance = candidates[destination]
        native = current.startswith("CX") and kind == "codex"
        if not native:
            env = row.get("launch_env") or {}
            model = str(row.get("observed_model") or env.get("ACC_MODEL_NAME") or "")
            if not provider_handoff_quota_exhausted(
                document, source_kind, source_account, model, moment, allow_5h,
            ):
                _settling_routes.pop(settle_key, None)
                continue
        retry_key = (registry_root, session_id, current, destination)
        if retry_key in _failed_transfers:
            continue
        signature = (current, destination, scheduled, allow_5h,
                     *(str(row.get(key)) for key in ACCOUNT_ROUTE_FIELDS))
        if not _route_settled(settle_key, signature, moment):
            waiting_settle_keys.add(settle_key)
            continue
        live = (tmux_has_session(tmux_name) if tmux_has_session is not None
                else _live_failover_source(tmux_name, current))
        if not live:
            continue
        if root is not None:
            latest = get_session(session_id, root=registry_root) or {}
            if not acc_native.call(
                None, "codex_failover", action="snapshot", check="binding",
                expected=[tmux_name, current, *(row.get(key) for key in ACCOUNT_ROUTE_FIELDS)],
                latest=[latest.get("tmux_name"), current_cli_tag(latest),
                        *(latest.get(key) for key in ACCOUNT_ROUTE_FIELDS)],
                transferred=TRANSFERRED_SOURCE_SESSION_TAG in (latest.get("session_tags") or ()),
            ):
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
        _settling_routes.pop(settle_key, None)
        if status != 0:
            _failed_transfers[retry_key] = moment
        performed.append({
            "session_id": session_id,
            "from_instance": int(current[2:]) if native else current,
            "to_instance": instance if native else destination,
            "status": status,
        })
    _prune_settling_routes(registry_root, waiting_settle_keys)
    print(f"attempts={len(performed)}", file=sys.stderr)
    return performed
