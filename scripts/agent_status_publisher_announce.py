"""agent_status_publisher.py — rate-limit and finished/question announcements.
"""
from __future__ import annotations
import sys

import fcntl
import acc_native
import os
import re
import shutil
import subprocess
from contextlib import closing, contextmanager, nullcontext
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping
from agent_phase_resolve import (
    PHASE_DONE,
    PHASE_DRAFT,
    PHASE_ATTN,
    DEFAULT_IDLE_DONE_THRESHOLD_SECONDS,
    DEFAULT_INACTIVE_DONE_SECONDS,
    LifecycleDecision,
    PHASE_INTERRUPTED,
    PHASE_RUNNING,
    PHASE_STOPPED,
    POSITIVE_RUN_EVIDENCE_REASONS,
    REASON_RECENT_PANE_ACTIVITY,
    codex_footer_elapsed_seconds,
    codex_footer_reasoning_effort,
    live_text_box_present,
    live_text_box_has_draft,
    pane_has_active_goal,
    pane_completed_footer,
    resolve_last_activity_at,
    require_task_start,
    strip_live_text_box_draft,
)
from rate_limit_timer import (
    codex_weekly_restrictions,
    is_rate_limit_error,
    provider_quota_exhausted,
    read_status as read_rate_limit_status,
    terminal_banners_for_entries,
    timer_for_kind,
    window_phase,
)
from stale_pane_monitor import (
    _agents_by_feature_key,
    capture_pane_tail,
    codex_resume_seconds,
    list_acc_tmux_session_starts,
    list_live_acc_tmux_names,
    stale_pane_message,
    pane_model_at_capacity,
    parse_iso_timestamp,
)




def rate_limit_announcement_deadline(row: dict, status: dict, at: datetime, *, capture: Callable[[str], str | None] = capture_pane_tail, model: str = "") -> float | None:
    """Resolve genuine throttling evidence and its optional reset deadline.

    Parameters: row - published lifecycle entry; status - account quota document;
        at - reference UTC instant; capture - pane reader for provider error evidence;
        model - session model scoping provider quota pools such as Antigravity's.
    Returns: reset epoch, zero for a limit without timing, or None without evidence.
    """
    print(f"row=<session> status={object.__repr__(status)} at={at} capture={capture} model={model}", file=sys.stderr)
    result = None
    if row.get("phase") == "RATE" and "rate_speech_deadline" in row:
        deadline = row["rate_speech_deadline"]
        if deadline is not None and (deadline == 0 or deadline > at.timestamp()):
            result = deadline
    elif row.get("phase") == "RATE":
        reason = row.get("phase_reason")
        if reason == "auto-continue-reset":
            try:
                deadline = datetime.fromisoformat(row.get("queued_reset_at") or "").timestamp()
                if deadline > at.timestamp():
                    result = deadline
            except (TypeError, ValueError):
                pass
        elif reason == "rate-limit-poller":
            timer = timer_for_kind(
                str(row.get("kind") or ""), instance=row.get("codex_instance"),
                status=status, now=at.timestamp(), model=model,
            )
            if timer is not None:
                result = float(timer.deadline)
        elif reason == "provider-error":
            pane = capture(str(row.get("tmux_name") or ""))
            if pane is not None:
                error = provider_error_message(pane)
                if error and is_rate_limit_error(error):
                    result = 0.0
    print(result, file=sys.stderr)
    return result


def rate_limit_instance_key(row: dict) -> str:
    """Identify the shared harness account independently of terminal sessions.

    Parameters: row - lifecycle identity containing kind and optional CX account.
    Returns: stable harness/account key matching the terminal's instance identity.
    """
    print("row=<session>", file=sys.stderr)
    result = acc_native.call(None, "quota_alert", action="key",
                             row={"kind": row.get("kind"), "codex_instance": row.get("codex_instance")})
    print("result=<account>", file=sys.stderr)
    return result


def rate_limit_announcement_text(row: dict, deadline: float, at: datetime) -> str:
    """Compose a concise harness/account message with known reset timing.

    Parameters: row - lifecycle identity;
        deadline - reset epoch or zero when unknown; at - reference UTC instant.
    Returns: complete spoken rate-limit message.
    """
    print(f"row=<session> deadline={deadline} at={at}", file=sys.stderr)
    result = acc_native.call(
        None, "quota_alert", action="message", now=round(at.timestamp() * 1_000_000),
        row={"kind": row.get("kind"), "codex_instance": row.get("codex_instance"),
             "rate_speech_deadline": deadline})
    print("result=<alert>", file=sys.stderr)
    return result


def rate_limit_clock_speech(deadline: float) -> str:
    """Express a local 24-hour reset time clearly for the speech engine.

    Parameters: deadline - reset instant as epoch seconds.
    Returns: naturally spoken 24-hour clock wording.
    """
    print(f"deadline={deadline}", file=sys.stderr)
    local = datetime.fromtimestamp(deadline)
    result = acc_native.call(None, "quota_alert", action="clock", hour=local.hour, minute=local.minute)
    print(result, file=sys.stderr)
    return result


def rate_limit_speech_text(message: str, deadline: float, at: datetime) -> str:
    """Convert the logged reset clock to speech-friendly wording.

    Parameters: message - alert containing a digital clock if timed; deadline - reset epoch or zero; at - reference UTC instant.
    Returns: spoken rate-limit alert.
    """
    print(f"message=<alert> deadline={deadline} at={at}", file=sys.stderr)
    result = message
    if deadline and deadline > at.timestamp():
        digital_clock = datetime.fromtimestamp(deadline).strftime("%H:%M")
        result = message.removesuffix(f"at {digital_clock}.") + f"at {rate_limit_clock_speech(deadline)}."
    print("result=<alert>", file=sys.stderr)
    return result


def completion_running_tokens(
    entries: list[dict[str, Any]], *, was_running: bool, previous_tokens: list[str],
) -> set[str]:
    """Find the sessions that start or sustain a completion cycle.

    Parameters: entries - current lifecycle rows; was_running - whether a cycle is armed;
        previous_tokens - session identities from the last running observation.
    Returns: active work identities and turns held by model capacity or a pending answer.
    """
    print(f"entries=<status> was_running={was_running} previous_tokens=<tokens>", file=sys.stderr)
    running = set(acc_native.call(None, "completion", action="tokens", entries=entries,
                                  running=was_running, previous=previous_tokens))
    print("result=<tokens>", file=sys.stderr)
    return running


def claim_all_agents_finished(
    snapshot: dict[str, Any],
    *,
    state_dir: Path | None = None,
    awaiting_hooks: dict[str, str] | None = None,
    completed_hook: tuple[str, str] | None = None,
) -> bool | str | dict | None:
    """Claim the end of an observed work cycle once, allowing time for a native end hook.

    Parameters: snapshot - timestamped lifecycle rows; state_dir - isolated tracker directory; awaiting_hooks - voiced turns awaiting end hooks; completed_hook - token and start time of the delivered end hook.
    Returns: True for a generic claim, a rate-limited row or timed-out hook token for a combined claim, False without a claim, or None when this hook was already covered.
    """
    print(f"snapshot=<status> state_dir={state_dir} awaiting_hooks=<hooks> completed_hook=<hook>", file=sys.stderr)
    stamp = parse_iso_timestamp(snapshot.get("updated_at")) or datetime.now(timezone.utc)
    result = acc_native.call(
        None, "completion", action="claim", root=str(state_dir or default_state_dir()),
        entries=snapshot.get("entries", []), hooks=list((awaiting_hooks or {}).items()),
        completed=completed_hook, now=round(stamp.timestamp() * 1_000_000))
    print("result=<claim>", file=sys.stderr)
    return result


DEFAULT_RETARGET_HOLD_SECONDS = 15.0


def hold_completion_for_retarget(
    tmux_name: str,
    *,
    state_dir: Path | None = None,
    now: datetime | None = None,
    duration_seconds: float = DEFAULT_RETARGET_HOLD_SECONDS,
) -> None:
    """Hold running-to-zero completion claims while a retargeted pane respawns.

    Parameters: tmux_name - live pane being respawned; state_dir - isolated tracker directory;
        now - optional UTC observation clock; duration_seconds - hold window, or <= 0 to clear.
    Returns: None.
    """
    print(f"tmux_name=<pane> state_dir={state_dir} now={now} duration_seconds={duration_seconds}", file=sys.stderr)
    stamp = now or datetime.now(timezone.utc)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    acc_native.call(
        None, "completion", action="hold", root=str(state_dir or default_state_dir()),
        tmux_name=str(tmux_name or ""), now=round(stamp.timestamp() * 1_000_000),
        duration_micros=round(float(duration_seconds) * 1_000_000),
    )
    print(None, file=sys.stderr)


def prepare_retarget_completion_hold(
    entry: Mapping[str, Any],
    tmux_name: str,
    *,
    state_dir: Path | None = None,
    retry_queued_turn: bool = False,
) -> bool:
    """Arm a bounded retarget completion hold when a live Codex pane is resuming active work.

    Parameters: entry - destination session registry row; tmux_name - live pane being replaced;
        state_dir - isolated tracker directory; retry_queued_turn - explicit continuation of an open or queued turn.
    Returns: True when a completion hold was recorded for the respawn.
    """
    print(f"entry=<private> tmux_name=<pane> state_dir={state_dir} retry_queued_turn={retry_queued_turn}", file=sys.stderr)
    kind = str(entry.get("kind") or "").strip().lower()
    resuming = bool(tmux_name) and kind == "codex" and (
        bool(retry_queued_turn) or codex_thread_has_active_goal(dict(entry))
    )
    if resuming:
        hold_completion_for_retarget(tmux_name, state_dir=state_dir)
    print(resuming, file=sys.stderr)
    return resuming


def hook_running_snapshot(state: dict[str, Any], *, state_dir: Path | None = None) -> dict[str, Any]:
    """Overlay synchronous hook state on the latest shared lifecycle view.

    Parameters: state - locked tracker state after a hook; state_dir - tracker directory.
    Returns: timestamped running rows, preserving untracked sessions, blocked statuses and current goal deferrals.
    """
    print(f"state=<tracker> state_dir={state_dir}", file=sys.stderr)
    snapshot = read_status_snapshot(snapshot_path(state_dir or default_state_dir()))
    rows = acc_native.call(None, "completion", action="snapshot", state=_completion_agents(state),
                           snapshot={"updated_at": snapshot.get("updated_at"), "entries": snapshot.get("entries", [])},
                           now=round(datetime.now(timezone.utc).timestamp() * 1_000_000))
    result = {"updated_at": datetime.now(timezone.utc).isoformat(), "entries": rows}
    print("result=<snapshot>", file=sys.stderr)
    return result


def all_agents_finished_message(completion_message: str) -> str:
    """Build one announcement from optional final-agent completion text.

    Parameters: completion_message - final agent's spoken completion text.
    Returns: punctuated text for a single announcement.
    """
    print("completion_message=<message>", file=sys.stderr)
    result = acc_native.call(None, "completion", action="message", message=completion_message)
    print("result=<message>", file=sys.stderr)
    return result


def announce_finished_transition(
    state: dict[str, Any],
    snapshot: dict[str, Any],
    state_dir: Path,
    completion_text: Callable[[dict[str, Any]], str] | None = None,
    *,
    guard_tracker_write: bool = False,
) -> bool:
    """Queue a running-to-zero announcement from a lifecycle observer.

    Parameters: state - tracker's lifecycle state; snapshot - current phases;
        state_dir - tracker directory; completion_text - optional final-agent wording resolver;
        guard_tracker_write - defer the claim while a tracker transaction is open.
    Returns: True after observing the transition, or False if the tracker is writing.
    """
    print(f"state={object.__repr__(state)} snapshot={object.__repr__(snapshot)} state_dir={state_dir} completion_text={completion_text} guard_tracker_write={guard_tracker_write}", file=sys.stderr)
    awaiting_hooks = awaiting_finish_hooks(state, snapshot)
    with ((state_dir / "state.lock").open("a+") if guard_tracker_write else nullcontext()) as tracker_lock:
        if tracker_lock is not None:
            try:
                # The scanner can arm the speech ledger before saving the
                # active turn. Let the writer or a later poll observe saved
                # state while display updates continue.
                fcntl.flock(tracker_lock.fileno(), fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                print(False, file=sys.stderr)
                return False
        claim = claim_all_agents_finished(
            snapshot, state_dir=state_dir, awaiting_hooks=awaiting_hooks,
        )
    if isinstance(claim, dict):
        agent = state.get("agents", {}).get(claim.get("run_token")) or {}
        at = parse_iso_timestamp(snapshot["updated_at"])
        deadline = claim["rate_speech_deadline"]
        message = rate_limit_announcement_text(claim, deadline, at)
        announce_zero_running_agents(state_dir, rate_limit_speech_text(message, deadline, at),
                                     agent.get("voice", ""), rate_limited=True)
    elif isinstance(claim, str):
        agent = state.get("agents", {}).get(claim) or state["retired_end_hook_agents"][claim]
        message = completion_text(agent) if completion_text else agent.get("completion_message", "")
        announce_zero_running_agents(state_dir, message, agent.get("voice", ""))
    elif claim:
        announce_zero_running_agents(state_dir)
    print(True, file=sys.stderr)
    return True


def announce_zero_running_agents(state_dir: Path, completion_message: str = "", voice: str = "", *, rate_limited: bool = False) -> None:
    """Queue the global completion sentence without delaying lifecycle polling.

    Parameters: state_dir - tracker directory owning mute, speed and volume controls; completion_message - optional last-agent text; voice - optional final agent voice; rate_limited - speak a rate notice after the finish prefix.
    Returns: None.
    """
    print(f"state_dir={state_dir} completion_message={completion_message} voice={voice} rate_limited={rate_limited}", file=sys.stderr)
    message = (f"All agents finished. {completion_message}" if rate_limited
               else all_agents_finished_message(completion_message))
    local = Path.home() / ".local/bin/agent-tts"
    engine = str(local) if local.is_file() else shutil.which("agent-tts")
    if engine:
        environment = dict(os.environ)
        environment["ACC_TRACKER_STATE_DIR"] = str(state_dir)
        environment["ATTS_STATE_DIR"] = os.environ.get("ATTS_STATE_DIR") or str(state_dir)
        environment["ATTS_ANNOUNCE_WORKSPACE"] = "0"
        # Observer claims carry no native turn identity. Keep the engine's
        # replay guard even when the launching process inherited a bypass.
        environment.pop("ATTS_PLAYBACK_ALREADY_DEDUPED", None)
        try:
            subprocess.Popen(
                [engine, "announce", "--event", "finish", "--completion-message", message,
                 "--voice", voice or os.environ.get("CODEX_TTS_VOICE") or os.environ.get("CODEX__TTS_VOICE") or "af_aoede"],
                env=environment, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, start_new_session=True,
            )
        except OSError:
            pass  # An unavailable engine never prevents lifecycle publication.
    print(None, file=sys.stderr)


def announce_terminal_question(registry_entry: dict[str, Any], state_dir: Path) -> None:
    """Queue shared clarification speech with the asking terminal as its context.

    Parameters: registry_entry - asking session's metadata; state_dir - tracker
        state used by the speech engine for shared audio settings.
    Returns: None after queuing speech or when the engine is unavailable.
    """
    print(f"registry_entry={object.__repr__(registry_entry)} state_dir={state_dir}", file=sys.stderr)
    local = Path.home() / ".local/bin/agent-tts"
    engine = str(local) if local.is_file() else shutil.which("agent-tts")
    if engine:
        environment = dict(os.environ)
        environment["ACC_TRACKER_STATE_DIR"] = str(state_dir)
        environment["ATTS_STATE_DIR"] = os.environ.get("ATTS_STATE_DIR") or str(state_dir)
        environment.pop("WINDOWID", None)
        environment.pop("TMUX_PANE", None)
        environment["TMUX"] = environment.get("TMUX") or "tracked"
        name = str(registry_entry.get("tmux_name") or "")
        try:
            result = subprocess.run(
                ["tmux", "display-message", "-p", "-t", f"={name}:", "#{pane_id}"],
                capture_output=True, text=True, check=False, timeout=1,
            )
            pane = result.stdout.strip()
            if result.returncode == 0 and re.fullmatch(r"%\d+", pane):
                environment["TMUX_PANE"] = pane
        except (OSError, subprocess.TimeoutExpired):
            pass  # The engine can still speak with an unknown workspace.
        launch_env = registry_entry.get("launch_env") or {}
        voice = (str(launch_env.get("CLAUDE_CLARIFY_VOICE") or "").strip()
                 or os.environ.get("CLAUDE_CLARIFY_VOICE", "").strip() or "af_jessica")
        project = str(registry_entry.get("project_name") or "")
        path = str(registry_entry.get("project_path") or "")
        if registry_entry.get("kind") == "claude":
            # Claude's own hook asks seconds later and names the folder. Matching its
            # words lets the engine drop that repeat.
            project = Path(path).name or project
        try:
            subprocess.Popen(
                [engine, "clarify", "--voice", voice,
                 "--project-name", project, "--project-path", path],
                env=environment, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, start_new_session=True,
            )
        except OSError:
            pass
    print(None, file=sys.stderr)


def announce_new_questions(registry_rows, previous_questions, quiet, pane_store, snapshot, base):
    """Speak once when a supported terminal starts waiting for an answer.

    Parameters: registry_rows - tracked sessions; previous_questions - already waiting names;
        quiet - muted names; pane_store - current waits; snapshot - published rows; base - tracker state path.
    Returns: None.
    """
    print(f"registry_rows={object.__repr__(registry_rows)} previous_questions={previous_questions} quiet={quiet} "
          f"pane_store={object.__repr__(pane_store)} snapshot={object.__repr__(snapshot)} base={base}", file=sys.stderr)
    for session in registry_rows:
        name = session.get("tmux_name")
        row = snapshot["by_tmux"].get(name, {})
        # Between turns, Claude's dialogs are menus the user opened, such as /model.
        if session.get("kind") == "claude" and not row.get("active_turn"):
            continue
        if (session.get("kind") in {"claude", "vibe", "antigravity"}
                and name not in previous_questions and name not in quiet
                and pane_store.get(name, {}).get("awaiting_user_answer")
                and row.get("phase_reason") == AWAITING_USER_ANSWER):
            announce_terminal_question(session, base)
    print(None, file=sys.stderr)
