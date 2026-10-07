"""Public parser regressions for composed model and effort selectors."""

import importlib.util
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest


@pytest.fixture
def tracker():
    """Load a fresh dispatcher without launching a runtime.

    Parameters: none.
    Returns: an isolated dispatcher module.
    """
    print("parameters=none", file=sys.stderr)
    path = Path(__file__).resolve().parents[1] / "scripts" / "codex-agent-tracker"
    loader = SourceFileLoader("chained_selector_tracker", str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules[loader.name] = module
    loader.exec_module(module)
    print(module, file=sys.stderr)
    return module


@pytest.mark.parametrize("command,selector,model", [
    ("ca", "sol", "gpt-6.1-sol"), ("cx2", "sol", "gpt-6.1-sol"),
    ("cac", "sol", "gpt-6.1-sol"), ("oa", "sol", "gpt-6.1-sol"),
    ("na", "sol", "gpt-6.1-sol"), ("cca", "opus", "opus[1m]"),
    ("ccc", "haiku", "claude-haiku-4-5-20251001"),
    ("ga", "grok", "grok-4.7"), ("gr", "grok46", "grok-4.6"),
    ("gra", "grok45", "grok-4.5"), ("gac", "grok", "grok-4.7"),
])
@pytest.mark.parametrize("suffix,effort", [("h", "high"), ("m", "medium")])
@pytest.mark.parametrize("prefix", ["", "-"])
def test_combined_selectors(tracker, command, selector, model, suffix, effort, prefix):
    """Resolve model and effort while preserving a multiword prompt.

    Parameters: tracker - dispatcher; command - frontend; selector - model alias;
        model - expected id; suffix - effort alias; effort - expected tier; prefix - spelling.
    Returns: None.
    """
    print(f"tracker={tracker} command={command} selector={selector} model={model} suffix={suffix} effort={effort} prefix={prefix}", file=sys.stderr)
    args = tracker.parse_args([command, prefix + selector + suffix, "fix", "the", "bug"])
    assert args.model == model
    assert args.reasoning_effort == effort
    assert args.prompt == ["fix", "the", "bug"]
    print(None, file=sys.stderr)


def test_selector_boundaries(tracker):
    """Keep selectors in prompts and option values literal; retain separate flags.

    Parameters: tracker - isolated dispatcher.
    Returns: None.
    """
    print(f"tracker={tracker}", file=sys.stderr)
    assert tracker.parse_args(["ca", "explain", "solh", "-solm"]).prompt == ["explain", "solh", "-solm"]
    assert "solh" in tracker.parse_args(["ca", "--", "solh"]).prompt
    args = tracker.parse_args(["ca", "--model", "solh", "-h", "probe"])
    assert args.model == "solh"
    assert args.reasoning_effort == "high"
    args = tracker.parse_args(["ca", "-nn", "solm", "probe"])
    assert args.no_note and args.model == "gpt-6.1-sol" and args.reasoning_effort == "medium"
    args = tracker.parse_args(["ca", "-sol", "-h", "probe"])
    assert args.model == "gpt-6.1-sol" and args.reasoning_effort == "high"
    assert tracker.parse_args(["ca"]).prompt == []
    assert tracker.parse_args([]).command is None
    assert tracker.parse_args(["ca", "unknownh"]).prompt == ["unknownh"]
    print(None, file=sys.stderr)


@pytest.mark.parametrize("argv", [["unknown"], ["ca", "--model"],
    ["ca", "-unknownh"], ["ca", "-solh", "-m"], ["ca", "-m", "solh"]])
def test_parser_rejections(tracker, argv):
    """Reject malformed dispatch, missing values and conflicting effort selections.

    Parameters: tracker - isolated dispatcher; argv - invalid public arguments.
    Returns: None.
    """
    print(f"tracker={tracker} argv={argv}", file=sys.stderr)
    with pytest.raises(SystemExit) as error:
        tracker.parse_args(argv)
    assert error.value.code == 2
    print(None, file=sys.stderr)
