"""Public regression tests for legacy CODEX_AGENT_*/AGENT_COMMAND_CENTER_* launch_env fallback."""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import agent_status_publisher as publisher
import summary_rename as rename
import tracker_sessions as sessions


def _load_tracker_module():
    """Load scripts/codex-agent-tracker as an importable module.

    Parameters: none.
    Returns: loaded codex-agent-tracker module.
    """
    print("parameters=none")
    script_path = Path(__file__).resolve().parents[1] / "scripts" / "codex-agent-tracker"
    loader = importlib.machinery.SourceFileLoader("codex_agent_tracker_legacy_test", str(script_path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    print(module.__name__)
    return module


class LegacyLaunchEnvFallbackTests(unittest.TestCase):
    """Verify pre-rename persisted sessions and live processes keep ACC_* metadata."""

    def test_list_and_get_session_backfill_legacy_launch_env_keys(self) -> None:
        """Normalize legacy CODEX_AGENT_* and AGENT_COMMAND_CENTER_* keys on registry reads.

        Parameters: self - the test case.
        Returns: None.
        """
        print(f"self={object.__repr__(self)}")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            reg_path = root / "sessions" / "registry.json"
            reg_path.parent.mkdir(parents=True, exist_ok=True)
            reg_path.write_text(
                json.dumps(
                    {
                        "sessions": {
                            "legacy1": {
                                "id": "legacy1",
                                "kind": "codex",
                                "project_path": "/tmp/demo",
                                "project_name": "Demo",
                                "summary": "Legacy session",
                                "tmux_name": "acc-codex-legacy1",
                                "last_opened_at": "2026-12-21T09:00:00+00:00",
                                "launch_env": {
                                    "CODEX_AGENT_FEATURE_KEY": "launch-old-1",
                                    "CODEX_AGENT_MODEL_NAME": "GPT 6.3 Astra",
                                    "CODEX_AGENT_INSTANCE": "2",
                                    "CODEX_AGENT_LABEL": "Demo instance 2",
                                    "CODEX_AGENT_PROJECT_NAME": "Demo",
                                    "AGENT_COMMAND_CENTER_RAW_LAUNCH": "1",
                                },
                            },
                            "mixed1": {
                                "id": "mixed1",
                                "kind": "codex",
                                "project_path": "/tmp/demo",
                                "project_name": "Demo",
                                "summary": "Mixed session",
                                "tmux_name": "acc-codex-mixed1",
                                "last_opened_at": "2026-12-21T09:01:00+00:00",
                                "launch_env": {
                                    "CODEX_AGENT_FEATURE_KEY": "launch-old-2",
                                    "ACC_FEATURE_KEY": "launch-new-2",
                                },
                            },
                        }
                    }
                ),
                encoding="utf-8",
            )
            listed = {row["id"]: row for row in sessions.list_sessions(root=root)}
            legacy_env = listed["legacy1"]["launch_env"]
            self.assertEqual(legacy_env.get("ACC_FEATURE_KEY"), "launch-old-1")
            self.assertEqual(legacy_env.get("ACC_MODEL_NAME"), "GPT 6.3 Astra")
            self.assertEqual(legacy_env.get("ACC_INSTANCE"), "2")
            self.assertEqual(legacy_env.get("ACC_LABEL"), "Demo instance 2")
            self.assertEqual(legacy_env.get("ACC_AGENT_PROJECT_NAME"), "Demo")
            self.assertEqual(legacy_env.get("ACC_RAW_LAUNCH"), "1")
            # Explicit ACC_* values must win over legacy keys.
            self.assertEqual(listed["mixed1"]["launch_env"].get("ACC_FEATURE_KEY"), "launch-new-2")
            loaded = sessions.get_session("legacy1", root=root)
            self.assertIsNotNone(loaded)
            self.assertEqual(loaded["launch_env"].get("ACC_FEATURE_KEY"), "launch-old-1")
        print(None)

    def test_publisher_and_rename_read_legacy_feature_key_for_category(self) -> None:
        """Resolve feature_key and task category even when a raw entry only has CODEX_AGENT_FEATURE_KEY.

        Parameters: self - the test case.
        Returns: None.
        """
        print(f"self={object.__repr__(self)}")
        raw_entry = {
            "id": "raw1",
            "kind": "codex",
            "project_path": "/tmp/demo",
            "launch_env": {"CODEX_AGENT_FEATURE_KEY": "launch-raw-1"},
        }
        self.assertEqual(publisher._feature_key_for_registry_entry(raw_entry), "launch-raw-1")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sessions.record_session(
                kind="codex",
                project_path="/tmp/demo",
                project_name="Demo",
                summary="Original",
                tmux_name="acc-legacy-cat",
                session_id="legacy-cat",
                root=root,
                launch_env={"CODEX_AGENT_FEATURE_KEY": "launch-cat-1"},
            )
            with patch("summary_rename.apply_session_window_title"):
                result = rename.rename_summary("legacy-cat", "Fix startup", category="bugfix", root=root)
            self.assertEqual(result["category"], "bugfix")
            self.assertEqual(
                sessions.read_task_category(root, "/tmp/demo", "launch-cat-1"),
                "bugfix",
            )
        print(None)

    def test_process_scan_reads_legacy_codex_agent_env(self) -> None:
        """Preserve feature_key, label and model_name from pre-rename live process environments.

        Parameters: self - the test case.
        Returns: None.
        """
        print(f"self={object.__repr__(self)}")
        proc = {
            "pid": 999999,
            "ppid": 1,
            "cmdline": ["node", str(Path.home() / ".local/node/bin/codex")],
        }
        legacy_env = {
            "PWD": "/tmp/demo",
            "CODEX_AGENT_FEATURE_KEY": "launch-proc-1",
            "CODEX_AGENT_LABEL": "Demo instance 1",
            "CODEX_AGENT_MODEL_NAME": "GPT 6.3 Astra",
            "CODEX_AGENT_PROJECT_PATH": "/tmp/demo",
            "CODEX_AGENT_PROJECT_NAME": "Demo",
            "CODEX_AGENT_INSTANCE": "1",
        }
        tracker = _load_tracker_module()
        with patch.object(tracker, "read_environ", return_value=legacy_env):
            info = tracker.classify_process(proc)
        self.assertIsNotNone(info)
        self.assertEqual(info["feature_key"], "launch-proc-1")
        self.assertEqual(info["label"], "Demo instance 1")
        self.assertEqual(info["model_name"], "GPT 6.3 Astra")
        self.assertEqual(info["project_name"], "Demo")
        self.assertEqual(info["instance_number"], "1")
        print(None)


if __name__ == "__main__":
    unittest.main()
