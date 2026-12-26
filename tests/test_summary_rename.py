"""Public regression checks for focused summary editing."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import tracker_sessions as sessions
import summary_rename as rename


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


if __name__ == '__main__':
    unittest.main()


