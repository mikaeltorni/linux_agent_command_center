"""Exercise availability-driven ACC help through the public dispatcher."""
import json
import os
import subprocess
import time
from pathlib import Path


def test_help_overview_follows_published_availability(tmp_path):
    """Show only providers with current poller availability, updating on each call.

    Parameters: tmp_path - isolated state and home directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    root = Path(__file__).resolve().parents[1]
    state = tmp_path / "state" / "agentic-cli-status" / "status.json"
    state.parent.mkdir(parents=True)
    env = dict(os.environ, HOME=str(tmp_path), XDG_STATE_HOME=str(tmp_path / "state"))
    state.write_text(json.dumps({"generated_at": time.time(), "clis": {"codex": {"available": True}, "claude_code": {"available": False}, "grok": {"available": False}}}))
    first = subprocess.run([str(root / "scripts/codex-agent-tracker"), "help", "overview"], env=env, capture_output=True, text=True, check=True).stdout
    harnesses = first.split("HARNESS COMMANDS", 1)[1].split("MODELS", 1)[0]
    models = first.split("MODELS", 1)[1].split("RUNTIMES", 1)[0]
    runtimes = first.split("RUNTIMES", 1)[1].split("MANAGEMENT AND INTERNAL COMMANDS", 1)[0]
    assert "  ca " in harnesses and "  cca " not in harnesses and "  ga " not in harnesses
    assert "codex catalog" in models and "claude catalog" not in models and "grok catalog" not in models
    assert "codex —" in runtimes and "grok —" not in runtimes
    assert "Local/Qwen" not in first and "LM Studio" not in first
    state.write_text(json.dumps({"generated_at": time.time(), "clis": {"codex": {"available": False}, "claude_code": {"available": True}}}))
    second = subprocess.run([str(root / "scripts/codex-agent-tracker"), "help", "overview"], env=env, capture_output=True, text=True, check=True).stdout
    second_harnesses = second.split("HARNESS COMMANDS", 1)[1].split("MODELS", 1)[0]
    assert "  cca " in second_harnesses and "  ca " not in second_harnesses
    state.write_text(json.dumps({"generated_at": time.time() - 9999, "clis": {"codex": {"available": True}}}))
    old = subprocess.run([str(root / "scripts/codex-agent-tracker"), "help", "overview"], env=env, capture_output=True, text=True, check=True).stdout
    assert "availability unavailable" in old.lower()
    state.write_text("{invalid")
    corrupt = subprocess.run([str(root / "scripts/codex-agent-tracker"), "help", "overview"], env=env, capture_output=True, text=True, check=True).stdout
    assert "availability unavailable" in corrupt.lower()
    state.unlink()
    missing = subprocess.run([str(root / "scripts/codex-agent-tracker"), "help", "overview"], env=env, capture_output=True, text=True, check=True).stdout
    assert "availability unavailable" in missing.lower()
    assert "  ca " not in missing.split("HARNESS COMMANDS", 1)[1].split("MODELS", 1)[0]
    print(None)
