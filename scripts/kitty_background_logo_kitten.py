"""Anchor a cached ACC background in Kitty without reloading kitty.conf."""

import sys
from contextlib import suppress
from functools import partial

from kittens.tui.handler import result_handler
from kitty.constants import is_wayland
from kitty.fast_data_types import get_options, get_os_window_size, set_options


def main(args):
    """Provide Kitty's required entry point for a result-only kitten.

    Parameters: args - kitten script, cached PNG path and optional fit fraction.
    Returns: None.
    """
    with suppress(OSError, ValueError):
        print(f"args={args}", file=sys.stderr)
        print(None, file=sys.stderr)


def _fit_logo(source, fraction, path, boss, window, data):
    """Fit the tinted master to the current framebuffer without a tracker round trip.

    Parameters: source - master pixbuf; fraction - shorter side share; path - cached image;
        boss - Kitty controller; window - matched terminal; data - resize geometry.
    Returns: None.
    """
    with suppress(OSError, ValueError):
        print(f"source={source} fraction={fraction} path={path} boss={object.__repr__(boss)} "
              f"window={object.__repr__(window)} data={data}", file=sys.stderr)
    from gi.repository import GdkPixbuf

    metrics = None if window.destroyed else get_os_window_size(window.os_window_id)
    if metrics:
        side = max(1, round(min(metrics["framebuffer_width"], metrics["framebuffer_height"]) * fraction))
        image = source.scale_simple(side, side, GdkPixbuf.InterpType.BILINEAR)
        _, png = image.save_to_bufferv("png", ["compression"], ["1"])
        boss.set_background_image(path, (window.os_window_id,), False, "centered", png)
        window.refresh()
    with suppress(OSError, ValueError):
        print(None, file=sys.stderr)


def _watch_logo(boss, window, path, fraction):
    """Apply the master now and attach its resize callback to this terminal.

    Parameters: boss - Kitty controller; window - matched terminal; path - cached master;
        fraction - logo share of the shorter side.
    Returns: None.
    """
    with suppress(OSError, ValueError):
        print(f"boss={object.__repr__(boss)} window={object.__repr__(window)} "
              f"path={path} fraction={fraction}", file=sys.stderr)
    import gi
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf

    source = GdkPixbuf.Pixbuf.new_from_file(path)
    callback = partial(_fit_logo, source, fraction, path)
    callback.acc_logo = True
    # The default 100 ms preview stretches the old frame before on_resize.
    # Preserve custom delays and leave other OS windows in shared processes alone.
    opts = get_options()
    if len(boss.os_window_map) == 1 and opts.resize_debounce_time == (0.1, 0.5):
        opts = opts._replace(background_image_layout="centered", resize_debounce_time=(0.01, 0.5))
        set_options(opts, is_wayland(), boss.args.debug_rendering, boss.args.debug_font_fallback)
    callback(boss, window, None)
    window.watchers.on_resize.append(callback)
    with suppress(OSError, ValueError):
        print(None, file=sys.stderr)


@result_handler(no_ui=True)
def handle_result(args, data, target_window_id, boss):
    """Let Kitty center the image on each redraw, including between polls.

    Parameters: args - script, cached PNG path and optional fit fraction; data - unused UI response;
        target_window_id - matched Kitty terminal; boss - running Kitty controller.
    Returns: None.
    """
    # The launcher's stderr reader can disappear while Kitty stays open.
    with suppress(OSError, ValueError):
        print(
            f"args={args} data={data} target_window_id={target_window_id} "
            f"boss={object.__repr__(boss)}", file=sys.stderr,
        )
    window = boss.window_id_map[target_window_id]
    # Kitty 0.32 draws with the process layout even for per-window images.
    # Retain the configured default image and target no windows in this call.
    boss.set_background_image(get_options().background_image, (), True, "centered")
    watchers = window.watchers.on_resize
    watchers[:] = [w for w in watchers if not getattr(w, "acc_logo", False)]
    if len(args) > 2:
        _watch_logo(boss, window, args[1], float(args[2]))
    else:
        boss.set_background_image(args[1], (window.os_window_id,), False, "centered")
    with suppress(OSError, ValueError):
        print(None, file=sys.stderr)
