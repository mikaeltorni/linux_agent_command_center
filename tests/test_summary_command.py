"""Public parser and help checks for sessions rename."""
import importlib.util
from importlib.machinery import SourceFileLoader
from pathlib import Path
from unittest.mock import patch
import pytest


def load_dispatcher():
    """Load the shared ACC command dispatcher.

    Parameters: none.
    Returns: the dispatcher module.
    """
    print('parameters=none')
    loader = SourceFileLoader('summary_dispatcher', str(Path(__file__).resolve().parents[1] / 'scripts/codex-agent-tracker'))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    print(module)
    return module


def test_rename_parser_and_dispatch():
    """Route a quoted multiword summary through the shared dispatcher.

    Parameters: none.
    Returns: None.
    """
    print('parameters=none')
    module = load_dispatcher()
    args = module._build_parser().parse_args(['sessions', 'rename', 'session-one', 'New summary'])
    with patch('summary_rename.rename_summary', return_value={'id': 'session-one', 'summary': 'New summary', 'tmux_name': 'acc-one', 'category': 'feature', 'category_source': 'ai'}) as rename:
        assert args.func(args) == 0
    rename.assert_called_once_with('session-one', 'New summary', category=None)
    print(None)


def test_rename_category_flag_and_stdout(capsys):
    """Forward --category and print the resolved category for the UIs.

    Parameters: capsys - pytest stdout capture.
    Returns: None.
    """
    print('parameters=none')
    module = load_dispatcher()
    args = module._build_parser().parse_args(
        ['sessions', 'rename', '--category', 'bugfix', '--', 'session-one', 'Fix crash'])
    assert args.category == 'bugfix'
    with patch('summary_rename.rename_summary', return_value={'id': 'session-one', 'summary': 'Fix crash', 'tmux_name': 'acc-one', 'category': 'bugfix', 'category_source': 'manual'}) as rename:
        assert args.func(args) == 0
    rename.assert_called_once_with('session-one', 'Fix crash', category='bugfix')
    out = capsys.readouterr().out
    assert 'category=bugfix' in out
    assert 'category_source=manual' in out
    print(None)


@pytest.mark.parametrize('operands', [[], ['session-one'], ['session-one', 'New', 'extra']])
def test_rename_operand_shape(operands):
    """Reject missing or extra rename operands before any mutation.

    Parameters: operands - invalid rename operand list.
    Returns: None.
    """
    print(f'operands={operands}')
    module = load_dispatcher()
    with pytest.raises(SystemExit) as failure:
        module._build_parser().parse_args(['sessions', 'rename', *operands])
    assert failure.value.code == 2
    print(None)


def test_rename_help_has_form_and_example():
    """Expose the accepted rename form in sessions help.

    Parameters: none.
    Returns: None.
    """
    print('parameters=none')
    module = load_dispatcher()
    from acc_help import render_reference
    help_text = render_reference(module._build_parser(), module.AGENT_TYPES, topic='sessions')
    assert 'rename' in help_text
    assert 'New summary' in help_text
    assert '--category' in help_text
    assert 'bugfix' in help_text
    assert 'performance' in help_text
    print(None)
