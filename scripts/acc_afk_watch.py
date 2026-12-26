"""acc_afk_indicator.py — watch: the AFK indicator main loop.
"""
import sys
import select
from concurrent.futures import ThreadPoolExecutor
import os
import subprocess
import time
import tkinter as tk
from tkinter import Canvas as TkCanvas, TclError
from pathlib import Path
from datetime import date, datetime, timedelta, timezone




# The hidden dashboard is kept drawn, so that a shortcut shows it at once.
HIDDEN_REFRESH_SECONDS = 5.0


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
    standby = _MonitorStandby(state) if manage_power else None
    clock = _IdleClock()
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
        nonlocal closed, visible, requested, cancel_input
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
                clock.dismissed()
        print(None)

    def on_card_click(event):
        """Focus a clicked agent card, or open the breakdown popup for a clicked day cell.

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
        else:
            cell = day_cell_at(getattr(canvas, "_afk_day_cells", None), event.x, event.y)
            if cell is not None:
                show_day_popup(window, canvas, getattr(canvas, "_afk_activity", None) or {}, cell)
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

    def prepare_dashboard(monitor, snapshot):
        """Draw a complete frame at the target monitor size without mapping it.

        Parameters: monitor - primary display geometry, snapshot - joined dashboard data.
        Returns: None.
        """
        print(f"monitor={monitor} snapshot=<redacted>")
        nonlocal geometry
        if monitor is None and isinstance(canvas, TkCanvas):
            monitor = f"{window.winfo_screenwidth()}x{window.winfo_screenheight()}+0+0"
        canvas._afk_monitor_geometry = monitor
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
        nonlocal requested
        if captured_activity(source, toggle=True):
            if visible:
                close_window()
            else:
                clock.dismissed()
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
            prepare_dashboard(*_load_dashboard(
                dashboard_sources(state), state, status_root, not visible and hotkey is None,
            ))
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
        nonlocal pending_frame, cancel_input, drawn_at
        nonlocal visible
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
        idle_seconds = clock.idle_seconds(
            idle, activity, visible=visible, sees_input=receiver is not None or media_monitor is not None,
        )
        if idle_seconds is None:
            window.after(350, tick)
            print(None)
            return
        if standby is not None:
            standby.update(idle_seconds, input_known=idle is not None or b"activity" in activity)
        power_saved = standby is not None and standby.saved
        show_status = idle_seconds >= screensaver_seconds and not power_saved
        due = visible or time.monotonic() - drawn_at >= HIDDEN_REFRESH_SECONDS
        sources = dashboard_sources(state) if show_status or due and hotkey is not None else ({}, {})
        automatic = show_status and dashboard_entries(sources[0], datetime.now(timezone.utc))
        if loader is not None:
            if pending_frame is None and not power_saved and (due or show_status):
                drawn_at = time.monotonic()
                pending_frame = loader.submit(_load_dashboard, sources, state, status_root, False)
                window.after(16, finish_refresh)
        elif automatic or due and hotkey is not None:
            drawn_at = time.monotonic()
            # Prime the canvas once before accepting hotkeys.
            prepare_dashboard(*_load_dashboard(
                sources, state, status_root, not visible and hotkey is None,
            ))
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
    drawn_at = float("-inf")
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
        if standby is not None and standby.saved:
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
