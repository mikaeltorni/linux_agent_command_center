"""kitty_outline.py — session display env, helper interpreter and the outline frame controller.
"""
from __future__ import annotations
import sys

import os
import re
import shutil
import subprocess
import threading
from collections.abc import Callable, Collection, Mapping, Sequence
from pathlib import Path
from typing import Any, TextIO




def resolve_session_display_env(
    *,
    environ_for: Callable[[int], dict[str, str]] | None = None,
) -> dict[str, str]:
    """Return DISPLAY/XAUTHORITY from a live GUI process when unset.

    The ACC tracker monitor often runs under systemd/tmux without a display.
    Outline helpers need the user's graphical session; borrow DISPLAY and
    XAUTHORITY from an attached Kitty client when the current environment
    lacks them.

    Args:
        environ_for: Injectable ``/proc/<pid>/environ`` reader (tests).

    Returns:
        Mapping with zero or more of ``DISPLAY`` / ``XAUTHORITY``.
    """
    read_env = environ_for or environ_from_pid
    found: dict[str, str] = {}
    for key in ("DISPLAY", "XAUTHORITY"):
        value = (os.environ.get(key) or "").strip()
        if value:
            found[key] = value
    if found.get("DISPLAY") and found.get("XAUTHORITY"):
        return found
    try:
        result = subprocess.run(
            ["pgrep", "-u", str(os.getuid()), "-x", "kitty"],
            check=False,
            capture_output=True,
            text=True,
            timeout=2,
        )
    except (OSError, subprocess.TimeoutExpired):
        return found
    if result.returncode != 0:
        return found
    for line in (result.stdout or "").splitlines()[:12]:
        text = line.strip()
        if not text.isdigit():
            continue
        env = read_env(int(text))
        display = (env.get("DISPLAY") or "").strip()
        xauth = (env.get("XAUTHORITY") or "").strip()
        if display and "DISPLAY" not in found:
            found["DISPLAY"] = display
        if xauth and "XAUTHORITY" not in found:
            found["XAUTHORITY"] = xauth
        if found.get("DISPLAY") and found.get("XAUTHORITY"):
            break
    return found


def _find_outline_helper_interpreter(
    which: Callable[[str], str | None] | None = None,
) -> str | None:
    """Return a Python that can run the X11 outline helper (ctypes + libX11).

    Prefers system ``/usr/bin/python3`` over the uv venv. The helper no longer
    needs PyGObject — only libX11 via ctypes.
    """
    executable_lookup = which or shutil.which
    candidates: list[str] = []
    for name in _PYTHON_CANDIDATES:
        found = (
            executable_lookup(name)
            if "/" not in name
            else (name if Path(name).exists() else None)
        )
        if found:
            candidates.append(found)
    for interpreter in candidates:
        try:
            result = subprocess.run(
                [
                    interpreter,
                    "-c",
                    "import ctypes,ctypes.util; assert ctypes.util.find_library('X11')",
                ],
                check=False,
                capture_output=True,
                timeout=3,
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        if result.returncode == 0:
            return interpreter
    return None


class OutlineFrameController:
    """Drive the system-Python GTK edge-frame helper over stdin.

    Args:
        spawn: Optional factory returning a started ``Popen`` with stdin pipe.
        logger: Centralized project logger.
    """

    def __init__(
        self,
        *,
        spawn: Callable[[], subprocess.Popen[Any]] | None = None,
        logger: Any = None,
    ) -> None:
        """Store the spawn factory and logger; the helper starts lazily on first write.

        Parameters: self - the frame controller; spawn - optional helper
            process factory; logger - project logger.

        Returns: None.
        """
        print(f"self={object.__repr__(self)} spawn={spawn} logger={logger}")
        self._logger = logger
        self._spawn = spawn or self._default_spawn
        self._process: subprocess.Popen[Any] | None = None
        self._lock = threading.Lock()
        self._active: set[str] = set()
        # note_id → last sent top-left banner fingerprint.
        self._labels: dict[str, str] = {}
        # note_id → last sent top-right activity-age fingerprint.
        self._ages: dict[str, str] = {}
        # note_id → last sent tags-box fingerprint.
        self._tags: dict[str, str] = {}
        self._workflows: dict[str, str] = {}
        self._progress: dict[str, str] = {}
        self._drafts: dict[str, str] = {}
        print(None)

    def _default_spawn(self) -> subprocess.Popen[Any]:
        """Spawn the X11 outline helper process with a pipe-connected stdin."""
        interpreter = _find_outline_helper_interpreter()
        if interpreter is None:
            raise RuntimeError("No Python with libX11 (ctypes) found for outline helper")
        helper_path = Path(__file__).resolve().with_name("kitty_outline_helper.py")
        if not helper_path.is_file():
            raise RuntimeError(f"outline helper missing: {helper_path}")
        env = dict(os.environ)
        # Prefer the installed scripts directory so flat imports resolve.
        scripts_dir = str(helper_path.parent)
        env["PYTHONPATH"] = (
            scripts_dir
            if not env.get("PYTHONPATH")
            else f"{scripts_dir}{os.pathsep}{env['PYTHONPATH']}"
        )
        # Tracker monitor often lacks DISPLAY; inherit from live Kitty clients.
        for key, value in resolve_session_display_env().items():
            env.setdefault(key, value)
        _log(
            self._logger,
            "info",
            "kitty_outline.py:frame_helper_spawn",
            interpreter=interpreter,
            helper=str(helper_path),
            backend="x11-simple-window",
            display=env.get("DISPLAY", ""),
        )
        return subprocess.Popen(
            [interpreter, str(helper_path)],
            cwd=scripts_dir,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            text=True,
            bufsize=1,
        )

    def _ensure(self) -> TextIO | None:
        """Return the helper's stdin, restarting the helper when it is not running.

        Parameters: self - the frame controller.

        Returns: the helper stdin, or None when the helper cannot start.
        """
        print(f"self={object.__repr__(self)}")
        with self._lock:
            if self._process is None or self._process.poll() is not None:
                try:
                    self._process = self._spawn()
                    # A new helper has no prior frame or label state. Send all
                    # desired sources again on this sync, including workflow.
                    self._active.clear()
                    self._labels.clear()
                    self._ages.clear()
                    self._tags.clear()
                    self._workflows.clear()
                    self._progress.clear()
                    self._drafts.clear()
                except Exception as error:
                    _log(
                        self._logger,
                        "warn",
                        "kitty_outline.py:frame_helper_spawn_failed",
                        error=str(error),
                    )
                    self._process = None
                    print(None)
                    return None
            stdin = self._process.stdin
            print(stdin)
            return stdin

    def upsert(
        self,
        note_id: str,
        x11_window_id: int,
        color: OutlineColor,
        *,
        thickness: int = OUTLINE_THICKNESS,
    ) -> bool:
        """Create or update the visible edge frame for one note window."""
        if not note_id or not x11_window_id:
            return False
        line = build_frame_upsert_line(
            note_id, x11_window_id, color, thickness=thickness
        )
        ok = self._write(line)
        if ok:
            self._active.add(note_id)
        return ok

    def label(self, note_id: str, timer: Any | None) -> bool:
        """Set or clear the shared CX/rate-limit banner for one note window.

        Unchanged banners are not re-sent: the helper keeps ticking the
        countdown from the deadline it already has.

        Args:
            note_id: Stable outline id.
            timer: Banner-like object, or None to clear.

        Returns:
            True when a line was written or the banner was already current.
        """
        if not note_id:
            return False
        fingerprint = timer.fingerprint() if timer is not None else ""
        if self._labels.get(note_id, "") == fingerprint:
            return True
        ok = self._write(build_frame_label_line(note_id, timer))
        if ok:
            if timer is None:
                self._labels.pop(note_id, None)
            else:
                self._labels[note_id] = fingerprint
        return ok

    def age(self, note_id: str, age: Any | None) -> bool:
        """Set or clear the grey top-right activity age for one note window.

        Unchanged ages are not re-sent: the helper keeps re-rendering ``N ago``
        from the instant it already has.

        Args:
            note_id: Stable outline id.
            age: An age-like object with ``since`` and ``rgb``, or None to clear.

        Returns:
            True when a line was written or the label was already current.
        """
        if not note_id:
            return False
        fingerprint = age.fingerprint() if age is not None else ""
        if self._ages.get(note_id, "") == fingerprint:
            return True
        ok = self._write(build_frame_age_line(note_id, age))
        if ok:
            if age is None:
                self._ages.pop(note_id, None)
            else:
                self._ages[note_id] = fingerprint
        return ok

    def tags(self, note_id: str, tags: Any | None) -> bool:
        """Set or clear the tags box left of the top-right age label.

        Unchanged names are not re-sent. An empty name list is treated as a
        clear so the helper frees the width.

        Args:
            note_id: Stable outline id.
            tags: Banner-like object with ``names``/``fingerprint``, or None
                to clear.

        Returns:
            True when a line was written or the box was already current.
        """
        if not note_id:
            return False
        payload = tags
        fingerprint = ""
        if payload is not None:
            text_fn = getattr(payload, "text", None)
            text = str(text_fn() or "").strip() if callable(text_fn) else ""
            names = tuple(getattr(payload, "names", ()) or ())
            if not text and not any(str(name).strip() for name in names):
                payload = None
            else:
                fingerprint = (
                    payload.fingerprint()
                    if hasattr(payload, "fingerprint")
                    else text
                )
        if self._tags.get(note_id, "") == fingerprint:
            return True
        ok = self._write(build_frame_tags_line(note_id, payload))
        if ok:
            logger = getattr(self, "_logger", None)
            if payload is None:
                self._tags.pop(note_id, None)
                _log(
                    logger,
                    "info",
                    f"kitty_outline.py:tags_cleared note_id={note_id}",
                )
            else:
                self._tags[note_id] = fingerprint
                count = len(getattr(payload, "names", ()) or ())
                _log(
                    logger,
                    "info",
                    f"kitty_outline.py:tags_set note_id={note_id} count={count}",
                )
        return ok

    def workflow(self, note_id: str, project_path: str) -> bool:
        """Set the plan source once; the helper watches file updates locally."""
        if not note_id:
            return False
        project = (project_path or "").strip()
        if self._workflows.get(note_id, "") == project:
            return True
        ok = self._write(build_frame_workflow_line(note_id, project))
        if ok:
            if project:
                self._workflows[note_id] = project
            else:
                self._workflows.pop(note_id, None)
        return ok

    def progress(self, note_id: str, in_progress: bool) -> bool:
        """Tell the helper whether one window still receives a display id.

        Parameters: self - the frame controller; note_id - stable outline id;
            in_progress - False for a finished window.

        Returns: True when the line was written or was already current.
        """
        print(
            f"self={object.__repr__(self)} note_id={note_id} "
            f"in_progress={in_progress}"
        )
        if not note_id:
            print(False)
            return False
        token = "1" if in_progress else "0"
        if self._progress.get(note_id) == token:
            print(True)
            return True
        ok = self._write(build_frame_progress_line(note_id, in_progress))
        if ok:
            self._progress[note_id] = token
        print(ok)
        return ok

    def draft(self, note_id: str, drafting: bool) -> bool:
        """Toggle the animated typing indicator for one outlined window.

        Parameters: self - the frame controller; note_id - stable outline id;
            drafting - True when the terminal holds an unsent draft.

        Returns: True when the line was written or was already current.
        """
        print(
            f"self={object.__repr__(self)} note_id={note_id} "
            f"drafting={drafting}"
        )
        if not note_id:
            print(False)
            return False
        token = "1" if drafting else "0"
        if self._drafts.get(note_id) == token:
            print(True)
            return True
        ok = self._write(build_frame_draft_line(note_id, drafting))
        if ok:
            self._drafts[note_id] = token
        print(ok)
        return ok

    def remove(self, note_id: str) -> bool:
        """Remove the edge frame for one note.

        Parameters: self - the frame controller; note_id - stable outline id.

        Returns: True when the remove line was written.
        """
        print(f"self={object.__repr__(self)} note_id={note_id}")
        ok = self._write(build_frame_remove_line(note_id))
        if ok:
            self._active.discard(note_id)
            self._labels.pop(note_id, None)
            self._ages.pop(note_id, None)
            self._tags.pop(note_id, None)
            self._workflows.pop(note_id, None)
            self._progress.pop(note_id, None)
            self._drafts.pop(note_id, None)
        print(ok)
        return ok

    def clear(self) -> bool:
        """Remove every edge frame.

        Parameters: self - the frame controller.

        Returns: True when the clear line was written.
        """
        print(f"self={object.__repr__(self)}")
        ok = self._write("CLEAR")
        if ok:
            self._active.clear()
            self._labels.clear()
            self._ages.clear()
            self._tags.clear()
            self._workflows.clear()
            self._progress.clear()
            self._drafts.clear()
        print(ok)
        return ok

    def sync_desired(
        self,
        desired: Mapping[str, tuple[int, OutlineColor]],
        timers: Mapping[str, Any] | None = None,
        ages: Mapping[str, Any] | None = None,
        tags: Mapping[str, Any] | None = None,
        workflow_projects: Mapping[str, str] | None = None,
        progress: Mapping[str, bool] | None = None,
        drafts: Mapping[str, bool] | None = None,
    ) -> None:
        """Apply frames for desired note→(x11_id, color); remove the rest.

        Parameters: self - the frame controller; desired - note id to window
            and color; timers - CX banners; ages - activity labels; tags -
            tag boxes; workflow_projects - plan paths; progress - in-progress
            flags; drafts - unsent draft flags driving the typing indicator.

        Returns: None.
        """
        print(
            f"self={object.__repr__(self)} desired={desired} timers={timers} "
            f"ages={ages} tags={tags} workflow_projects={workflow_projects} "
            f"progress={progress} drafts={drafts}"
        )
        for note_id, (x11_id, color) in desired.items():
            if progress is not None:
                self.progress(note_id, bool(progress.get(note_id, False)))
            self.upsert(note_id, x11_id, color)
            self.label(note_id, (timers or {}).get(note_id))
            self.age(note_id, (ages or {}).get(note_id))
            self.tags(note_id, (tags or {}).get(note_id))
            self.workflow(note_id, (workflow_projects or {}).get(note_id, ""))
            if drafts is not None:
                self.draft(note_id, bool(drafts.get(note_id, False)))
        for note_id in list(self._active - set(desired)):
            self.remove(note_id)
        print(None)

    def _write(self, line: str) -> bool:
        """Write one helper command line, returning False when the pipe is unusable."""
        stdin = self._ensure()
        if stdin is None:
            return False
        try:
            stdin.write(line.rstrip("\n") + "\n")
            stdin.flush()
            return True
        except (BrokenPipeError, OSError) as error:
            _log(
                self._logger,
                "warn",
                "kitty_outline.py:frame_helper_write_failed",
                error=str(error),
                line=line[:80],
            )
            with self._lock:
                self._process = None
            return False

    def close(self) -> None:
        """Ask the helper to quit and drop the process handle."""
        try:
            self._write("QUIT")
        except Exception:
            pass
        with self._lock:
            process = self._process
            self._process = None
        if process is not None:
            try:
                process.terminate()
            except Exception:
                pass


def _run_outline_for_note(
    spec: OutlineSpec,
    *,
    kitty: str,
    note_targets: Sequence[KittyOutlineTarget],
    fallback_listen_on: str | None,
    run: Callable[..., subprocess.CompletedProcess[str]],
    logger: Any,
) -> bool:
    """Apply one outline spec to every resolved target for a note.

    Returns True when at least one target applied successfully, or when every
    target reported a soft no-match (idle-safe). Hard failures return False so
    the next poll retries.
    """
    if not note_targets:
        if fallback_listen_on is None:
            return False
        note_targets = previous_targets_fallback(spec.note_id, fallback_listen_on)
    any_hard_ok = False
    any_attempt = False
    for target in note_targets:
        any_attempt = True
        ok = _run_outline_spec(
            spec,
            kitty=kitty,
            listen_on=target.listen_on,
            window_id=target.window_id,
            run=run,
            logger=logger,
        )
        if ok:
            any_hard_ok = True
    if not any_attempt:
        return False
    return any_hard_ok


def _run_outline_spec(
    spec: OutlineSpec,
    *,
    kitty: str,
    listen_on: str | None,
    window_id: str | None,
    run: Callable[..., subprocess.CompletedProcess[str]],
    logger: Any,
) -> bool:
    """Execute remote-control commands for one spec; log failures, never raise.

    Thin wrapper delegating to __run_outline_spec_impl.
    Parameters: spec, kitty, listen_on, window_id, run, logger.
    Returns: the __run_outline_spec_impl result.
    """
    print(f"spec={spec}, kitty={kitty}, listen_on={listen_on}, window_id={window_id}, run={run}, logger={logger}", file=sys.stderr)
    _result = __run_outline_spec_impl(spec, kitty=kitty, listen_on=listen_on, window_id=window_id, run=run, logger=logger)
    print(_result, file=sys.stderr)
    return _result

def __run_outline_spec_impl(
    spec: OutlineSpec,
    *,
    kitty: str,
    listen_on: str | None,
    window_id: str | None,
    run: Callable[..., subprocess.CompletedProcess[str]],
    logger: Any,
) -> bool:
    """Execute remote-control commands for one spec; log failures, never raise.

    Args:
        spec: Apply or clear description.
        kitty: Absolute path to the kitty binary.
        listen_on: Optional listen address.
        window_id: Optional kitty window id for ``id:`` matching.
        run: Subprocess runner.
        logger: Centralized logger.

    Returns:
        ``True`` when every command returned exit status 0 (or soft no-match).
    """
    commands = build_outline_commands(
        spec, kitty=kitty, listen_on=listen_on, window_id=window_id
    )
    if not commands:
        return False
    real_success = False
    saw_no_match = False
    for command in commands:
        if command.changes_geometry:
            _log(
                logger,
                "error",
                "kitty_outline.py:geometry_command_blocked",
                argv=command.argv,
            )
            return False
        try:
            result = run(
                command.argv,
                check=False,
                capture_output=True,
                text=True,
                timeout=2,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            _log(
                logger,
                "warn",
                "kitty_outline.py:outline_command_failed",
                note_id=spec.note_id,
                action=command.action,
                error=str(error),
            )
            return False
        if getattr(result, "returncode", 1) != 0:
            stderr = (getattr(result, "stderr", None) or "")[:200]
            # No matching OS window is idle-safe (note linked but kitty gone).
            # For apply: do not count as success so a later window still gets
            # outlined. For clear: treat as success so we stop retrying every poll.
            if _is_no_match_stderr(stderr):
                saw_no_match = True
                _log(
                    logger,
                    "info",
                    "kitty_outline.py:outline_no_matching_window",
                    note_id=spec.note_id,
                    action=command.action,
                    outline_action=spec.action,
                )
                continue
            _log(
                logger,
                "warn",
                "kitty_outline.py:outline_command_nonzero",
                note_id=spec.note_id,
                action=command.action,
                returncode=getattr(result, "returncode", None),
                stderr=stderr,
            )
            return False
        real_success = True
    if real_success:
        return True
    # Window already gone: clearing is complete; applying must retry later.
    return saw_no_match and spec.action == "clear"


def _is_no_match_stderr(stderr: str) -> bool:
    """Return True when kitty reports no windows matched the env clause."""
    text = (stderr or "").lower()
    return (
        "no matches" in text
        or "no matching" in text
        or "matched 0" in text
        or "0 windows" in text
    )


def active_x11_window_id(
    *, run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run
) -> int | None:
    """Return the X11 window with keyboard focus, or ``None`` when unavailable.

    Args:
        run: Injectable subprocess runner used to query the EWMH active-window
            property. Callers run this helper from ACC's monitor worker.
    """
    try:
        result = run(
            ["xprop", "-root", "_NET_ACTIVE_WINDOW"],
            check=False,
            capture_output=True,
            text=True,
            timeout=2,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if getattr(result, "returncode", 1) != 0:
        return None
    match = re.search(
        r"window id # (0x[0-9a-fA-F]+)",
        str(getattr(result, "stdout", "") or ""),
    )
    if match is None:
        return None
    try:
        window_id = int(match.group(1), 16)
    except ValueError:
        return None
    return window_id or None
