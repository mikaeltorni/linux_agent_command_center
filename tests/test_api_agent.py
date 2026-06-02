#!/usr/bin/env python3
"""Tests for FreeLLMAPI agent integration.

Components:
  - load_tracker_module(): Imports the tracker without executing its CLI.
  - test_tracker_defines_api_agent_type(): Verifies API agent defaults.
  - test_tracker_api_session_paths(): Verifies isolated API session storage.
  - test_activation_maps_fla_and_fr(): Verifies activation env variables.
  - test_installer_creates_api_helpers(): Verifies shell helper installation.
  - test_api_wrapper_configures_custom_chat_provider(): Verifies Codex custom
    provider configuration for FreeLLMAPI.
  - test_responses_proxy_translates_input_to_chat_messages(): Verifies the
    compatibility proxy payload conversion.

Usage:
  python3 tests/test_api_agent.py
"""

from __future__ import annotations

from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
import json
from pathlib import Path
import sys
import tempfile
from uuid import uuid4


ROOT_DIR = Path(__file__).resolve().parent.parent
TRACKER_PATH = ROOT_DIR / "scripts" / "codex-agent-tracker"
sys.path.insert(0, str(ROOT_DIR))
sys.path.insert(0, str(ROOT_DIR / "scripts"))


def load_tracker_module():
    """Import the tracker module under a unique test name."""
    name = f"tracker_test_{uuid4().hex}"
    loader = SourceFileLoader(name, str(TRACKER_PATH))
    spec = spec_from_loader(name, loader)
    if spec is None or spec.loader is None:
        raise RuntimeError("Unable to create import spec for tracker")
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_tracker_defines_api_agent_type():
    """Tracker should define a first-class FreeLLMAPI agent type."""
    module = load_tracker_module()

    api = module.AGENT_TYPES["api"]

    assert api["display"] == "API"
    assert api["command"].endswith("/.local/bin/api")
    assert api["codex_home"].endswith("/.codex-api")
    assert api["queue"] is False


def test_tracker_api_session_paths():
    """API sessions should live in ~/.codex-api and classify as api."""
    module = load_tracker_module()

    assert str(module.session_root_for_kind("api")).endswith("/.codex-api/sessions")
    assert module.session_kind(Path.home() / ".codex-api" / "sessions" / "session.jsonl") == "api"


def test_activation_maps_fla_and_fr():
    """Activation helpers should map FreeLLMAPI launch/resume commands."""
    source = (ROOT_DIR / "scripts" / "agent_command_center_activation.py").read_text(encoding="utf-8")
    shell_source = (ROOT_DIR / "scripts" / "activate_agent_instructions.sh").read_text(encoding="utf-8")

    assert '"fla": "FLA"' in source
    assert '"fr": "FR"' in source
    assert "[FLA]=\"FreeLLMAPI Agent\"" in shell_source
    assert "[FR]=\"FreeLLMAPI Resume\"" in shell_source


def test_installer_creates_api_helpers():
    """Shared installer should create fla/fr helpers next to ca/cr/qa/qr."""
    source = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")

    assert "for command_name in ca qa cr qr fla fr ka acc" in source
    assert "ca|qa|fla|ka)" in source


def test_api_wrapper_configures_custom_chat_provider():
    """Generated API wrapper should configure Codex to use FreeLLMAPI chat completions."""
    import generate_api_wrappers

    with tempfile.TemporaryDirectory() as td:
        home = Path(td)
        written = generate_api_wrappers.write_wrappers(
            home,
            home / ".local" / "bin",
            "http://localhost:3001/v1",
            "auto",
            "af_bella",
            1,
        )

        wrapper = (home / ".local" / "bin" / "api").read_text(encoding="utf-8")
        config = (home / ".codex-api" / "config.toml").read_text(encoding="utf-8")
        catalog = json.loads((home / ".codex-api" / "model-catalog.json").read_text(encoding="utf-8"))

    assert home / ".codex-api" / "config.toml" in written
    assert home / ".codex-api" / "model-catalog.json" in written
    assert 'model_provider = "freellmapi"' in config
    assert 'model_catalog_json = "model-catalog.json"' in config
    assert 'base_url = "http://127.0.0.1:3311/v1"' in config
    assert 'env_key = "FREELLMAPI_API_KEY"' in config
    assert 'wire_api = "responses"' in config
    assert "requires_openai_auth = false" in config
    assert f'export CODEX_HOME="${{FREELLMAPI_CODEX_HOME:-{home / ".codex-api"}}}"' in wrapper
    assert 'export FREELLMAPI_API_KEY="${FREELLMAPI_API_KEY:-${OPENAI_API_KEY:-freellmapi-dev-key}}"' in wrapper
    assert 'export FREELLMAPI_TARGET_BASE_URL="${FREELLMAPI_BASE_URL:-http://localhost:3001/v1}"' in wrapper
    assert "ensure_freellmapi_proxy" in wrapper
    assert "ensure_freellmapi_backend" in wrapper
    assert "no_provider_keys" in wrapper
    assert "has no usable provider keys yet" in wrapper
    assert "setsid -f python3" in wrapper
    assert "printf 'FreeLLMAPI compatibility proxy missing: %s\\n'" in wrapper
    assert "--profile api" not in wrapper
    assert "[profiles.api]" not in config
    assert '"/' not in wrapper.split('exec "', 1)[1].split('/.local/bin/codex"', 1)[0]
    assert (home / ".codex-api" / "freellmapi_responses_proxy.py") in written
    assert catalog["models"][0]["slug"] == "auto"


def test_responses_proxy_translates_input_to_chat_messages():
    """Responses compatibility proxy should translate Codex input into chat messages."""
    import freellmapi_responses_proxy

    payload = freellmapi_responses_proxy.chat_completion_payload(
        {
            "model": "auto",
            "input": [
                {"role": "system", "content": [{"type": "input_text", "text": "Be terse."}]},
                {"role": "user", "content": [{"type": "input_text", "text": "Say OK."}]},
            ],
            "stream": True,
            "max_output_tokens": 32,
        }
    )

    assert payload["model"] == "auto"
    assert payload["stream"] is True
    assert payload["max_tokens"] == 32
    assert payload["messages"] == [
        {"role": "system", "content": "Be terse."},
        {"role": "user", "content": "Say OK."},
    ]


if __name__ == "__main__":
    tests = [t for name, t in sorted(globals().items()) if name.startswith("test_") and callable(t)]
    failed = 0
    for test_fn in tests:
        try:
            test_fn()
            print(f"  PASS: {test_fn.__doc__}")
        except Exception as exc:
            failed += 1
            print(f"  FAIL: {test_fn.__doc__} - {exc}")
    raise SystemExit(failed)
