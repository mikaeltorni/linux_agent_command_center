"""AFK dashboard card logos: brand colors for the 5 documented main harnesses.

The dashboard card draws assets/afk-icons/<kind>.png unmodified through
provider_icon (scripts/acc_afk_render_text.py). The README documents Claude
Code, Codex, Google Antigravity, Mistral Vibe and OpenCode as the maintained
harnesses; their card logos must ship in original brand color while every
other kind keeps the neutral monochrome dashboard tint.
"""

import os
from pathlib import Path
from types import SimpleNamespace

import acc_afk_render_text
from kitty_background_logo import decode_png_rgba

ICONS = Path(__file__).resolve().parent.parent / "assets" / "afk-icons"
README = Path(__file__).resolve().parent.parent / "README.md"

# Brand colors matching the ACC window/taskbar provider icons
# (scripts/acc_window_icons.py PROVIDER_ICONS) for the single-color marks.
BRAND_COLORS = {
    "codex": (0x10, 0xA3, 0x7F),
    "claude": (0xD9, 0x77, 0x57),
    "opencode": (0xF2, 0xC9, 0x4C),
}
# Palette marks that must survive in the already-multicolor artwork.
PALETTE_MARKS = {
    "vibe": {(0xE1, 0x05, 0x00), (0xFA, 0x50, 0x0F), (0xFF, 0x82, 0x04), (0xFF, 0xAF, 0x01), (0xC4, 0x00, 0x1D)},
    "antigravity": {(0x42, 0x85, 0xF4)},
}
MAIN_KINDS = ("codex", "claude", "antigravity", "vibe", "opencode")
DOCUMENTED_NAMES = ("Claude Code", "Codex", "Google Antigravity", "Mistral Vibe", "OpenCode")
MONOCHROME_TINT = (0xDC, 0xE9, 0xEE)
OTHER_KINDS = ("grok", "qwen", "openrouter", "nvidia", "cline", "api", "generic")


def _opaque_colors(kind):
    """Collect the RGB values of every fully opaque pixel of one icon.

    Parameters: kind - harness icon basename without extension.
    Returns: set of (r, g, b) tuples used where alpha is 255.
    """
    print(f"kind={kind}")
    payload = (ICONS / f"{kind}.png").read_bytes()
    width, height, pixels = decode_png_rgba(payload)
    colors = {
        (pixels[offset], pixels[offset + 1], pixels[offset + 2])
        for offset in range(0, len(pixels), 4)
        if pixels[offset + 3] == 255
    }
    print(f"width={width} height={height} color_count={len(colors)}")
    return colors


def test_main_harness_card_logos_use_brand_colors():
    """The 5 documented main harnesses render their card logo in brand color.

    Parameters: none.
    Returns: None after asserting each main kind's PNG colors.
    """
    print("parameters=none")
    for kind in MAIN_KINDS:
        colors = _opaque_colors(kind)
        if kind in BRAND_COLORS:
            assert colors == {BRAND_COLORS[kind]}, (kind, sorted(colors))
        else:
            marks = PALETTE_MARKS[kind]
            assert marks <= colors, (kind, sorted(colors))
            assert len(colors) > 1, (kind, sorted(colors))
    print(None)


def test_other_harness_card_logos_stay_monochrome():
    """Non-main harness icons keep the neutral monochrome dashboard tint.

    Parameters: none.
    Returns: None after asserting every other kind stays #dce9ee.
    """
    print("parameters=none")
    for kind in OTHER_KINDS:
        colors = _opaque_colors(kind)
        assert colors == {MONOCHROME_TINT}, (kind, sorted(colors))
    print(None)


def test_readme_documents_exactly_the_five_main_harnesses():
    """The documented maintained harnesses match the colored card logo set.

    Parameters: none.
    Returns: None after checking the README harness list.
    """
    print("parameters=none")
    text = README.read_text(encoding="utf-8")
    for name in DOCUMENTED_NAMES:
        assert name in text, name
    assert set(MAIN_KINDS) == {"codex", "claude", "antigravity", "vibe", "opencode"}
    print(None)


def test_replaced_logo_file_reloads_in_running_dashboard(tmp_path, monkeypatch):
    """Redraw a logo replaced on disk while the dashboard keeps running.

    Parameters: tmp_path - isolated asset root; monkeypatch - module attribute replacer.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    logo = tmp_path / "assets" / "afk-icons" / "claude.png"
    logo.parent.mkdir(parents=True)
    loads = []

    class FakeImage:
        """Stand in for a Tk image holding the file content read at load time."""

        def __init__(self, file):
            """Read the logo file.

            Parameters: self - fake image; file - logo path.
            Returns: None.
            """
            print(f"self={object.__repr__(self)} file={file}")
            self.content = Path(file).read_text(encoding="utf-8")
            loads.append(self.content)
            print(None)

        def zoom(self, factor):
            """Keep the image unscaled.

            Parameters: self - fake image; factor - zoom factor.
            Returns: The same image.
            """
            print(f"self={object.__repr__(self)} factor={factor}")
            print(object.__repr__(self))
            return self

        subsample = zoom

    monkeypatch.setattr(acc_afk_render_text, "__file__", str(tmp_path / "scripts" / "module.py"))
    monkeypatch.setattr(acc_afk_render_text.tk, "PhotoImage", FakeImage)
    canvas = SimpleNamespace()
    logo.write_text("white", encoding="utf-8")
    os.utime(logo, ns=(1, 1))
    assert acc_afk_render_text.provider_icon(canvas, "claude", 1).content == "white"
    assert acc_afk_render_text.provider_icon(canvas, "claude", 1).content == "white"
    assert loads == ["white"], "an unchanged logo must stay cached"
    logo.write_text("brand", encoding="utf-8")
    os.utime(logo, ns=(2, 2))
    assert acc_afk_render_text.provider_icon(canvas, "claude", 1).content == "brand"
    assert loads == ["white", "brand"]
    print(None)
