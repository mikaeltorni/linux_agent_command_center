"""tracker_sessions.py — interactive transfer pickers, session browser and tmux wrap/interrupt guards.
"""
from __future__ import annotations

import json
import os
import select
import shlex
import shutil
import subprocess
import sys
import termios
import time
import tty
import uuid
from html import escape
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from acc_logging_utils import get_logger, log_call
from rate_limit_timer import gradient_rgb
from tracker_sessions_transfer_input import (
    ImageAttachments, focus_editor_for_shortcut, is_image_paste, keep_editor_focus,
)




def focused_transfer_quota_markup(limits: Sequence[tuple[str, int]]) -> str:
    """Render the poller's remaining-window percentages as colored quota chips.

    Parameters: limits - display label and remaining percentage per window.
    Returns: Pango markup for the row's usage column.
    """
    print(f"limits={limits}", file=sys.stderr)
    chips = []
    for label, left in limits:
        red, green, blue = gradient_rgb(left)
        color = f"#{red:02x}{green:02x}{blue:02x}"
        chips.append(
            f'<span foreground="#000000" background="{color}"> {escape(label)} {left}% </span>'
        )
    markup = "  ".join(chips) or "Usage unavailable"
    print(markup, file=sys.stderr)
    return markup


# Match the palette and type of Phrase Automation's Codex account overlay.
_FOCUSED_TRANSFER_OVERLAY_CSS = b"""
#acc-transfer-overlay {
    background: transparent;
    box-shadow: none;
}
#acc-transfer-overlay .transfer-panel {
    background-color: #455ba2;
    color: #f5f5f5;
    border: 1px solid rgba(255, 255, 255, 0.18);
    border-radius: 8px;
    padding: 14px 16px;
    font: 12pt monospace;
}
#acc-transfer-overlay .transfer-field {
    color: #e2e8ff;
    font: bold 10pt sans-serif;
}
#acc-transfer-overlay .transfer-title {
    font-size: 14pt;
    font-weight: bold;
}
#acc-transfer-overlay treeview.view {
    background-color: transparent;
    color: #f5f5f5;
}
#acc-transfer-overlay treeview.view:selected {
    background-color: rgba(24, 39, 93, 0.65);
}
#acc-transfer-overlay entry,
#acc-transfer-overlay button {
    background: rgba(24, 39, 93, 0.62);
    color: #f5f5f5;
    border: 1px solid rgba(255, 255, 255, 0.26);
    border-radius: 4px;
    box-shadow: none;
    text-shadow: none;
    caret-color: #f5f5f5;
}
#acc-transfer-overlay entry:focus,
#acc-transfer-overlay button:focus,
#acc-transfer-overlay button:hover {
    border-color: #ffffff;
}
#acc-transfer-overlay entry placeholder,
#acc-transfer-overlay entry:disabled {
    color: #e2e8ff;
}
"""


def pick_focused_transfer_destination(
    title: str, destinations: Sequence[tuple[str, str, int | None, list[tuple[str, int]]]],
    models_by_harness: Mapping[str, Sequence[tuple[str, str, bool]]],
    efforts_for_selection: Callable[[str, str | None], Sequence[tuple[str, str, bool]]],
    capture_image: Callable[[], str] | None = None,
) -> tuple[str, int | None, str, str | None, str | None, list[str]] | None:
    """Choose one transfer destination in a centered blue desktop overlay.

    Thin wrapper delegating to _pick_focused_transfer_destination_impl.
    Parameters: title, destinations, models_by_harness, efforts_for_selection, capture_image.
    Returns: the _pick_focused_transfer_destination_impl result.
    """
    print(f"title={title}, destinations={destinations}, models_by_harness={models_by_harness}, efforts_for_selection={efforts_for_selection}, capture_image={capture_image}", file=sys.stderr)
    _result = _pick_focused_transfer_destination_impl(title, destinations, models_by_harness, efforts_for_selection, capture_image)
    print(_result, file=sys.stderr)
    return _result

def _pick_focused_transfer_destination_impl(
    title: str, destinations: Sequence[tuple[str, str, int | None, list[tuple[str, int]]]],
    models_by_harness: Mapping[str, Sequence[tuple[str, str, bool]]],
    efforts_for_selection: Callable[[str, str | None], Sequence[tuple[str, str, bool]]],
    capture_image: Callable[[], str] | None = None,
) -> tuple[str, int | None, str, str | None, str | None, list[str]] | None:
    """Choose one transfer destination in a centered blue desktop overlay.

    Parameters: title - menu title; destinations - label, harness, optional CX account and quota windows per row.
        models_by_harness - receiver catalogs; efforts_for_selection - supported tiers for a model;
        capture_image - saves the clipboard image and returns its path, or raises ValueError.
    Returns: harness, optional CX account, instructions, model, effort and image paths, or None when closed.
    """
    print(f"title=<redacted> destinations={destinations} "
          f"models_by_harness={models_by_harness} efforts_for_selection={efforts_for_selection} capture_image={capture_image}", file=sys.stderr)
    if not destinations:
        notify_message("No transfer destinations available.")
        print(None, file=sys.stderr)
        return None
    ensure_gui_session_env()
    try:
        import gi

        gi.require_version("Gdk", "3.0")
        gi.require_version("Gtk", "3.0")
        from gi.repository import Gdk, Gtk, Pango
    except (ImportError, ValueError):
        notify_message("The transfer menu requires GTK 3.", error=True)
        print(None, file=sys.stderr)
        return None
    if not Gtk.init_check()[0]:
        print("No graphical display available for the transfer menu.", file=sys.stderr)
        print(None, file=sys.stderr)
        return None

    dialog = Gtk.Dialog(title=title)
    dialog.set_name("acc-transfer-overlay")
    dialog.set_decorated(False)
    dialog.set_position(Gtk.WindowPosition.CENTER)
    dialog.set_keep_above(True)
    dialog.set_skip_taskbar_hint(True)
    dialog.set_skip_pager_hint(True)
    screen = dialog.get_screen()
    visual = screen.get_rgba_visual()
    if visual is not None:
        dialog.set_visual(visual)
    rows = Gtk.ListStore(str, str)
    for label, _harness, _account, limits in destinations:
        rows.append([label, focused_transfer_quota_markup(limits)])
    view = Gtk.TreeView(model=rows)
    view.set_headers_visible(False)
    name = Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.END, ypad=6)
    column = Gtk.TreeViewColumn("Destination", name, text=0)
    column.set_min_width(200)
    column.set_expand(True)
    view.append_column(column)
    view.set_enable_search(False)
    view.append_column(Gtk.TreeViewColumn("Remaining", Gtk.CellRendererText(), markup=1))
    view.connect("row-activated", lambda *_args: dialog.response(Gtk.ResponseType.OK))
    fields = Gtk.Grid(column_spacing=12, row_spacing=5)
    models = Gtk.ComboBoxText(hexpand=True)
    efforts = Gtk.ComboBoxText()
    selectors = (
        (models, "Model   Alt+K / Alt+L"),
        (efforts, "Reasoning effort   Alt+, / Alt+."),
    )
    for pos, (combo, caption) in enumerate(selectors):
        label = Gtk.Label(label=caption, xalign=0)
        label.get_style_context().add_class("transfer-field")
        label.set_mnemonic_widget(combo)
        fields.attach(label, pos, 0, 1, 1)
        fields.attach(combo, pos, 1, 1, 1)
    models.get_cells()[0].set_property("ellipsize", Pango.EllipsizeMode.END)
    models.get_cells()[0].set_property("max-width-chars", 35)
    harness = None

    def populate(combo, options, fallback, preferred=None):
        """Install valid catalog choices and select a compatible default.
        Parameters: combo - selector; options - labeled IDs and defaults; fallback - empty label; preferred - prior ID.
        Returns: None.
        """
        print(f"combo={combo} options={options} fallback={fallback} preferred={preferred}", file=sys.stderr)
        combo.remove_all()
        selected = 0
        for index, (label, value, default) in enumerate(options):
            if combo is models and not label.startswith("Configured — "):
                label = label.partition(" — ")[0]
            combo.append(value, label)
            if default:
                selected = index
        if not options:
            combo.append_text(fallback)
        combo.set_sensitive(len(options) > 1)
        if not preferred or not combo.set_active_id(preferred):
            combo.set_active(selected)
        print(None, file=sys.stderr)

    def update_efforts(combo):
        """Reconcile reasoning with the current model.
        Parameters: combo - model selector.
        Returns: None.
        """
        print(f"combo={combo}", file=sys.stderr)
        if combo.get_active() >= 0:
            tiers = efforts_for_selection(harness, combo.get_active_id() or None)
            if tiers and not any(default for _, _, default in tiers):
                tiers = [("Default", "", True), *tiers]
            populate(efforts, tiers, "Not applicable", efforts.get_active_id())
        print(None, file=sys.stderr)

    def update_receiver(selection):
        """Refresh selectors only when the receiving harness changes.
        Parameters: selection - destination tree selection.
        Returns: None.
        """
        print(f"selection={selection}", file=sys.stderr)
        nonlocal harness
        store, row = selection.get_selected()
        if row is not None:
            receiver = destinations[store.get_path(row).get_indices()[0]][1]
            if receiver != harness:
                harness = receiver
                efforts.remove_all()
                populate(models, models_by_harness.get(harness, ()), "Provider default")
        print(None, file=sys.stderr)

    def move_destination(direction):
        """Move the highlighted row without taking focus from the editor.
        Parameters: direction - negative for up, positive for down.
        Returns: None.
        """
        print(f"direction={direction}", file=sys.stderr)
        store, row = view.get_selection().get_selected()
        if row is not None:
            adjacent = store.iter_previous(row) if direction < 0 else store.iter_next(row)
            if adjacent is not None:
                view.set_cursor(store.get_path(adjacent))
        print(None, file=sys.stderr)

    # Notes steps effort within the supported range. Legacy Alt+E cycles.
    shortcuts = {
        Gdk.KEY_k: (models, -1, True),
        Gdk.KEY_l: (models, 1, True),
        Gdk.KEY_m: (models, 1, True),
        Gdk.KEY_comma: (efforts, -1, False),
        Gdk.KEY_period: (efforts, 1, False),
        Gdk.KEY_e: (efforts, 1, True),
    }

    def step_selector(combo, direction, wrap):
        """Move within the current receiver's available options.
        Parameters: combo - selector; direction - signed step; wrap - cycle past the endpoints.
        Returns: None.
        """
        print(f"combo={combo} direction={direction} wrap={wrap}", file=sys.stderr)
        if combo.get_sensitive():
            count = len(combo.get_model())
            target = combo.get_active() + direction
            combo.set_active(target % count if wrap else max(0, min(target, count - 1)))
        print(None, file=sys.stderr)

    def handle_key(window, event):
        """Route confirmation, destination and selector keys within the picker.
        Parameters: window - transfer dialog; event - GTK key press.
        Returns: whether the picker consumed the key.
        """
        print(f"window={window} event={event}", file=sys.stderr)
        handled = True
        modifiers = event.state & Gtk.accelerator_get_default_mod_mask()
        if modifiers == Gdk.ModifierType.MOD1_MASK and event.keyval in shortcuts:
            step_selector(*shortcuts[event.keyval])
        elif is_image_paste(event.keyval, modifiers):
            attachments.paste()
        elif modifiers:
            focus_editor_for_shortcut(instructions, event.keyval, modifiers)
            handled = False
        elif event.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            window.response(Gtk.ResponseType.OK)
        elif event.keyval == Gdk.KEY_Escape:
            window.response(Gtk.ResponseType.CANCEL)
        elif window.get_focus() == instructions and event.keyval in (Gdk.KEY_Up, Gdk.KEY_Down):
            move_destination(-1 if event.keyval == Gdk.KEY_Up else 1)
        else:
            handled = False
        print(handled, file=sys.stderr)
        return handled

    models.connect("changed", update_efforts)
    view.get_selection().connect("changed", update_receiver)
    dialog.connect("key-press-event", handle_key)
    view.set_cursor(0)
    scroll = Gtk.ScrolledWindow()
    scroll.set_propagate_natural_height(True)
    scroll.set_propagate_natural_width(True)
    scroll.set_min_content_width(560)
    scroll.set_max_content_width(880)
    scroll.set_max_content_height(260)
    scroll.add(view)
    instructions = Gtk.Entry()
    keep_editor_focus(view, (models, efforts))
    attachments = ImageAttachments(capture_image)
    guide = Gtk.Box(spacing=12)
    caption = Gtk.Label(label="Instructions (optional)", xalign=0)
    caption.set_mnemonic_widget(instructions)
    hint = Gtk.Label(label="↑ / ↓  Destination     Ctrl+Shift+V  Image     Enter  Transfer     Esc  Cancel", xalign=1)
    guide.get_style_context().add_class("transfer-field")
    guide.pack_start(caption, False, False, 0)
    guide.pack_end(hint, False, False, 0)
    content = dialog.get_content_area()
    content.get_style_context().add_class("transfer-panel")
    content.set_spacing(8)
    heading = Gtk.Label(label=title, xalign=0, ellipsize=Pango.EllipsizeMode.END)
    heading.set_tooltip_text(title)
    heading.get_style_context().add_class("transfer-title")
    for index, widget in enumerate((heading, guide, instructions, attachments.box, scroll, fields)):
        content.pack_start(widget, widget is scroll, True, 0)
        content.reorder_child(widget, index)

    destination = None
    style = Gtk.CssProvider()
    style.load_from_data(_FOCUSED_TRANSFER_OVERLAY_CSS)
    Gtk.StyleContext.add_provider_for_screen(screen, style, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    try:
        dialog.show_all()
        # Attached images must grow the window instead of squeezing the list.
        scroll.set_min_content_height(min(260, view.get_preferred_height()[1]))
        instructions.grab_focus()
        response = dialog.run()
        while response == Gtk.ResponseType.OK and not attachments.settle():
            response = dialog.run()
        if response == Gtk.ResponseType.OK:
            model, row = view.get_selection().get_selected()
            if row is not None:
                index = model.get_path(row).get_indices()[0]
                _label, harness, account, _limits = destinations[index]
                destination = (harness, account, instructions.get_text(),
                               models.get_active_id() or None, efforts.get_active_id() or None,
                               list(attachments.paths))
    finally:
        dialog.destroy()
        # Receiver startup can block for seconds without another GTK iteration.
        screen.get_display().sync()
        Gtk.StyleContext.remove_provider_for_screen(screen, style)
    print(None if destination is None else (*destination[:2], "<redacted>", *destination[3:]), file=sys.stderr)
    return destination


def _prepare_terminal_menu() -> None:
    """Stop mouse reporting inherited from a prior TUI before reading keys."""
    if sys.stdout.isatty():
        sys.stdout.write("\x1b[?1000l\x1b[?1002l\x1b[?1003l\x1b[?1006l\x1b[?25h")
        sys.stdout.flush()


def _read_key() -> str:
    """Read one complete key, CSI/SS3 sequence, or mouse report from the TTY."""
    if not sys.stdin.isatty():
        return ""
    fd = sys.stdin.fileno()
    try:
        old = termios.tcgetattr(fd)
    except termios.error:
        return ""
    try:
        tty.setraw(fd)
        ch = os.read(fd, 1)
        if not ch:
            return ""
        if ch == b"\x1b":
            readable, _, _ = select.select([fd], [], [], 0.05)
            if not readable:
                return "\x1b"
            second = os.read(fd, 1)
            if second not in {b"[", b"O"}:
                return (ch + second).decode("utf-8", "replace")
            sequence = bytearray(ch + second)
            # CSI mouse reports contain coordinates and can be much longer
            # than arrow keys. Consume through the final byte so their tail
            # never becomes prompt text or masks a following Escape press.
            for _ in range(64):
                readable, _, _ = select.select([fd], [], [], 0.05)
                if not readable:
                    break
                part = os.read(fd, 1)
                if not part:
                    break
                sequence.extend(part)
                if 0x40 <= part[0] <= 0x7e:
                    break
            return sequence.decode("utf-8", "replace")
        if ch in {b"\r", b"\n"}:
            return "\n"
        if ch == b"\x03":
            raise KeyboardInterrupt
        return ch.decode("utf-8", "replace")
    finally:
        try:
            termios.tcsetattr(fd, termios.TCSANOW, old)
        except termios.error as exc:
            logger.warning("terminal input settings could not be restored: %s", exc)


def _render_transfer_picker(
    instruction: str,
    rows: Sequence[tuple[str, Any]],
    selected: int,
    *,
    heading: str = "",
    extra_text: str | None = None,
    caret: int = 0,
) -> None:
    """Draw the shared selection list for individual and STOPPED batch transfers."""
    sys.stdout.write("\033[2J\033[H")
    if heading:
        print(heading)
    print(instruction)
    if extra_text is not None:
        print("Type extra instructions; Left/Right edit text")
    print()
    for index, (label, _value) in enumerate(rows):
        print(f"{'>' if index == selected else ' '} {label}")
    if extra_text is not None:
        print()
        print(f"Extra instructions: {extra_text[:caret]}█{extra_text[caret:]}")
    sys.stdout.flush()


@log_call(logger)
def select_codex_transfer_destination(
    options: Sequence[tuple[str, int, bool]], source_count: int
) -> int | None:
    """Pick one registered destination account for a STOPPED Codex batch.

    Args:
        options: Transfer-picker account rows (label, id, selected).
        source_count: Number of eligible source terminals shown for confirmation.

    Returns:
        The selected account id, or ``None`` when cancelled or unavailable.
    """
    if not sys.stdin.isatty() or not options:
        logger.warning("batch transfer picker unavailable tty=%s options=%s", sys.stdin.isatty(), len(options))
        return None
    _prepare_terminal_menu()
    selected = next((index for index, row in enumerate(options) if row[2]), 0)
    while True:
        _render_transfer_picker(
            "Choose Codex account (Up/Down CX, Enter transfer, Esc cancel)",
            [(label, instance_id) for label, instance_id, _current in options],
            selected,
            heading=f"Transfer {source_count} STOPPED Codex window(s) to account",
        )
        try:
            key = _read_key()
        except KeyboardInterrupt:
            return None
        if not key:
            logger.warning("batch transfer picker input closed")
            return None
        if key == "\x1b":
            return None
        if key == "\x1b[A":
            selected = (selected - 1) % len(options)
        elif key == "\x1b[B":
            selected = (selected + 1) % len(options)
        elif key in {"\n", "\r"}:
            destination = options[selected][1]
            logger.info("batch transfer destination selected instance=%s sources=%s", destination, source_count)
            return destination


@log_call(logger)
def select_transfer_agent_interactive(
    source_session: str,
    options: Sequence[tuple[str, str]],
    transfer_fn: Callable[
        [str, str, str, int | None, str | None, str | None], int
    ],
    *,
    codex_instances: Sequence[tuple[str, int, bool]] = (),
    models_by_harness: Mapping[
        str, Sequence[tuple[str, str, bool]]
    ] | None = None,
    efforts_for_selection: Callable[
        [str, str | None], Sequence[tuple[str, str, bool]]
    ] | None = None,
) -> int:
    """Pick a receiver/account/model/effort and edit guidance in one menu.

    Thin wrapper delegating to _select_transfer_agent_interactive_impl.
    Parameters: source_session, options, transfer_fn, codex_instances, models_by_harness, efforts_for_selection.
    Returns: the _select_transfer_agent_interactive_impl result.
    """
    print(f"source_session={source_session}, options={options}, transfer_fn={transfer_fn}, codex_instances={codex_instances}, models_by_harness={models_by_harness}, efforts_for_selection={efforts_for_selection}", file=sys.stderr)
    _result = _select_transfer_agent_interactive_impl(source_session, options, transfer_fn, codex_instances=codex_instances, models_by_harness=models_by_harness, efforts_for_selection=efforts_for_selection)
    print(_result, file=sys.stderr)
    return _result

def _select_transfer_agent_interactive_impl(
    source_session: str,
    options: Sequence[tuple[str, str]],
    transfer_fn: Callable[
        [str, str, str, int | None, str | None, str | None], int
    ],
    *,
    codex_instances: Sequence[tuple[str, int, bool]] = (),
    models_by_harness: Mapping[
        str, Sequence[tuple[str, str, bool]]
    ] | None = None,
    efforts_for_selection: Callable[
        [str, str | None], Sequence[tuple[str, str, bool]]
    ] | None = None,
) -> int:
    """Pick a receiver/account/model/effort and edit guidance in one menu.

    Up/Down are the only selection keys. Left/Right move the text caret,
    printable input (including digits) edits the prompt, and Enter confirms the
    active stage. Codex adds a registered-CX stage, and providers with shared
    model catalogs add a model stage. Providers with reasoning controls then
    add a model-aware effort stage. Escape walks back one stage or cancels from
    the agent stage. Keeping navigation vertical prevents provider, account,
    model, or effort shortcuts from stealing receiver-prompt characters.

    Args:
        source_session: Stable registry id or tmux name of the source.
        options: ``(label, harness)`` rows from ACC's shared harness catalog.
        transfer_fn: Callback receiving source, harness, edited prompt, the
            selected Codex instance id, model id, and reasoning effort.
        codex_instances: ``(label, id, selected)`` registered account rows.
        models_by_harness: Harness-keyed ``(label, model, selected)`` rows from
            ACC's shared provider model catalogs.
        efforts_for_selection: Callback returning valid ``(label, effort,
            selected)`` rows for the active provider/model pair.

    Returns:
        Callback status, or zero when cancelled / unavailable.
    """
    if not sys.stdin.isatty() or not options:
        logger.warning(
            "transfer agent menu unavailable tty=%s options=%s",
            sys.stdin.isatty(),
            len(options),
        )
        return 0
    _prepare_terminal_menu()
    model_rows_by_harness = models_by_harness or {}
    stage = "agent"
    selected = 0
    instance_selected = next(
        (index for index, row in enumerate(codex_instances) if row[2]), 0
    )
    model_selected = {
        harness: next((index for index, row in enumerate(rows) if row[2]), 0)
        for harness, rows in model_rows_by_harness.items()
    }
    effort_selected: dict[tuple[str, str], int] = {}
    text = ""
    caret = 0
    while True:
        harness = options[selected][1]
        model_rows = model_rows_by_harness.get(harness, ())
        model = (
            model_rows[model_selected.get(harness, 0)][1]
            if model_rows
            else None
        )
        effort_rows = tuple(
            efforts_for_selection(harness, model)
            if efforts_for_selection is not None
            else ()
        )
        effort_key = (harness, model or "")
        if effort_key not in effort_selected:
            effort_selected[effort_key] = next(
                (index for index, row in enumerate(effort_rows) if row[2]), 0
            )
        if stage == "effort":
            instruction = "Choose reasoning effort (Up/Down effort, Enter launch, Esc back)"
            active_rows = [
                (label, effort) for label, effort, _ in effort_rows
            ]
            active_selected = effort_selected[effort_key]
        elif stage == "model":
            instruction = "Choose receiver model (Up/Down model, Enter select, Esc back)"
            active_rows = [(label, model) for label, model, _ in model_rows]
            active_selected = model_selected.get(harness, 0)
        elif stage == "instance":
            instruction = "Choose Codex account (Up/Down CX, Enter select, Esc back)"
            active_rows = [
                (label, instance_id)
                for label, instance_id, _ in codex_instances
            ]
            active_selected = instance_selected
        else:
            instruction = "Transfer session to agent (Up/Down agent, Enter select, Esc cancel)"
            active_rows = list(options)
            active_selected = selected
        _render_transfer_picker(
            instruction, active_rows, active_selected,
            extra_text=text, caret=caret,
        )
        try:
            key = _read_key()
        except KeyboardInterrupt:
            print()
            return 0
        if not key:
            logger.warning("transfer agent picker input closed source=%s", source_session)
            return 0
        if key == "\x1b":
            if stage == "effort":
                if model_rows:
                    stage = "model"
                elif harness == "ca" and codex_instances:
                    stage = "instance"
                else:
                    stage = "agent"
                continue
            if stage == "model":
                stage = (
                    "instance"
                    if harness == "ca" and codex_instances
                    else "agent"
                )
                continue
            if stage == "instance":
                stage = "agent"
                continue
            print()
            return 0
        if key in {"\x1b[A"}:
            if stage == "effort":
                effort_selected[effort_key] = (
                    effort_selected[effort_key] - 1
                ) % len(effort_rows)
            elif stage == "model":
                model_selected[harness] = (
                    model_selected.get(harness, 0) - 1
                ) % len(model_rows)
            elif stage == "instance":
                instance_selected = (instance_selected - 1) % len(codex_instances)
            else:
                selected = (selected - 1) % len(options)
        elif key in {"\x1b[B"}:
            if stage == "effort":
                effort_selected[effort_key] = (
                    effort_selected[effort_key] + 1
                ) % len(effort_rows)
            elif stage == "model":
                model_selected[harness] = (
                    model_selected.get(harness, 0) + 1
                ) % len(model_rows)
            elif stage == "instance":
                instance_selected = (instance_selected + 1) % len(codex_instances)
            else:
                selected = (selected + 1) % len(options)
        elif key == "\x1b[D":
            caret = max(0, caret - 1)
        elif key == "\x1b[C":
            caret = min(len(text), caret + 1)
        elif key in {"\x7f", "\b"}:
            if caret:
                text = text[: caret - 1] + text[caret:]
                caret -= 1
        elif key in {"\n", "\r"}:
            if stage == "agent" and harness == "ca" and codex_instances:
                stage = "instance"
                continue
            if stage in {"agent", "instance"} and model_rows:
                stage = "model"
                continue
            if stage in {"agent", "instance", "model"} and effort_rows:
                stage = "effort"
                continue
            instance_id = (
                codex_instances[instance_selected][1]
                if harness == "ca" and codex_instances
                else None
            )
            selected_model = (
                model
                if model_rows and stage in {"model", "effort"}
                else None
            )
            effort = (
                effort_rows[effort_selected[effort_key]][1]
                if stage == "effort"
                else None
            )
            print()
            logger.info(
                "transfer agent selected source=%s harness=%s instance=%s "
                "model=%s effort=%s extra_chars=%s",
                source_session,
                harness,
                instance_id or "",
                selected_model or "",
                effort or "",
                len(text),
            )
            return transfer_fn(
                source_session,
                harness,
                text,
                instance_id,
                selected_model,
                effort,
            )
        elif key and key.isprintable():
            text = text[:caret] + key + text[caret:]
            caret += len(key)


# --- Focused sub-sibling module ------------------------------------------
# The remaining transfer UI lives in tracker_sessions_transfer_ui_b.py, exec'd
# into this module's namespace so all public names keep working unchanged.
import os as _t_os
from importlib.machinery import SourceFileLoader as _t_loader  # Reuses saved bytecode.
_t_here = _t_os.path.dirname(_t_os.path.realpath(__file__))
_t_path = _t_os.path.join(_t_here, 'tracker_sessions_transfer_ui_b.py')
exec(_t_loader('tracker_sessions_transfer_ui_b', _t_path).get_code('tracker_sessions_transfer_ui_b'), globals())
del _t_os, _t_here, _t_path, _t_loader
