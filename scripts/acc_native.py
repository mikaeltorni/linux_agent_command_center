"""Call the native ACC library inside this process.

The Rust library keeps its own caches between calls, so frequent callers such
as the status monitor need neither a new process nor a service.
"""
from __future__ import annotations

import ctypes
import json
import sys
from functools import lru_cache
from pathlib import Path
from typing import Any

LIBRARY = "libacc_tools.so"


def library_path() -> Path:
    """Locate the library beside the installed scripts, or in the build of a checkout.

    Parameters: none.
    Returns: its path, which may not exist.
    """
    print("parameters=none", file=sys.stderr)
    folder = Path(__file__).resolve().parent
    installed = folder / LIBRARY
    result = installed if installed.exists() else folder.parent / "target" / "release" / LIBRARY
    print(result, file=sys.stderr)
    return result


@lru_cache(maxsize=1)
def _library() -> ctypes.CDLL:
    """Load the library once.

    Parameters: none.
    Returns: the library with its two functions declared; raises OSError when it is missing.
    """
    print("parameters=none", file=sys.stderr)
    result = ctypes.CDLL(str(library_path()))
    result.acc_call.argtypes = [ctypes.c_char_p]
    # A plain pointer, because c_char_p would lose the address to release.
    result.acc_call.restype = ctypes.c_void_p
    result.acc_free.argtypes = [ctypes.c_void_p]
    result.acc_free.restype = None
    print(result, file=sys.stderr)
    return result


def call(logger: Any, op: str, **fields: Any) -> Any:
    """Send one request to the library and log what it reports.

    Parameters: logger - receives the library's messages; op - operation name; fields - its JSON arguments.
    Returns: the decoded result; raises RuntimeError when the request fails.
    """
    print(f"op={op} fields={sorted(fields)}", file=sys.stderr)
    library = _library()
    # ASCII escapes also carry the surrogates of undecodable file names.
    reply = library.acc_call(json.dumps({"op": op, **fields}).encode("ascii"))
    try:
        answer = json.loads(ctypes.string_at(reply))
    finally:
        library.acc_free(reply)
    if "error" in answer:
        raise RuntimeError(f"native {op} failed: {answer['error']}")
    for level, message in answer["events"]:
        getattr(logger, level)("%s", message)
    result = answer["result"]
    print(f"result={type(result).__name__}", file=sys.stderr)
    return result
