"""Load a script's focused sibling modules into the script's own namespace.

Large ACC scripts keep their public names in one entry file while the code
lives in ``<name>_*.py`` files beside it. This module is the only owner of how
those files are found, compiled and executed.
"""

from __future__ import annotations

import os
from collections.abc import Iterable
from importlib.machinery import SourceFileLoader
from typing import Any

from acc_logging_utils import get_logger, log_call

logger = get_logger(__name__)


@log_call(logger)
def _sibling_directory(script: str) -> str:
    """Find the real directory holding a script's siblings.

    Parameters: script - the entry file's ``__file__``, possibly a symlink.
    Returns: the directory of the resolved script.
    """
    return os.path.dirname(os.path.realpath(script))


def load_siblings(namespace: dict[str, Any], names: Iterable[str]) -> None:
    """Execute sibling modules in order inside the calling script's namespace.

    ``SourceFileLoader`` reuses saved bytecode, so unchanged siblings are not
    compiled again on every command start.

    Parameters: namespace - the script's ``globals()``, including ``__file__``; names - sibling module names in load order.
    Returns: None.
    """
    names = tuple(names)
    # Log the names only: the namespace is the whole calling module.
    logger.debug("ENTER load_siblings(file=%r, names=%r)", namespace["__file__"], names)
    directory = _sibling_directory(namespace["__file__"])
    for name in names:
        path = os.path.join(directory, f"{name}.py")
        exec(SourceFileLoader(name, path).get_code(name), namespace)
    logger.debug("EXIT load_siblings -> None")
