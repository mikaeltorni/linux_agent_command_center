"""Public checks for task-category picking during a CLI window rename."""
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import tracker_sessions as sessions
import summary_rename as rename
import task_category as categories


class TaskCategoryTests(unittest.TestCase):

    def test_parse_classification_reply_variants(self):
        """Accept bare, piped and free-text AI replies with known categories.

        Parameters: self - the test case.
        Returns: None.
        """
        print(f'self={object.__repr__(self)}')
        self.assertEqual(categories.parse_classification_reply('bugfix|crash on startup'), 'bugfix')
        self.assertEqual(categories.parse_classification_reply('docs'), 'docs')
        self.assertEqual(categories.parse_classification_reply('The answer is: test\nbecause'), 'test')
        self.assertEqual(categories.parse_classification_reply('I cannot classify'), '')
        self.assertEqual(categories.parse_classification_reply(''), '')
        print(None)

    def test_local_fallback_heuristic(self):
        """Classify titles offline by whole-word keywords, defaulting to other.

        Parameters: self - the test case.
        Returns: None.
        """
        print(f'self={object.__repr__(self)}')
        self.assertEqual(categories.classify_category_locally('Fix crash on startup'), 'bugfix')
        self.assertEqual(categories.classify_category_locally('Fix crash on startup?'), 'bugfix')
        self.assertEqual(categories.classify_category_locally('Can you fix the crash?'), 'bugfix')
        self.assertEqual(categories.classify_category_locally('Update README docs'), 'docs')
        self.assertEqual(categories.classify_category_locally('Update README docs?'), 'docs')
        self.assertEqual(categories.classify_category_locally('What does this do?'), 'query')
        self.assertEqual(categories.classify_category_locally('Add login button'), 'other')
        self.assertEqual(categories.classify_category_locally('Speed up the dashboard render'), 'performance')
        self.assertEqual(categories.classify_category_locally('Reduce query latency'), 'performance')
        # "prefix" must not count as the keyword "fix".
        self.assertEqual(categories.classify_category_locally('Refactor the prefix logic'), 'refactor')
        print(None)

    def test_title_category_matches_only_whole_category_words(self):
        """Detect a category explicitly named in the new title.

        Parameters: self - the test case.
        Returns: None.
        """
        print(f'self={object.__repr__(self)}')
        self.assertEqual(categories.title_category('largest bugfix ever'), 'bugfix')
        self.assertEqual(categories.title_category('docs for the API'), 'docs')
        self.assertEqual(categories.title_category('performance tuning for search'), 'performance')
        self.assertEqual(categories.title_category('Add login button'), '')
        self.assertEqual(categories.title_category('Fix the prefix'), '')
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
            helper = Path(directory) / 'fake-kitty'
            helper.write_text('#!/bin/sh\ncat >/dev/null\nprintf \'{"status":"ok","text":"refactor|tidy the parser"}\'\n')
            helper.chmod(helper.stat().st_mode | stat.S_IXUSR)
            with patch('summary_rename.apply_session_window_title'), \
                    patch('task_category._description_executable', return_value=str(helper)), \
                    patch('task_category.session_context_prompts', return_value=['earlier prompt one']):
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
                    patch('task_category.classify_category_with_ai', return_value='feature') as ai:
                result = rename.rename_summary('title', 'largest bugfix ever', root=root)
            self.assertEqual(result['category'], 'bugfix')
            self.assertEqual(result['category_source'], 'title')
            ai.assert_not_called()
            self.assertEqual(sessions.read_task_category(root, '/tmp/demo', feature_key), 'bugfix')
        print(None)

    def test_ai_request_carries_custom_prompt_and_context(self):
        """Send the category list and session prompts to the generate-json helper.

        Parameters: self - the test case.
        Returns: None.
        """
        print(f'self={object.__repr__(self)}')
        with tempfile.TemporaryDirectory() as directory:
            helper = Path(directory) / 'capture-kitty'
            capture = Path(directory) / 'request.json'
            helper.write_text(
                '#!/bin/sh\n'
                f'cat > {capture}\n'
                'printf \'{"status":"ok","text":"docs"}\'\n')
            helper.chmod(helper.stat().st_mode | stat.S_IXUSR)
            with patch('task_category._description_executable', return_value=str(helper)):
                category = categories.classify_category_with_ai(
                    'Document the rename flow', ['first prompt', 'fix earlier thing'])
            self.assertEqual(category, 'docs')
            request = json.loads(capture.read_text(encoding='utf-8'))
            self.assertIn('feature', request['system_prompt'])
            self.assertIn('other', request['system_prompt'])
            self.assertIn('performance', request['system_prompt'])
            self.assertIn('question mark', request['system_prompt'].lower())
            self.assertIn('Document the rename flow', request['user_prompt'])
            self.assertIn('first prompt', request['user_prompt'])
            self.assertIn('fix earlier thing', request['user_prompt'])
        print(None)


if __name__ == '__main__':
    unittest.main()
