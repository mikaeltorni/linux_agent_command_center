"""Public checks for task-category picking during a CLI window rename."""
import contextlib
import json
import logging
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import tracker_sessions as sessions
import summary_rename as rename
import acc_native
from agent_activity_age import TASK_COLORS


def ask(action: str, **fields):
    """Ask the native library about categories.

    Parameters: action - question; fields - its arguments.
    Returns: the answer.
    """
    print(f'action={action} fields={fields}')
    result = acc_native.call(logging.getLogger(__name__), 'task_category', action=action, **fields)
    print(result)
    return result


@contextlib.contextmanager
def fake_helper(script: str):
    """Put a made-up description helper first on PATH.

    Parameters: script - shell commands of the helper.
    Returns: a context that yields the folder of the helper.
    """
    print(f'script={script}')
    with tempfile.TemporaryDirectory() as directory:
        helper = Path(directory) / 'kitty-terminal-description'
        helper.write_text(f'#!/bin/sh\n{script}\n')
        helper.chmod(0o755)
        path = f'{directory}:{os.environ["PATH"]}'
        with patch.dict(os.environ, {'PATH': path, 'ACC_USE_EXTERNAL_KITTY_DESCRIPTION': '1'}):
            yield Path(directory)
    print(None)


class TaskCategoryTests(unittest.TestCase):
    def test_order_matches_palette_and_hotkeys_fit_alt_digits(self):
        """Pick the palette's first nine categories with Alt+1..9 and show them.

        Parameters: self - the test case.
        Returns: None.
        """
        print(f'self={object.__repr__(self)}')
        names = tuple(TASK_COLORS)
        self.assertEqual([ask('hotkey', digit=digit) for digit in range(11)], ['', *names[:9], ''])
        labels = [f'Alt+{index + 1} {name}' for index, name in enumerate(names[:9])]
        row = '  '.join([*labels, *names[9:]])
        self.assertEqual(ask('editor', selected='').splitlines()[0], row)
        self.assertEqual(ask('editor', selected='bugfix').splitlines()[0],
                         row.replace('Alt+2 bugfix', '[Alt+2 bugfix]'))
        print(None)

    def test_helper_reply_variants(self):
        """Accept bare, piped and free-text AI replies, and fall back on the rest.

        Parameters: self - the test case.
        Returns: None.
        """
        print(f'self={object.__repr__(self)}')
        cases = {
            'bugfix|crash on startup': ['bugfix', 'ai'],
            'docs': ['docs', 'ai'],
            '"Docs" | why': ['docs', 'ai'],
            '`Docs`': ['docs', 'ai'],
            'The answer is: test\nbecause': ['test', 'ai'],
            'I cannot classify': ['other', 'fallback'],
            '': ['other', 'fallback'],
        }
        for reply, expected in cases.items():
            body = json.dumps({'status': 'ok', 'text': reply})
            with self.subTest(reply=reply), fake_helper(f"cat >/dev/null\ncat <<'END'\n{body}\nEND"):
                self.assertEqual(ask('pick', name='Rework the menu', prompts=[]), expected)
        for script in ('exit 3', 'echo broken', 'echo \'{"status":"error","text":"docs"}\''):
            with self.subTest(script=script), fake_helper(script):
                self.assertEqual(ask('pick', name='Fix the menu', prompts=[]), ['bugfix', 'fallback'])
        print(None)

    def test_local_fallback_heuristic(self):
        """Classify titles offline by whole-word keywords, defaulting to other.

        Parameters: self - the test case.
        Returns: None.
        """
        print(f'self={object.__repr__(self)}')
        cases = {
            'Fix crash on startup': 'bugfix', 'Fix crash on startup?': 'bugfix',
            'Can you fix the crash?': 'bugfix', 'Update README docs': 'docs',
            'Update README docs?': 'docs', 'What does this do?': 'query',
            'Add login button': 'other', 'Speed up the dashboard render': 'performance',
            'Reduce query latency': 'performance',
            # "prefix" must not count as the keyword "fix".
            'Refactor the prefix logic': 'refactor',
        }
        with patch.dict(os.environ, {'ACC_USE_EXTERNAL_KITTY_DESCRIPTION': '0'}):
            for name, expected in cases.items():
                with self.subTest(name=name):
                    self.assertEqual(ask('pick', name=name, prompts=[]), [expected, 'fallback'])
        print(None)

    def test_title_category_matches_only_whole_category_words(self):
        """Detect a category explicitly named in the new title.

        Parameters: self - the test case.
        Returns: None.
        """
        print(f'self={object.__repr__(self)}')
        cases = {
            'largest bugfix ever': 'bugfix', 'docs for the API': 'docs',
            'performance tuning for search': 'performance', 'Add login button': '',
            'Fix the prefix': '', 'Show the latest sessions': '',
            'Test the DOCS': 'test',
        }
        for name, expected in cases.items():
            with self.subTest(name=name):
                self.assertEqual(ask('title', name=name), expected)
        print(None)

    def test_rename_with_manual_category_stores_it(self):
        """Store an explicit category beside the session label.

        Parameters: self - the test case.
        Returns: None.
        """
        print(f'self={object.__repr__(self)}')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            feature_key = 'feat-key-1'
            sessions.record_session(
                kind='codex', project_path='/tmp/demo', project_name='demo', summary='Original',
                tmux_name='acc-cat', session_id='cat', root=root,
                launch_env={'ACC_FEATURE_KEY': feature_key},
            )
            with patch('summary_rename.apply_session_window_title'):
                result = rename.rename_summary('cat', 'Fix the login crash', category='bugfix', root=root)
            self.assertEqual(result['category'], 'bugfix')
            self.assertEqual(result['category_source'], 'manual')
            self.assertEqual(
                sessions.read_task_category(root, '/tmp/demo', feature_key), 'bugfix')
            with patch('summary_rename.apply_session_window_title'):
                with self.assertRaises(ValueError):
                    rename.rename_summary('cat', 'Nope', category='nonsense', root=root)
            self.assertEqual(sessions.get_session('cat', root=root)['summary'], 'Fix the login crash')
        print(None)

    def test_rename_without_category_uses_ai_then_fallback(self):
        """Let the AI pick for ambiguous titles; fall back offline otherwise.

        Parameters: self - the test case.
        Returns: None.
        """
        print(f'self={object.__repr__(self)}')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            feature_key = 'feat-key-2'
            sessions.record_session(
                kind='codex', project_path='/tmp/demo', project_name='demo', summary='Original',
                tmux_name='acc-ai', session_id='ai', root=root,
                launch_env={'ACC_FEATURE_KEY': feature_key},
            )
            with patch('summary_rename.apply_session_window_title'), \
                    fake_helper('cat >/dev/null\nprintf \'{"status":"ok","text":"refactor|tidy the parser"}\''), \
                    patch('session_prompt_history.prompts_for_session', return_value=['earlier prompt one']):
                result = rename.rename_summary('ai', 'Tidy the parser internals', root=root)
            self.assertEqual(result['category'], 'refactor')
            self.assertEqual(result['category_source'], 'ai')
            self.assertEqual(sessions.read_task_category(root, '/tmp/demo', feature_key), 'refactor')
            with patch('summary_rename.apply_session_window_title'), \
                    patch.dict(os.environ, {'ACC_USE_EXTERNAL_KITTY_DESCRIPTION': '0'}):
                fallback = rename.rename_summary('ai', 'Rework the menu flow', root=root)
            self.assertEqual(fallback['category'], 'other')
            self.assertEqual(fallback['category_source'], 'fallback')
            self.assertEqual(sessions.read_task_category(root, '/tmp/demo', feature_key), 'other')
        print(None)

    def test_title_category_word_beats_the_ai(self):
        """A category named in the new title wins without calling the AI.

        Parameters: self - the test case.
        Returns: None.
        """
        print(f'self={object.__repr__(self)}')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            feature_key = 'feat-key-3'
            sessions.record_session(
                kind='codex', project_path='/tmp/demo', project_name='demo', summary='Original',
                tmux_name='acc-title', session_id='title', root=root,
                launch_env={'ACC_FEATURE_KEY': feature_key},
            )
            with patch('summary_rename.apply_session_window_title'), \
                    fake_helper('touch "$0.called"') as folder:
                result = rename.rename_summary('title', 'largest bugfix ever', root=root)
                self.assertFalse((folder / 'kitty-terminal-description.called').exists())
            self.assertEqual(result['category'], 'bugfix')
            self.assertEqual(result['category_source'], 'title')
            self.assertEqual(sessions.read_task_category(root, '/tmp/demo', feature_key), 'bugfix')
        print(None)

    def test_ai_request_carries_custom_prompt_and_context(self):
        """Send the category list and session prompts to the generate-json helper.

        Parameters: self - the test case.
        Returns: None.
        """
        print(f'self={object.__repr__(self)}')
        prompts = [f'prompt {index} ' + 'x' * 500 for index in range(8)]
        script = 'cat > "$0.json"\nprintf \'{"status":"ok","text":"docs"}\''
        with fake_helper(script) as folder:
            answer = ask('pick', name='Document the rename flow', prompts=prompts)
            self.assertEqual(answer, ['docs', 'ai'])
            request = json.loads((folder / 'kitty-terminal-description.json').read_text(encoding='utf-8'))
            blocks = [f'<prompt>\n{prompt[:400]}\n</prompt>' for prompt in prompts[-6:]]
            context = '\n'.join(blocks)
            self.assertIn(f'<session_context>\n{context}\n</session_context>', request['user_prompt'])
            self.assertIn('feature', request['system_prompt'])
            self.assertIn('other', request['system_prompt'])
            self.assertIn('performance', request['system_prompt'])
            self.assertIn('question mark', request['system_prompt'].lower())
            self.assertIn('Document the rename flow', request['user_prompt'])
        print(None)

    def test_editor_alt_digits_pick_and_clear_category(self):
        """Alt+1..9 sets the draft category; the same key again clears it.

        Parameters: self - the test case.
        Returns: None.
        """
        print(f'self={object.__repr__(self)}')
        editor = rename.SummaryEditor('test', 'ab')
        self.assertEqual(editor.category, '')
        self.assertEqual(editor.key('Alt+2', ''), ('category', 'ab'))
        self.assertEqual(editor.category, 'bugfix')
        self.assertEqual(editor.key('Alt+2', ''), ('category', 'ab'))
        self.assertEqual(editor.category, '')
        editor.key('Alt+9', '')
        self.assertEqual(editor.category, 'other')
        self.assertEqual(editor.key('Alt+0', ''), ('edit', 'ab'))
        self.assertEqual(editor.category, 'other')
        self.assertEqual(editor.key('x', 'x'), ('edit', 'abx'))
        self.assertEqual(editor.category, 'other')
        print(None)

    def test_inline_paint_shows_picker_and_hint_below_rename_line(self):
        """Render the Alt+number row and the AI hint under the rename line.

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
        host = MagicMock()
        host.spec.x11_id = 42
        host.spec.note_id = 'acc-test'
        host.spec.thickness = 2
        host.last_frame = (100, 200, 600, 400)
        with patch('summary_inline_x11.session_for_outline', return_value={'id': 'test', 'summary': 'Original'}):
            controller.begin(host)
        controller.editor.key('Alt+2', '')
        controller.paint()
        text = spec.call_args.args[0]
        lines = text.splitlines()
        self.assertTrue(lines[0].startswith('Rename: Original'))
        self.assertIn('Alt+1 feature', lines[1])
        self.assertIn('[Alt+2 bugfix]', lines[1])
        self.assertIn('AI picks the category', lines[2])
        controller.finish()
        print(None)

    def test_inline_save_shows_transient_category_notice(self):
        """Keep a top-left notice with the chosen category for a moment.

        Parameters: self - the test case.
        Returns: None.
        """
        print(f'self={object.__repr__(self)}')
        import ctypes as C
        from summary_inline_x11 import InlineSummaryController, Event
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sessions.record_session(kind='codex', project_path='/tmp/demo', project_name='demo',
                                    summary='Original', tmux_name='acc-note', session_id='note', root=root)
            lib, display, banner, spec = MagicMock(), MagicMock(), MagicMock(), MagicMock()
            lib.XGrabKeyboard.return_value = 0
            keys = [('F2', ''), ('Alt+2', ''), ('Return', '')]
            lib.XPending.side_effect = [1] * len(keys) + [0, 0]
            source = Event()
            source.key.type = 2
            source.key.window = 42
            source.key.state = 0
            lib.XNextEvent.side_effect = lambda dpy, pointer: C.memmove(pointer, C.byref(source), C.sizeof(source))
            controller = InlineSummaryController(display, lib, banner, spec)
            host = MagicMock()
            host.spec.x11_id = 42
            host.spec.note_id = 'note'
            host.spec.thickness = 2
            host.last_frame = (100, 200, 600, 400)
            display.toplevel_ancestor.return_value = 99
            display.window_geometry.return_value = (100, 200, 600, 400)
            with patch('summary_inline_x11.session_for_outline', return_value={'id': 'note', 'summary': 'Original'}), \
                    patch('summary_inline_x11.decode_key', side_effect=keys), \
                    patch('summary_inline_x11.rename_summary', side_effect=lambda session_id, text, category=None: rename.rename_summary(session_id, text, category=category, root=root)), \
                    patch('summary_rename.apply_session_window_title'), \
                    patch.dict(os.environ, {'ACC_USE_EXTERNAL_KITTY_DESCRIPTION': '0'}), \
                    patch('summary_inline_x11.time') as fake_time:
                fake_time.monotonic.return_value = 1000.0
                controller.poll({'note': host})
                # Saved with the Alt+2 pick: the banner stays up as a notice.
                self.assertIsNone(controller.editor)
                self.assertIsNotNone(controller.notice)
                self.assertIn('bugfix', controller.notice[0])
                self.assertIn('Alt+2', controller.notice[0])
                banner.return_value.destroy.assert_not_called()
                controller.paint()
                self.assertIn('Category: bugfix', spec.call_args.args[0])
                # After the notice deadline the banner is removed.
                fake_time.monotonic.return_value = 1000.0 + 3.0
                controller.poll({'note': host})
                banner.return_value.destroy.assert_called_once()
                self.assertIsNone(controller.notice)
            self.assertEqual(sessions.get_session('note', root=root)['summary'], 'Original')
        print(None)

    def test_notice_text_names_ai_source(self):
        """Distinguish manual picks from AI picks in the notice line.

        Parameters: self - the test case.
        Returns: None.
        """
        print(f'self={object.__repr__(self)}')
        from summary_inline_x11 import category_notice_text, category_notice_rgb
        self.assertEqual(category_notice_text('bugfix', 'manual', 'bugfix'),
                         'Category: bugfix (Alt+2)')
        self.assertEqual(category_notice_text('bugfix', 'title', ''),
                         'Category: bugfix (named in the new title)')
        ai_notice = category_notice_text('feature', 'ai', '')
        self.assertIn('Category: feature', ai_notice)
        self.assertIn('AI', ai_notice)
        self.assertEqual(category_notice_text('', 'fallback', ''), 'Category: none')
        self.assertEqual(category_notice_rgb('bugfix'), (0xF8, 0x71, 0x71))
        print(None)


if __name__ == '__main__':
    unittest.main()
