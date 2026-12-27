"""tracker_sessions.py — tmux window title set/rescan and kitty client title helpers.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import unicodedata

from acc_native import call as _title_call
from pathlib import Path
from typing import Any, Callable

from acc_logging_utils import log_call, report_failure


def _title_inputs(entry):
    """Resolve provider eligibility and the launch and display directories.
    Parameters: entry - saved session row.
    Returns: launch path, display path, summary, provider and eligible runtime ID.
    """
    print("entry=<private>", file=sys.stderr)
    result = _session_context(
        "title", project=str(entry.get("project_path") or ""), name=str(entry.get("project_name") or ""),
        summary=str(entry.get("summary") or ""), kind=str(entry.get("kind") or ""),
        runtime=str(entry.get("runtime_session_id") or ""),
        supported=sorted(CODEX_STYLE_RESUME_KINDS | TRANSCRIPT_WORKTREE_KINDS),
    )
    print("result=<private>", file=sys.stderr)
    return result


def session_window_title(entry: dict[str, Any], *, max_length: int = 255) -> str:
    """Build the terminal title from the current editing turn when available.

    Parameters: entry - saved ACC session row; max_length - maximum terminal title length.
    Returns: the terminal title with description and linked checkout context.
    """
    print(f"entry={object.__repr__(entry)} max_length={max_length}", file=sys.stderr)
    _, project, summary, kind, runtime = _title_inputs(entry)
    declared = workflow_review_worktrees(entry)
    path = declared[0] if declared else _session_worktree_path(entry)
    title = build_window_title(summary, project, worktree_path=path)
    count = len(declared)
    if not declared and runtime:
        home = str((entry.get("launch_env") or {}).get("CODEX_HOME") or "")
        roots = set(linked_worktrees_for_kind(kind, runtime, project, home))
        if active := linked_worktree_root(path):
            roots.add(active)
        count = len(roots)
    title = with_worktree_count_mark(title, count)
    result = _sanitize_window_title(title, max_length=max_length)
    print("result=<redacted title>", file=sys.stderr)
    return result


def _session_worktree_path(entry: dict[str, Any]) -> str:
    """Return the directory used for a session title's worktree label.

    Prefer a live linked pane, then transcript evidence, then the live or launch directory.
    Parameters: entry - session row.
    Returns: preferred live or recorded checkout.
    """
    print("entry=<private>", file=sys.stderr)
    project, _, _, kind, runtime = _title_inputs(entry)
    name = str(entry.get("tmux_name") or "").strip()
    cwd = tmux_pane_cwd(name) if name and tmux_has_session(name) else ""
    if cwd:
        cwd = _session_context("resolve", path=cwd)
        if linked := linked_worktree_root(cwd):
            print("result=<private>", file=sys.stderr)
            return linked
    result = cwd or project
    if project and runtime:
        home = str((entry.get("launch_env") or {}).get("CODEX_HOME") or "")
        try:
            path = latest_worktree_for_kind(kind, runtime, project, home)
            folder, same = _session_context("transcript", path=path, project=project)
            if folder and (not same or linked_worktree_root(folder)):
                result = folder
        except Exception as exc:
            print(f"title lookup unavailable: {type(exc).__name__}", file=sys.stderr)
    print("result=<private>", file=sys.stderr)
    return result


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
    _title_call(
        None, "session_title", action="rename", name=tmux_name,
        title=title or "", version=unicodedata.unidata_version,
    )
    print(None, file=sys.stderr)


def current_tmux_window_name(tmux_name: str) -> str:
    """Return the current tmux window name for ``tmux_name``, or empty.
    Parameters: tmux_name - target session or exact window selector.
    Returns: normalized window name or empty text.
    """
    print(f"tmux_name={tmux_name}", file=sys.stderr)
    result = _title_call(None, "session_title", action="current", name=tmux_name or "")
    print("result=<redacted title>", file=sys.stderr)
    return result


def _parse_tmux_client_sessions(payload: str) -> dict[str, list[tuple[int, str]]]:
    """Convert tmux's client rows into typed sessions and client identities.

    Parameters: payload - tab-separated session, client pid and tty output.
    Returns: attached clients grouped by their exact tmux session name.
    """
    print("payload=<redacted client inventory>", file=sys.stderr)
    rows = _title_call(None, "session_title", action="clients", payload=payload)
    result = {name: [tuple(pair) for pair in clients] for name, clients in rows.items()}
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
    rows = [(str(row.get("tmux_name") or ""), (row.get("launch_env") or {}).get(ACC_TRANSFER_SOURCE_TMUX_ENV))
            for row in list_sessions()]
    names = _session_context("receivers", source=source_tmux, rows=rows)
    attached = bool(names and set(names).intersection(_tmux_client_sessions()))
    print(attached, file=sys.stderr)
    return attached


def _environ_from_pid(pid: int) -> dict[str, str]:
    """Read ``/proc/<pid>/environ`` as a string map (best effort).
    Parameters: pid - client process ID.
    Returns: decoded environment or an empty mapping.
    """
    print(f"pid={pid}", file=sys.stderr)
    env = _title_call(None, "session_title", action="environment", pid=pid)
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
    env = _environ_from_pid(pid)
    command = _title_call(
        None, "session_title", action="kitty", title=title or "",
        window=env.get("KITTY_WINDOW_ID") or "", address=env.get("KITTY_LISTEN_ON") or "",
        kitten=str(Path(__file__).with_name("kitty_session_title.py")),
    )
    if command and shutil.which("kitty"):
        runner = run_kitty or subprocess.run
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
    written = _title_call(None, "session_title", action="write_tty", tty=tty or "", title=title or "")
    print(written, file=sys.stderr)
    return written


@log_call(logger)
def apply_session_window_title(tmux_name: str, title: str) -> None:
    """Set the tmux window name and every attached outer Kitty/desktop title.

    Tmux ``rename-window`` alone is not enough: with ``set-titles`` off the
    Kitty/Mutter title stays on whatever ``summarized_prompt_title`` or the
    agent TUI last painted (often the legacy ``AI · Project`` form). This is
    the single write path continuous rescan and Super+S reopen share.

    Parameters: tmux_name - target session, title - proposed window name.
    Returns: None.
    """
    print(f"tmux_name={tmux_name} title=<private>", file=sys.stderr)
    clean = _sanitize_window_title(title)
    if not clean:
        print(None, file=sys.stderr)
        return
    set_tmux_window_title(tmux_name, clean)
    clients = _tmux_clients_for_session(tmux_name)
    for pid, tty in clients:
        _set_kitty_title_for_client(pid, tty, clean)
    print(None, file=sys.stderr)


def _place_discovered_session_project(entry: dict[str, Any]) -> None:
    """Place attached windows when an unassigned launch first gains a worktree.

    Use only each tmux client's WINDOWID: the monitor's focused window belongs
    to an unrelated task. Keep the recorded launch directory unchanged.

    Parameters: entry - session row.
    Returns: None.
    """
    print("entry=<private>", file=sys.stderr)
    launch_path = str(entry.get("project_path") or "").strip()
    launch_env = dict(entry.get("launch_env") or {})
    if not launch_path or resolve_project_placement(launch_path, launch_env=launch_env):
        print(None, file=sys.stderr)
        return
    worktree = _session_worktree_path(entry)
    if not worktree or worktree == launch_path:
        print(None, file=sys.stderr)
        return
    placement = resolve_project_placement(worktree, launch_env=launch_env)
    if not placement:
        print(None, file=sys.stderr)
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
    print(None, file=sys.stderr)


def _recover_cached_session_summary(entry: dict[str, Any], root: Path | None) -> dict[str, Any]:
    """Promote a late session-scoped AI label while preserving concurrent edits.

    Parameters: entry - live registry row; root - optional isolated state directory.
    Returns: current registry metadata with any recovered summary persisted.
    """
    print(f"entry=<private> root={root}", file=sys.stderr)
    result = entry
    feature = _session_context(
        "recovery", summary=str(entry.get("summary") or ""), prompt=str(entry.get("copy_prompt") or ""),
        pending=TITLE_PENDING_SUMMARY, kind=str(entry.get("kind")),
        feature=str((entry.get("launch_env") or {}).get("ACC_FEATURE_KEY") or ""),
    )
    if feature:
        label = read_feature_label(str(entry.get("project_path") or ""), feature, root=root)
        if label and label != entry.get("summary"):
            session_id = str(entry.get("id") or "")
            patch = _session_context(
                "patch", id=session_id, label=label, feature=feature,
                expected={key: entry.get(key) for key in ("summary", "copy_prompt", "kind")},
            )
            changed = patch_sessions([patch], root)
            result = changed[0] if changed else get_session(session_id, root=root) or entry
    print("result=<private>", file=sys.stderr)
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
        # Reassert the outer desktop title even when tmux already matches.
        write(tmux_name, desired)
        changed, discovered = _session_context("change", current=current, desired=desired)
        if discovered:
            _place_discovered_session_project(entry)
        updated += changed
    print(updated, file=sys.stderr)
    return updated
