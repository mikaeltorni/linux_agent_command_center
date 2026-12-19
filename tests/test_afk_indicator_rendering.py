"""test_afk_indicator checks: rendering scenarios (split from tests/test_afk_indicator.py)."""

import json
import os
import subprocess
import sys
from pathlib import Path
import pytest

from test_afk_indicator_common import (
    SCRIPT,
    _ManualCanvas,
    _ManualWindow,
    _bg_canvas_spy,
    _load_afk_module,
    _load_indicator_with_stubbed_tk,
    _status_launcher,
    isolate_display_session,
)


def test_dashboard_clock_is_large_right_aligned_and_updates(monkeypatch, tmp_path):
    """Draw the current local time with seconds on every visible refresh.

    Parameters: monkeypatch - isolated desktop and clock; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from datetime import datetime, timedelta, timezone
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_clock", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    moments = iter([datetime(2026, 11, 12, 10, 34, 56, tzinfo=timezone.utc), datetime(2026, 11, 12, 10, 34, 57, tzinfo=timezone.utc)])
    class Clock(datetime):
        """Provide controlled local clock ticks for the watcher."""
        @classmethod
        def now(cls, tz=None):
            """Return the next dashboard instant or a fixed run-clock instant.

            Parameters: cls - clock class; tz - optional requested timezone.
            Returns: aware current time for the requested clock.
            """
            print(f"cls={cls} tz={tz}")
            result = next(moments).astimezone() if tz is None else datetime(2026, 11, 12, 10, 34, 56, tzinfo=timezone.utc).astimezone(tz)
            print(result)
            return result
    canvas, window = MagicMock(), MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    monkeypatch.setattr(module, "datetime", Clock)
    monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(return_value=window), Canvas=MagicMock(return_value=canvas)))
    monkeypatch.setattr(module, "primary_geometry", lambda: "1920x1080+0+0")
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"phase": "RUNNING"}]}))
    callbacks = [True]
    def next_tick(delay, callback):
        """Run the second scheduled refresh once.

        Parameters: delay - poll interval; callback - refresh callback.
        Returns: None.
        """
        print(f"delay={delay} callback={callback}")
        if callbacks:
            callbacks.pop()
            callback()
        print(None)
    window.after.side_effect = next_tick
    module.watch()
    expected = [(datetime(2026, 11, 12, 10, 34, 56, tzinfo=timezone.utc) + timedelta(seconds=i)).astimezone().strftime("%H:%M:%S") for i in range(2)]
    clocks = [call for call in canvas.create_text.call_args_list if call.kwargs.get("text") in expected]
    assert [call.kwargs["text"] for call in clocks] == expected
    assert all(call.kwargs.get("anchor") == "ne" and call.args[0] > 1400 and call.kwargs["font"][1] >= 28 for call in clocks)
    print(None)


def test_provider_logo_is_centered_on_title_at_multiple_scales(monkeypatch, tmp_path):
    """Align a compact provider mark to its title without touching the time row.

    Parameters: monkeypatch - isolated desktop probes; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_logo_alignment", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "spotify_playback_title", lambda *args, **kwargs: None)
    class Photo:
        """Track pixel dimensions through Tk image scaling."""
        def __init__(self, file):
            """Initialize a bundled image.

            Parameters: self - image; file - source filename.
            Returns: None.
            """
            print(f"self={object.__repr__(self)} file={file}")
            self.size = 64
            print(None)
        def zoom(self, factor):
            """Apply integral enlargement.

            Parameters: self - image; factor - enlargement ratio.
            Returns: the image.
            """
            print(f"self={self} factor={factor}")
            self.size *= factor
            print(self)
            return self
        def subsample(self, factor):
            """Apply integral reduction.

            Parameters: self - image; factor - reduction ratio.
            Returns: the image.
            """
            print(f"self={self} factor={factor}")
            self.size //= factor
            print(self)
            return self
    monkeypatch.setattr(module, "idle_milliseconds", lambda: 400000)
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    (tmp_path / "agent_status_snapshot.json").write_text(json.dumps({"entries": [{"tmux_name": "a", "phase": "RUNNING", "kind": "codex"}]}))
    (tmp_path / "model_status_bar.json").write_text(json.dumps({"providers": [{"agents": [{"tmux_name": "a", "title": "Align this title"}]}]}))
    for width in (1600, 3200):
        monitor = f"{round(width / 0.9)}x2000+0+0"
        monkeypatch.setattr(module, "primary_geometry", lambda: monitor)
        canvas = MagicMock()
        canvas.winfo_width.return_value = width
        canvas.winfo_height.return_value = 1800
        monkeypatch.setattr(module, "tk", MagicMock(Tk=MagicMock(), Canvas=MagicMock(return_value=canvas), PhotoImage=Photo))
        module.watch()
        logo = canvas.create_image.call_args
        title = next(call for call in canvas.create_text.call_args_list if call.kwargs.get("text") == "Align this title")
        scale = width / 1600
        assert logo.kwargs["anchor"] == "center"
        assert logo.kwargs["image"].size == 20 * scale
        assert logo.args[1] == title.args[1] + 12 * scale
        assert logo.args[0] + logo.kwargs["image"].size / 2 < title.args[0]
        assert logo.args[1] + logo.kwargs["image"].size / 2 < title.args[1] + 27 * scale
    print(None)


def test_afk_header_reclaims_space_below_clock(monkeypatch):
    """Place the usage panel directly below the compact song and clock header.

    Parameters: monkeypatch - isolated desktop probes.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from unittest.mock import MagicMock
    spec = importlib.util.spec_from_file_location("afk_compact_header", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    canvas = MagicMock()
    canvas.winfo_width.return_value = 1600
    canvas.winfo_height.return_value = 900
    monkeypatch.setattr(module, "provider_icon", lambda *args: None)
    module.draw_dashboard(canvas, {"spotify_title": "Artist - Song", "entries": [
        {"phase": "RUNNING", "workspace": 1, "category": "feature", "category_color": "4ade80"}]})
    panel = next(call for call in canvas.create_rectangle.call_args_list if call.kwargs.get("fill") == "#101f2d")
    separator = next(call for call in canvas.create_line.call_args_list if call.kwargs.get("fill") == "#2b4053")
    badge = next(call for call in canvas.create_text.call_args_list if call.kwargs.get("text") == "FEATURE")
    footer = next(call for call in canvas.create_text.call_args_list if call.kwargs.get("text") == "STARS GAINED  /  STARS LOST  /  COMMITS  /  TOKENS")
    assert separator.args[1] == 80
    assert panel.args[1] == 97
    assert badge.args[1] == 200
    assert badge.kwargs["fill"] == "#4ade80"
    assert footer.args[1] == 670
    print(None)


def test_afk_smooth_text_renders_antialiased_transparent_png():
    """Render antialiased text into an image accepted by the actual Tk canvas.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    import importlib.util
    import os
    import tkinter as tk
    import pytest
    if not os.environ.get("DISPLAY"):
        pytest.skip("X11 display is unavailable")
    spec = importlib.util.spec_from_file_location("afk_real_font", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    root = tk.Tk()
    root.withdraw()
    try:
        canvas = tk.Canvas(root, width=400, height=80)
        canvas.create_text(0, 0, anchor="nw", text="Smooth dashboard", font=("Sans", 28, "bold"))
        module.enable_smooth_text(canvas)
        canvas.delete("all")
        item = canvas.create_text(0, 0, anchor="nw", text="Smooth dashboard", font=("Sans", 28, "bold"))
        assert canvas.type(item) == "image"
        assert canvas._afk_text_cache
        assert module.measure_card_text(canvas, "WWWW", 28) > module.measure_card_text(canvas, "iiii", 28)
    finally:
        root.destroy()
    print(None)


def test_smooth_dashboard_draws_all_text_with_real_canvas():
    """Render the actual dashboard as retained antialiased image labels.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    import importlib.util
    import os
    import tkinter as tk
    import pytest
    if not os.environ.get("DISPLAY"):
        pytest.skip("X11 display is unavailable")
    spec = importlib.util.spec_from_file_location("afk_real_dashboard", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    root = tk.Tk()
    root.withdraw()
    try:
        canvas = tk.Canvas(root, width=1600, height=900)
        canvas.winfo_width = lambda: 1600
        canvas.winfo_height = lambda: 900
        module.enable_smooth_text(canvas)
        snapshot = {"spotify_title": "Artist - Song", "entries": [{"phase": "RUNNING", "title": "Example", "model": "GPT-6.1 Terra", "reasoning_effort": "high"}]}
        module.draw_dashboard(canvas, snapshot)
        assert any(key[0] == "Artist - Song" for key in canvas._afk_text_cache)
        assert any(key[0] == "HIGH" for key in canvas._afk_text_cache)
        assert not any(canvas.type(item) == "text" for item in canvas.find_all())
        assert len(canvas._afk_frame_images) > 20
        width, height, png = canvas._afk_text_renderer.render("Smooth", 28, True, "#f4f8ff")
        assert width > 0 and height > 0 and png.startswith(bytes((137, 80, 78, 71, 13, 10, 26, 10)))
        module.draw_dashboard(canvas, snapshot)
        assert len(canvas._afk_text_cache) <= 512
    finally:
        root.destroy()
    print(None)
