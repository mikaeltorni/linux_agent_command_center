"""Check generated provider TOML retains the installed Reserve opt-out."""

import os
from pathlib import Path
import subprocess
import tempfile
import tomllib
import unittest

ROOT = Path(__file__).resolve().parents[1]


class ReserveProviderDefaultsTests(unittest.TestCase):
    def test_generated_configs_disable_reserve(self):
        """Generate every provider home/profile and check the boolean and existing contracts.

        Parameters: self - the test instance.
        Returns: None.
        """
        print(f"self={object.__repr__(self)}")
        for kind in ["qwen", "openrouter", "nvidia"]:
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as temporary:
                dest = Path(temporary)
                env = dict(os.environ, TARGET_HOME=temporary, SCRIPT_DIR=str(ROOT), TEST_KIND=kind, TEST_DEST=temporary)
                shell = '''set -euo pipefail
run_as_target() { "$@"; }
toml_string_array() { printf '[]'; }
source "$SCRIPT_DIR/configs/lmstudio/defaults.sh"
agent_command_center_apply_target_defaults
source "$SCRIPT_DIR/lib/${TEST_KIND}_codex.sh"
"write_${TEST_KIND}_config_toml" "$TEST_DEST"
'''
                result = subprocess.run(["bash", "-c", shell], env=env, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                configs = [dest / "config.toml"]
                if kind == "qwen":
                    configs.append(dest / "qwen.config.toml")
                for path in configs:
                    config = tomllib.loads(path.read_text())
                    self.assertIs(config["features"]["luna_reserve_auto_switch"], False)
                    self.assertEqual(config["approval_policy"], "never")
                    self.assertEqual(config["sandbox_mode"], "danger-full-access")
                    self.assertIs(config["features"]["multi_agent"], False)
                    self.assertTrue(config["model"])
        print(None)


if __name__ == "__main__":
    unittest.main()
