"""Direct public checks for pure AFK workflow formatting helpers."""

import pytest

from acc_afk_format import _hex_rgb, _rgb_hex, workflow_dim_hex, workflow_segments


def test_hex_colors_round_trip_and_dim_toward_background():
    """Convert RGB bytes and preserve established phase dimming colors.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    assert _hex_rgb("#00ff80") == (0, 255, 128)
    assert _rgb_hex((0, 255, 128)) == "#00ff80"
    assert workflow_dim_hex("#37d3be") == "#206065"
    assert workflow_dim_hex("#eeab57") == "#605241"
    assert workflow_dim_hex("#37d3be", alpha=1.0) == "#37d3be"
    assert workflow_dim_hex("#37d3be", alpha=0.0) == "#142235"
    print(None)


def test_workflow_segments_keep_phase_colors_and_question_override():
    """Color complete, active, pending, and question segments by public contract.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    workflow = {
        "segments": [
            {"phase": "Plan", "status": "complete"},
            {"phase": "Write code", "status": "in_progress"},
            {"phase": "Write documentation", "status": "pending"},
        ]
    }
    blocks = workflow_segments(workflow, 100)
    assert [color for _start, _end, color in blocks] == ["#5ca8ff", "#37d3be", "#605241"]
    coordinates = [value for start, end, _color in blocks for value in (start, end)]
    assert coordinates == pytest.approx([0, 86 / 3, 86 / 3 + 7, 172 / 3 + 7, 172 / 3 + 14, 100])
    question = {
        "interaction": {"mode": "question"},
        "segments": [{"phase": "Write code", "status": "in_progress"}],
    }
    assert workflow_segments(question, 80) == [(0.0, 80.0, "#5ca8ff")]
    print(None)


def test_workflow_segments_reject_empty_geometry_without_losing_dense_rows():
    """Return no blocks for unusable input and retain every dense plan row.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    assert workflow_segments(None, 100) == []
    assert workflow_segments({"segments": [{"phase": "Plan"}]}, 0) == []
    workflow = {
        "segments": [
            {"phase": "Write code", "feature": f"F{index}", "status": "pending"}
            for index in range(50)
        ]
    }
    blocks = workflow_segments(workflow, 20)
    assert len(blocks) == 50
    assert all(0 <= start <= end <= 20 for start, end, _color in blocks)
    print(None)
