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

class SummaryRenameTests(unittest.TestCase):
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
            env = {**os.environ, 'CODEX_AGENT_TRACKER_STATE_DIR': directory}
            tracker = Path(rename.__file__).with_name('codex-agent-tracker')
            command = [sys.executable, str(tracker), 'sessions', 'rename', '--']
            for session_id in ('hovered', 'other'):
                sessions.record_session(kind='codex', project_path=directory, project_name='demo',
                                        summary='Same title', tmux_name=f'acc-{session_id}-rename-test',
                                        session_id=session_id, root=root)
            subprocess.run([*command, 'hovered', '-  Renamed café'],
                           env=env, capture_output=True, text=True, check=True)
            self.assertEqual(sessions.get_session('hovered', root=root)['summary'], '- Renamed café')
            self.assertEqual(sessions.get_session('other', root=root)['summary'], 'Same title')
            for args, message in [
                (['hovered'], 'required'),
                (['hovered', '   '], 'Summary cannot be blank'),
                (['unknown', 'New'], 'Unknown session'),
            ]:
                result = subprocess.run([*command, *args], env=env, capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0, args)
                self.assertIn(message, result.stderr)
                self.assertEqual(sessions.get_session('hovered', root=root)['summary'], '- Renamed café')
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
                with patch('summary_inline_x11.session_for_outline', return_value={'id': 'test', 'summary': 'Original'}), patch('summary_inline_x11.decode_key', side_effect=keys), patch('summary_inline_x11.rename_summary', side_effect=lambda session_id, text: rename.rename_summary(session_id, text, root=root)), patch('summary_rename.apply_session_window_title'):
                    controller.poll({'acc-test': host})
                self.assertEqual(sessions.get_session('test', root=root)['summary'], expected)
                self.assertIsNone(controller.editor)
                lib.XUngrabKeyboard.assert_called_once()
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

if __name__ == '__main__':
    unittest.main()


def test_review_control_click_uses_its_own_frame():
    """Route a left click on REVIEW to the shared ACC review action.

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
    lib.XPending.side_effect = [1, 0]
    lib.XNextEvent.side_effect = lambda _dpy, ptr: C.memmove(ptr, C.byref(source), C.sizeof(source))
    controller = InlineSummaryController(display, lib, MagicMock(), MagicMock())
    frame = SimpleNamespace(spec=SimpleNamespace(x11_id=42, note_id="acc-review"),
                            workflow=SimpleNamespace(win=77),
                            review=SimpleNamespace(win=88, clickable=True))
    with patch("summary_inline_x11.request_session_review") as review:
        controller.poll({"acc-review": frame})
        review.assert_called_once_with("acc-review")
    print(None)
