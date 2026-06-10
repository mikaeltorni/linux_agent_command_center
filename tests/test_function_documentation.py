"""Enforce function-level documentation across Python production and test code."""

from __future__ import annotations

import ast
import re
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parents[1]
PYTHON_GLOBS = (
    "configs/**/*.py",
    "scripts/*.py",
    "tests/*.py",
)
PYTHON_EXECUTABLES = (
    ROOT_DIR / "scripts" / "codex-agent-tracker",
)
SHELL_GLOBS = (
    "lib/*.sh",
    "scripts/*.sh",
    "utilities/*.sh",
)
SHELL_EXECUTABLES = (
    ROOT_DIR / "install.sh",
    ROOT_DIR / "scripts" / "agent-command-center",
)
SHELL_FUNCTION = re.compile(
    r"^\s*(?:function\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*\(\)\s*\{"
)


def python_sources() -> list[Path]:
    """Return every Python source file maintained by this repository."""
    sources = {
        path
        for pattern in PYTHON_GLOBS
        for path in ROOT_DIR.glob(pattern)
        if path.is_file()
    }
    sources.update(path for path in PYTHON_EXECUTABLES if path.is_file())
    return sorted(sources)


def undocumented_functions(path: Path) -> list[str]:
    """Return qualified function locations that do not have docstrings."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    return [
        f"{path.relative_to(ROOT_DIR)}:{node.lineno}:{node.name}"
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and ast.get_docstring(node) is None
    ]


def shell_sources() -> list[Path]:
    """Return every shell source file maintained by this repository."""
    sources = {
        path
        for pattern in SHELL_GLOBS
        for path in ROOT_DIR.glob(pattern)
        if path.is_file()
    }
    sources.update(path for path in SHELL_EXECUTABLES if path.is_file())
    return sorted(sources)


def undocumented_shell_functions(path: Path) -> list[str]:
    """Return shell functions without an immediately preceding comment."""
    missing: list[str] = []
    previous_nonblank = ""
    for line_number, line in enumerate(
        path.read_text(encoding="utf-8").splitlines(),
        start=1,
    ):
        match = SHELL_FUNCTION.match(line)
        if match and not previous_nonblank.lstrip().startswith("#"):
            missing.append(
                f"{path.relative_to(ROOT_DIR)}:{line_number}:{match.group(1)}"
            )
        if line.strip():
            previous_nonblank = line
    return missing


def test_every_python_function_has_a_docstring():
    """Every Python function should explain its responsibility."""
    missing = [
        location
        for path in python_sources()
        for location in undocumented_functions(path)
    ]

    assert missing == [], "Missing function docstrings:\n" + "\n".join(missing)


def test_every_shell_function_has_a_comment():
    """Every shell function should have a responsibility comment."""
    missing = [
        location
        for path in shell_sources()
        for location in undocumented_shell_functions(path)
    ]

    assert missing == [], "Missing shell function comments:\n" + "\n".join(missing)
