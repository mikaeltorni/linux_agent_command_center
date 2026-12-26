"""Call the native ACC library inside this process.

The Rust library keeps its own caches between calls, so frequent callers such
as the status monitor need neither a new process nor a service.
"""
from __future__ import annotations

import ctypes
import json
import sys
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Any

LIBRARY = "libacc_tools.so"


def native_path(name: str) -> Path:
    """Locate a native file beside the installed scripts, or in the build of a checkout.

    Parameters: name - file name of a program or library.
    Returns: its path, which may not exist.
    """
    print(f"name={name}", file=sys.stderr)
    folder = Path(__file__).resolve().parent
    installed = folder / name
    result = installed if installed.exists() else folder.parent / "target" / "release" / name
    print(result, file=sys.stderr)
    return result


def library_path() -> Path:
    """Locate the native library.

    Parameters: none.
    Returns: its path, which may not exist.
    """
    print("parameters=none", file=sys.stderr)
    result = native_path(LIBRARY)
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

    Parameters: logger - receives the library's messages; op - operation name; fields - its JSON arguments, with the runtime Unicode version added for afk_spotify.
    Returns: the decoded result; raises RuntimeError for native failures and replays command decoding errors.
    """
    if op == "afk_spotify":
        fields.setdefault("unicode_version", unicodedata.unidata_version)
    print(f"op={op} fields={sorted(fields)}", file=sys.stderr)
    library = _library()
    # ASCII escapes also carry the surrogates of undecodable file names.
    reply = library.acc_call(json.dumps({"op": op, **fields}).encode("ascii"))
    try:
        answer = json.loads(ctypes.string_at(reply))
    finally:
        library.acc_free(reply)
    if "error" in answer:
        if isinstance(answer["error"], dict) and answer["error"].get("kind") == "decode": bytes(answer["error"]["bytes"]).decode(answer["error"]["encoding"])
        raise RuntimeError(f"native {op} failed: {answer['error']}")
    for level, message in answer["events"]:
        getattr(logger, level)("%s", message)
    result = answer["result"]
    print(f"result={type(result).__name__}", file=sys.stderr)
    return result
