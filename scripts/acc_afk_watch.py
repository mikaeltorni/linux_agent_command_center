"""acc_afk_indicator.py — watch: the AFK indicator main loop.
"""
import sys
import select
from concurrent.futures import ThreadPoolExecutor
import time
import math
import os
import subprocess
import tkinter as tk
from tkinter import Canvas as TkCanvas, TclError
from pathlib import Path
from datetime import date, datetime, timedelta, timezone




def watch(manual=False):
    """Show the agent status dashboard and manage X11 monitor standby on separate timers.

    Thin wrapper delegating to _watch_impl.
    Parameters: manual.
    Returns: the _watch_impl result.
    """
    print(f"manual={manual}", file=sys.stderr)
    _result = _watch_impl(manual)
    print(_result, file=sys.stderr)
    return _result

def watch_first_input(window, receiver, monitor, pending, dismiss):
    """Check pointer position and ready input streams between automatic frames.

    Parameters: window - Tk root, receiver - captured input socket, monitor - XInput observer,
        pending - notifications retained for the next idle tick, dismiss - automatic close callback.
    Returns: a callback to cancel the pending check.
    """
    print(f"window={window} receiver={receiver} monitor={monitor} pending={pending} dismiss={dismiss}")
    origin = window.winfo_pointerxy()
    readers = {}
    if receiver is not None:
        readers[receiver] = lambda: captured_activity(receiver)
    if monitor is not None:
        readers[monitor.process.stdout] = monitor.drain

    def check_input():
        """Dismiss on movement or ordinary input and preserve media for idle accounting.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        nonlocal timer
        timer = None
        for source in select.select(list(readers), [], [], 0)[0]:
            pending.update(readers[source]())
        if window.winfo_pointerxy() != origin or b"activity" in pending:
            pending.add(b"activity")
            dismiss()
        else:
            timer = window.after(16, check_input)
        print(None)

    timer = window.after(16, check_input)

    def cancel():
        """Stop the check when the automatic frame closes.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        if timer is not None:
            window.after_cancel(timer)
        print(None)

    print(cancel)
    return cancel


def _watch_impl(manual=False):
    """Show the agent status dashboard and manage X11 monitor standby on separate timers.

    Parameters: manual - True to open immediately and keep the window until the user clicks outside it.
    Returns: None when the standalone window closes or the watcher stops.
    """
    print(f"manual={manual}")
    manage_power = not manual and os.environ.get("XDG_SESSION_TYPE") == "x11"
    # None allows a request this idle period, False records a failed request.
    power_saved = None
    standby_layout = None
    window_snapshot = ""
    restored_serial = None
    wake_deadline = None
    previous_serial = None
    attempted_serial = None
    window = tk.Tk()
    window.withdraw()
    window.overrideredirect(True)
    window.attributes("-topmost", True)
    canvas = tk.Canvas(window, bg=dashboard_bg(manual), highlightthickness=0)
    if isinstance(canvas, TkCanvas):
        enable_smooth_text(canvas)
    canvas.pack(fill="both", expand=True)
    geometry = None
    visible = False
    closed = False
    state = Path(os.environ.get("ACC_TRACKER_STATE_DIR", Path.home() / ".local/state/codex-agent-tracker"))
    status_root = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state"))

    requested = manual
    canvas._afk_bg = dashboard_bg(requested)
    hotkey = None
    cancel_input = None
    pending_input = set()

    def close_window():
        """Dismiss the visible frame, keeping the watcher and its canvas alive.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        nonlocal closed, visible, requested, last_captured, cancel_input
        if visible and not closed:
            requested = False
            visible = False
            if cancel_input is not None:
                cancel_input()
                cancel_input = None
            hide_day_popup(canvas)
            if manual:
                closed = True
                window.destroy()
            else:
                window.withdraw()
                last_captured = time.monotonic()
        print(None)

    def on_card_click(event):
        """Focus the agent whose card was clicked, like a taskbar tile click.

        Parameters: event - Tk button event carrying x and y.
        Returns: None.
        """
        print(f"event={event}")
        regions = getattr(canvas, "_afk_card_regions", None) or []
        row = card_at(regions, event.x, event.y)
        argv = focus_agent_argv(row) if row is not None else None
        if argv is not None:
            subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            close_window()
        print(None)

    canvas.bind("<Button-1>", on_card_click)
    canvas.bind("<Motion>", make_day_motion_handler(window, canvas))
    canvas.bind("<Leave>", lambda _event: hide_day_popup(canvas))
    if not manual and isinstance(canvas, TkCanvas) and hasattr(window, "createfilehandler"):
        hotkey = activity_socket("acc-afk-toggle-")
    if manual or hotkey is not None:
        window.bind("<FocusOut>", lambda _event: (
            close_window() if requested and not dashboard_has_focus(window) else None
        ))
    receiver = None if manual else activity_socket()
    media_monitor = None if manual else start_desktop_media_monitor()
    last_captured = None
    previous_idle = None
    idle_offset = 0
    media_pending = None
    pending_reset = None

    def load_dashboard(sources):
        """Read monitor and dashboard sources without accessing Tk.

        Parameters: sources - paired dashboard status and taskbar documents.
        Returns: monitor geometry and joined dashboard snapshot.
        """
        print("sources=<redacted>")
        status, bar = sources
        monitor = primary_geometry()
        entries = status.get("entries")
        tmux_names = {
            str(row["tmux_name"])
            for row in (entries if isinstance(entries, list) else ())
            if isinstance(row, dict) and row.get("tmux_name")
        }
        models, efforts = read_session_metadata(state / "sessions/registry.json", tmux_names)
        snapshot = workspace_snapshot(status, bar, models, efforts)
        snapshot["codex_status"] = read_snapshot(status_root / "agentic-cli-status/status.json")
        snapshot["daily_activity"] = read_snapshot(state / "daily_activity.json")
        snapshot["presence"] = activity_presence_line(state, status, bar, snapshot["daily_activity"], time.time())
        snapshot["spotify_title"] = spotify_playback_title(force=not visible and hotkey is None)
        result = monitor, snapshot
        print("result=<redacted dashboard>")
        return result

    def prepare_dashboard(monitor, snapshot):
        """Draw a complete frame at the target monitor size without mapping it.

        Parameters: monitor - primary display geometry, snapshot - joined dashboard data.
        Returns: None.
        """
        print(f"monitor={monitor} snapshot={snapshot}")
        nonlocal geometry
        if monitor is None and isinstance(canvas, TkCanvas):
            monitor = f"{window.winfo_screenwidth()}x{window.winfo_screenheight()}+0+0"
        desired_geometry, viewport = inset_geometry(monitor)
        if desired_geometry and desired_geometry != geometry:
            window.geometry(desired_geometry)
            geometry = desired_geometry

        draw_dashboard(canvas, snapshot, viewport)
        canvas._afk_activity = snapshot.get("daily_activity") or {}
        reanchor_day_popup(window, canvas)
        print(None)

    def finish_refresh():
        """Paint completed background reads on the Tk thread without blocking input.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        nonlocal pending_frame
        if pending_frame.done():
            frame, pending_frame = pending_frame, None
            prepare_dashboard(*frame.result())
        else:
            window.after(16, finish_refresh)
        print(None)

    def focus_dashboard():
        """Give the mapped dashboard X11 focus so click-away produces FocusOut.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        # Tk 9 skips the X focus request for override-redirect windows.
        # Keep the window unmanaged during mapping and restore that flag immediately.
        window.overrideredirect(False)
        try:
            window.focus_force()
        finally:
            window.overrideredirect(True)
        print(None)

    def show_dashboard():
        """Map the prepared canvas and focus it for an explicit request.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        nonlocal visible, cancel_input
        bg = dashboard_bg(requested)
        canvas.configure(bg=bg)
        canvas._afk_bg = bg
        if not visible:
            if not requested and isinstance(canvas, TkCanvas) and hasattr(window, "winfo_pointerxy"):
                cancel_input = watch_first_input(window, receiver, media_monitor, pending_input, close_window)
            window.deiconify()
            window.update_idletasks()
            window.attributes("-alpha", 0.95 if requested else 0.8)
            if requested:
                focus_dashboard()
        window.lift()
        visible = True
        print(None)

    def toggle_dashboard(source, mask):
        """Handle each authenticated hotkey immediately on the Tk event loop.

        Parameters: source - readable socket, mask - Tk readiness flags.
        Returns: None.
        """
        print(f"source={source} mask={mask}")
        nonlocal requested, last_captured
        if captured_activity(source, toggle=True):
            if visible:
                close_window()
            else:
                last_captured = time.monotonic()
                requested = True
                show_dashboard()
        print(None)

    def refresh_manual():
        """Refresh an explicitly opened window without checking for desktop idle.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        if not closed:
            prepare_dashboard(*load_dashboard(dashboard_sources(state)))
            show_dashboard()
            window.after(1000, refresh_manual)
        print(None)

    def tick():
        """Refresh idle state and apply display power or update the dashboard.

        Thin wrapper delegating to _tick_impl.
        Parameters: none.
        Returns: the _tick_impl result.
        """
        print("parameters=none", file=sys.stderr)
        _result = _tick_impl()
        print(_result, file=sys.stderr)
        return _result

    def _tick_impl():
        """Refresh idle state and apply display power or update the dashboard.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        nonlocal pending_frame, cancel_input
        nonlocal visible, last_captured, previous_idle, idle_offset, media_pending, pending_reset
        nonlocal power_saved, standby_layout, wake_deadline, previous_serial, attempted_serial
        nonlocal window_snapshot, restored_serial
        if closed:
            print(None)
            return
        activity = captured_activity(receiver)
        activity.update(pending_input)
        pending_input.clear()
        idle = idle_milliseconds()
        activity.update(captured_activity(receiver))
        if media_monitor is not None:
            activity.update(media_monitor.drain())
        # Keep the song cache fresh in the background and re-query instantly
        # when a media key was pressed, so the window opens on the current song.
        spotify_playback_title(force=any(message.startswith(b"media") for message in activity))
        if b"activity" in activity:
            last_captured = time.monotonic()
            idle_offset = 0
            media_pending = None
            pending_reset = None
        elif visible:
            received_at = time.monotonic()
            media_times = [received_at] if b"media" in activity else []
            for message in activity:
                if message.startswith(b"media:"):
                    try:
                        timestamp = float(message[6:])
                    except ValueError:
                        continue
                    if math.isfinite(timestamp) and received_at - 5 <= timestamp <= received_at:
                        media_times.append(timestamp)
            if media_times:
                media_pending = max(media_times)
        if pending_reset is not None:
            saved_idle, reset_time = pending_reset
            idle_offset = saved_idle if (media_pending is not None and abs(media_pending - reset_time) < 0.35 and b"activity" not in activity) else 0
            pending_reset = None
            media_pending = None
        if idle is not None:
            if previous_idle is not None and idle < previous_idle:
                if media_pending is not None and abs(time.monotonic() - idle / 1000 - media_pending) < 0.35:
                    idle_offset += previous_idle
                elif visible and (receiver is not None or media_monitor is not None) and not activity:
                    pending_reset = (idle_offset + previous_idle, time.monotonic() - idle / 1000)
                    media_pending = None
                    previous_idle = idle
                    window.after(350, tick)
                    print(None)
                    return
                else:
                    idle_offset = 0
                media_pending = None
            previous_idle = idle
            idle += idle_offset
        idle_seconds = idle / 1000 if idle is not None else 0
        if last_captured is not None:
            idle_seconds = min(idle_seconds, time.monotonic() - last_captured)
        if manage_power:
            standby_seconds = read_afk_timeout(state / "settings.json")
            standby_due = idle_seconds >= standby_seconds
            if standby_due and power_saved is None:
                standby_layout = read_x11_display_layout()
                restored_serial = None
                window_snapshot = ""
                if standby_layout and standby_layout.arguments and len(standby_layout.positions) > 1:
                    window_snapshot = exchange_window_positions("")
                wake_deadline = None
                previous_serial = None
                attempted_serial = None
                power_saved = set_x11_display_power(awake=False)
            elif not standby_due and (idle is not None or b"activity" in activity):
                if not power_saved or set_x11_display_power(awake=True):
                    if power_saved and standby_layout and standby_layout.primary and standby_layout.arguments:
                        wake_deadline = time.monotonic() + X11_WAKE_CHECK_SECONDS
                    power_saved = None

            if wake_deadline is not None:
                if time.monotonic() >= wake_deadline:
                    wake_deadline = None
                    window_snapshot = ""
                else:
                    current = read_x11_display_layout()
                    # Let Mutter settle for a tick. A second disconnect may follow
                    # the first recovery, so handle each stable configuration once.
                    if current and current.serial == previous_serial:
                        if attempted_serial != current.serial and primary_needs_restore(standby_layout, current):
                            attempted_serial = current.serial
                            if restore_x11_display_layout(standby_layout, current) and not window_snapshot:
                                wake_deadline = None
                        elif (window_snapshot and restored_serial != current.serial
                              and matching_desktop(standby_layout, current)):
                            if exchange_window_positions(window_snapshot):
                                restored_serial = current.serial
                    previous_serial = current.serial if current else None
        show_status = idle_seconds >= screensaver_seconds and not power_saved
        sources = dashboard_sources(state) if show_status or hotkey is not None else ({}, {})
        automatic = show_status and dashboard_entries(sources[0], datetime.now(timezone.utc))
        if loader is not None:
            if pending_frame is None and not power_saved:
                pending_frame = loader.submit(load_dashboard, sources)
                window.after(16, finish_refresh)
        elif automatic or hotkey is not None:
            # Prime the canvas once before accepting hotkeys.
            prepare_dashboard(*load_dashboard(sources))
        if requested or automatic:
            show_dashboard()
        elif visible:
            if cancel_input is not None:
                cancel_input()
                cancel_input = None
            window.withdraw()
            visible = False
        if not closed:
            window.after(1000, tick)
        print(None)

    pending_frame = loader = None
    try:
        if manual:
            refresh_manual()
        else:
            screensaver_seconds = read_screensaver_delay()
            tick()
            if hotkey is not None:
                loader = ThreadPoolExecutor(max_workers=1)
                window.createfilehandler(hotkey, tk.READABLE, toggle_dashboard)
        window.mainloop()
    finally:
        if cancel_input is not None:
            cancel_input()
        if power_saved:
            set_x11_display_power(awake=True)
        if hotkey is not None:
            if loader is not None:
                loader.shutdown(wait=False)
            window.deletefilehandler(hotkey)
            hotkey.close()
        if receiver is not None:
            receiver.close()
        if media_monitor is not None:
            media_monitor.close()
    print(None)
