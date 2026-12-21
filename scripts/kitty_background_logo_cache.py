"""Bundled icon lookup and cached tinted PNG generation for background logos.

Focused sibling module of ``kitty_background_logo.py``; it writes atomic cached
PNG files per harness, tint color, opacity and canvas size.
"""

from __future__ import annotations

import hashlib
import os
import tempfile
from pathlib import Path

from agent_activity_age import TASK_COLORS


def resolve_logo_kind(kind: str | None) -> str:
    """Resolve one published harness kind to its bundled AFK icon name.

    Parameters: kind - harness kind label from a status entry.
    Returns: known harness icon name or "generic".
    """
    print(f"kind={kind}")
    normalized = str(kind or "").strip().lower()
    result = normalized if normalized in KNOWN_LOGO_KINDS else "generic"
    print(result)
    return result


def logo_color_for_category(category: str | None) -> str:
    """Resolve a task category to its logo tint from the shared task palette.

    Parameters: category - published task category label.
    Returns: six-digit RGB hex from TASK_COLORS, or the neutral fallback.
    """
    print(f"category={category}")
    normalized = str(category or "").strip().lower()
    result = TASK_COLORS.get(normalized, NEUTRAL_LOGO_COLOR)
    print(result)
    return result


def _resolve_icon_path(
    kind: str,
    icon_dir: Path | None,
) -> tuple[str, Path]:
    """Locate the bundled icon for one harness kind.

    Parameters: kind - harness kind label; icon_dir - optional explicit icon directory.
    Returns: icon name actually selected and its SVG or fallback PNG path.
    """
    print(f"kind={kind} icon_dir={icon_dir}")
    resolved = resolve_logo_kind(kind)
    if icon_dir is not None:
        roots = [Path(icon_dir)]
    else:
        repo_icons = Path(__file__).resolve().parent.parent / "assets" / "afk-icons"
        xdg_home = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))
        roots = [
            repo_icons,
            xdg_home / "acc-afk-icons",
            Path.home() / ".local/share/acc-afk-icons",
        ]
    for root in roots:
        vector = root / f"{resolved}.svg"
        if vector.is_file():
            try:
                import gi
                gi.require_version("GdkPixbuf", "2.0")
                from gi.repository import GdkPixbuf
            except (ImportError, ValueError):
                pass
            else:
                if any(fmt.get_name() == "svg" for fmt in GdkPixbuf.Pixbuf.get_formats()):
                    result = (resolved, vector)
                    print(result)
                    return result
        candidate = root / f"{resolved}.png"
        if candidate.is_file():
            result = (resolved, candidate)
            print(result)
            return result
    for root in roots:
        fallback = root / "generic.png"
        if fallback.is_file():
            result = ("generic", fallback)
            print(result)
            return result
    raise FileNotFoundError(f"no bundled logo icon for kind {resolved!r}")


def _resolve_cache_dir(cache_dir: Path | None) -> Path:
    """Resolve the generated background-logo cache directory.

    Parameters: cache_dir - optional explicit cache directory.
    Returns: directory path for generated logos.
    """
    print(f"cache_dir={cache_dir}")
    if cache_dir is not None:
        result = Path(cache_dir)
    else:
        state_root = Path(
            os.environ.get(
                "CODEX_AGENT_TRACKER_STATE_DIR",
                Path.home() / ".local/state/codex-agent-tracker",
            )
        )
        result = state_root / DEFAULT_CACHE_SUBDIR
    print(result)
    return result


def ensure_tinted_logo_png(
    kind: str,
    *,
    icon_dir: Path | None = None,
    cache_dir: Path | None = None,
    color_hex: str = NEUTRAL_LOGO_COLOR,
    opacity: float = DEFAULT_LOGO_OPACITY,
    canvas_size: tuple[int, int] = DEFAULT_CANVAS_SIZE,
    logo_fraction: float = DEFAULT_LOGO_FRACTION,
) -> Path:
    """Return the cached tinted logo PNG for a harness and render options.

    Parameters: kind - harness kind label; icon_dir - bundled icon directory override;
        cache_dir - generated cache directory override; color_hex - tint RGB hex;
        opacity - faint alpha scale; canvas_size - output pixel dimensions;
        logo_fraction - glyph share of the shorter canvas side.
    Returns: path to the cached tinted PNG.
    """
    print(
        f"kind={kind} icon_dir={icon_dir} cache_dir={cache_dir} "
        f"color_hex={color_hex} opacity={opacity} canvas_size={canvas_size} "
        f"logo_fraction={logo_fraction}"
    )
    rgb = parse_hex_rgb(color_hex)
    color = "".join(f"{channel:02x}" for channel in rgb)
    opacity_value, size, fraction = _validate_render_options(
        opacity, canvas_size, logo_fraction
    )
    icon_name, source_path = _resolve_icon_path(kind, icon_dir)
    source = source_path.read_bytes()
    target_dir = _resolve_cache_dir(cache_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    options = (
        f"|center-v2|{color}|{opacity_value:.4f}|{size[0]}x{size[1]}|{fraction:.4f}".encode()
    )
    digest = hashlib.sha256(source + options).hexdigest()[:12]
    opacity_token = int(round(opacity_value * 1000))
    filename = (
        f"{icon_name}-{color}-{opacity_token}-{size[0]}x{size[1]}-{digest}.png"
    )
    path = target_dir / filename
    if path.is_file() and path.stat().st_size > 8:
        print(path)
        return path
    if source_path.suffix == ".svg":
        mask = _rasterize_svg(source, _logo_side(size, fraction))
        canvas = _compose_logo_canvas(
            *mask, rgb=rgb, opacity=opacity_value, canvas_size=size, logo_fraction=fraction
        )
        payload = encode_rgba_png(*canvas)
    else:
        payload = render_background_logo_png(
            source,
            color_hex=color,
            opacity=opacity_value,
            canvas_size=size,
            logo_fraction=fraction,
        )
    handle_fd, temporary_name = tempfile.mkstemp(
        dir=str(target_dir), prefix=".kitty-bg-", suffix=".png"
    )
    try:
        with os.fdopen(handle_fd, "wb") as handle:
            handle.write(payload)
        os.replace(temporary_name, path)
    except BaseException:
        try:
            os.unlink(temporary_name)
        except OSError:
            pass
        raise
    print(path)
    return path
