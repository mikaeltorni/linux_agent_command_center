"""Checks for compact token labels at the thousands boundary."""
import importlib.util
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))


def test_token_labels_use_whole_thousands(monkeypatch):
    """Check both token display formatters across their unit boundaries.

    Parameters: monkeypatch - isolate the optional GUI dependency.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    from types import SimpleNamespace
    monkeypatch.setitem(sys.modules, "tkinter", SimpleNamespace(Canvas=object, TclError=Exception, font=None))
    from acc_token_usage import format_compact_tokens
    spec = importlib.util.spec_from_file_location("acc_afk_indicator", SCRIPTS / "acc_afk_indicator.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for count, compact, activity in [(999, "999", "999"), (1500, "2k", "2K"), (123456, "123k", "123K"), (1000000, "1M", "1M"), (1200000000, "1.2B", "1.2B"), (2000000000, "2B", "2B"), (150000000, "150M", "150M"), (5500000, "5.5M", "5.5M")]:
        assert format_compact_tokens(count) == compact, count
        assert module.format_activity_tokens(count) == activity, count
    print(None)
