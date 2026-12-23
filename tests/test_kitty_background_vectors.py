"""Check the actual provider artwork through the public background cache."""

import math
import subprocess
from pathlib import Path

import pytest

import kitty_background_logo as logo
from test_kitty_background_logo import _decode_filter0_rgba_png

SYSTEM_PYTHON = "/usr/bin/python3"
SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
SVG_PROBE = """
import gi
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf
raise SystemExit(not any(item.get_name() == "svg" for item in GdkPixbuf.Pixbuf.get_formats()))
"""
RENDER = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import kitty_background_logo as logo
path = logo.ensure_tinted_logo_png(
    sys.argv[2], cache_dir=Path(sys.argv[3]), canvas_size=(int(sys.argv[4]), int(sys.argv[5])))
print(path)
"""


@pytest.fixture(scope="module")
def render_logo():
    """Render with system Python, which owns the SVG loader the tracker uses.

    A virtual environment has no GdkPixbuf bindings and would silently measure
    the small PNG fallback instead of the vector artwork.
    Parameters: none.
    Returns: a callable taking kind, cache_dir and canvas_size and returning the PNG path.
    """
    print("parameters=none")
    if not Path(SYSTEM_PYTHON).is_file() or subprocess.run(
        [SYSTEM_PYTHON, "-c", SVG_PROBE], capture_output=True
    ).returncode:
        pytest.skip("system Python needs python3-gi and librsvg2-common")

    def render(kind, cache_dir, canvas_size):
        """Create one cached logo in a system Python process.

        Parameters: kind - provider identifier; cache_dir - isolated PNG cache; canvas_size - width and height.
        Returns: the rendered PNG path.
        """
        print(f"kind={kind} cache_dir={cache_dir} canvas_size={canvas_size}")
        done = subprocess.run(
            [SYSTEM_PYTHON, "-c", RENDER, str(SCRIPTS_DIR), kind, str(cache_dir), *map(str, canvas_size)],
            capture_output=True, text=True,
        )
        assert done.returncode == 0, done.stderr
        path = Path(done.stdout.splitlines()[-1])
        print(path)
        return path

    print(render)
    return render


@pytest.mark.parametrize("kind", sorted(logo.KNOWN_LOGO_KINDS))
def test_visible_vector_bounds_and_edges(kind, tmp_path, render_logo):
    """Measure painted margins and edge sharpness on a tall console.

    Parameters: kind - provider identifier; tmp_path - isolated PNG cache; render_logo - system Python renderer.
    Returns: None.
    """
    print(f"kind={kind} tmp_path={tmp_path}")
    path = render_logo(kind, cache_dir=tmp_path, canvas_size=(641, 1060))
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


def test_claude_mark_is_a_symmetric_burst(tmp_path, render_logo):
    """Check the drawn Claude mark has twelve equal rays and mirrors onto itself.

    Parameters: tmp_path - isolated PNG cache; render_logo - system Python renderer.
    Returns: None.
    """
    print(f"{tmp_path=}")
    path = render_logo("claude", cache_dir=tmp_path, canvas_size=(800, 800))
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
