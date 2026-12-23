"""Public regression checks for focused summary editing."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock
from types import SimpleNamespace
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import tracker_sessions as sessions
import summary_rename as rename

def _decode_key_press(state, name, keysym, payload):
    """Decode one simulated X11 key press through the inline editor.

    Parameters: state - modifier mask; name - key name; keysym - X11 key symbol;
        payload - text bytes reported by the lookup.
    Returns: the decoded key and text.
    """
    print(f"state={state} name={name} keysym={keysym} payload={payload}")
    from summary_inline_x11 import decode_key, KeyEvent

    lib = MagicMock()
    def lookup(_event, buffer, _size, symbol_ptr, _unused):
        """Imitate XLookupString by filling the text buffer and key symbol.

        Parameters: _event - ignored event; buffer - text output; _size - ignored size;
            symbol_ptr - key symbol output; _unused - ignored compose status.
        Returns: the payload length.
        """
        print(f"_event={_event} buffer={buffer} _size={_size} symbol_ptr={symbol_ptr} _unused={_unused}")
        buffer.raw = payload + b'\x00' * (64 - len(payload))
        symbol_ptr._obj.value = keysym
        print(len(payload))
        return len(payload)
    lib.XLookupString.side_effect = lookup
    lib.XKeysymToString.return_value = name
    event = KeyEvent()
    event.state = state
    result = decode_key(lib, event)
    print(f"result={result}")
    return result


class SummaryRenameTests(unittest.TestCase):
    def setUp(self):
        """Disable the external AI helper so rename tests stay offline.

        Parameters: self - the test case.
        Returns: None.
        """
        print(f'self={object.__repr__(self)}')
        disable = patch.dict(os.environ, {'ACC_USE_EXTERNAL_KITTY_DESCRIPTION': '0'})
        disable.start()
        self.addCleanup(disable.stop)
        print(None)

    def test_rename_persists_and_preserves_session(self):
        """Rename a registered session without changing its identity.

        Parameters: self - the test case.
        Returns: None.
        """
        print(f'self={object.__repr__(self)}')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sessions.record_session(kind='codex', project_path='/tmp/demo', project_name='demo', summary='Original', tmux_name='acc-test', session_id='test', root=root)
            with patch('summary_rename.apply_session_window_title') as write:
                result = rename.rename_summary('test', 'New summary', root=root)
            self.assertEqual(sessions.get_session('test', root=root)['summary'], 'New summary')
            self.assertEqual(result['tmux_name'], 'acc-test')
            write.assert_called_once()
            self.assertTrue(write.call_args.args[1].startswith('New summary'))
        print(None)

    def test_rejections_preserve_summary(self):
        """Reject blank and unknown targets without changing the public record.

        Parameters: self - the test case.
        Returns: None.
        """
        print(f'self={object.__repr__(self)}')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sessions.record_session(kind='codex', project_path='/tmp/demo', project_name='demo', summary='Original', tmux_name='acc-test', session_id='test', root=root)
            for target, text in [('test', ''), ('test', '\n\t'), ('missing', 'New')]:
                with self.assertRaises(ValueError):
                    rename.rename_summary(target, text, root=root)
                self.assertEqual(sessions.get_session('test', root=root)['summary'], 'Original')
        print(None)

    def test_taskbar_rename_subprocess(self):
        """Save one taskbar title through the public ACC sessions rename command.

        Parameters: self - the test case.
        Returns: None.
        """
        print(f'self={object.__repr__(self)}')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            env = {**os.environ, 'ACC_TRACKER_STATE_DIR': directory,
                   'ACC_USE_EXTERNAL_KITTY_DESCRIPTION': '0'}
            tracker = Path(rename.__file__).with_name('codex-agent-tracker')
            base = [sys.executable, str(tracker), 'sessions', 'rename']
            command = [*base, '--']
            for session_id in ('hovered', 'other'):
                sessions.record_session(kind='codex', project_path=directory, project_name='demo',
                                        summary='Same title', tmux_name=f'acc-{session_id}-rename-test',
                                        session_id=session_id, root=root)
            rename_result = subprocess.run([*command, 'hovered', '-  Renamed café'],
                           env=env, capture_output=True, text=True, check=True)
            self.assertIn('category=', rename_result.stdout)
            self.assertIn('category_source=', rename_result.stdout)
            category_result = subprocess.run([*base, '--category', 'bugfix', '--', 'hovered', 'Fix the crash'],
                           env=env, capture_output=True, text=True, check=True)
            self.assertIn('category=bugfix', category_result.stdout)
            self.assertIn('category_source=manual', category_result.stdout)
            self.assertEqual(sessions.get_session('hovered', root=root)['summary'], 'Fix the crash')
            bad = subprocess.run([*base, '--category', 'nonsense', '--', 'hovered', 'Nope'],
                           env=env, capture_output=True, text=True)
            self.assertNotEqual(bad.returncode, 0)
            self.assertIn('Unknown category', bad.stderr)
            self.assertEqual(sessions.get_session('hovered', root=root)['summary'], 'Fix the crash')
            self.assertEqual(sessions.get_session('other', root=root)['summary'], 'Same title')
            for args, message in [
                (['hovered'], 'required'),
                (['hovered', '   '], 'Summary cannot be blank'),
                (['unknown', 'New'], 'Unknown session'),
            ]:
                result = subprocess.run([*command, *args], env=env, capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0, args)
                self.assertIn(message, result.stderr)
                self.assertEqual(sessions.get_session('hovered', root=root)['summary'], 'Fix the crash')
        print(None)

    def test_inline_editor_accepts_text(self):
        """Collect typed text and commit it through the editor public interface.

        Parameters: self - the test case.
        Returns: None.
        """
        print(f'self={object.__repr__(self)}')
        editor = rename.SummaryEditor('test', 'Old')
        editor.key('BackSpace', '')
        editor.key('x', 'x')
        self.assertEqual(editor.value, 'Olx')
        self.assertEqual(editor.key('Return', ''), ('save', 'Olx'))
        print(None)

    def test_x11_grabs_are_window_scoped_and_editor_releases(self):
        """Keep F2 local to tracked windows and release the keyboard on close.

        Parameters: self - the test case.
        Returns: None.
        """
        print(f'self={object.__repr__(self)}')
        from summary_inline_x11 import InlineSummaryController
        lib, display, banner = MagicMock(), MagicMock(), MagicMock()
        lib.XPending.return_value = 0
        lib.XKeysymToKeycode.return_value = 68
        lib.XGrabKeyboard.return_value = 0
        controller = InlineSummaryController(display, lib, banner, MagicMock())
        host = SimpleNamespace(spec=SimpleNamespace(x11_id=42, note_id='acc-test'), last_frame=None)
        controller.poll({'acc-test': host})
        self.assertEqual({(call.args[2], call.args[3]) for call in lib.XGrabKey.call_args_list},
                         {(mask, 42) for mask in (0, 1, 2, 3, 16, 17, 18, 19)})
        with patch('summary_inline_x11.session_for_outline', return_value={'id': 'test', 'summary': 'Original'}):
            controller.begin(host)
        self.assertEqual(controller.editor.session_id, 'test')
        controller.finish()
        lib.XUngrabKeyboard.assert_called_once()
        banner.return_value.destroy.assert_called_once()
        self.assertIsNone(controller.editor)
        print(None)

    def test_f3_requests_review_for_the_tracked_frame(self):
        """Route plain F3 only for a matching ACC window.

        Parameters: self - the test case.
        Returns: None.
        """
        print(f'self={object.__repr__(self)}')
        import ctypes as C
        from summary_inline_x11 import Event, InlineSummaryController

        lib, display = MagicMock(), MagicMock()
        lib.XKeysymToKeycode.side_effect = [68, 69]
        host = SimpleNamespace(spec=SimpleNamespace(x11_id=42, note_id='acc-test'))
        controller = InlineSummaryController(display, lib, MagicMock(), MagicMock())
        events = [Event(), Event(), Event()]
        for event, window, state in zip(events, (99, 42, 42), (0, 1, 16)):
            event.key.type = 2
            event.key.window = window
            event.key.state = state
        pending = iter(events)
        lib.XPending.side_effect = [1, 1, 1, 0]
        lib.XNextEvent.side_effect = lambda _dpy, ptr: C.memmove(ptr, C.byref(next(pending)), C.sizeof(Event))
        with patch('summary_inline_x11.socket.socket', create=True) as sender:
            with patch('summary_inline_x11.decode_key', return_value=('F3', '')):
                controller.poll({'acc-test': host})
            sender.return_value.__enter__.return_value.sendto.assert_called_once()
            payload = sender.return_value.__enter__.return_value.sendto.call_args.args[0]
            self.assertEqual(payload, b'acc-test')
        grabbed = {(call.args[1], call.args[2], call.args[3]) for call in lib.XGrabKey.call_args_list}
        self.assertEqual({row for row in grabbed if row[0] == 69},
                         {(69, mask, 42) for mask in (0, 2, 16, 18)})
        print(None)

    def test_editor_stays_at_terminal_top_inside_frame(self):
        """Anchor inline editing just below the titlebar in the owning frame.

        Parameters: self - the test case.
        Returns: None.
        """
        print(f'self={object.__repr__(self)}')
        from summary_inline_x11 import InlineSummaryController
        lib, display, banner, spec = MagicMock(), MagicMock(), MagicMock(), MagicMock()
        lib.XGrabKeyboard.return_value = 0
        display.toplevel_ancestor.return_value = 99
        display.window_geometry.return_value = (100, 200, 600, 400)
        controller = InlineSummaryController(display, lib, banner, spec)
        host = SimpleNamespace(spec=SimpleNamespace(x11_id=42, note_id='acc-test', thickness=2), last_frame=(100, 200, 600, 400))
        with patch('summary_inline_x11.session_for_outline', return_value={'id': 'test', 'summary': 'Original'}):
            controller.begin(host)
        self.assertEqual(banner.call_args.kwargs['y_offset'], 32)
        controller.paint()
        banner.return_value.place.assert_called_with(100, 200, 600, 2, 99, (100, 200, 600, 400))
        controller.finish()
        print(None)

    def test_inline_event_loop_saves_or_cancels_without_leaking_keys(self):
        """Keep typed input inside the editor and release it on Enter or Esc.

        Parameters: self - the test case.
        Returns: None.
        """
        print(f'self={object.__repr__(self)}')
        import ctypes as C
        from summary_inline_x11 import InlineSummaryController, Event
        cases = [
            (0, [('Left', ''), ('Left', ''), ('Right', ''), ('x', 'x')], 'Return', 'Originaxl'),
            (19, [('a', 'a'), ('b', 'b'), ('c', 'c')], 'Return', 'abc'),
            (1, [], 'Return', 'Original'),
            (0, [('x', 'x')], 'Escape', 'Original'),
        ]
        for state, edits, exit_key, expected in cases:
            with self.subTest(state=state, exit_key=exit_key), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                sessions.record_session(kind='codex', project_path='/tmp/demo', project_name='demo', summary='Original', tmux_name='acc-test', session_id='test', root=root)
                lib, display, banner = MagicMock(), MagicMock(), MagicMock()
                lib.XGrabKeyboard.return_value = 0
                keys = [('F2', ''), *edits, (exit_key, '')]
                lib.XPending.side_effect = [1] * len(keys) + [0]
                source = Event()
                source.key.type = 2
                source.key.window = 42
                source.key.state = state
                lib.XNextEvent.side_effect = lambda dpy, pointer: C.memmove(pointer, C.byref(source), C.sizeof(source))
                controller = InlineSummaryController(display, lib, banner, MagicMock())
                host = SimpleNamespace(spec=SimpleNamespace(x11_id=42, note_id='acc-test'), last_frame=None)
                with patch('summary_inline_x11.session_for_outline', return_value={'id': 'test', 'summary': 'Original'}), patch('summary_inline_x11.decode_key', side_effect=keys), patch('summary_inline_x11.rename_summary', side_effect=lambda session_id, text, category=None: rename.rename_summary(session_id, text, category=category, root=root)), patch('summary_rename.apply_session_window_title'):
                    controller.poll({'acc-test': host})
                self.assertEqual(sessions.get_session('test', root=root)['summary'], expected)
                self.assertIsNone(controller.editor)
                lib.XUngrabKeyboard.assert_called_once()
                if exit_key == 'Return' and not ((state & 1) and not edits):
                    # A saved rename keeps the banner up briefly as the category notice.
                    banner.return_value.destroy.assert_not_called()
                    self.assertIsNotNone(controller.notice)
                else:
                    banner.return_value.destroy.assert_called_once()
        print(None)

    def test_inline_caret_navigation_and_escape_action(self):
        """Show a live caret and report cancellation without committing a draft.

        Parameters: self - the test case.
        Returns: None.
        """
        print(f'self={object.__repr__(self)}')
        editor = rename.SummaryEditor('test', 'ab')
        editor.key('Left', '')
        editor.key('x', 'x')
        self.assertEqual(editor.value, 'axb')
        self.assertIn('ax▏b', editor.render())
        self.assertEqual(editor.key('Escape', ''), ('cancel', 'axb'))
        print(None)

    def test_editor_word_jumps_with_ctrl_and_alt(self):
        """Jump over whole words with Ctrl/Alt+arrows like a console line editor.

        Parameters: self - the test case.
        Returns: None.
        """
        print(f'self={object.__repr__(self)}')
        editor = rename.SummaryEditor('test', 'alpha beta  gamma')
        self.assertEqual(editor.cursor, len('alpha beta  gamma'))
        editor.key('Ctrl+Left', '')
        self.assertEqual(editor.cursor, len('alpha beta  '))
        editor.key('Ctrl+Left', '')
        self.assertEqual(editor.cursor, len('alpha '))
        editor.key('Alt+b', '')
        self.assertEqual(editor.cursor, 0)
        editor.key('Ctrl+Right', '')
        self.assertEqual(editor.cursor, len('alpha '))
        editor.key('Alt+f', '')
        self.assertEqual(editor.cursor, len('alpha beta  '))
        print(None)

    def test_editor_shift_selection_paints_over_with_typing(self):
        """Select with Shift+hotkeys and paint over the selection by typing.

        Parameters: self - the test case.
        Returns: None.
        """
        print(f'self={object.__repr__(self)}')
        editor = rename.SummaryEditor('test', 'hello world')
        editor.key('Home', '')
        editor.key('Shift+Ctrl+Right', '')
        self.assertEqual(editor.render(), '▌hello ▐▏world')
        editor.key('z', 'z')
        self.assertEqual(editor.value, 'zworld')
        self.assertEqual(editor.cursor, 1)
        editor.key('Shift+End', '')
        self.assertEqual(editor.render(), 'z▌world▐▏')
        editor.key('BackSpace', '')
        self.assertEqual(editor.value, 'z')
        self.assertEqual(editor.cursor, 1)
        editor.key('Shift+Home', '')
        editor.key('Delete', '')
        self.assertEqual(editor.value, '')
        editor.key('o', 'o')
        editor.key('k', 'k')
        self.assertEqual(editor.value, 'ok')
        print(None)

    def test_editor_selection_deleted_by_delete_and_word_kill(self):
        """Delete an active selection and kill words with console hotkeys.

        Parameters: self - the test case.
        Returns: None.
        """
        print(f'self={object.__repr__(self)}')
        editor = rename.SummaryEditor('test', 'abc def')
        editor.key('Home', '')
        for _ in range(3):
            editor.key('Shift+Right', '')
        editor.key('Delete', '')
        self.assertEqual(editor.value, ' def')
        self.assertEqual(editor.cursor, 0)
        editor.key('End', '')
        editor.key('Ctrl+w', '')
        self.assertEqual(editor.value, ' ')
        editor.key('Ctrl+u', '')
        self.assertEqual(editor.value, '')
        second = rename.SummaryEditor('test', 'abc def')
        second.key('Home', '')
        second.key('Ctrl+Right', '')
        second.key('Ctrl+k', '')
        self.assertEqual(second.value, 'abc ')
        print(None)

    def test_editor_ctrl_u_kills_to_start(self):
        """Keep the readline Ctrl+u kill-to-start behavior without a selection.

        Parameters: self - the test case.
        Returns: None.
        """
        print(f'self={object.__repr__(self)}')
        editor = rename.SummaryEditor('test', 'abc')
        editor.key('Left', '')
        editor.key('Ctrl+u', '')
        self.assertEqual(editor.value, 'c')
        self.assertEqual(editor.cursor, 0)
        print(None)

    def test_decode_key_reports_modifier_prefixes(self):
        """Decode Ctrl/Alt/Shift modifier prefixes for editor key routing.

        Parameters: self - the test case.
        Returns: None.
        """
        print(f'self={object.__repr__(self)}')
        self.assertEqual(_decode_key_press(0, b'Left', 0xFF51, b''), ('Left', ''))
        self.assertEqual(_decode_key_press(4, b'Left', 0xFF51, b''), ('Ctrl+left', ''))
        self.assertEqual(_decode_key_press(5, b'Left', 0xFF51, b''), ('Ctrl+Shift+left', ''))
        self.assertEqual(_decode_key_press(1, b'Left', 0xFF51, b''), ('Shift+left', ''))
        self.assertEqual(_decode_key_press(1, b'A', 0x41, b'A'), ('A', 'A'))
        self.assertEqual(_decode_key_press(8, b'b', 0x62, b'b'), ('Alt+b', 'b'))
        print(None)

    def test_inline_editor_console_keys_drive_rename(self):
        """Drive word jump and shift paint-over through the X11 event loop.

        Parameters: self - the test case.
        Returns: None.
        """
        print(f'self={object.__repr__(self)}')
        import ctypes as C
        from summary_inline_x11 import InlineSummaryController, Event
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sessions.record_session(kind='codex', project_path='/tmp/demo', project_name='demo', summary='alpha beta', tmux_name='acc-test', session_id='test', root=root)
            lib, display, banner = MagicMock(), MagicMock(), MagicMock()
            lib.XGrabKeyboard.return_value = 0
            keys = [('F2', ''), ('Ctrl+Left', ''), ('Shift+Ctrl+Right', ''), ('z', 'z'), ('Return', '')]
            lib.XPending.side_effect = [1] * len(keys) + [0]
            source = Event()
            source.key.type = 2
            source.key.window = 42
            source.key.state = 0
            lib.XNextEvent.side_effect = lambda dpy, pointer: C.memmove(pointer, C.byref(source), C.sizeof(source))
            controller = InlineSummaryController(display, lib, banner, MagicMock())
            host = SimpleNamespace(spec=SimpleNamespace(x11_id=42, note_id='acc-test'), last_frame=None)
            with patch('summary_inline_x11.session_for_outline', return_value={'id': 'test', 'summary': 'alpha beta'}), patch('summary_inline_x11.decode_key', side_effect=keys), patch('summary_inline_x11.rename_summary', side_effect=lambda session_id, text, category=None: rename.rename_summary(session_id, text, category=category, root=root)), patch('summary_rename.apply_session_window_title'):
                controller.poll({'acc-test': host})
            self.assertEqual(sessions.get_session('test', root=root)['summary'], 'alpha z')
            self.assertIsNone(controller.editor)
        print(None)

    def test_editor_ctrl_shift_arrows_select_whole_words(self):
        """Select word by word with Ctrl+Shift+Left/Right and paint over it.

        Parameters: self - the test case.
        Returns: None.
        """
        print(f'self={object.__repr__(self)}')
        editor = rename.SummaryEditor('test', 'alpha beta gamma')
        editor.key('Ctrl+Shift+Left', '')
        self.assertEqual(editor.cursor, 11)
        self.assertEqual(editor.render(), 'alpha beta ▏▌gamma▐')
        editor.key('Ctrl+Shift+Left', '')
        self.assertEqual(editor.cursor, 6)
        self.assertEqual(editor.render(), 'alpha ▏▌beta gamma▐')
        editor.key('Ctrl+Shift+Left', '')
        self.assertEqual(editor.cursor, 0)
        self.assertEqual(editor.render(), '▏▌alpha beta gamma▐')
        editor.key('Ctrl+Shift+Right', '')
        self.assertEqual(editor.cursor, 6)
        self.assertEqual(editor.render(), 'alpha ▏▌beta gamma▐')
        editor.key('Ctrl+Shift+Right', '')
        self.assertEqual(editor.cursor, 11)
        self.assertEqual(editor.render(), 'alpha beta ▏▌gamma▐')
        editor.key('z', 'z')
        self.assertEqual(editor.value, 'alpha beta z')
        self.assertEqual(editor.cursor, 12)
        print(None)

    def test_editor_ctrl_shift_home_end_a_e_select_to_bounds(self):
        """Select to line start/end with Ctrl+Shift+Home/End/a/e and delete it.

        Parameters: self - the test case.
        Returns: None.
        """
        print(f'self={object.__repr__(self)}')
        editor = rename.SummaryEditor('test', 'alpha beta')
        editor.key('Ctrl+Shift+Home', '')
        self.assertEqual(editor.cursor, 0)
        self.assertEqual(editor.render(), '▏▌alpha beta▐')
        editor.key('Ctrl+Shift+End', '')
        self.assertEqual(editor.cursor, 10)
        self.assertEqual(editor.render(), 'alpha beta▏')
        editor.key('Ctrl+Shift+a', '')
        self.assertEqual(editor.cursor, 0)
        self.assertEqual(editor.render(), '▏▌alpha beta▐')
        editor.key('Ctrl+Shift+e', '')
        self.assertEqual(editor.cursor, 10)
        self.assertIsNone(editor.selection())
        second = rename.SummaryEditor('test', 'abc def')
        second.key('Ctrl+Shift+Home', '')
        second.key('BackSpace', '')
        self.assertEqual(second.value, '')
        third = rename.SummaryEditor('test', 'abc def')
        third.key('Ctrl+Shift+a', '')
        self.assertEqual(third.render(), '▏▌abc def▐')
        third.key('Delete', '')
        self.assertEqual(third.value, '')
        print(None)

    def test_decode_key_ctrl_shift_prefixes_for_all_navigation_keys(self):
        """Decode Ctrl+Shift prefixes on arrows, Home and End alike.

        Parameters: self - the test case.
        Returns: None.
        """
        print(f'self={object.__repr__(self)}')
        self.assertEqual(_decode_key_press(5, b'Left', 0xFF51, b''), ('Ctrl+Shift+left', ''))
        self.assertEqual(_decode_key_press(5, b'Right', 0xFF53, b''), ('Ctrl+Shift+right', ''))
        self.assertEqual(_decode_key_press(5, b'Home', 0xFF50, b''), ('Ctrl+Shift+home', ''))
        self.assertEqual(_decode_key_press(5, b'End', 0xFF57, b''), ('Ctrl+Shift+end', ''))
        print(None)

    def test_inline_editor_ctrl_shift_word_select_drives_rename(self):
        """Select a word with Ctrl+Shift+Left through the X11 loop and retype it.

        Parameters: self - the test case.
        Returns: None.
        """
        print(f'self={object.__repr__(self)}')
        import ctypes as C
        from summary_inline_x11 import InlineSummaryController, Event
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sessions.record_session(kind='codex', project_path='/tmp/demo', project_name='demo', summary='alpha beta', tmux_name='acc-test', session_id='test', root=root)
            lib, display, banner = MagicMock(), MagicMock(), MagicMock()
            lib.XGrabKeyboard.return_value = 0
            keys = [('F2', ''), ('Ctrl+Shift+Left', ''), ('z', 'z'), ('Return', '')]
            lib.XPending.side_effect = [1] * len(keys) + [0]
            source = Event()
            source.key.type = 2
            source.key.window = 42
            source.key.state = 0
            lib.XNextEvent.side_effect = lambda dpy, pointer: C.memmove(pointer, C.byref(source), C.sizeof(source))
            controller = InlineSummaryController(display, lib, banner, MagicMock())
            host = SimpleNamespace(spec=SimpleNamespace(x11_id=42, note_id='acc-test'), last_frame=None)
            with patch('summary_inline_x11.session_for_outline', return_value={'id': 'test', 'summary': 'alpha beta'}), patch('summary_inline_x11.decode_key', side_effect=keys), patch('summary_inline_x11.rename_summary', side_effect=lambda session_id, text, category=None: rename.rename_summary(session_id, text, category=category, root=root)), patch('summary_rename.apply_session_window_title'):
                controller.poll({'acc-test': host})
            self.assertEqual(sessions.get_session('test', root=root)['summary'], 'alpha z')
            self.assertIsNone(controller.editor)
        print(None)

if __name__ == '__main__':
    unittest.main()


def test_age_box_click_routes_to_review_only_when_clickable():
    """Route a left click on the top-right age box to review only when clickable.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    import ctypes as C
    from summary_inline_x11 import Event, InlineSummaryController

    lib, display = MagicMock(), MagicMock()
    source = Event()
    source.button.type = 4
    source.button.window = 88
    source.button.button = 1
    lib.XPending.side_effect = [1, 0, 1, 0]
    lib.XNextEvent.side_effect = lambda _dpy, ptr: C.memmove(ptr, C.byref(source), C.sizeof(source))
    controller = InlineSummaryController(display, lib, MagicMock(), MagicMock())
    clickable_frame = SimpleNamespace(
        spec=SimpleNamespace(x11_id=42, note_id="acc-review"),
        workflow=SimpleNamespace(win=77),
        age=SimpleNamespace(win=88, clickable=True),
    )
    plain_frame = SimpleNamespace(
        spec=SimpleNamespace(x11_id=42, note_id="acc-review"),
        workflow=SimpleNamespace(win=77),
        age=SimpleNamespace(win=88, clickable=False),
    )
    with patch("summary_inline_x11.request_session_review") as review:
        controller.poll({"acc-review": clickable_frame})
        review.assert_called_once_with("acc-review")
        review.reset_mock()
        controller.poll({"acc-review": plain_frame})
        review.assert_not_called()
    print(None)
