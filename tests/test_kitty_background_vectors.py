"""Check the actual provider artwork through the public background cache."""

import math

import pytest

import kitty_background_logo as logo
from test_kitty_background_logo import _decode_filter0_rgba_png


@pytest.mark.parametrize("kind", sorted(logo.KNOWN_LOGO_KINDS))
def test_visible_vector_bounds_and_edges(kind, tmp_path):
    """Measure painted margins and edge sharpness on a tall console.

    Parameters: kind - provider identifier; tmp_path - isolated PNG cache.
    Returns: None.
    """
    print(f"kind={kind} tmp_path={tmp_path}")
    path = logo.ensure_tinted_logo_png(kind, cache_dir=tmp_path, canvas_size=(641, 1060))
    width, height, pixels = _decode_filter0_rgba_png(path.read_bytes())
    alpha = pixels[3::4]
    painted = [i for i, value in enumerate(alpha) if value]
    columns = [i % width for i in painted]
    assert abs(min(columns) + max(columns) + 1 - width) <= 1
    assert abs(painted[0] // width + painted[-1] // width + 1 - height) <= 1
    # An antialiased vector contour has a narrow fringe even on large displays.
    assert path.name.startswith(kind + "-")
    assert max(alpha) == 41
    if kind in {"antigravity", "vibe"}:
        assert sum(26 <= a <= 36 for a in alpha) > len(painted) / 5
    assert sum(0 < a < 20 for a in alpha) < len(painted) * 0.08
    print(None)


def test_claude_mark_is_a_symmetric_burst(tmp_path):
    """Check the drawn Claude mark has twelve equal rays and mirrors onto itself.

    Parameters: tmp_path - isolated PNG cache.
    Returns: None.
    """
    print(f"{tmp_path=}")
    path = logo.ensure_tinted_logo_png("claude", cache_dir=tmp_path, canvas_size=(800, 800))
    width, height, pixels = _decode_filter0_rgba_png(path.read_bytes())
    alpha = pixels[3::4]
    peak = max(alpha)
    rows = [alpha[start:start + width] for start in range(0, width * height, width)]
    painted = sum(value > 0 for value in alpha)
    variants = {
        "left-right": [row[::-1] for row in rows],
        "top-bottom": rows[::-1],
        "quarter turn": [bytes(column) for column in zip(*rows[::-1])],
    }
    for name, variant in variants.items():
        changed = sum(
            abs(before - after) > peak / 2
            for row, other in zip(rows, variant)
            for before, after in zip(row, other)
        )
        assert changed < painted * 0.01, f"{name}: {changed} of {painted} pixels differ"
    reaches = []
    for ray in range(12):
        angle = math.radians(ray * 30)
        reaches.append(max(
            radius for radius in range(width // 2)
            if rows[int(height / 2 - radius * math.cos(angle))][int(width / 2 + radius * math.sin(angle))] > peak / 2
        ))
        gap = angle + math.radians(15)
        radius = width * 0.2
        assert rows[int(height / 2 - radius * math.cos(gap))][int(width / 2 + radius * math.sin(gap))] == 0
    assert max(reaches) - min(reaches) <= 2, reaches
    print(None)
