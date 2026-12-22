#!/usr/bin/env python3
"""Shared helpers, fixtures, and constants for the test_standalone_install test modules.

Split out of tests/test_standalone_install.py, which remains a thin facade re-exporting
these names alongside the per-area test modules.
"""

from __future__ import annotations
import ast
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent


def _sibling_checkout(name: str, marker: str) -> Path | None:
    """Find a real sibling checkout while skipping nested worktree group dirs."""
    override = os.environ.get(f"ACC_TEST_{name.upper()}_DIR")
    if override:
        candidate = Path(override)
        if (candidate / marker).is_file():
            return candidate
    for parent in ROOT_DIR.parents:
        candidate = parent / name
        if (candidate / marker).is_file():
            return candidate
    return None


def installed_tracker_modules(destination: Path | None = None) -> set[str]:
    """Run the shared module installer and list the files it deploys.

    Parameters: destination - existing target directory, or None for a temporary one.
    Returns: the installed file names.
    """
    print(f"destination={destination}")
    with tempfile.TemporaryDirectory() as temporary:
        target = destination or Path(temporary)
        script = (
            'set -euo pipefail\nrun_as_target() { "$@"; }\n'
            'source "$1/lib/install_tracker_modules.sh"\n'
            'install_tracker_modules "$1/scripts" "$2"\n'
        )
        subprocess.run(["bash", "-c", script, "bash", str(ROOT_DIR), str(target)], check=True, capture_output=True)
        names = {path.name for path in target.iterdir() if path.is_file()}
    print(names)
    return names


def _python_modules_installed_by_tracker_config(source: str) -> set[str]:
    """Return Python module names copied beside the installed tracker.

    Parameters: source - tracker installer text.
    Returns: imported or executable Python module names installed for the tracker.
    """
    print(f"source={source}")
    copied = set(
        re.findall(
            r'(?:install -D -m (?:0644|0755)|install_acc_entrypoint) '
            r'"\$scripts_source/([^"]+)\.py" "\$bin_dir/[^"]+\.py"',
            source,
        )
    )
    if 'install -D -m 0755 "$scripts_source/codex-agent-tracker"' in source:
        copied.add("codex-agent-tracker")
    if "install_tracker_modules " in source:
        copied.update(Path(name).stem for name in installed_tracker_modules())
    # Portable sessions come from their own shared installer.
    scripts = ROOT_DIR / "scripts"
    patterns = []
    if 'install_portable_sessions "$scripts_source"' in source:
        portable = (ROOT_DIR / "lib/install_portable_sessions.sh").read_text()
        patterns.extend(re.findall(r'"\$source"/(\w+_\*\.py)', portable))
    for pattern in patterns:
        copied.update(path.stem for path in scripts.glob(pattern))
    print(copied)
    return copied


def _local_imports(path: Path, local_modules: set[str]) -> set[str]:
    """Return project-local module imports used by ``path``."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    imports: set[str] = set()
    for node in ast.walk(tree):
        module = ""
        if isinstance(node, ast.Import):
            candidates = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            candidates = [node.module]
        else:
            continue
        for candidate in candidates:
            parts = candidate.split(".")
            module = parts[1] if parts[0] == "scripts" and len(parts) > 1 else parts[0]
            if module in local_modules:
                imports.add(module)
    return imports


def _extract_bash_function(source: str, name: str) -> str:
    """Return the text of a top-level bash function definition.

    Arguments:
        source: full script text.
        name: function name, defined as ``name() {`` at column 0.
    Returns:
        The function definition, including its closing brace.
    """
    start = source.index(f"{name}() {{")
    end = source.index("\n}\n", start) + len("\n}\n")
    return source[start:end]


# Drives the real shared component runtime with the dependency install stubbed,
# recording whether the core ran for a given selection.
_CORE_PROBE = r"""
set -euo pipefail
SCRIPT_DIR="$1"; MARKER="$2"; shift 2
log() { :; }
source "$ISC_FUNCTIONS_DIR/component_loader.sh"
isc_load_helpers
isc_activate_components
source "$SCRIPT_DIR/installer/components.sh"
install_codex_claude_setup_dependency() { echo dependency >> "$MARKER"; }
acc_postflight() { :; }
install_tracking_codex_wrapper() { echo codex_wrapper >> "$MARKER"; }
detect_codex_wrapper() { return 1; }
component_main "$@" >/dev/null 2>&1 || true
"""


def _run_core_probe(tmp_path: Path, *args: str) -> list[str]:
    """Run component_main with stubs and return the entry points it invoked.

    Args:
        tmp_path: pytest temporary directory holding the marker file.
        *args: selection flags forwarded to component_main.

    Returns:
        The stub names recorded, in execution order.
    """
    marker = tmp_path / "marker.txt"
    marker.write_text("")
    functions_dir = _sibling_checkout(
        "linux_installation_scripts_functions", "component_loader.sh"
    )
    if functions_dir is None:
        functions_dir = Path.home() / "projects/linux_installation_scripts_functions"
    subprocess.run(
        ["bash", "-c", _CORE_PROBE, "probe", str(ROOT_DIR), str(marker), *args],
        cwd=ROOT_DIR, text=True, capture_output=True, check=False,
        env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path),
             "ISC_FUNCTIONS_DIR": str(functions_dir)},
    )
    return marker.read_text().split()


# Executes the real uninstall_agent_tracker body against a throwaway HOME with
# run_as_target/msg/systemctl stubbed out to plain local operations.
_TRACKER_UNINSTALL_PROBE = r"""
set -euo pipefail
HOME="$1"; TARGET_HOME="$1"
msg() { :; }
log() { :; }
run_as_target() { "$@"; }
systemctl() { :; }
source "$2/lib/lifecycle.sh"
uninstall_agent_tracker
"""
