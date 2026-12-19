"""Inline summary editing on existing X11 terminal frames."""
import ctypes as C
import hashlib
import os
import socket
import time
from agent_activity_age import TASK_COLORS
from summary_rename import SummaryEditor, session_for_outline, rename_summary
from task_category import CATEGORY_AI_HINT, category_picker_text, hotkey_for_category

SHIFT_MASK = 1
CONTROL_MASK = 4
MOD1_MASK = 8  # X11 Mod1, normally Alt; Alt+left-click cycles only the clicked console
LOCK_MASKS = (0, 2, 16, 18)  # CapsLock and NumLock combinations

# How long the chosen-category notice stays on the window's top-left corner.
NOTICE_DISPLAY_SECONDS = 2.5
BANNER_TEXT_RGB = (245, 245, 245)


def category_notice_rgb(category: str) -> tuple[int, int, int]:
    """Resolve the banner color for a category from the shared task palette.

    Parameters: category - resolved category name, possibly empty.
    Returns: the category's RGB tuple, or the plain banner text color.
    """
    print(f'category={category}')
    hex_color = TASK_COLORS.get(str(category or '').strip().lower(), '')
    result = (BANNER_TEXT_RGB if not hex_color
              else tuple(int(hex_color[index:index + 2], 16) for index in (0, 2, 4)))
    print(result)
    return result


def category_notice_text(category: str, source: str, picked: str) -> str:
    """Build the transient top-left notice shown after a rename is saved.

    Parameters: category - resolved category; source - manual, ai or fallback;
        picked - the Alt+number category the user picked, or empty.
    Returns: one-line notice text naming the chosen category.
    """
    print(f'category={category} source={source} picked={picked}')
    if not category:
        result = 'Category: none'
    elif source == 'manual' and picked:
        result = f'Category: {category} ({hotkey_for_category(picked)})'
    elif source == 'title':
        result = f'Category: {category} (named in the new title)'
    else:
        result = f'Category: {category} (AI picked from the new title and session context)'
    print(result)
    return result


class KeyEvent(C.Structure):
    _fields_ = [('type', C.c_int), ('serial', C.c_ulong), ('send_event', C.c_int),
               ('display', C.c_void_p), ('window', C.c_ulong), ('root', C.c_ulong),
               ('subwindow', C.c_ulong), ('time', C.c_ulong), ('x', C.c_int),
               ('y', C.c_int), ('x_root', C.c_int), ('y_root', C.c_int),
               ('state', C.c_uint), ('keycode', C.c_uint), ('same_screen', C.c_int)]

class ButtonEvent(C.Structure):
    # XButtonEvent and XKeyEvent differ only in the name of the detail field.
    _fields_ = KeyEvent._fields_[:-2] + [('button', C.c_uint), ('same_screen', C.c_int)]

class Event(C.Union):
    _fields_ = [('type', C.c_int), ('key', KeyEvent), ('button', ButtonEvent), ('pad', C.c_long * 24)]


def bind_keys(lib):
    """Declare pointer-safe X11 key API signatures.

    Parameters: lib - loaded X11 shared library.
    Returns: None.
    """
    print(f'lib={lib}')
    signatures = {
        'XStringToKeysym': ([C.c_char_p], C.c_ulong),
        'XKeysymToKeycode': ([C.c_void_p, C.c_ulong], C.c_uint),
        'XGrabKey': ([C.c_void_p, C.c_int, C.c_uint, C.c_ulong, C.c_int, C.c_int, C.c_int], C.c_int),
        'XUngrabKey': ([C.c_void_p, C.c_int, C.c_uint, C.c_ulong], C.c_int),
        'XGrabKeyboard': ([C.c_void_p, C.c_ulong, C.c_int, C.c_int, C.c_int, C.c_ulong], C.c_int),
        'XUngrabKeyboard': ([C.c_void_p, C.c_ulong], C.c_int),
        'XPending': ([C.c_void_p], C.c_int),
        'XNextEvent': ([C.c_void_p, C.POINTER(Event)], C.c_int),
        'XLookupString': ([C.POINTER(KeyEvent), C.c_char_p, C.c_int, C.POINTER(C.c_ulong), C.c_void_p], C.c_int),
        'XKeysymToString': ([C.c_ulong], C.c_char_p),
    }
    for name, (args, result) in signatures.items():
        getattr(lib, name).argtypes = args
        getattr(lib, name).restype = result
    print(None)


def decode_key(lib, event):
    """Convert an X11 key event into editor arguments.

    Parameters: lib - X11 library; event - received key event.
    Returns: symbol name and printable text.
    """
    print(f'lib={lib} event={event}')
    buffer = C.create_string_buffer(64)
    symbol = C.c_ulong()
    size = lib.XLookupString(C.byref(event), buffer, 63, C.byref(symbol), None)
    name = lib.XKeysymToString(symbol.value)
    text = buffer.raw[:size].decode('utf-8', errors='replace')
    # XLookupString returns Latin-1 on traditional layouts. Unicode keysyms
    # carry full codepoints; use them for Nordic and other non-ASCII letters.
    if symbol.value & 0xFF000000 == 0x01000000:
        text = chr(symbol.value & 0xFFFFFF)
    elif 0xA0 <= symbol.value <= 0xFF:
        text = chr(symbol.value)
    symbol_name = (name or b'').decode('ascii', errors='replace')
    modifiers = []
    if event.state & CONTROL_MASK:
        modifiers.append('Ctrl')
    if event.state & MOD1_MASK:
        modifiers.append('Alt')
    # Shift is already reflected in printable text; only non-text keys need it.
    if event.state & SHIFT_MASK and (not text or not text.isprintable()):
        modifiers.append('Shift')
    if modifiers:
        symbol_name = '+'.join(modifiers) + '+' + symbol_name.lower()
    result = (symbol_name, text)
    print(result)
    return result


def request_session_review(outline_id: str) -> None:
    """Send one review request to the running desktop reviewer.

    Parameters: outline_id - stable ACC frame identity.
    Returns: None.
    """
    print(f'outline_id={outline_id}')
    runtime = os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    address = "\0acc-terminal-review-" + hashlib.sha256(os.fsencode(runtime)).hexdigest()
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM | socket.SOCK_NONBLOCK) as sender:
            sender.sendto(outline_id.encode(), address)
    except OSError:
        pass  # The optional desktop reviewer can be stopped.
    print(None)


class InlineSummaryController:
    """Own passive F2 and F3 grabs, editor lifetime, and one frame-local banner."""
    def __init__(self, display, lib, banner_factory, spec_factory):
        """Store the renderer boundaries and bind the key APIs.

        Parameters: self - controller; display - X11 wrapper; lib - X11 library;
            banner_factory - inline banner creator; spec_factory - text spec creator.
        Returns: None.
        """
        print(f'self={object.__repr__(self)} display={display} lib={lib} banner_factory={banner_factory} spec_factory={spec_factory}')
        self.display, self.lib = display, lib
        self.banner_factory, self.spec_factory = banner_factory, spec_factory
        self.grabbed = set()
        self.editor = None
        self.host = None
        self.banner = None
        self.notice = None
        bind_keys(lib)
        self.f2 = lib.XKeysymToKeycode(display.dpy, lib.XStringToKeysym(b'F2'))
        self.f3 = lib.XKeysymToKeycode(display.dpy, lib.XStringToKeysym(b'F3'))
        print(None)

    def poll(self, frames):
        """Route summary editing, review actions and workflow detail clicks.

        Parameters: self - controller; frames - current outline frame mapping.
        Returns: None.
        """
        print(f'self={object.__repr__(self)} frames={frames}')
        wanted = {host.spec.x11_id for host in frames.values()}
        for window in wanted - self.grabbed:
            for lock_mask in LOCK_MASKS:
                if self.f3 and self.f3 != self.f2:
                    self.lib.XGrabKey(self.display.dpy, self.f3, lock_mask, window, False, 1, 1)
                for mask in (lock_mask, lock_mask | SHIFT_MASK):
                    self.lib.XGrabKey(self.display.dpy, self.f2, mask, window, False, 1, 1)
        for window in self.grabbed - wanted:
            self.lib.XUngrabKey(self.display.dpy, self.f2, 1 << 15, window)
            if self.f3 and self.f3 != self.f2:
                self.lib.XUngrabKey(self.display.dpy, self.f3, 1 << 15, window)
        self.grabbed = wanted
        if self.host is not None and self.host.spec.x11_id not in wanted:
            self.finish()
        event = Event()
        while self.lib.XPending(self.display.dpy):
            self.lib.XNextEvent(self.display.dpy, C.byref(event))
            if event.type == 4 and event.button.button == 1:
                review = next((host for host in frames.values()
                               if getattr(host, "age", None) is not None
                               and host.age.clickable
                               and host.age.win == event.button.window), None)
                if review is not None:
                    request_session_review(review.spec.note_id)
                    continue
                panel = next((host.workflow for host in frames.values()
                              if host.workflow.win == event.button.window), None)
                if panel is not None:
                    panel.toggle_workflow_details()
            if event.type != 2:
                continue
            symbol, text = decode_key(self.lib, event.key)
            base_key = symbol.split('+')[-1].lower()
            if self.editor is None:
                if base_key in ('f2', 'f3'):
                    host = next((h for h in frames.values() if h.spec.x11_id == event.key.window), None)
                    if host is not None and base_key == 'f2':
                        self.begin(host, clear=bool(event.key.state & SHIFT_MASK))
                    elif host is not None and event.key.state in LOCK_MASKS:
                        request_session_review(host.spec.note_id)
            else:
                action, value = self.editor.key(symbol, text)
                if action in ('save', 'cancel'):
                    notice = None
                    notice_category = ''
                    if action == 'save' and value.strip():
                        try:
                            result = rename_summary(
                                self.editor.session_id, value,
                                category=self.editor.category or None,
                            )
                            notice_category = str(result.get('category') or '')
                            notice = category_notice_text(
                                notice_category,
                                str(result.get('category_source') or ''),
                                self.editor.category,
                            )
                        except (ValueError, OSError):
                            pass  # keep original on missing/stale registry
                    self.finish(notice=notice, notice_category=notice_category)
        self.paint()
        self.lib.XFlush(self.display.dpy)
        print(None)

    def begin(self, host, *, clear=False):
        """Open an editor only for a registered terminal identity.

        Parameters: self - controller; host - selected terminal frame host;
            clear - whether to start with an empty draft.
        Returns: None.
        """
        print(f'self={object.__repr__(self)} host={host} clear={clear}')
        entry = session_for_outline(host.spec.note_id)
        if entry is not None and self.lib.XGrabKeyboard(self.display.dpy, host.spec.x11_id, False, 1, 1, 0) == 0:
            self.editor = SummaryEditor(entry['id'], '' if clear else entry['summary'])
            self.host = host
            self.banner = self.banner_factory(self.display, host.spec.note_id, align='left', y_offset=32)
        print(None)

    def paint(self):
        """Paint the live draft or the saved-category notice inside the frame.

        Parameters: self - controller.
        Returns: None.
        """
        print(f'self={object.__repr__(self)}')
        if self.host is None or self.host.last_frame is None:
            print(None)
            return
        x, y, width, height = self.host.last_frame
        parent = self.display.toplevel_ancestor(self.host.spec.x11_id)
        offset = self.display.window_geometry(parent) if parent is not None else None
        if self.editor is not None:
            text = ('Rename: ' + self.editor.render() + '  Enter saves · Esc cancels\n'
                    + category_picker_text(self.editor.category) + '\n'
                    + CATEGORY_AI_HINT)
            self.banner.update_spec(self.spec_factory(text, 0, BANNER_TEXT_RGB))
        elif self.notice is not None:
            text, notice_category, deadline = self.notice
            if time.monotonic() >= deadline:
                self.notice = None
                self.banner.destroy()
                self.host = self.banner = None
                print(None)
                return
            self.banner.update_spec(self.spec_factory(
                text, 0, category_notice_rgb(notice_category)))
        else:
            print(None)
            return
        self.banner.place(x, y, width, self.host.spec.thickness, parent, offset)
        print(None)

    def finish(self, notice=None, notice_category=''):
        """Release the keyboard; keep the banner briefly when a notice is given.

        Parameters: self - controller; notice - optional top-left category
            notice text to show for a moment before the banner is removed;
            notice_category - the category the notice names, for its color.
        Returns: None.
        """
        print(f'self={object.__repr__(self)} notice={notice}')
        self.lib.XUngrabKeyboard(self.display.dpy, 0)
        if notice and self.banner is not None and self.host is not None:
            self.notice = (notice, notice_category, time.monotonic() + NOTICE_DISPLAY_SECONDS)
            self.editor = None
        else:
            if self.banner is not None:
                self.banner.destroy()
            self.editor = self.host = self.banner = None
            self.notice = None
        print(None)
