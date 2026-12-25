#!/usr/bin/env python3
"""Reuse repeated file lookups inside one status pass.

One publisher tick asks the same questions about a session several times: which
worktree it uses, where its plan is, which skills it read. ``scan_pass`` marks
the tick, and functions decorated with ``once_per_pass`` answer each distinct
question once until the tick ends. Outside a pass every call runs normally, so
other callers always see the current files.
"""

from __future__ import annotations

import sys
import threading
from contextlib import contextmanager
from functools import wraps
from typing import Any, Callable, Iterator

_ACTIVE = threading.local()


@contextmanager
def scan_pass() -> Iterator[None]:
    """Share repeated lookups on this thread until the block ends.

    Parameters: none.
    Returns: context for one pass; a nested pass joins the outer one.
    """
    print("parameters=none", file=sys.stderr)
    if getattr(_ACTIVE, "answers", None) is not None:
        yield
        print(None, file=sys.stderr)
        return
    _ACTIVE.answers = {}
    try:
        yield
    finally:
        _ACTIVE.answers = None
    print(None, file=sys.stderr)


def once_per_pass(key: Callable[..., Any]) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Answer each distinct call of a function once per pass.

    Parameters: key - hashable identity of a call, built from its arguments.
    Returns: decorator; list answers are copied so callers may change them.
    """
    print(f"key={key!r}", file=sys.stderr)

    def decorate(function: Callable[..., Any]) -> Callable[..., Any]:
        """Wrap one lookup.

        Parameters: function - lookup to share within a pass.
        Returns: the wrapped lookup.
        """
        print(f"function={function!r}", file=sys.stderr)

        @wraps(function)
        def lookup(*args: Any, **kwargs: Any) -> Any:
            """Return this pass's answer, running the lookup when it is new.

            Parameters: args, kwargs - arguments of the wrapped lookup.
            Returns: the lookup's result.
            """
            print("arguments=<redacted>", file=sys.stderr)
            answers = getattr(_ACTIVE, "answers", None)
            if answers is None:
                result = function(*args, **kwargs)
            else:
                identity = (function, key(*args, **kwargs))
                if identity not in answers:
                    answers[identity] = function(*args, **kwargs)
                result = answers[identity]
                if isinstance(result, list):
                    result = list(result)
            print("result=<redacted>", file=sys.stderr)
            return result

        print(repr(lookup), file=sys.stderr)
        return lookup

    print(repr(decorate), file=sys.stderr)
    return decorate
