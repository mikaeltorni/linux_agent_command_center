"""Exercise terminal overlays through a real isolated X11 server."""

import os
import select
import shutil
import subprocess
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

import pytest

import kitty_outline_helper as helper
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
            ["Xvfb", "-displayfd", str(ready.fileno()), "-screen", "0", "1024x768x24",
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


def test_codex_badge_cycles_two_queued_x11_clicks(workflow_display, tmp_path, monkeypatch):
    """Click the rendered CX2 badge twice before the tracker processes either click.

    Parameters: workflow_display - disposable X11 display; tmp_path - isolated registry;
        monkeypatch - environment patcher.
    Returns: None.
    """
    print(f"workflow_display={workflow_display} tmp_path={tmp_path} monkeypatch={monkeypatch}")
    import codex_failover
    import tracker_sessions

    monkeypatch.setenv("AGENT_COMMAND_CENTER_STATE_DIR", str(tmp_path))
    note_id = "note-cx2"
    row = tracker_sessions.record_session(
        kind="codex", project_path=str(tmp_path), project_name="test", summary="CX2",
        tmux_name="acc-codex-x11-test", root=tmp_path,
        launch_env={"ACC_CODEX_INSTANCE": "2", "PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID": note_id},
    )
    session_id = row["id"]
    codex_failover.set_session_failover_target(session_id, 1, root=tmp_path)
    display = workflow_display
    parent = display.create_strip((0, 0, 0), 1)
    offset = (0, 0, 800, 600)
    display.place(parent, *offset, (0, 0, 0), 1)
    frame = helper.OutlineFrameHost(display, helper.FrameSpec(note_id, parent, (0, 0, 0), 1, 4))
    frame.set_banner(helper.BannerSpec("CX2→1", 0, (192, 132, 252)))
    frame.set_clickable(True)
    assert frame.banner.place(0, 0, 800, 4, parent, offset) > 0
    controller = InlineSummaryController(display, helper._X11, None, None)
    subprocess.run(
        ["xdotool", "mousemove", "--window", str(frame.banner.win), "6", "6",
         "click", "--repeat", "2", "1"],
        check=True, timeout=5,
    )
    controller.poll({note_id: frame})

    changes = codex_failover.process_outline_clicks(
        tmp_path, tracker_sessions.list_sessions(root=tmp_path), root=tmp_path, instance_ids=[1, 2],
    )
    assert [change["target"] for change in changes] == [0, 1]
    assert codex_failover.session_failover_target(tracker_sessions.get_session(session_id, root=tmp_path)) == 1
    print(None)
