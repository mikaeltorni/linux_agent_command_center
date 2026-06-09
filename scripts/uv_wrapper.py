#!/usr/bin/env python3
"""
uv_wrapper.py — Supply-chain protected uv wrapper for agent_command_center.

Enforces a rolling 24-hour delay on newly published Python packages to mitigate
supply-chain attacks. Every uv operation that resolves or updates packages uses
--exclude-newer with a dynamically calculated cutoff.

Usage:
    uv run python scripts/uv_wrapper.py sync      # Same as `uv sync`
    uv run python scripts/uv_wrapper.py install   # Same as `uv sync` (for venv creation)
    uv run python scripts/uv_wrapper.py add <pkg> # Add a package with protection
    uv run python scripts/uv_wrapper.py lock      # Regenerate lock with protection
    uv run python scripts/uv_wrapper.py pip       # Generate hash-locked requirements

The wrapper calculates: UV_EXCLUDE_NEWER = (current UTC time - 24 hours).
"""

import datetime
import os
import subprocess
import sys


def get_exclude_newer_cutoff() -> str:
    """Calculate the rolling 24-hour cutoff for package publication age."""
    cutoff = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=24)
    return cutoff.strftime("%Y-%m-%d")


def run_uv(args: list[str]) -> int:
    """Run uv with --exclude-newer for any package-resolution operation."""
    protected_commands = {
        "sync", "lock", "add", "install", "update", "pip", "export",
        "tree", "compile"
    }

    if not args:
        print("Usage: uv_wrapper.py <sync|lock|add|install|update|export|export-pip>", file=sys.stderr)
        return 1

    cmd = args[0]
    remaining_args = args[1:]

    env = os.environ.copy()
    env["UV_EXCLUDE_NEWER"] = get_exclude_newer_cutoff()

    uv_cmd = [sys.executable, "-m", "uv", cmd] + remaining_args

    try:
        result = subprocess.run(uv_cmd, env=env)
        return result.returncode
    except Exception as e:
        print(f"Error running uv: {e}", file=sys.stderr)
        return 1


def export_pip_requirements() -> int:
    """Generate hash-locked requirements.txt for pip --require-hashes."""
    cutoff = get_exclude_newer_cutoff()
    env = os.environ.copy()
    env["UV_EXCLUDE_NEWER"] = cutoff

    result = subprocess.run(
        [sys.executable, "-m", "uv", "export", "--require-hashes", "-o", "requirements.txt"],
        env=env
    )
    return result.returncode


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: uv_wrapper.py <sync|lock|add|install|update|export|export-pip>", file=sys.stderr)
        sys.exit(1)

    cmd = sys.argv[1]
    if cmd == "export-pip":
        sys.exit(export_pip_requirements())
    else:
        sys.exit(run_uv(sys.argv[1:]))