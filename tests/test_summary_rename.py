"""Public regression checks for focused summary editing."""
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
        self.assertEqual([call.args[3] for call in lib.XGrabKey.call_args_list], [42] * 4)
        with patch('summary_inline_x11.session_for_outline', return_value={'id': 'test', 'summary': 'Original'}):
            controller.begin(host)
        self.assertEqual(controller.editor.session_id, 'test')
        controller.finish()
        lib.XUngrabKeyboard.assert_called_once()
        banner.return_value.destroy.assert_called_once()
        self.assertIsNone(controller.editor)
        print(None)

    def test_cli_editor_opens_blank(self):
        """Open a replacement draft without copying the generated summary.

        Parameters: self - the test case.
        Returns: None.
        """
        print(f'self={object.__repr__(self)}')
        from summary_inline_x11 import InlineSummaryController
        lib, display = MagicMock(), MagicMock()
        lib.XGrabKeyboard.return_value = 0
        controller = InlineSummaryController(display, lib, MagicMock(), MagicMock())
        host = SimpleNamespace(spec=SimpleNamespace(x11_id=42, note_id='acc-test'), last_frame=None)
        with patch('summary_inline_x11.session_for_outline', return_value={'id': 'test', 'summary': 'Original'}):
            controller.begin(host)
        self.assertEqual(controller.editor.value, '')
        controller.editor.key('a', 'a')
        self.assertEqual(controller.editor.key('Return', ''), ('save', 'a'))
        controller.finish()
        print(None)

if __name__ == '__main__':
    unittest.main()
