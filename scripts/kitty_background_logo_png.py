"""Pure PNG encode/decode, tinting and scaling for faint Kitty background logos.

Focused sibling module of ``kitty_background_logo.py``; it uses only the
standard library and relies on shared constants defined by the facade.
"""

from __future__ import annotations

import math
import struct
import zlib

def parse_hex_rgb(color_hex: str) -> tuple[int, int, int]:
    """Parse a six-digit RGB hex color into byte channels.

    Parameters: color_hex - six hex digits, optionally prefixed with '#'.
    Returns: red, green and blue integers in 0..255.
    """
    print(f"color_hex={color_hex}")
    text = str(color_hex or "").strip().lstrip("#").lower()
    if len(text) != 6 or any(ch not in "0123456789abcdef" for ch in text):
        raise ValueError(f"invalid RGB hex color: {color_hex!r}")
    result = (int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16))
    print(result)
    return result


def _validate_render_options(
    opacity: object,
    canvas_size: object,
    logo_fraction: object,
) -> tuple[float, tuple[int, int], float]:
    """Validate shared logo opacity, canvas size and size fraction.

    Parameters: opacity - alpha scale in (0, 1]; canvas_size - positive pixel pair;
        logo_fraction - logo share of the shorter canvas side in (0, 1].
    Returns: normalized float opacity, integer size pair and float fraction.
    """
    print(
        f"opacity={opacity} canvas_size={canvas_size} logo_fraction={logo_fraction}"
    )
    if (
        isinstance(opacity, bool)
        or not isinstance(opacity, (int, float))
        or not math.isfinite(float(opacity))
        or not 0 < float(opacity) <= 1
    ):
        raise ValueError("opacity must be a finite number in (0, 1]")
    if not isinstance(logo_fraction, (int, float)) or isinstance(logo_fraction, bool):
        raise ValueError("logo_fraction must be a finite number in (0, 1]")
    if not math.isfinite(float(logo_fraction)) or not 0 < float(logo_fraction) <= 1:
        raise ValueError("logo_fraction must be a finite number in (0, 1]")
    if not isinstance(canvas_size, (tuple, list)) or len(canvas_size) != 2:
        raise ValueError("canvas_size must be a (width, height) pair")
    width, height = canvas_size
    if (
        isinstance(width, bool)
        or isinstance(height, bool)
        or not isinstance(width, int)
        or not isinstance(height, int)
        or width <= 0
        or height <= 0
    ):
        raise ValueError("canvas_size dimensions must be positive integers")
    result = (float(opacity), (int(width), int(height)), float(logo_fraction))
    print(result)
    return result


def _unfilter_scanlines(
    raw: bytes,
    width: int,
    height: int,
    bytes_per_pixel: int,
) -> bytes:
    """Reverse PNG scanline filters for one 8-bit non-interlaced image.

    Parameters: raw - decompressed IDAT bytes; width - image width; height - image height;
        bytes_per_pixel - channels per pixel.
    Returns: concatenated unfiltered scanline bytes.
    """
    print(
        f"raw_len={len(raw)} width={width} height={height} "
        f"bytes_per_pixel={bytes_per_pixel}"
    )
    stride = width * bytes_per_pixel
    if len(raw) != height * (stride + 1):
        raise ValueError("PNG scanline size mismatch")
    rows: list[bytes] = []
    previous = bytearray(stride)
    offset = 0
    for _ in range(height):
        filter_type = raw[offset]
        offset += 1
        current = bytearray(raw[offset : offset + stride])
        offset += stride
        if filter_type == 1:
            for index in range(stride):
                left = current[index - bytes_per_pixel] if index >= bytes_per_pixel else 0
                current[index] = (current[index] + left) & 0xFF
        elif filter_type == 2:
            for index in range(stride):
                current[index] = (current[index] + previous[index]) & 0xFF
        elif filter_type == 3:
            for index in range(stride):
                left = current[index - bytes_per_pixel] if index >= bytes_per_pixel else 0
                current[index] = (current[index] + ((left + previous[index]) >> 1)) & 0xFF
        elif filter_type == 4:
            for index in range(stride):
                left = current[index - bytes_per_pixel] if index >= bytes_per_pixel else 0
                upper = previous[index]
                upper_left = previous[index - bytes_per_pixel] if index >= bytes_per_pixel else 0
                estimate = left + upper - upper_left
                distance_left = abs(estimate - left)
                distance_up = abs(estimate - upper)
                distance_upper_left = abs(estimate - upper_left)
                if distance_left <= distance_up and distance_left <= distance_upper_left:
                    prediction = left
                elif distance_up <= distance_upper_left:
                    prediction = upper
                else:
                    prediction = upper_left
                current[index] = (current[index] + prediction) & 0xFF
        elif filter_type != 0:
            raise ValueError(f"unsupported PNG filter type: {filter_type}")
        rows.append(bytes(current))
        previous = current
    result = b"".join(rows)
    print(f"unfiltered_len={len(result)}")
    return result


def decode_png_rgba(payload: bytes) -> tuple[int, int, bytes]:
    """Decode one 8-bit non-interlaced RGBA PNG into pixel bytes.

    Parameters: payload - raw PNG file bytes.
    Returns: image width, image height and raw RGBA pixel bytes.
    """
    print(f"payload_len={len(payload)}")
    if payload[:8] != PNG_SIGNATURE:
        raise ValueError("not a PNG payload")
    offset = 8
    width = height = 0
    idat = bytearray()
    while offset + 8 <= len(payload):
        length = struct.unpack(">I", payload[offset : offset + 4])[0]
        kind = payload[offset + 4 : offset + 8]
        end = offset + 12 + length
        if end > len(payload):
            raise ValueError("truncated PNG chunk")
        data = payload[offset + 8 : offset + 8 + length]
        offset = end
        if kind == b"IHDR":
            if length != 13:
                raise ValueError("invalid PNG header")
            width, height, depth, color_type, compression, filter_method, interlace = (
                struct.unpack(">IIBBBBB", data)
            )
            if (depth, color_type, compression, filter_method, interlace) != (8, 6, 0, 0, 0):
                raise ValueError("unsupported PNG format")
        elif kind == b"IDAT":
            idat.extend(data)
        elif kind == b"IEND":
            break
    if width <= 0 or height <= 0:
        raise ValueError("missing PNG image header")
    try:
        raw = zlib.decompress(bytes(idat))
    except zlib.error as error:
        raise ValueError("invalid PNG image data") from error
    pixels = _unfilter_scanlines(raw, width, height, 4)
    result = (width, height, pixels)
    print(f"width={width} height={height} pixels={len(pixels)}")
    return result


def _png_chunk(kind: bytes, data: bytes) -> bytes:
    """Serialize one PNG chunk with length, type, payload and CRC.

    Parameters: kind - four-byte chunk type; data - chunk payload bytes.
    Returns: complete PNG chunk bytes.
    """
    print(f"kind={kind} data_len={len(data)}")
    payload = kind + data
    result = struct.pack(">I", len(data)) + payload
    result += struct.pack(">I", zlib.crc32(payload) & 0xFFFFFFFF)
    print(f"chunk_bytes={len(result)}")
    return result


def encode_rgba_png(width: int, height: int, pixels: bytes) -> bytes:
    """Encode raw RGBA pixels as a filter-0 PNG payload.

    Parameters: width - image width; height - image height; pixels - raw RGBA bytes.
    Returns: complete PNG file bytes.
    """
    print(f"width={width} height={height} pixels_len={len(pixels)}")
    if width <= 0 or height <= 0 or len(pixels) != width * height * 4:
        raise ValueError("invalid RGBA pixel buffer size")
    stride = width * 4
    raw = b"".join(
        b"\x00" + pixels[row * stride : (row + 1) * stride] for row in range(height)
    )
    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    result = (
        PNG_SIGNATURE
        + _png_chunk(b"IHDR", header)
        + _png_chunk(b"IDAT", zlib.compress(raw))
        + _png_chunk(b"IEND", b"")
    )
    print(f"png_bytes={len(result)}")
    return result


def _scale_alpha_bilinear(
    alpha: bytes,
    source_width: int,
    source_height: int,
    target_width: int,
    target_height: int,
) -> bytes:
    """Scale one opaque alpha plane with bilinear sampling.

    Parameters: alpha - source alpha bytes; source_width - source width;
        source_height - source height; target_width - output width;
        target_height - output height.
    Returns: scaled alpha bytes of length target_width * target_height.
    """
    print(
        f"alpha_len={len(alpha)} source_width={source_width} "
        f"source_height={source_height} target_width={target_width} "
        f"target_height={target_height}"
    )
    x_positions: list[tuple[int, int, float]] = []
    for column in range(target_width):
        position = (column + 0.5) * source_width / target_width - 0.5
        position = min(max(position, 0.0), float(source_width - 1))
        lower = int(position)
        upper = min(lower + 1, source_width - 1)
        x_positions.append((lower, upper, position - lower))
    scaled = bytearray(target_width * target_height)
    for row in range(target_height):
        position = (row + 0.5) * source_height / target_height - 0.5
        position = min(max(position, 0.0), float(source_height - 1))
        top = int(position)
        bottom = min(top + 1, source_height - 1)
        weight_y = position - top
        top_offset = top * source_width
        bottom_offset = bottom * source_width
        out_offset = row * target_width
        for column, (left, right, weight_x) in enumerate(x_positions):
            top_value = (
                alpha[top_offset + left] * (1.0 - weight_x)
                + alpha[top_offset + right] * weight_x
            )
            bottom_value = (
                alpha[bottom_offset + left] * (1.0 - weight_x)
                + alpha[bottom_offset + right] * weight_x
            )
            value = top_value * (1.0 - weight_y) + bottom_value * weight_y
            scaled[out_offset + column] = max(0, min(255, int(round(value))))
    result = bytes(scaled)
    print(f"scaled_len={len(result)}")
    return result


def _logo_side(size: tuple[int, int], fraction: float) -> int:
    """Calculate the raster extent from validated render options.

    Parameters: size - canvas dimensions; fraction - share of shorter side.
    Returns: logo extent in pixels.
    """
    print(f"size={size} fraction={fraction}")
    result = max(1, round(min(size) * fraction))
    print(result)
    return result


def _rasterize_svg(source: bytes, side: int) -> tuple[int, int, bytes]:
    """Rasterize bundled square artwork and retain tonal detail in the mask.

    Parameters: source - SVG bytes; side - requested pixel extent.
    Returns: width, height and alpha mask for composition.
    """
    print(f"source_len={len(source)} side={side}")
    from gi.repository import GdkPixbuf, Gio, GLib

    try:
        stream = GLib.Bytes.new(source)
        image = GdkPixbuf.Pixbuf.new_from_stream_at_scale(
            Gio.MemoryInputStream.new_from_bytes(stream), side, side, True, None
        )
    except GLib.Error as exc:
        raise ValueError("unreadable logo vector") from exc
    pixels = bytearray(image.add_alpha(False, 0, 0, 0).get_pixels())
    # Green varies across both the Mistral bands and the Antigravity gradient.
    # Preserve solid black symbolic marks and the single-color Codex knot.
    green = pixels[1::4]
    alpha = pixels[3::4]
    solid = bytes(g for g, a in zip(green, alpha) if a == 255) if any(green) else b""
    if solid and min(solid) != max(solid):
        peak = max(solid)
        tones = bytes(round(255 * (0.65 + 0.35 * min(g, peak) / peak)) for g in range(256))
        alpha = bytes(round(a * tones[g] / 255) for a, g in zip(alpha, green))
    result = image.get_width(), image.get_height(), bytes(alpha)
    print(f"width={result[0]} height={result[1]} mask_len={len(alpha)}")
    return result


def _compose_logo_canvas(
    source_width: int,
    source_height: int,
    source_alpha: bytes,
    *,
    rgb: tuple[int, int, int],
    opacity: float,
    canvas_size: tuple[int, int],
    logo_fraction: float,
) -> tuple[int, int, bytes]:
    """Center a tinted, faintly translucent glyph on a transparent canvas.

    Parameters: source_width - icon width; source_height - icon height;
        source_alpha - icon alpha bytes; rgb - tint color; opacity - alpha scale;
        canvas_size - output pixel dimensions; logo_fraction - logo share of the
        shorter canvas side.
    Returns: canvas width, canvas height and RGBA bytes.
    """
    print(
        f"source_width={source_width} source_height={source_height} "
        f"source_alpha_len={len(source_alpha)} rgb={rgb} opacity={opacity} "
        f"canvas_size={canvas_size} logo_fraction={logo_fraction}"
    )
    canvas_width, canvas_height = canvas_size
    side = _logo_side(canvas_size, logo_fraction)
    if source_width >= source_height:
        logo_width = side
        logo_height = max(1, int(round(side * source_height / source_width)))
    else:
        logo_height = side
        logo_width = max(1, int(round(side * source_width / source_height)))
    logo_height = min(logo_height, side)
    logo_width = min(logo_width, side)
    scaled = source_alpha
    if (source_width, source_height) != (logo_width, logo_height):
        scaled = _scale_alpha_bilinear(
            source_alpha, source_width, source_height, logo_width, logo_height
        )
    alpha = scaled.translate(bytes(round(i * opacity) for i in range(256)))
    # Center actual painted pixels, including asymmetric viewBox padding.
    rows = [alpha[i:i + logo_width] for i in range(0, len(alpha), logo_width)]
    left = min(logo_width - len(row.lstrip(b"\0")) for row in rows)
    right = max(len(row.rstrip(b"\0")) for row in rows)
    top = (len(alpha) - len(alpha.lstrip(b"\0"))) // logo_width
    bottom = (len(alpha.rstrip(b"\0")) + logo_width - 1) // logo_width
    offset_x = (canvas_width - (right - left)) // 2
    offset_y = (canvas_height - (bottom - top)) // 2
    canvas = bytearray(canvas_width * canvas_height * 4)
    for row, mask in enumerate(rows[top:bottom]):
        destination = ((offset_y + row) * canvas_width + offset_x) * 4
        line = bytearray((*rgb, 0)) * (right - left)
        line[3::4] = mask[left:right]
        canvas[destination:destination + len(line)] = line
    result = (canvas_width, canvas_height, bytes(canvas))
    print(
        f"canvas_width={canvas_width} canvas_height={canvas_height} "
        f"logo_width={logo_width} logo_height={logo_height}"
    )
    return result


def render_background_logo_png(
    source_png: bytes,
    *,
    color_hex: str = NEUTRAL_LOGO_COLOR,
    opacity: float = DEFAULT_LOGO_OPACITY,
    canvas_size: tuple[int, int] = DEFAULT_CANVAS_SIZE,
    logo_fraction: float = DEFAULT_LOGO_FRACTION,
) -> bytes:
    """Render a tinted faint harness glyph onto a transparent centered canvas.

    Parameters: source_png - RGBA source icon bytes; color_hex - tint RGB hex;
        opacity - alpha scale in (0, 1]; canvas_size - output pixel dimensions;
        logo_fraction - glyph share of the shorter canvas side.
    Returns: PNG bytes of the rendered background image.
    """
    print(
        f"source_png_len={len(source_png)} color_hex={color_hex} opacity={opacity} "
        f"canvas_size={canvas_size} logo_fraction={logo_fraction}"
    )
    rgb = parse_hex_rgb(color_hex)
    opacity_value, size, fraction = _validate_render_options(
        opacity, canvas_size, logo_fraction
    )
    source_width, source_height, pixels = decode_png_rgba(source_png)
    alpha = pixels[3::4]
    width, height, canvas = _compose_logo_canvas(
        source_width,
        source_height,
        alpha,
        rgb=rgb,
        opacity=opacity_value,
        canvas_size=size,
        logo_fraction=fraction,
    )
    result = encode_rgba_png(width, height, canvas)
    print(f"rendered_bytes={len(result)}")
    return result
