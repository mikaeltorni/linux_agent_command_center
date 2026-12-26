"""Public runtime selection and environment access for shell wrappers."""
import os
from pathlib import Path
from unittest.mock import patch

from test_agent_tracker_runtime_common import load_tracker_module


def test_wrapper_discovery():
    """Check wrapper, profile and environment precedence before opening process data.
    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    tracker = load_tracker_module()
    root = Path.home() / ".local/bin"
    for name, extra, env, expected in [
        ("codex2", [], {}, ("codex", "Codex 2")),
        ("qwen7", [], {}, ("qwen", "Local 7")),
        ("api", ["--profile", "qwen"], {}, ("api", "API")),
        ("codex", ["--profile", "qwen"], {}, ("qwen", "Codex")),
        ("qwen", [], {"CODEX_HOME": "/tmp/.codex-api", "ACC_LABEL": "job"}, ("api", "job")),
        ("codex４", [], {}, ("codex", "Codex ４")),
        ("codex", ["codex-agent-tracker"], {}, None),
        ("other", [], {}, None),
    ]:
        proc = {"pid": os.getpid(), "cmdline": ["/bin/bash", "-x", str(root / name), *extra]}
        with patch.object(tracker, "read_environ", return_value=env) as read:
            found = tracker.classify_process(proc)
        assert (None if found is None else (found["kind"], found["label"])) == expected, name
        assert read.call_count == int(expected is not None), name
        assert ("env" in proc) == (expected is not None), name
    print(None)
