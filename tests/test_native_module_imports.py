"""Check that no script imports a module that a native program replaced."""

import ast
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def test_session_worktree_imports_exist():
    """Imports inside functions fail only when used, so check all of them.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none", file=sys.stderr)
    missing = [
        f"{path.name}:{node.lineno} {node.module}"
        for path in sorted(SCRIPTS.glob("*.py"))
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.ImportFrom)
        and (node.module or "").startswith("session_worktree")
        and not (SCRIPTS / f"{node.module}.py").is_file()
    ]
    assert missing == []
    print(None, file=sys.stderr)
