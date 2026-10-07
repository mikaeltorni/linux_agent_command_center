"""Exercise generated provider launchers with an isolated native-CLI substitute."""

import json
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("provider,writer,command", [
    ("qwen", "write_qwen_wrapper", "qwen-local"),
    ("openrouter", "write_openrouter_wrapper", "openrouter"),
    ("openrouter", "write_openrouter_plain_wrapper", "openr"),
    ("nvidia", "write_nvidia_wrapper", "nvidia"),
    ("nvidia", "write_nvidia_plain_wrapper", "nvi"),
])
@pytest.mark.parametrize("explicit", [False, True])
def test_generated_provider_model_default(tmp_path, provider, writer, command, explicit):
    """Keep provider defaults overridable by a single explicit native model flag.

    Parameters: tmp_path - isolated home; provider - runtime family; writer - generator;
        command - generated entrypoint; explicit - whether a model override is supplied.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} provider={provider} writer={writer} command={command} explicit={explicit}", file=sys.stderr)
    home = tmp_path / "home"
    bin_dir = home / ".local/bin"
    bin_dir.mkdir(parents=True)
    native = tmp_path / "native/bin/codex"
    native.parent.mkdir(parents=True)
    native.write_text("#!/usr/bin/python3\nimport json, os, sys\nprint(json.dumps({'argv': sys.argv[1:], 'home': os.environ.get('CODEX_HOME')}))\n")
    native.chmod(0o755)
    service = bin_dir / "systemctl"
    service.write_text("#!/bin/sh\nexit 0\n")
    service.chmod(0o755)
    script = "\n".join([
        "set -euo pipefail",
        f"CODEX_HOME={shlex.quote(str(tmp_path / 'foreign-provider'))}",
        f"TARGET_HOME={shlex.quote(str(home))}",
        f"source {shlex.quote(str(ROOT / 'configs/lmstudio/defaults.sh'))}",
        "agent_command_center_apply_target_defaults",
        f"source {shlex.quote(str(ROOT / 'lib' / (provider + '_codex.sh')))}",
        f"{provider.upper()}_CODEX_NPM_PREFIX={shlex.quote(str(native.parent.parent))}",
        f"{provider.upper()}_CODEX_MODEL=fixture-default",
        "QWEN_CODEX_LMSTUDIO_MODEL=fixture-default",
        "NVIDIA_CODEX_PROXY_PORT=0",
        'run_as_target() { "$@"; }',
        writer,
    ])
    generated = subprocess.run(["bash", "-c", script], cwd=ROOT, text=True, capture_output=True)
    assert generated.returncode == 0, generated.stderr
    # An isolated PATH and service substitute prevent provider/server activation.
    env = {
        "HOME": str(home), "PATH": f"{bin_dir}:/usr/bin:/bin",
        "AGENT_COMMAND_CENTER_RAW_LAUNCH": "1", "CODEX_AGENT_SKIP_TRACKER": "1",
        "ATTS_SUPPRESS_ANNOUNCEMENTS": "1", "OPENROUTER_API_KEY": "fixture",
        "NVIDIA_API_KEY": "fixture",
    }
    args = ["-m", "fixture-selected"] if explicit else []
    result = subprocess.run([str(bin_dir / command), *args, "completion", "bash"],
                            cwd=tmp_path, env=env, text=True, capture_output=True, timeout=10)
    assert result.returncode == 0, result.stderr
    captured = json.loads(result.stdout)
    assert captured["home"] == str(home / (".codex-" + provider))
    argv = captured["argv"]
    assert argv.count("-m") == int(explicit)
    assert 'model="fixture-default"' in argv
    if explicit:
        assert argv[argv.index("-m") + 1] == "fixture-selected"
    assert argv[-2:] == ["completion", "bash"]
    print(None, file=sys.stderr)
