"""Public tests for optional OpenRouter window naming and categorization."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from test_agent_tracker_runtime import load_tracker_module
import acc_help
import openrouter_key
import tracker_sessions


def _write_fake_helper(path: Path, payload: dict[str, str], log_file: Path) -> None:
    """Create an executable fake kitty-terminal-description script for tests.

    Parameters: path - helper script destination; payload - JSON response dict; log_file - file recording invocation env.
    Returns: None.
    """
    print(f"path={path} payload={payload} log_file={log_file}")
    body = (
        "#!/usr/bin/env python3\n"
        "import json, os, sys\n"
        f"with open({str(log_file)!r}, 'a', encoding='utf-8') as handle:\n"
        "    handle.write(os.environ.get('OPENROUTER_ENV_FILE', '') + '\\n')\n"
        f"print({json.dumps(json.dumps(payload))})\n"
    )
    path.write_text(body, encoding="utf-8")
    path.chmod(0o700)
    print(None)


def test_openrouter_key_added_later_to_env_file_is_picked_up_dynamically(
    tmp_path, monkeypatch
):
    """Re-check .env on every attempt so adding or removing the key takes effect immediately.

    Parameters: tmp_path - isolated workspace and state; monkeypatch - isolated environment.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    tracker = load_tracker_module()
    env_file = tmp_path / ".env"
    env_file.write_text("# optional openrouter key\n", encoding="utf-8")
    log_file = tmp_path / "helper.log"
    helper = tmp_path / "kitty-terminal-description"
    _write_fake_helper(
        helper,
        {"status": "ok", "label": "Fix auth bug", "category": "bugfix"},
        log_file,
    )

    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setenv("OPENROUTER_ENV_FILE", str(env_file))
    monkeypatch.setattr(tracker, "STATE_DIR", tmp_path)
    monkeypatch.setattr(tracker, "kitty_description_executable", lambda: str(helper))

    # 1. Key absent -> no helper call, agent-kind title, no category.
    first_title = tracker.summarized_prompt_title(
        "fix login bug", str(tmp_path), feature_key="sess-1", kind="codex"
    )
    assert first_title.startswith("(codex) - ")
    assert not log_file.exists()

    # 2. User adds key to .env later -> immediately picked up on next attempt.
    env_file.write_text("OPENROUTER_API_KEY=sk-or-test-placeholder\n", encoding="utf-8")
    second_title = tracker.summarized_prompt_title(
        "fix login bug", str(tmp_path), feature_key="sess-2", kind="codex"
    )
    assert second_title.startswith("Fix auth bug - ")
    logged_paths = log_file.read_text(encoding="utf-8").splitlines()
    assert logged_paths == [str(env_file)]
    assert (
        tracker_sessions.read_task_category(tmp_path, str(tmp_path), "sess-2")
        == "bugfix"
    )
    assert (
        tracker_sessions.resolve_summary_label(
            str(tmp_path),
            "codex",
            feature_key="sess-3",
            raw_prompt="pending summary",
            root=tmp_path,
        )
        == "Task"
    )

    # 3. User removes key from .env -> immediately stops calling helper again.
    env_file.write_text("OPENROUTER_API_KEY=\n", encoding="utf-8")
    third_title = tracker.summarized_prompt_title(
        "another prompt", str(tmp_path), feature_key="sess-4", kind="grok"
    )
    assert third_title.startswith("(grok) - ")
    assert log_file.read_text(encoding="utf-8").splitlines() == [str(env_file)]
    print(None)


def test_openrouter_key_never_logged_and_help_documents_optional_setup(
    tmp_path, monkeypatch, capsys
):
    """Keep API key values out of stdout/stderr and document optional OpenRouter env in acc help.

    Parameters: tmp_path - isolated env file; monkeypatch - isolated environment; capsys - output capture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} capsys={capsys}")
    secret = "sk-or-v1-super-secret-value-never-log"
    env_file = tmp_path / ".env"
    env_file.write_text(f"OPENROUTER_API_KEY={secret}\n", encoding="utf-8")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setenv("OPENROUTER_ENV_FILE", str(env_file))

    capsys.readouterr()
    source = openrouter_key.resolve_openrouter_key_source()
    captured = capsys.readouterr()
    assert source.configured is True
    assert source.env_file == env_file
    assert secret not in captured.out
    assert secret not in captured.err

    assert "OPENROUTER_API_KEY" in acc_help.GLOBAL_ENVIRONMENT
    assert "optional" in acc_help.GLOBAL_ENVIRONMENT["OPENROUTER_API_KEY"].lower()
    assert "ACC_OPENROUTER_ENV_FILE" in acc_help.GLOBAL_ENVIRONMENT
    print(None)
