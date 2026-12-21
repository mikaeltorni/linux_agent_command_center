"""Check the actual provider artwork through the public background cache."""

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
