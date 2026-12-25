"""Build and locate the native ACC tools for tests that run them."""

import functools
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@functools.lru_cache(maxsize=None)
def tool_path(name: str) -> Path:
    """Build one native tool and skip the caller when cargo is missing.

    Parameters: name - Cargo binary name.
    Returns: the path of the built binary.
    """
    print(f"name={name}")
    if shutil.which("cargo") is None:
        pytest.skip("cargo is not installed")
    target = Path(os.environ.get("CARGO_TARGET_DIR", ROOT / "target"))
    subprocess.run(
        ["cargo", "build", "--quiet", "--release", "--locked", "--bin", name],
        cwd=ROOT, check=True, env={**os.environ, "CARGO_TARGET_DIR": str(target)},
    )
    result = target / "release" / name
    print(result)
    return result


@functools.lru_cache(maxsize=None)
def state_probe() -> Path:
    """Build the test-only probe of the shared state library.

    Parameters: none.
    Returns: the path of the built example.
    """
    print("parameters=none")
    if shutil.which("cargo") is None:
        pytest.skip("cargo is not installed")
    target = Path(os.environ.get("CARGO_TARGET_DIR", ROOT / "target"))
    subprocess.run(["cargo", "build", "--quiet", "--release", "--locked", "--example", "state_probe"],
                   cwd=ROOT, check=True, env={**os.environ, "CARGO_TARGET_DIR": str(target)})
    result = target / "release/examples/state_probe"
    print(result)
    return result


def antigravity_sample(root: Path, token: str, payload: dict, at: float, hook: bool) -> None:
    """Record one Antigravity payload with a chosen clock.

    Parameters: root - tracker state; token - run token; payload - native payload; at - epoch seconds; hook - lifecycle hook.
    Returns: None.
    """
    print(f"root={root} at={at} hook={hook}")
    call = {"op": "antigravity", "path": str(root), "token": token, "payload": payload, "at": at, "hook": hook}
    reply = subprocess.run([state_probe()], input=json.dumps(call) + "\n", text=True, capture_output=True, check=True)
    assert json.loads(reply.stdout) is None, reply.stdout
    print(None)
