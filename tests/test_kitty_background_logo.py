"""Public checks for faint harness-logo Kitty backgrounds.

Covers per-harness logo rendering, cached PNG generation, remote-control argv
construction, syncer apply/update/skip behavior, installer packaging, and the
publisher integration that sends each console's harness style to Kitty.
"""

from __future__ import annotations

import struct
import zlib
from datetime import datetime, timezone
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import MagicMock

import pytest

import kitty_background_logo as logo
from agent_status_publisher import AgentStatusEntry, apply_outlines_from_entries
from kitty_outline import DEFAULT_KITTY_LISTEN_ON, KittyOutlineTarget
from test_standalone_install_common import installed_tracker_modules


def _png_chunk(kind: bytes, data: bytes) -> bytes:
    """Build one PNG chunk with its length, type, data, and CRC.

    Parameters: kind - four-byte chunk type; data - chunk payload bytes.
    Returns: the complete serialized PNG chunk.
    """
    print(f"kind={kind} data_len={len(data)}")
    result = struct.pack(">I", len(data)) + kind + data
    result += struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    print(result)
    return result


def _solid_rgba_png(width: int, height: int, rgba: tuple[int, int, int, int]) -> bytes:
    """Encode a solid-color RGBA PNG independently of the module under test.

    Parameters: width - image width in pixels; height - image height in pixels;
        rgba - RGBA tuple for every pixel.
    Returns: complete PNG bytes.
    """
    print(f"width={width} height={height} rgba={rgba}")
    row = b"\x00" + bytes(rgba) * width
    raw = row * height
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    result = (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", zlib.compress(raw))
        + _png_chunk(b"IEND", b"")
    )
    print(f"bytes={len(result)}")
    return result


def _decode_filter0_rgba_png(payload: bytes) -> tuple[int, int, bytes]:
    """Decode the filter-0 RGBA PNGs produced by the background renderer.

    Parameters: payload - PNG file bytes.
    Returns: image width, height, and raw RGBA pixel bytes.
    """
    print(f"payload_len={len(payload)}")
    assert payload[:8] == b"\x89PNG\r\n\x1a\n"
    offset = 8
    width = height = 0
    idat = bytearray()
    while offset < len(payload):
        length = struct.unpack(">I", payload[offset : offset + 4])[0]
        kind = payload[offset + 4 : offset + 8]
        data = payload[offset + 8 : offset + 8 + length]
        offset += 12 + length
        if kind == b"IHDR":
            width, height, depth, color_type = struct.unpack(">IIBB", data[:10])
            assert (depth, color_type) == (8, 6)
        elif kind == b"IDAT":
            idat.extend(data)
        elif kind == b"IEND":
            break
    raw = zlib.decompress(bytes(idat))
    stride = width * 4
    assert len(raw) == height * (stride + 1)
    pixels = bytearray()
    for row in range(height):
        start = row * (stride + 1)
        assert raw[start] == 0
        pixels.extend(raw[start + 1 : start + 1 + stride])
    result = (width, height, bytes(pixels))
    print(f"width={width} height={height} pixels={len(result[2])}")
    return result


def _pixel(pixels: bytes, width: int, x: int, y: int) -> tuple[int, int, int, int]:
    """Return one RGBA pixel from raw bytes.

    Parameters: pixels - raw RGBA image bytes; width - image width; x - column;
        y - row.
    Returns: the RGBA tuple at that position.
    """
    print(f"width={width} x={x} y={y}")
    offset = (y * width + x) * 4
    result = tuple(pixels[offset : offset + 4])
    print(result)
    return result


def _write_icon(icon_dir: Path, name: str, fill: tuple[int, int, int, int]) -> Path:
    """Write one synthetic harness icon into an isolated icon directory.

    Parameters: icon_dir - directory for provider PNGs; name - provider file stem;
        fill - solid RGBA pixel tuple.
    Returns: the written icon path.
    """
    print(f"icon_dir={icon_dir} name={name} fill={fill}")
    icon_dir.mkdir(parents=True, exist_ok=True)
    path = icon_dir / f"{name}.png"
    path.write_bytes(_solid_rgba_png(4, 4, fill))
    print(path)
    return path


def _target(
    *,
    note_id: str = "note-1",
    listen_on: str = "unix:@agent-command-center-kitty-42",
    window_id: str = "1",
    platform_window_id: int = 111,
) -> KittyOutlineTarget:
    """Build one real-looking Kitty outline target for background checks.

    Parameters: note_id - outline identity; listen_on - Kitty remote address;
        window_id - Kitty internal window id; platform_window_id - X11 id.
    Returns: a KittyOutlineTarget instance.
    """
    print(
        f"note_id={note_id} listen_on={listen_on} window_id={window_id} "
        f"platform_window_id={platform_window_id}"
    )
    result = KittyOutlineTarget(
        note_id=note_id,
        listen_on=listen_on,
        window_id=window_id,
        platform_window_id=platform_window_id,
    )
    print(result)
    return result


def _ok_run(argv: list[str], **kwargs: object) -> CompletedProcess[str]:
    """Record a successful Kitty remote-control call.

    Parameters: argv - command arguments; kwargs - subprocess options.
    Returns: a successful CompletedProcess.
    """
    print(f"argv={argv} kwargs={kwargs}")
    result = CompletedProcess(argv, 0, "", "")
    print(result)
    return result


def test_render_background_logo_png_tints_and_centers_neutral_glyph():
    """A neutral tinted glyph fills a centered box on a transparent canvas.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    source = _solid_rgba_png(4, 4, (220, 233, 238, 255))
    payload = logo.render_background_logo_png(
        source,
        color_hex="e4e7ed",
        opacity=0.16,
        canvas_size=(40, 40),
        logo_fraction=0.5,
    )
    width, height, pixels = _decode_filter0_rgba_png(payload)
    assert (width, height) == (40, 40)
    expected_alpha = round(255 * 0.16)
    assert _pixel(pixels, width, 20, 20) == (0xE4, 0xE7, 0xED, expected_alpha)
    assert _pixel(pixels, width, 9, 20) == (0, 0, 0, 0)
    assert _pixel(pixels, width, 30, 20) == (0, 0, 0, 0)
    assert _pixel(pixels, width, 20, 9) == (0, 0, 0, 0)
    assert _pixel(pixels, width, 20, 30) == (0, 0, 0, 0)
    print(None)


def test_resolve_logo_kind_keeps_known_harnesses_and_falls_back_to_generic():
    """Every bundled harness resolves to itself; unknown kinds use generic.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    for kind in (
        "codex", "claude", "cline", "grok", "qwen", "openrouter", "nvidia",
        "opencode", "vibe", "antigravity", "api",
    ):
        assert logo.resolve_logo_kind(kind) == kind
    assert logo.resolve_logo_kind("") == "generic"
    assert logo.resolve_logo_kind("local-qwen") == "generic"
    print(None)


def test_ensure_tinted_logo_png_caches_per_harness_and_falls_back(tmp_path: Path):
    """Cached tinted PNGs are reused and unknown harnesses read ``generic.png``.

    Parameters: tmp_path - isolated test directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    icon_dir = tmp_path / "icons"
    cache_dir = tmp_path / "cache"
    _write_icon(icon_dir, "claude", (220, 233, 238, 255))
    _write_icon(icon_dir, "generic", (220, 233, 238, 255))
    first = logo.ensure_tinted_logo_png(
        "claude",
        icon_dir=icon_dir,
        cache_dir=cache_dir,
        color_hex=logo.NEUTRAL_LOGO_COLOR,
        opacity=0.16,
        canvas_size=(40, 40),
    )
    assert first.is_file()
    assert first.parent == cache_dir
    assert first.name.startswith("claude-")
    stamp = first.stat().st_mtime_ns
    again = logo.ensure_tinted_logo_png(
        "claude",
        icon_dir=icon_dir,
        cache_dir=cache_dir,
        color_hex=logo.NEUTRAL_LOGO_COLOR,
        opacity=0.16,
        canvas_size=(40, 40),
    )
    assert again == first
    assert again.stat().st_mtime_ns == stamp
    fallback = logo.ensure_tinted_logo_png(
        "unknown-harness",
        icon_dir=icon_dir,
        cache_dir=cache_dir,
        color_hex=logo.NEUTRAL_LOGO_COLOR,
        opacity=0.16,
        canvas_size=(40, 40),
    )
    assert fallback.name.startswith("generic-")
    print(None)


def test_build_set_background_image_argv_targets_one_kitty_window(tmp_path: Path):
    """Remote-control argv targets the window id on its real listen socket.

    Parameters: tmp_path - isolated test directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    image = tmp_path / "logo.png"
    result = logo.build_set_background_image_argv(
        "/usr/bin/kitty",
        listen_on="unix:@agent-command-center-kitty-42",
        window_id="1",
        image_path=image,
    )
    assert result == [
        "/usr/bin/kitty",
        "@",
        "--to",
        "unix:@agent-command-center-kitty-42",
        "kitten",
        "--match",
        "id:1",
        str(Path(logo.__file__).resolve().with_name("kitty_background_logo_kitten.py")),
        str(image),
        "0.5",
    ]
    print(None)


def test_read_platform_window_size_parses_xdotool_shell_output():
    """xdotool geometry parsing returns positive width and height.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")

    def _fake_run(argv, **kwargs):
        """Return a successful xdotool geometry response for one window.

        Parameters: argv - command arguments; kwargs - subprocess options.
        Returns: completed process with shell geometry lines.
        """
        print(f"argv={argv} kwargs={kwargs}")
        result = CompletedProcess(
            argv,
            0,
            "WINDOW=111\nX=10\nY=20\nWIDTH=1272\nHEIGHT=659\nSCREEN=0\n",
            "",
        )
        print(result)
        return result

    size = logo.read_platform_window_size(
        111,
        run=_fake_run,
        which=lambda name: "/usr/bin/xdotool" if name == "xdotool" else None,
    )
    assert size == (1272, 659)
    failed = logo.read_platform_window_size(
        111,
        run=lambda argv, **kwargs: CompletedProcess(argv, 1, "", "bad"),
        which=lambda name: "/usr/bin/xdotool" if name == "xdotool" else None,
    )
    assert failed is None
    print(None)


@pytest.mark.parametrize("layout", ["fit", "centered"])
def test_syncer_applies_updates_and_skips_unchanged_logo(tmp_path: Path, layout):
    """Only fixed pixel backgrounds need a tracker refresh after a resize.

    Parameters: tmp_path - isolated test directory; layout - local fitting or fixed pixels.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} layout={layout}")
    icon_dir = tmp_path / "icons"
    cache_dir = tmp_path / "cache"
    _write_icon(icon_dir, "codex", (220, 233, 238, 255))
    dimensions = (3840, 2160)
    probes = MagicMock(side_effect=lambda window_id: dimensions)
    calls: list[list[str]] = []

    def _run(argv, **kwargs):
        """Record one successful Kitty remote-control call.

        Parameters: argv - command arguments; kwargs - subprocess options.
        Returns: successful completed process.
        """
        print(f"argv={argv} kwargs={kwargs}")
        calls.append(list(argv))
        result = CompletedProcess(argv, 0, "", "")
        print(result)
        return result

    syncer = logo.KittyBackgroundLogoSync(
        run=_run,
        which=lambda name: "/usr/bin/kitty" if name == "kitty" else None,
        icon_dir=icon_dir,
        cache_dir=cache_dir,
        window_size=probes, layout=layout,
        opacity=0.16,
    )
    styles = {"note-1": logo.BackgroundLogoStyle(kind="codex")}
    first = syncer.sync(styles=styles, targets=[_target()])
    assert len(calls) == 1
    assert first == syncer.applied
    assert set(first) == {"note-1"}
    argv = calls[0]
    assert argv[:5] == [
        "/usr/bin/kitty", "@", "--to", "unix:@agent-command-center-kitty-42",
        "kitten",
    ]
    assert argv[5:7] == ["--match", "id:1"]
    assert Path(argv[7]).is_file()
    image_path = Path(argv[8])
    assert image_path.is_file()
    assert image_path.parent == cache_dir

    second = syncer.sync(styles=styles, targets=[_target()])
    assert second == first
    assert len(calls) == 1

    third = syncer.sync(styles=styles, targets=[_target(window_id="2")])
    assert third != first
    assert len(calls) == 2
    assert calls[1][5:7] == ["--match", "id:2"]
    dimensions = (1272, 257)
    resized = syncer.sync(styles=styles, targets=[_target(window_id="2")])
    if layout == "fit":
        assert resized == third and len(calls) == 2
        probes.assert_not_called()
    else:
        assert resized != third and len(calls) == 3
        assert _decode_filter0_rgba_png(Path(calls[-1][-1]).read_bytes())[:2] == dimensions

    cleared = syncer.sync(styles={}, targets=[])
    assert cleared == {}
    assert syncer.applied == {}
    print(None)


def test_syncer_skips_dead_default_socket_and_retries_failures(tmp_path: Path):
    """Shared dead sockets are ignored; failed remote calls are not recorded.

    Parameters: tmp_path - isolated test directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    icon_dir = tmp_path / "icons"
    cache_dir = tmp_path / "cache"
    _write_icon(icon_dir, "generic", (220, 233, 238, 255))
    calls: list[list[str]] = []

    def _run(argv, **kwargs):
        """Record one failed Kitty remote-control call.

        Parameters: argv - command arguments; kwargs - subprocess options.
        Returns: failed completed process with a connection error.
        """
        print(f"argv={argv} kwargs={kwargs}")
        calls.append(list(argv))
        result = CompletedProcess(argv, 1, "", "connection refused")
        print(result)
        return result

    syncer = logo.KittyBackgroundLogoSync(
        run=_run,
        which=lambda name: "/usr/bin/kitty" if name == "kitty" else None,
        icon_dir=icon_dir,
        cache_dir=cache_dir,
        window_size=lambda window_id: (40, 40),
        opacity=0.16,
    )
    styles = {"note-1": logo.BackgroundLogoStyle(kind="unknown")}
    dead = syncer.sync(
        styles=styles,
        targets=[_target(listen_on=DEFAULT_KITTY_LISTEN_ON, platform_window_id=0)],
    )
    assert dead == {}
    assert calls == []
    failed = syncer.sync(styles=styles, targets=[_target()])
    assert failed == {}
    assert len(calls) == 1
    assert calls[0][8].endswith(".png")
    print(None)


def test_outline_publisher_syncs_background_logos_with_entries(monkeypatch, tmp_path: Path):
    """The publisher resolves targets once and sends each entry's harness style.

    Parameters: monkeypatch - pytest patching helper; tmp_path - isolated test directory.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import agent_status_publisher as publisher

    target = _target(note_id="note-2", listen_on="unix:@agent-command-center-kitty-42")
    outline_syncer = MagicMock()
    outline_syncer.sync.return_value = {"note-2": "outline-fingerprint"}
    background_syncer = MagicMock()
    background_syncer.sync.return_value = {"note-2": "bg-fingerprint"}
    monkeypatch.setattr(
        publisher,
        "resolve_kitty_targets_for_tmux",
        lambda note_tmux: [target],
    )
    monkeypatch.setattr(publisher, "_get_outline_sync", lambda: outline_syncer)
    monkeypatch.setattr(
        publisher,
        "get_default_background_logo_sync",
        lambda: background_syncer,
    )
    entry = AgentStatusEntry(
        key="session-2",
        phase="RUNNING",
        last_activity_at=datetime(2026, 7, 23, 12, 0, tzinfo=timezone.utc),
        kind="codex",
        tmux_name="acc-codex-two",
        note_id="note-2",
    )
    result = apply_outlines_from_entries([entry])
    assert result == {"note-2": "outline-fingerprint"}
    assert outline_syncer.sync.call_args.kwargs["targets"] == [target]
    assert background_syncer.sync.call_args.kwargs["targets"] == [target]
    assert background_syncer.sync.call_args.kwargs["styles"] == {
        "note-2": logo.BackgroundLogoStyle(kind="codex")
    }
    print(None)


def test_installers_ship_background_logo_module_and_harness_assets():
    """Both installers ship vector artwork, the loader and fallback PNGs.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    root = Path(__file__).resolve().parents[1]
    tracker = (root / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")
    standalone = (root / "scripts" / "install_standalone.sh").read_text(encoding="utf-8")
    assert "kitty_background_logo.py" in installed_tracker_modules()
    assert "assets/afk-icons" in tracker
    assert "acc-afk-icons" in tracker
    for installer in (tracker, standalone):
        assert "*.{png,svg}" in installer
        assert "librsvg2-common" in installer
    print(None)
