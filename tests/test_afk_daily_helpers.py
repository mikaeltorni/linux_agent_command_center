"""Direct public checks for independent AFK daily popup helpers."""

from unittest.mock import MagicMock, Mock

import pytest

import acc_afk_daily as daily


def _popup_canvas(width=200, height=100, screen_width=1000, screen_height=800, root_x=50, root_y=60):
    """Build isolated popup and canvas geometry doubles.

    Parameters: width - popup width; height - popup height; screen_width - screen width;
        screen_height - screen height; root_x - canvas root x; root_y - canvas root y.
    Returns: popup and canvas mocks with the requested geometry.
    """
    print(f"width={width} height={height} screen_width={screen_width} screen_height={screen_height} root_x={root_x} root_y={root_y}")
    popup = MagicMock()
    popup.winfo_reqwidth.return_value = width
    popup.winfo_reqheight.return_value = height
    canvas = MagicMock()
    canvas.winfo_screenwidth.return_value = screen_width
    canvas.winfo_screenheight.return_value = screen_height
    canvas.winfo_rootx.return_value = root_x
    canvas.winfo_rooty.return_value = root_y
    result = (popup, canvas)
    print("result=<popup and canvas doubles>")
    return result


def test_position_day_popup_places_above_below_and_clamps_to_screen():
    """Calculate established popup geometry while leaving Tk calls in the adapter.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    popup, canvas = _popup_canvas()
    daily.position_day_popup(popup, canvas, (100, 200, 180, 240, "day"))
    popup.geometry.assert_called_once_with("200x100+90+152")

    popup, canvas = _popup_canvas(root_x=0, root_y=0)
    daily.position_day_popup(popup, canvas, (100, 10, 180, 40, "day"))
    popup.geometry.assert_called_once_with("200x100+40+48")

    popup, canvas = _popup_canvas()
    daily.position_day_popup(popup, canvas, (900, 780, 1000, 790, "day"))
    popup.geometry.assert_called_once_with("200x100+796+696")
    print(None)


def test_reanchor_day_popup_preserves_original_popup_and_cell(monkeypatch):
    """Find the current day cell and reanchor the original popup object.

    Parameters: monkeypatch - isolated popup operation adapters.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    popup, canvas = _popup_canvas()
    first = (0, 0, 20, 20, "2026-01-01")
    second = (20, 20, 40, 40, "2026-01-02")
    canvas._afk_day_popup = popup
    canvas._afk_popup_day = "2026-01-02"
    canvas._afk_day_cells = [first, second]
    calls = []

    def fake_position(popup_arg, canvas_arg, cell):
        """Record one reanchor operation.

        Parameters: popup_arg - popup object; canvas_arg - canvas object; cell - selected cell.
        Returns: None.
        """
        print(f"popup_arg=<redacted> canvas_arg=<redacted> cell={cell}")
        calls.append((popup_arg, canvas_arg, cell))
        print(None)

    monkeypatch.setattr(daily, "position_day_popup", fake_position)
    result = daily.reanchor_day_popup(MagicMock(), canvas)
    assert result is popup
    assert calls == [(popup, canvas, second)]
    assert calls[0][2] is second
    print(None)


def test_reanchor_day_popup_rejects_short_cell_like_python_indexing(monkeypatch):
    """Raise IndexError for a four-field cell instead of hiding the popup.

    Parameters: monkeypatch - isolated popup hide adapter.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    popup, canvas = _popup_canvas()
    canvas._afk_day_popup = popup
    canvas._afk_popup_day = "day"
    canvas._afk_day_cells = [(0, 0, 1, 1)]
    hide = Mock()
    monkeypatch.setattr(daily, "hide_day_popup", hide)
    with pytest.raises(IndexError):
        daily.reanchor_day_popup(MagicMock(), canvas)
    hide.assert_not_called()
    print(None)


def test_position_day_popup_clamps_to_dashboard_monitor_bounds():
    """Keep the day popup inside the dashboard's monitor on multi-monitor desktops.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    # Primary monitor DP-4 sits below monitor 1 (DP-0 at +0+0) on a 6000x5384 desktop.
    popup, canvas = _popup_canvas(
        width=200, height=200, screen_width=6000, screen_height=5384, root_x=192, root_y=2268
    )
    canvas._afk_monitor_geometry = "3840x2160+0+2160"
    daily.position_day_popup(popup, canvas, (100, 10, 180, 40, "day"))
    popup.geometry.assert_called_once_with("200x200+232+2316")

    popup, canvas = _popup_canvas(
        width=200, height=100, screen_width=6000, screen_height=5384, root_x=192, root_y=2268
    )
    canvas._afk_monitor_geometry = "3840x2160+0+2160"
    daily.position_day_popup(popup, canvas, (3600, 1500, 3680, 1530, "day"))
    popup.geometry.assert_called_once_with("200x100+3636+3660")

    popup, canvas = _popup_canvas(width=200, height=100)
    canvas._afk_monitor_geometry = "3840x2160+0+2160"
    canvas.winfo_rootx.side_effect = daily.TclError("unmapped")
    daily.position_day_popup(popup, canvas, (100, 200, 180, 240, "day"))
    popup.geometry.assert_called_once_with("200x100+40+2252")
    print(None)
