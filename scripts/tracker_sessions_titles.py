"""tracker_sessions.py — tmux window title set/rescan and kitty client title helpers.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tty
import unicodedata

from acc_native import call as _title_call
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from acc_logging_utils import get_logger, log_call, report_failure
from acc_workspace_placement import (
    current_window_id,
    current_window_wm_class,
    default_placement_monitor,
    place_terminal_process,
    resolve_project_placement,
    schedule_terminal_placement,
    schedule_window_placement,
)
from acc_session_monitors import read_monitor_layout, remember_session_monitors, saved_monitor_target
from session_worktree import (
    latest_codex_effort_checkpoint,
    latest_worktree_for_kind,
    linked_worktrees_for_kind,
    linked_worktree_root,
    workflow_review_worktrees,
    vibe_projection_checkpoint,
    with_worktree_count_mark,
)
from tracker_project_context import (
    build_window_title,
    clean_title_prompt,
    default_project_root,
    prompt_title_with_git_context,
    window_title_description,
)




def session_window_title(entry: dict[str, Any], *, max_length: int = 255) -> str:
    """Build the terminal title from the current editing turn when available.

    Parameters: entry - saved ACC session row; max_length - maximum terminal title length.
    Returns: the terminal title with description and linked checkout context.
    """
    print(f"entry={object.__repr__(entry)} max_length={max_length}", file=sys.stderr)
    summary = " ".join(str(entry.get("summary") or "(no summary)").split())
    project_path = str(entry.get("project_path") or "").strip()
    if not project_path:
        project_path = str(entry.get("project_name") or "").strip()
    declared = workflow_review_worktrees(entry)
    worktree_path = declared[0] if declared else _session_worktree_path(entry)
    title = build_window_title(
        summary,
        project_path,
        worktree_path=worktree_path,
    )
    runtime_id = str(entry.get("runtime_session_id") or "").strip()
    kind = str(entry.get("kind") or "").strip()
    if declared:
        title = with_worktree_count_mark(title, len(declared))
    elif runtime_id and kind in CODEX_STYLE_RESUME_KINDS | TRANSCRIPT_WORKTREE_KINDS:
        launch_env = dict(entry.get("launch_env") or {})
        roots = set(
            linked_worktrees_for_kind(
                kind, runtime_id, project_path, str(launch_env.get("CODEX_HOME") or "")
            )
        )
        active_root = linked_worktree_root(worktree_path)
        if active_root:
            roots.add(active_root)
        title = with_worktree_count_mark(title, len(roots))
    result = _sanitize_window_title(title, max_length=max_length)
    print("result=<redacted title>", file=sys.stderr)
    return result


def _session_worktree_path(entry: dict[str, Any]) -> str:
    """Return the directory used for a session title's worktree label.

    Priority:
    1. A live pane that is itself rooted in a linked worktree. This is the
       strongest signal for agents launched directly inside their worktree.
    2. Structured transcript evidence (Codex tool ``workdir``, exec ``cmd``,
       and apply-patch paths; Claude/Grok tool targets). ACC harness
       processes normally remain at their launch checkout while tools work
       elsewhere, so a live *main-checkout* pane must not mask this evidence.
       A resolver result equal to the launch path also counts when that path
       is itself a linked worktree, as with context-transfer receivers.
    3. Live pane cwd or launch ``project_path`` fallback.
    """
    project_path = str(entry.get("project_path") or "").strip()
    tmux_name = str(entry.get("tmux_name") or "").strip()
    pane_cwd = ""
    if tmux_name and tmux_has_session(tmux_name):
        pane_cwd = tmux_pane_cwd(tmux_name)
        if pane_cwd:
            try:
                resolved = str(Path(pane_cwd).expanduser().resolve())
            except OSError:
                resolved = pane_cwd
            pane_cwd = resolved
            pane_worktree = linked_worktree_root(pane_cwd)
            if pane_worktree:
                logger.debug(
                    "title worktree from linked live pane session=%s cwd=%s root=%s",
                    tmux_name,
                    pane_cwd,
                    pane_worktree,
                )
                return pane_worktree
    kind = str(entry.get("kind") or "").strip()
    runtime_id = str(entry.get("runtime_session_id") or "").strip()
    supported = kind in CODEX_STYLE_RESUME_KINDS or kind in TRANSCRIPT_WORKTREE_KINDS
    if project_path and runtime_id and supported:
        launch_env = dict(entry.get("launch_env") or {})
        try:
            transcript_path = latest_worktree_for_kind(
                kind,
                runtime_id,
                project_path,
                str(launch_env.get("CODEX_HOME") or ""),
            )
            try:
                transcript_resolved = str(Path(transcript_path).expanduser().resolve())
                project_resolved = str(Path(project_path).expanduser().resolve())
            except OSError:
                transcript_resolved = transcript_path
                project_resolved = project_path
            # A different result is a validated linked tree. Equality can be
            # a main-checkout fallback OR a launch inside a linked worktree;
            # validate the latter instead of discarding transferred sessions.
            if transcript_resolved and (
                transcript_resolved != project_resolved
                or linked_worktree_root(transcript_resolved)
            ):
                logger.debug(
                    "title worktree from transcript or linked launch session=%s root=%s",
                    tmux_name or runtime_id,
                    transcript_resolved,
                )
                return transcript_resolved
        except Exception as exc:  # pragma: no cover - defensive title fallback
            logger.debug("worktree title lookup failed for %s: %s", runtime_id, exc)
    return pane_cwd or project_path


def _sanitize_window_title(title: str, *, max_length: int = 255) -> str:
    """Normalize a composed title without clipping its description at 120 chars.

    Parameters: title - composed window title; max_length - full title size limit.
    Returns: printable single-line title within the requested limit.
    """
    print(f"title=<redacted> max_length={max_length}", file=sys.stderr)
    clean = _title_call(
        None, "session_title", action="clean", title=title or "", limit=max_length,
        version=unicodedata.unidata_version,
    )
    print("clean=<redacted>", file=sys.stderr)
    return clean


@log_call(logger)
def set_tmux_window_title(tmux_name: str, title: str) -> None:
    """Rename the target tmux window and disable automatic renames.
    Parameters: tmux_name - target session; title - proposed window name.
    Returns: None.
    """
    print(f"tmux_name={tmux_name} title=<redacted>", file=sys.stderr)
    clean = _sanitize_window_title(title)
    if not clean or not shutil.which("tmux"):
        print(None, file=sys.stderr)
        return
    try:
        subprocess.run(
            ["tmux", "set-option", "-t", tmux_name, "automatic-rename", "off"],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        subprocess.run(
            ["tmux", "rename-window", "-t", tmux_name, clean],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as exc:
        logger.warning("tmux rename-window failed session=%s: %s", tmux_name, exc)
    print(None, file=sys.stderr)


def current_tmux_window_name(tmux_name: str) -> str:
    """Return the current tmux window name for ``tmux_name``, or empty.
    Parameters: tmux_name - target session or exact window selector.
    Returns: normalized window name or empty text.
    """
    print(f"tmux_name={tmux_name}", file=sys.stderr)
    name = (tmux_name or "").strip()
    if not name or not shutil.which("tmux"):
        print("", file=sys.stderr)
        return ""
    try:
        result = subprocess.run(
            ["tmux", "display-message", "-p", "-t", name, "#{window_name}"],
            check=False,
            capture_output=True,
            text=True,
        )
    except OSError as exc:
        logger.debug("tmux window name probe failed session=%s: %s", name, exc)
        print("", file=sys.stderr)
        return ""
    if result.returncode != 0:
        print("", file=sys.stderr)
        return ""
    print("result=<redacted title>", file=sys.stderr)
    return " ".join((result.stdout or "").split())


def _parse_tmux_client_sessions(payload: str) -> dict[str, list[tuple[int, str]]]:
    """Convert tmux's client rows into typed sessions and client identities.

    Parameters: payload - tab-separated session, client pid and tty output.
    Returns: attached clients grouped by their exact tmux session name.
    """
    print(f"payload={payload}", file=sys.stderr)
    result = {}
    for line in payload.splitlines():
        fields = line.split("\t")
        if len(fields) != 3 or not fields[0].strip():
            continue
        try:
            pid = int(fields[1].strip())
        except ValueError:
            continue
        result.setdefault(fields[0].strip(), []).append((pid, fields[2].strip()))
    print(result, file=sys.stderr)
    return result


def _tmux_client_sessions() -> dict[str, list[tuple[int, str]]]:
    """Read all attached tmux clients in one bounded subprocess.

    Parameters: none.
    Returns: attached clients grouped by session, empty when tmux is unavailable.
    """
    print("parameters=none", file=sys.stderr)
    result = {}
    if shutil.which("tmux"):
        try:
            response = subprocess.run(
                ["tmux", "list-clients", "-F", "#{client_session}\t#{client_pid}\t#{client_tty}"],
                check=False, capture_output=True, text=True, timeout=2,
            )
            if response.returncode == 0:
                result = _parse_tmux_client_sessions(response.stdout or "")
        except (OSError, subprocess.SubprocessError):
            pass
    print(result, file=sys.stderr)
    return result


def _tmux_clients_for_session(tmux_name: str) -> list[tuple[int, str]]:
    """Return attached client identities for one exact session.

    Parameters: tmux_name - the requested tmux session name.
    Returns: client pid and tty pairs, empty when the session is unattached.
    """
    print(f"tmux_name={tmux_name}", file=sys.stderr)
    name = (tmux_name or "").strip()
    result = _tmux_client_sessions().get(name, []) if name else []
    print(result, file=sys.stderr)
    return result


def transfer_receiver_console_open(source_tmux: str) -> bool:
    """Check whether a receiver linked to this source still has a console attached.

    Parameters: source_tmux - exact tmux name of the transfer source.
    Returns: whether one of its receivers has an attached tmux client.
    """
    print(f"source_tmux={source_tmux}", file=sys.stderr)
    if not source_tmux:
        print(False, file=sys.stderr)
        return False
    names = {
        str(row.get("tmux_name") or "")
        for row in list_sessions()
        if (row.get("launch_env") or {}).get(ACC_TRANSFER_SOURCE_TMUX_ENV) == source_tmux
    }
    attached = bool(names and names.intersection(_tmux_client_sessions()))
    print(attached, file=sys.stderr)
    return attached


def _environ_from_pid(pid: int) -> dict[str, str]:
    """Read ``/proc/<pid>/environ`` as a string map (best effort).
    Parameters: pid - client process ID.
    Returns: decoded environment or an empty mapping.
    """
    print(f"pid={pid}", file=sys.stderr)
    try:
        raw = Path(f"/proc/{pid}/environ").read_bytes()
    except OSError:
        print({}, file=sys.stderr)
        return {}
    env: dict[str, str] = {}
    for item in raw.split(b"\0"):
        if not item or b"=" not in item:
            continue
        key, _sep, value = item.partition(b"=")
        try:
            env[key.decode("utf-8", "replace")] = value.decode("utf-8", "replace")
        except Exception:  # pragma: no cover - defensive decode
            continue
    print("env=<redacted>", file=sys.stderr)
    return env


def _set_kitty_title_for_client(
    pid: int,
    tty: str,
    title: str,
    *,
    run_kitty: Callable[..., Any] | None = None,
) -> bool:
    """Push ``title`` to the outer Kitty window that owns tmux client ``pid``.

    Kitty does not pick up bare tmux window renames when ``set-titles`` is off
    (the desktop default). Attached clients expose ``KITTY_WINDOW_ID`` and
    ``KITTY_LISTEN_ON`` in their environment; remote-control those to update the
    user-visible Mutter/taskbar title using a silent kitten that also updates
    the OS title locked by older ``--title`` launches. Falls back to an OSC-2
    write on the client tty when remote control is unavailable.

    Parameters: pid - client process ID; tty - terminal device; title - sanitized title;
        run_kitty - optional remote control runner.
    Returns: whether a remote command or terminal write succeeded.
    """
    print(f"pid={pid} tty={tty} title=<redacted> run_kitty={run_kitty}", file=sys.stderr)
    clean = " ".join((title or "").split())
    if not clean:
        print(False, file=sys.stderr)
        return False
    runner = run_kitty or subprocess.run
    env = _environ_from_pid(pid)
    window_id = (env.get("KITTY_WINDOW_ID") or "").strip()
    listen_on = (env.get("KITTY_LISTEN_ON") or "").strip()
    if window_id and shutil.which("kitty"):
        base = ["kitty"]
        if listen_on:
            base.extend(["@", "--to", listen_on])
        else:
            base.append("@")
        # --title locks Kitty's OS title independently of terminal/tab titles.
        # The no-UI kitten repairs already-open windows through Kitty itself.
        command = base + [
            "kitten", "--match", f"id:{window_id}",
            str(Path(__file__).with_name("kitty_session_title.py")), clean,
        ]
        try:
            result = runner(
                command, check=False, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, timeout=1,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            logger.debug("kitty title command failed pid=%s: %s", pid, exc)
        else:
            if getattr(result, "returncode", 1) == 0:
                print(True, file=sys.stderr)
                return True
            logger.debug("kitty title command rejected pid=%s status=%s", pid, result.returncode)
    if tty:
        try:
            with Path(tty).open("w", encoding="utf-8") as stream:
                stream.write(f"\033]2;{clean}\007")
                stream.flush()
            print(True, file=sys.stderr)
            return True
        except OSError as exc:
            logger.debug("client tty title write failed tty=%s: %s", tty, exc)
    print(False, file=sys.stderr)
    return False


@log_call(logger)
def apply_session_window_title(tmux_name: str, title: str) -> None:
    """Set the tmux window name and every attached outer Kitty/desktop title.

    Tmux ``rename-window`` alone is not enough: with ``set-titles`` off the
    Kitty/Mutter title stays on whatever ``summarized_prompt_title`` or the
    agent TUI last painted (often the legacy ``AI · Project`` form). This is
    the single write path continuous rescan and Super+S reopen share.
    """
    clean = _sanitize_window_title(title)
    if not clean:
        return
    set_tmux_window_title(tmux_name, clean)
    clients = _tmux_clients_for_session(tmux_name)
    outer_ok = 0
    for pid, tty in clients:
        if _set_kitty_title_for_client(pid, tty, clean):
            outer_ok += 1
    if clients:
        # Debug by default: continuous rescan re-asserts every few seconds.
        logger.debug(
            "outer title apply session=%s clients=%s updated=%s title=%r",
            tmux_name,
            len(clients),
            outer_ok,
            clean,
        )


def _place_discovered_session_project(entry: dict[str, Any]) -> None:
    """Place attached windows when an unassigned launch first gains a worktree.

    Use only each tmux client's WINDOWID: the monitor's focused window belongs
    to an unrelated task. Keep the recorded launch directory unchanged.
    """
    launch_path = str(entry.get("project_path") or "").strip()
    launch_env = dict(entry.get("launch_env") or {})
    if not launch_path or resolve_project_placement(launch_path, launch_env=launch_env):
        return
    worktree = _session_worktree_path(entry)
    if not worktree or worktree == launch_path:
        return
    placement = resolve_project_placement(worktree, launch_env=launch_env)
    if not placement:
        return
    for pid, _tty in _tmux_clients_for_session(str(entry.get("tmux_name") or "")):
        window_id = _environ_from_pid(pid).get("WINDOWID", "").strip()
        if not window_id:
            continue
        try:
            schedule_window_placement(
                window_id, workspace=placement.workspace,
                monitor=placement.monitor, tile=placement.tile,
            )
        except OSError as exc:
            logger.warning(
                "discovered project placement failed session=%s: %s", entry.get("id"), exc
            )
            continue
        logger.info(
            "discovered project placement session=%s project=%s window=%s workspace=%s",
            entry.get("id"), worktree, window_id, placement.workspace,
        )


def _summary_is_fallback(entry: dict[str, Any]) -> bool:
    """Identify generated placeholders and launch-prompt fallback summaries.

    Parameters: entry - session metadata containing the summary and original prompt.
    Returns: whether a cached AI label may replace the existing summary.
    """
    print(f"entry={entry}", file=sys.stderr)
    summary = str(entry.get("summary") or "").strip()
    prompt = clean_title_prompt(str(entry.get("copy_prompt") or ""))
    result = summary in {"", TITLE_PENDING_SUMMARY, f"({entry.get('kind')})"} or bool(
        prompt and summary == prompt[:120]
    )
    print(result, file=sys.stderr)
    return result


def _recover_cached_session_summary(entry: dict[str, Any], root: Path | None) -> dict[str, Any]:
    """Promote a late session-scoped AI label while preserving concurrent edits.

    Parameters: entry - live registry row; root - optional isolated state directory.
    Returns: current registry metadata with any recovered summary persisted.
    """
    print(f"entry={entry} root={root}", file=sys.stderr)
    result = entry
    feature_key = str((entry.get("launch_env") or {}).get("ACC_FEATURE_KEY") or "").strip()
    if feature_key and _summary_is_fallback(entry):
        label = read_feature_label(str(entry.get("project_path") or ""), feature_key, root=root)
        if label and label != entry.get("summary"):
            session_id = str(entry.get("id") or "")
            changed = patch_sessions([{
                "id": session_id, "set": {"summary": label},
                "expected": {key: entry.get(key) for key in ("summary", "copy_prompt", "kind")},
                "expected_env": {"ACC_FEATURE_KEY": feature_key},
            }], root)
            result = changed[0] if changed else get_session(session_id, root=root) or entry
    print(result, file=sys.stderr)
    return result


def rescan_live_session_titles(
    root: Path | None = None,
    *,
    list_entries: Callable[[], list[dict[str, Any]]] | None = None,
    is_live: Callable[[str], bool] | None = None,
    read_title: Callable[[str], str] | None = None,
    write_title: Callable[[str, str], None] | None = None,
    compose_title: Callable[[dict[str, Any]], str] | None = None,
) -> int:
    """Reassert full terminal titles and save attached terminals’ current monitors.

    The monitor calls this every five seconds, recovering session-scoped cached
    AI labels that arrived after a launch fallback. Monitor observations never
    move running windows; saved displays are used only when a session is reopened.

    Parameters: root - optional registry root; list_entries - injectable session list;
        is_live - live predicate; read_title - title reader; write_title - title writer;
        compose_title - desired title builder.
    Returns: count of changed titles; monitor updates are saved independently.
    """
    print(f"root={root} list_entries={list_entries} is_live={is_live} read_title={read_title} write_title={write_title} compose_title={compose_title}", file=sys.stderr)
    entries = list_entries() if list_entries is not None else list_sessions(root=root)
    try:
        remember_session_monitors(entries, root=root)
    except (OSError, ValueError) as error:
        report_failure(f"monitor observation unavailable: {error}")
    # Saved rows number in the thousands; one inventory replaces a tmux process per row.
    live_check = is_live or live_tmux_session_names().__contains__
    read = read_title or current_tmux_window_name
    write = write_title or apply_session_window_title
    compose = compose_title or session_window_title
    updated = 0
    for entry in entries:
        tmux_name = str(entry.get("tmux_name") or "").strip()
        if not tmux_name or not live_check(tmux_name):
            continue
        entry = _recover_cached_session_summary(entry, root)
        # Match set_tmux_window_title sanitization so a long title is not
        # rewritten every tick solely because compose uses a higher max length.
        desired = _sanitize_window_title(compose(entry))
        if not desired:
            continue
        current = read(tmux_name)
        # Always re-assert the full write path (tmux + outer Kitty). After the
        # first tmux-only fix, window names can already match while Mutter still
        # shows the legacy "AI · Project" title from launch; skipping would leave
        # the desktop stuck forever.
        write(tmux_name, desired)
        if current == desired:
            continue
        if current.endswith(" - no worktree") and not desired.endswith(" - no worktree"):
            _place_discovered_session_project(entry)
        updated += 1
        print("title rescan updated session=%s kind=%s from=%r to=%r" % (entry.get("id"), entry.get("kind"), current, desired,), file=sys.stderr)
    if updated:
        print("title rescan complete updated=%s live_checked=%s" % (updated, len(entries),), file=sys.stderr)
    print(updated, file=sys.stderr)
    return updated
