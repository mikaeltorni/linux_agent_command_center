"""Minimal tkinter stand-in for test interpreters without python3-tk.

tests/conftest.py appends this directory to the end of sys.path, so an
installed tkinter always takes precedence.
"""
import sys

READABLE = 2


class TclError(Exception):
    """Stand-in for the Tcl error type."""


class Canvas:
    """Canvas type that tests replace with their own fakes."""


class Toplevel:
    """Toplevel type that tests replace with their own fakes."""


class PhotoImage:
    """PhotoImage type that tests replace with their own fakes."""


class Tk:
    """Root window type; opening one for real needs the real toolkit."""

    def __init__(self, *args, **kwargs):
        """Skip the running test, because no real window can be opened.

        Parameters: self - root window; args - ignored; kwargs - ignored.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} args={args} kwargs={kwargs}", file=sys.stderr)
        import pytest
        pytest.skip("real tkinter is not installed (python3-tk)")
