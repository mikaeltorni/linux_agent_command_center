"""Exercise terminal overlays through a real isolated X11 server."""

import os
import re
import select
import shutil
import subprocess
import sys
import time
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

import pytest

import kitty_outline_helper as helper
from agent_workflow_status import WorkflowMicrostep
from kitty_outline import build_frame_workflow_line
from summary_inline_x11 import InlineSummaryController


@pytest.fixture
def workflow_display(monkeypatch):
    """Open a private X11 display for rendering and mouse events.

    Parameters: monkeypatch - isolated display environment changes.
    Returns: a connected display wrapper for the duration of the test.
    """
    print(f"monkeypatch={monkeypatch}")
    if not shutil.which("Xvfb") or not shutil.which("xdotool"):
        pytest.skip("Xvfb and xdotool are needed for the isolated X11 check")
    read_fd, write_fd = os.pipe()
    with os.fdopen(read_fd, "rb") as number, os.fdopen(write_fd, "wb") as ready:
        with subprocess.Popen(
            ["Xvfb", "-displayfd", str(ready.fileno()), "-screen", "0", "1600x1000x24",
             "-nolisten", "tcp"], pass_fds=(ready.fileno(),),
        ) as server:
            try:
                ready.close()
                assert select.select([number], [], [], 5)[0], "Xvfb did not become ready"
                display_number = number.readline().decode().strip()
                assert display_number.isdecimal(), "Xvfb did not publish a display number"
                monkeypatch.setenv("DISPLAY", f":{display_number}")
                monkeypatch.delenv("XAUTHORITY", raising=False)
                display = helper.X11Display()
                try:
                    print(display)
                    yield display
                finally:
                    display.close()
            finally:
                server.terminate()
    print(None)


@pytest.mark.parametrize("width,height", [(640, 360), (1280, 880)])
def test_active_workflow_details_toggle_on_real_clicks(workflow_display, width, height):
    """Hide Todo and Completed while the workflow keeps updating, then reopen them.

    Parameters: workflow_display - disposable X11 display; width and height - terminal size.
    Returns: None.
    """
    print(f"workflow_display={workflow_display} width={width} height={height}")
    display = workflow_display
    offset = (0, 0, width, height)
    parent = display.create_strip((0, 0, 0), 1)
    display.place(parent, *offset, (0, 0, 0), 1)
    panel = helper.TerminalBannerHost(display, "active", align="right", y_offset=helper.WORKFLOW_PANEL_TOP)
    frame = SimpleNamespace(spec=SimpleNamespace(x11_id=parent), workflow=panel)
    controller = InlineSummaryController(display, helper._X11, None, None)
    spec = helper.WorkflowProgressSpec(
        (("Write documentation", "in_progress"),),
        (
            WorkflowMicrostep(1, "Write documentation", "Review install", "complete", ""),
            WorkflowMicrostep(2, "Write documentation", "Update README", "in_progress", ""),
            WorkflowMicrostep(3, "Write documentation", "Commit README", "pending", ""),
        ),
        estimate_label="~3m left",
        loaded_skills=("setup-repository-guidelines",),
    )
    panel.update_spec(spec)
    with patch.object(panel, "_paint", wraps=panel._paint) as paint:
        panel.place(0, 0, width, 4, parent, offset, now=1)
        expanded = display.window_geometry(panel.win)
        text = paint.call_args.args[0]
        assert "Todo:\nCommit README" in text
        assert "Completed:\nReview install" in text
        assert "setup-repository-guidelines" in text
        subprocess.run(
            ["xdotool", "mousemove", "--window", str(panel.win), "6", str(expanded[3] - 3), "click", "1"],
            check=True, timeout=5,
        )
        controller.poll({"active": frame})
        panel.place(0, 0, width, 4, parent, offset, now=2)
        collapsed = display.window_geometry(panel.win)
        assert collapsed[3] < expanded[3]
        assert paint.call_args.args[0] == "Write documentation · Update README 1 out of 3 · ~3m left"

        panel.update_spec(replace(
            spec, estimate_label="~2m left", microsteps=(
                spec.microsteps[0],
                replace(spec.microsteps[1], status="complete"),
                replace(spec.microsteps[2], status="in_progress"),
            ),
        ))
        panel.place(0, 0, width, 4, parent, offset, now=3)
        assert paint.call_args.args[0] == "Write documentation · Commit README 2 out of 3 · ~2m left"
        subprocess.run(
            ["xdotool", "mousemove", "--window", str(panel.win), "6", "6", "click", "1"],
            check=True, timeout=5,
        )
        controller.poll({"active": frame})
        panel.place(0, 0, width, 4, parent, offset, now=4)
        reopened = paint.call_args.args[0]
        assert "Completed:\nReview install\nUpdate README" in reopened
        assert "setup-repository-guidelines" in reopened
    print(None)


def test_completed_workflow_reflows_on_real_clicks(workflow_display):
    """Collapse the regular Completed list and reopen it via real mouse clicks.

    Parameters: workflow_display - disposable X11 display.
    Returns: None.
    """
    print(f"workflow_display={workflow_display}")
    display = workflow_display
    parent = display.create_strip((0, 0, 0), 1)
    display.place(parent, 0, 0, 800, 600, (0, 0, 0), 1)
    panel = helper.TerminalBannerHost(display, "completed", align="right", y_offset=42)
    spec = helper.WorkflowProgressSpec(
        (("Write code", "complete"),), ended="Complete",
        code_summaries=({"number": "1.2",
                         "summary": "Completed repository change with a long description",
                         "status": "complete"},),
        loaded_skills=("setup-repository-guidelines",),
    )
    panel.update_spec(spec)
    frame = SimpleNamespace(spec=SimpleNamespace(x11_id=parent), workflow=panel)
    controller = InlineSummaryController(display, helper._X11, None, None)
    offset = (0, 0, 800, 600)
    with patch.object(panel, "_paint", wraps=panel._paint) as paint:
        panel.place(0, 0, 800, 4, parent, offset, now=1)
        expanded = display.window_geometry(panel.win)
        assert "Completed:\n1 · Completed repository change" in paint.call_args.args[0]
        assert "setup-repository-guidelines" in paint.call_args.args[0]
        subprocess.run(
            ["xdotool", "mousemove", "--window", str(panel.win), "6", str(expanded[3] - 3), "click", "1"],
            check=True, timeout=5,
        )
        controller.poll({"completed": frame})
        panel.place(0, 0, 800, 4, parent, offset, now=1.1)
        collapsed = display.window_geometry(panel.win)
        assert collapsed[2] < expanded[2]
        assert collapsed[3] < expanded[3]
        assert paint.call_args.args[0] == "Complete"

        panel.update_spec(replace(spec, feature_estimates={"unused": {"label": "4m"}}))
        paint.reset_mock()
        panel.place(0, 0, 800, 4, parent, offset, now=3)
        assert display.window_geometry(panel.win) == collapsed
        paint.assert_not_called()

        subprocess.run(
            ["xdotool", "mousemove", "--window", str(panel.win), "6", "6", "click", "1"],
            check=True, timeout=5,
        )
        controller.poll({"completed": frame})
        panel.place(0, 0, 800, 4, parent, offset, now=3.1)
        assert display.window_geometry(panel.win) == expanded
        assert "Completed:\n1 · Completed repository change" in paint.call_args.args[0]
    print(None)


def test_workflow_panel_survives_idle_ticks_and_x11_exposure(workflow_display):
    """Keep the completed bar cached during time ticks and when uncovered.

    Parameters: workflow_display - disposable X11 display.
    Returns: None.
    """
    print(f"workflow_display={workflow_display}")
    display = workflow_display
    offset = (0, 0, 800, 600)
    parent = display.create_strip((0, 0, 0), 1)
    display.place(parent, *offset, (0, 0, 0), 1)
    panel = helper.TerminalBannerHost(display, "completed", align="right", y_offset=42)
    panel.update_spec(helper.WorkflowProgressSpec((("Write code", "complete"),), ended="Complete"))
    panel.place(0, 0, 800, 4, parent, offset, now=1)
    with patch.object(display, "place", wraps=display.place) as place:
        panel.place(0, 0, 800, 4, parent, offset, now=2.5)
        panel.place(0, 0, 800, 4, parent, offset, now=4)
        place.assert_not_called()

    cover = display.create_strip((0, 0, 0), 1)
    display.place(cover, *offset, (0, 0, 0), 1, parent)
    helper._X11.XSync(display.dpy, False)
    display.destroy(cover)
    helper._X11.XSync(display.dpy, False)
    image = helper._X11.XGetImage(
        display.dpy, panel.win, helper.BANNER_PAD_X + 1, helper.BANNER_PAD_Y + 1,
        1, 1, -1, helper.Z_PIXMAP,
    )
    assert image
    try:
        assert helper._X11.XGetPixel(image, 0, 0) == display.pixel_for((92, 168, 255))
    finally:
        helper._X11.XDestroyImage(image)
    print(None)


def wait_for_workflow_panel_rect(window, accepts):
    """Wait for the helper's workflow child to reach the expected X11 rectangle.

    Parameters: window - frame X11 id; accepts - predicate on (x, y, width, height)
        relative to the frame window.
    Returns: the workflow panel's (x, y, width, height) in pixels.
    """
    print(f"window={window} accepts={accepts}")
    deadline = time.monotonic() + 3
    rect = None
    while time.monotonic() < deadline:
        tree = subprocess.check_output(
            ["xwininfo", "-id", str(window), "-children"], text=True, timeout=1,
        )
        panel = re.search(
            rf'^\s+0x[\da-f]+ "phrase-outline-strip": \(\)\s+(\d+)x(\d+)\+(-?\d+)\+({helper.WORKFLOW_PANEL_TOP + 4})\s',
            tree, re.MULTILINE,
        )
        if panel:
            rect = (int(panel[3]), int(panel[4]), int(panel[1]), int(panel[2]))
            if accepts(*rect):
                print(rect)
                return rect
        time.sleep(0.02)
    raise AssertionError(f"Workflow panel measured {rect}")


def wait_for_workflow_panel(window, accepts):
    """Wait for the helper's workflow child to reach the expected X11 geometry.

    Parameters: window - frame X11 id; accepts - predicate on the panel's width and height.
    Returns: the workflow panel's width and height in pixels.
    """
    print(f"window={window} accepts={accepts}")
    _x, _y, width, height = wait_for_workflow_panel_rect(
        window, lambda _px, _py, w, h: accepts(w, h),
    )
    size = (width, height)
    print(size)
    return size


def test_workflow_overlay_repositions_to_top_right_after_leftward_retile(workflow_display, tmp_path):
    """Keep the workflow overlay at top-right when a right-tiled console expands leftward.

    Parameters: workflow_display - private X11 server; tmp_path - isolated workflow plan.
    Returns: None.
    """
    print(f"workflow_display={workflow_display} tmp_path={tmp_path}")
    display = workflow_display
    title_height = 37
    thickness = 4
    frame = display.create_strip((0, 0, 0), 1)
    terminal = display.create_strip((0, 0, 0), 1)
    display.place(frame, 800, 0, 800, 600 + title_height, (0, 0, 0), 1)
    subprocess.run(
        ["xprop", "-id", str(terminal), "-f", "_NET_FRAME_EXTENTS", "32c",
         "-set", "_NET_FRAME_EXTENTS", f"0, 0, {title_height}, 0"],
        check=True, timeout=1,
    )
    display.place(terminal, 0, title_height, 800, 600, (0, 0, 0), 1, parent=frame)
    plan = tmp_path / "workflow.md"
    plan.write_text(
        "## Tasks\n"
        "| Order | Task | Status | Details |\n"
        "| --- | --- | --- | --- |\n"
        "| 1 | Investigate | complete | Done. |\n"
        "| 2 | Plan | complete | Done. |\n"
        "| 3 | Write code | complete | Done. |\n"
        "| 4 | Write documentation | complete | Done. |\n",
        encoding="utf-8",
    )
    with subprocess.Popen(
        [sys.executable, helper.__file__], stdin=subprocess.PIPE, text=True,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    ) as app:
        try:
            app.stdin.write(
                f"{build_frame_workflow_line('retile', str(plan))}\n"
                f"UPSERT retile {terminal} 20 120 90 1 {thickness}\n"
            )
            app.stdin.flush()
            right_half = wait_for_workflow_panel_rect(
                frame, lambda px, _py, w, _h: px + w == 800 - thickness,
            )
            # Simulate closing the left sibling so this right-tiled console expands leftward
            # while its root right edge stays at x=1600.
            display.place(frame, 0, 0, 1600, 600 + title_height, (0, 0, 0), 1)
            display.place(terminal, 0, title_height, 1600, 600, (0, 0, 0), 1, parent=frame)
            full_width = wait_for_workflow_panel_rect(
                frame, lambda px, _py, w, _h: px + w == 1600 - thickness,
            )
            assert full_width[0] > right_half[0]
            # Retile back to the right half and verify the panel returns to its top-right.
            display.place(frame, 800, 0, 800, 600 + title_height, (0, 0, 0), 1)
            display.place(terminal, 0, title_height, 800, 600, (0, 0, 0), 1, parent=frame)
            returned = wait_for_workflow_panel_rect(
                frame, lambda px, _py, w, _h: px + w == 800 - thickness,
            )
            assert returned[0] == right_half[0]
        finally:
            try:
                app.communicate("QUIT\n", timeout=5)
            except subprocess.TimeoutExpired:
                app.kill()
                app.communicate()
                raise
    assert app.returncode == 0
    print(None)


@pytest.mark.parametrize("title_height", [0, 37])
def test_workflow_overlay_stays_within_console_after_resize(workflow_display, tmp_path, title_height):
    """Measure the compact outline of a long plan across terminal resizes.

    Parameters: workflow_display - private X11 server; tmp_path - isolated workflow plan;
        title_height - window-manager title bar height in pixels.
    Returns: None.
    """
    print(f"workflow_display={workflow_display} tmp_path={tmp_path} title_height={title_height}")
    display = workflow_display
    terminal = display.create_strip((0, 0, 0), 1)
    frame = terminal
    if title_height:
        frame = display.create_strip((0, 0, 0), 1)
        display.place(frame, 0, 0, 840, 874 + title_height, (0, 0, 0), 1)
        subprocess.run(
            ["xprop", "-id", str(terminal), "-f", "_NET_FRAME_EXTENTS", "32c",
             "-set", "_NET_FRAME_EXTENTS", f"0, 0, {title_height}, 0"],
            check=True, timeout=1,
        )
    parent = frame if title_height else None
    display.place(terminal, 0, title_height, 840, 874, (0, 0, 0), 1, parent=parent)
    plan = tmp_path / "workflow.md"
    plan.write_text(
        "## Tasks\n"
        "| Order | Task | Status | Details |\n"
        "| --- | --- | --- | --- |\n"
        "| 4 | Write documentation | in_progress | |\n\n"
        "## Microsteps\n"
        "| Step | Phase | Feature | Stage | Action | Status | Evidence |\n"
        "| --- | --- | --- | --- | --- | --- | --- |\n"
        "| 1 | Write documentation | - | - | Update README | in_progress | |\n"
        + "".join(
            f"| {step} | Write documentation | - | - | Review installation notes for terminal {step} | complete | |\n"
            for step in range(2, 20)
        ),
        encoding="utf-8",
    )
    with subprocess.Popen(
        [sys.executable, helper.__file__], stdin=subprocess.PIPE, text=True,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    ) as app:
        try:
            app.stdin.write(
                f"{build_frame_workflow_line('resize', str(plan))}\n"
                f"UPSERT resize {terminal} 20 120 90 1 4\n"
            )
            app.stdin.flush()
            expanded = wait_for_workflow_panel(frame, lambda w, h: 0 < w <= 630 and 70 < h <= 160)
            for width, height in ((840, 301), (330, 221), (330, 119), (319, 97), (840, 874)):
                if parent:
                    display.place(frame, 0, 0, width, height + title_height, (0, 0, 0), 1)
                display.place(terminal, 0, title_height, width, height, (0, 0, 0), 1, parent=parent)
                max_width = width * 3 // 4
                max_height = min(height * 3 // 4, height + title_height - helper.WORKFLOW_PANEL_TOP - 8)
                try:
                    wait_for_workflow_panel(frame, lambda w, h: 0 < w <= max_width and 0 < h <= max_height)
                except AssertionError as error:
                    raise AssertionError(
                        f"{width}×{height} console, cap {max_width}×{max_height}: {error}"
                    ) from error
            wait_for_workflow_panel(frame, lambda w, h: (w, h) == expanded)
        finally:
            try:
                app.communicate("QUIT\n", timeout=5)
            except subprocess.TimeoutExpired:
                app.kill()
                app.communicate()
                raise
    assert app.returncode == 0
    print(None)


def badge_background(display, window):
    """Read a background pixel inside the unlettered badge padding.

    Parameters: display - disposable X11 display; window - rendered badge id.
    Returns: the background pixel in the display's colormap.
    """
    print(f"display={display} window={window}")
    image = helper._X11.XGetImage(
        display.dpy, window, 4, 4, 1, 1, -1, helper.Z_PIXMAP,
    )
    assert image
    try:
        pixel = helper._X11.XGetPixel(image, 0, 0)
    finally:
        helper._X11.XDestroyImage(image)
    print(pixel)
    return pixel


def test_cli_badge_ignores_x11_clicks(workflow_display, tmp_path, monkeypatch):
    """Ignore old protocol messages and all former account badge gestures.

    Parameters: workflow_display - private X11 server; tmp_path - isolated registry;
        monkeypatch - environment and quota overrides.
    Returns: None.
    """
    print(f"workflow_display={workflow_display} tmp_path={tmp_path} monkeypatch={monkeypatch}")
    import codex_failover
    import tracker_sessions

    monkeypatch.setenv("ACC_STATE_DIR", str(tmp_path))
    monkeypatch.setattr(codex_failover, "available_cli_instances",
                        lambda status=None: {"CX1": ("codex", 1), "CX2": ("codex", 2)})
    row = tracker_sessions.record_session(
        kind="codex", project_path=str(tmp_path), project_name="test", summary="CX1",
        tmux_name="acc-cx1", root=tmp_path, launch_env={"ACC_CODEX_INSTANCE": "1"},
    )
    app = helper.OutlineHelperApp()
    display = workflow_display
    parent = display.create_strip((0, 0, 0), 1)
    offset = (0, 0, 800, 600)
    display.place(parent, *offset, (0, 0, 0), 1)
    try:
        app._handle_line("CLICKABLE acc-cx1 1")
        app._handle_line(f"UPSERT acc-cx1 {parent} 20 120 90 1 4")
        frame = app.frames["acc-cx1"]
        frame.set_banner(helper.BannerSpec("CX1→3", 0, (192, 132, 252)))
        assert frame.banner.place(0, 0, 800, 4, parent, offset) > 0
        app._handle_line("CLICKABLE acc-cx1 1")
        for gesture in (["click", "1"], ["keydown", "Alt_L", "click", "1", "keyup", "Alt_L"], ["click", "3"]):
            subprocess.run(
                ["xdotool", "mousemove", "--window", str(frame.banner.win), "6", "6", *gesture],
                check=True, timeout=5,
            )
            app.summary_editor.poll(app.frames)
            assert tracker_sessions.get_session(row["id"], root=tmp_path) == row, gesture
            assert frame.banner.spec.prefix == "CX1→3", gesture
        assert not frame.banner.clickable
        for label in ("CX1→2", "CX1", "CX3→2"):
            frame.set_banner(helper.BannerSpec(label, 0, (192, 132, 252)))
            assert frame.banner.spec.prefix == label
    finally:
        app._shutdown()
    print(None)


def test_restored_codex_badge_uses_persisted_target_background(workflow_display):
    """Paint active and inactive labels correctly on a newly created badge.

    Parameters: workflow_display - disposable X11 display.
    Returns: None.
    """
    print(f"workflow_display={workflow_display}")
    display = workflow_display
    parent = display.create_strip((0, 0, 0), 1)
    offset = (0, 0, 800, 600)
    display.place(parent, *offset, (0, 0, 0), 1)
    for index, (prefix, background) in enumerate((
        ("CX2→1", (0x0D, 0x39, 0x35)),
        ("CX2", (0x14, 0x14, 0x18)),
        ("CX2→2", (0x14, 0x14, 0x18)),
        ("CX2→VB1", (0x55, 0x2C, 0x15)),
        ("VB1→CX2∞", (0x21, 0x36, 0x68)),
        ("GK1 · Credits", (0x14, 0x14, 0x18)),
    )):
        banner = helper.TerminalBannerHost(display, f"restored-{index}")
        banner.update_spec(helper.BannerSpec(prefix, 0, (192, 132, 252)))
        assert banner.place(0, 0, 800, 4, parent, offset) > 0
        assert badge_background(display, banner.win) == display.pixel_for(background), prefix
        banner.destroy()
    print(None)


def wait_for_console_overlays(window, visible):
    """Wait for a console's X11 outline and labels to map or unmap.

    Parameters: window - the terminal's X11 ID; visible - whether overlays should be mapped.
    Returns: the IDs of mapped overlays when the expected state is reached.
    """
    print(f"window={window} visible={visible}")
    deadline = time.monotonic() + 3
    mapped = []
    while time.monotonic() < deadline:
        children = subprocess.check_output(
            ["xwininfo", "-id", str(window), "-children"], text=True, timeout=1,
        )
        overlays = re.findall(r'(?m)^\s+(0x[\da-f]+) "phrase-outline-[^"]+":', children)
        mapped = [
            xid for xid in overlays
            if "Map State: IsViewable" in subprocess.check_output(
                ["xwininfo", "-id", xid], text=True, timeout=1,
            )
        ]
        if (visible and len(mapped) >= 6) or (not visible and not mapped):
            print(mapped)
            return mapped
        time.sleep(0.02)
    raise AssertionError(f"Console {window}: expected visible={visible}, mapped overlays={mapped}")


def test_console_overlays_follow_each_windows_hidden_state(workflow_display, tmp_path, monkeypatch):
    """Keep overlays off a minimized console and resume them on the same window.

    Parameters: workflow_display - isolated X11 server; tmp_path - isolated tracker state;
        monkeypatch - environment fixture.
    Returns: None.
    """
    print(f"workflow_display={workflow_display} tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.setenv("ACC_STATE_DIR", str(tmp_path))
    display = workflow_display
    first = display.create_strip((0, 0, 0), 1)
    second = display.create_strip((0, 0, 0), 1)
    for window, x in ((first, 0), (second, 650)):
        display.place(window, x, 0, 640, 480, (0, 0, 0), 1)
    subprocess.run(
        ["xprop", "-id", str(first), "-f", "_NET_WM_STATE", "32a",
         "-set", "_NET_WM_STATE", "_NET_WM_STATE_HIDDEN"],
        check=True, timeout=1,
    )
    plan = tmp_path / "workflow.md"
    plan.write_text(
        "## Tasks\n"
        "| Order | Task | Status | Details |\n"
        "| --- | --- | --- | --- |\n"
        "| 4 | Write code | in_progress | Check X11 visibility. |\n",
        encoding="utf-8",
    )
    with subprocess.Popen(
        [sys.executable, helper.__file__], stdin=subprocess.PIPE, text=True,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    ) as app:
        try:
            app.stdin.write(
                f"UPSERT first {first} 20 120 90 1 4\n"
                f"{build_frame_workflow_line('first', str(plan))}\n"
                f"UPSERT second {second} 120 90 20 1 4\n"
                f"{build_frame_workflow_line('second', str(plan))}\n"
            )
            app.stdin.flush()
            wait_for_console_overlays(second, visible=True)
            wait_for_console_overlays(first, visible=False)

            subprocess.run(
                ["xprop", "-id", str(second), "-f", "_NET_WM_STATE", "32a",
                 "-set", "_NET_WM_STATE", "_NET_WM_STATE_HIDDEN"],
                check=True, timeout=1,
            )
            app.stdin.write(f"UPSERT second {second} 200 30 100 1 4\n")
            app.stdin.flush()
            wait_for_console_overlays(second, visible=False)

            subprocess.run(
                ["xprop", "-id", str(first), "-remove", "_NET_WM_STATE"],
                check=True, timeout=1,
            )
            wait_for_console_overlays(first, visible=True)
            wait_for_console_overlays(second, visible=False)
            subprocess.run(
                ["xprop", "-id", str(second), "-remove", "_NET_WM_STATE"],
                check=True, timeout=1,
            )
            wait_for_console_overlays(second, visible=True)
        finally:
            try:
                app.communicate("QUIT\n", timeout=5)
            except subprocess.TimeoutExpired:
                app.kill()
                app.communicate()
                raise
    assert app.returncode == 0
    print(None)


def test_console_cx_badges_render_account_priority_and_default_route(workflow_display, tmp_path, monkeypatch):
    """Render the account preference and default route on each real console badge.

    Parameters: workflow_display - private X11 server; tmp_path - isolated tracker root;
        monkeypatch - environment fixture.
    Returns: None.
    """
    print(f"workflow_display={workflow_display} tmp_path={tmp_path} monkeypatch={monkeypatch}")
    from datetime import datetime, timezone
    from unittest.mock import MagicMock

    from agent_status_publisher import AgentStatusEntry, apply_outlines_from_entries
    from kitty_outline import build_frame_label_line

    monkeypatch.setenv("ACC_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    priority = tmp_path / "codex-priority"
    quota = {"clis": {"codex": {"enabled": True, "instances": [
        {"id": 1, "available": True, "authenticated": True, "failover_target": 2},
        {"id": 2, "available": True, "authenticated": True, "failover_target": 1},
    ]}, "vibe": {"enabled": True, "available": True}}}
    entries = [
        AgentStatusEntry(key=name, phase="DONE", last_activity_at=datetime(2026, 12, 8, tzinfo=timezone.utc), kind=kind,
                         tmux_name=name, codex_instance=instance)
        for name, kind, instance in (
            ("acc-cx-one", "codex", "1"), ("acc-cx-two", "codex", "2"),
            ("acc-cx-custom", "codex", "2"), ("acc-vibe", "vibe", ""),
        )
    ]
    registry = [
        {"kind": "codex", "tmux_name": name, "launch_env": {"ACC_CODEX_INSTANCE": account}}
        for name, account in (("acc-cx-one", "1"), ("acc-cx-two", "2"))
    ] + [
        {"kind": "codex", "tmux_name": "acc-cx-custom",
         "launch_env": {"ACC_CODEX_INSTANCE": "2"}, "cli_failover_target": "VB1"},
    ]
    syncer = MagicMock()
    app = helper.OutlineHelperApp()
    display = workflow_display
    try:
        for i, entry in enumerate(entries):
            terminal = display.create_strip((0, 0, 0), 1)
            display.place(terminal, 390 * i, 0, 380, 300, (0, 0, 0), 1)
            app._handle_line(f"UPSERT {entry.tmux_name} {terminal} 20 120 90 1 4")
        for selected, target, expected in (
            ("1", 1, ("CX1→2", "CX2→1", "CX2→1", "VB1")),
            ("2", "VB1", ("CX1→2", "CX2→VB1", "CX2→VB1", "VB1")),
            ("0", None, ("CX1→2", "CX2", "CX2", "VB1")),
        ):
            quota["clis"]["codex"]["instances"][1]["failover_target"] = target
            priority.write_text(selected, encoding="utf-8")
            apply_outlines_from_entries(entries, outline_sync=syncer, registry_rows=registry, quota=quota)
            published = syncer.sync.call_args.kwargs["rate_limit_timers"]
            for entry, label in zip(entries, expected, strict=True):
                key = entry.tmux_name
                app._handle_line(build_frame_label_line(key, published[key]))
                badge = app.frames[key].banner
                assert badge.spec.text(now=1) == label
                assert badge.win
                pixel = helper._X11.XGetImage(
                    display.dpy, badge.win, 1, badge._last_box[3] - 1, 1, 1, -1, helper.Z_PIXMAP,
                )
                assert pixel
                try:
                    underlined = helper._X11.XGetPixel(pixel, 0, 0) == display.pixel_for((56, 214, 198))
                finally:
                    helper._X11.XDestroyImage(pixel)
                assert underlined == (entry.kind == "codex" and entry.codex_instance == selected)
                background = (0x0D, 0x39, 0x35) if label in ("CX1→2", "CX2→1") else (
                    (0x55, 0x2C, 0x15) if label == "CX2→VB1" else (0x14, 0x14, 0x18)
                )
                assert badge_background(display, badge.win) == display.pixel_for(background)
        current_badge = app.frames["acc-cx-two"].banner
        baseline = current_badge.spec
        old_label = build_frame_label_line("acc-cx-two", published["acc-cx-two"])
        for malformed in (" 1", " maybe CX1", " 1 VB1"):
            app._handle_line(old_label + malformed)
            assert current_badge.spec is baseline
    finally:
        app._shutdown()
    print(None)
