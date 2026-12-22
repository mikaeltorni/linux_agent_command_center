"""acc_afk_indicator.py — dashboard entries, smooth text renderer and card text fitting/measuring.
"""
from functools import lru_cache
import math
import os
import tkinter as tk
from tkinter import Canvas as TkCanvas, TclError
from tkinter import font as tkfont
from pathlib import Path




class SmoothTextRenderer:
    """Render antialiased text with the system Cairo and Pango libraries."""

    def __init__(self):
        """Load the system text renderer.

        Parameters: self - renderer instance.
        Returns: None.
        """
        print(f"self={object.__repr__(self)}")
        import ctypes
        self.ctypes = ctypes
        self.cairo = ctypes.CDLL("libcairo.so.2")
        self.pango = ctypes.CDLL("libpango-1.0.so.0")
        self.pc = ctypes.CDLL("libpangocairo-1.0.so.0")
        self.gobject = ctypes.CDLL("libgobject-2.0.so.0")
        ptr, integer, string = ctypes.c_void_p, ctypes.c_int, ctypes.c_char_p
        definitions = [(self.cairo, "cairo_image_surface_create", ptr, [integer, integer, integer]), (self.cairo, "cairo_create", ptr, [ptr]), (self.cairo, "cairo_destroy", None, [ptr]), (self.cairo, "cairo_surface_destroy", None, [ptr]), (self.cairo, "cairo_set_source_rgba", None, [ptr, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double]), (self.cairo, "cairo_move_to", None, [ptr, ctypes.c_double, ctypes.c_double]), (self.pc, "pango_cairo_create_layout", ptr, [ptr]), (self.pc, "pango_cairo_show_layout", None, [ptr, ptr]), (self.pango, "pango_layout_set_text", None, [ptr, string, integer]), (self.pango, "pango_font_description_from_string", ptr, [string]), (self.pango, "pango_font_description_free", None, [ptr]), (self.pango, "pango_layout_set_font_description", None, [ptr, ptr]), (self.pango, "pango_layout_get_pixel_size", None, [ptr, ctypes.POINTER(integer), ctypes.POINTER(integer)]), (self.gobject, "g_object_unref", None, [ptr])]
        for library, name, result, arguments in definitions:
            function = getattr(library, name)
            function.restype, function.argtypes = result, arguments
        self.callback_type = ctypes.CFUNCTYPE(integer, ptr, ctypes.POINTER(ctypes.c_ubyte), ctypes.c_uint)
        self.cairo.cairo_surface_write_to_png_stream.restype = integer
        self.cairo.cairo_surface_write_to_png_stream.argtypes = [ptr, self.callback_type, ptr]
        print(None)

    @lru_cache(maxsize=1024)
    def measure(self, text, size, bold):
        """Reuse label widths across dashboard refreshes.

        Parameters: self - renderer, text - label, size - point size, bold - font weight flag.
        Returns: width in pixels.
        """
        print(f"self={self} text={text} size={size} bold={bold}")
        result = self.render(text, size, bold, "#ffffff", pixels=False)[0]
        print(result)
        return result

    def render(self, text, size, bold, color, pixels=True):
        """Measure or paint a UTF-8 text label using Pango.

        Parameters: self - renderer; text - label; size - point size; bold - bold flag; color - Tk color; pixels - whether to generate PNG bytes.
        Returns: measured width, height, and optional PNG data.
        """
        print(f"self={object.__repr__(self)} text={text} size={size} bold={bold} color={color} pixels={pixels}")
        c, p, ct = self.cairo, self.pango, self.ctypes
        surface = c.cairo_image_surface_create(0, 1, 1)
        context = c.cairo_create(surface)
        layout = self.pc.pango_cairo_create_layout(context)
        description = p.pango_font_description_from_string(f"Sans {'Bold' if bold else 'Regular'} {max(1, size)}".encode())
        p.pango_layout_set_font_description(layout, description)
        p.pango_layout_set_text(layout, text.encode("utf-8"), -1)
        width, height = ct.c_int(), ct.c_int()
        p.pango_layout_get_pixel_size(layout, ct.byref(width), ct.byref(height))
        p.pango_font_description_free(description)
        self.gobject.g_object_unref(layout)
        c.cairo_destroy(context)
        c.cairo_surface_destroy(surface)
        data = b""
        if pixels and text:
            surface = c.cairo_image_surface_create(0, max(1, width.value + 2), max(1, height.value + 2))
            context = c.cairo_create(surface)
            layout = self.pc.pango_cairo_create_layout(context)
            description = p.pango_font_description_from_string(f"Sans {'Bold' if bold else 'Regular'} {max(1, size)}".encode())
            p.pango_layout_set_font_description(layout, description)
            p.pango_layout_set_text(layout, text.encode("utf-8"), -1)
            rgb = tuple(int(color[index:index + 2], 16) / 255 for index in (1, 3, 5))
            c.cairo_set_source_rgba(context, *rgb, 1.0)
            c.cairo_move_to(context, 1, 1)
            self.pc.pango_cairo_show_layout(context, layout)
            chunks = []
            callback = self.callback_type(lambda closure, buffer, length: (chunks.append(ct.string_at(buffer, length)), 0)[1])
            status = c.cairo_surface_write_to_png_stream(surface, callback, None)
            p.pango_font_description_free(description)
            self.gobject.g_object_unref(layout)
            c.cairo_destroy(context)
            c.cairo_surface_destroy(surface)
            if status:
                raise RuntimeError("Cairo PNG encoding failed")
            data = b"".join(chunks)
        result = (width.value, height.value, data)
        print(f"width={result[0]} height={result[1]} png_bytes={len(result[2])}")
        return result


def enable_smooth_text(canvas):
    """Use antialiased image labels on the existing Tk canvas.

    Parameters: canvas - dashboard drawing canvas.
    Returns: None.
    """
    print(f"canvas={canvas}")
    renderer = SmoothTextRenderer()
    original = canvas.create_text
    canvas._afk_text_cache = {}
    canvas._afk_frame_images = []
    canvas._afk_text_renderer = renderer
    def create_text(x, y, **options):
        """Draw a retained transparent image for a dashboard text item.

        Parameters: x - horizontal position; y - vertical position; options - Tk text options.
        Returns: canvas image identifier.
        """
        print(f"x={x} y={y} options={options}")
        text = str(options.get("text", ""))
        if not text:
            result = original(x, y, **options)
            print(result)
            return result
        font = options.get("font", ("Sans", 12))
        size = abs(int(font[1]))
        bold = len(font) > 2 and font[2] == "bold"
        color = options.get("fill", "#ffffff")
        key = (text, size, bold, color)
        if key not in canvas._afk_text_cache:
            _, _, data = renderer.render(text, size, bold, color)
            if len(canvas._afk_text_cache) >= 512:
                canvas._afk_text_cache.pop(next(iter(canvas._afk_text_cache)))
            canvas._afk_text_cache[key] = tk.PhotoImage(master=canvas, data=data)
        image = canvas._afk_text_cache[key]
        canvas._afk_frame_images.append(image)
        result = canvas.create_image(x, y, anchor=options.get("anchor", "center"), image=image, tags=options.get("tags", ()))
        print(result)
        return result
    canvas.create_text = create_text
    print(None)


def fit_card_text(canvas, value, width, size, bold=False):
    """Fit a single text line to its actual pixel width on the drawing surface.

    Parameters: canvas - Tk drawing surface; value - displayed text; width - available pixels; size - font size; bold - bold font flag.
    Returns: normalized text clipped with an ellipsis when needed.
    """
    print(f"canvas={canvas} value={value} width={width} size={size} bold={bold}")
    text = " ".join(str(value or "").split())
    try:
        renderer = canvas.__dict__.get("_afk_text_renderer")
        cache = canvas.__dict__.setdefault("_afk_fonts", {})
        key = (size, bold)
        if renderer is not None:
            measure = lambda value: renderer.measure(value, size, bold)
        else:
            if key not in cache:
                cache[key] = tkfont.Font(root=canvas, family="Sans", size=size, weight="bold" if bold else "normal")
            measure = cache[key].measure
        if measure(text) > width:
            low, high = 0, len(text)
            while low < high:
                middle = (low + high + 1) // 2
                if measure(text[:middle].rstrip() + "…") <= width:
                    low = middle
                else:
                    high = middle - 1
            text = text[:low].rstrip() + "…" if measure("…") <= width else ""
    except (TclError, RuntimeError, AttributeError, TypeError, ValueError):
        text = clip_card_text(text, max(1, int(width / max(1, size * 0.6))))
    print(text)
    return text


def measure_card_text(canvas, value, size, bold=False):
    """Measure a card label with the same font used to draw it.

    Parameters: canvas - Tk drawing surface; value - label text; size - font size; bold - bold font flag.
    Returns: estimated or measured label width in pixels.
    """
    print(f"canvas={canvas} value={value} size={size} bold={bold}")
    try:
        renderer = canvas.__dict__.get("_afk_text_renderer")
        cache = canvas.__dict__.setdefault("_afk_fonts", {})
        key = (size, bold)
        if renderer is not None:
            measured = renderer.measure(value, size, bold)
        else:
            if key not in cache:
                cache[key] = tkfont.Font(root=canvas, family="Sans", size=size, weight="bold" if bold else "normal")
            measured = cache[key].measure(value)
        if not isinstance(measured, (int, float)) or isinstance(measured, bool) or not math.isfinite(measured):
            raise ValueError("font measurement unavailable")
        result = float(measured)
    except (TclError, RuntimeError, AttributeError, TypeError, ValueError):
        result = len(value) * max(1, size * 0.75)
    print(result)
    return result


def provider_icon(canvas, kind, scale):
    """Load and retain the matching provider mark, reloading it when its file changes.

    Parameters: canvas - Tk drawing surface; kind - provider identifier; scale - dashboard scale.
    Returns: Tk image, or None when artwork is unavailable.
    """
    print(f"canvas={canvas} kind={kind} scale={scale}")
    names = {"codex", "claude", "grok", "qwen", "openrouter", "nvidia", "opencode", "cline", "api", "vibe", "antigravity"}
    name = str(kind or "").lower()
    name = name if name in names else "generic"
    size = max(1, round(20 * scale))
    cache = canvas.__dict__.setdefault("_afk_icons", {})
    key = (name, size)
    source = Path(__file__).resolve().parent.parent / "assets" / "afk-icons" / f"{name}.png"
    installed = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "acc-afk-icons" / f"{name}.png"
    default_installed = Path.home() / ".local/share/acc-afk-icons" / f"{name}.png"
    path = source if source.is_file() else installed if installed.is_file() else default_installed
    # The installer can replace artwork without restarting this process.
    try:
        version = (str(path), path.stat().st_mtime_ns)
    except OSError:
        version = (str(path), None)
    if key not in cache or cache[key][0] != version:
        try:
            image = tk.PhotoImage(file=str(path))
            divisor = math.gcd(64, size)
            image = image.zoom(size // divisor).subsample(64 // divisor)
        except (AttributeError, OSError, TclError):
            image = None
        cache[key] = (version, image)
    result = cache[key][1]
    print(result)
    return result
