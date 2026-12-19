"""Public tests for optional OpenRouter window naming and categorization."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

from test_agent_tracker_runtime import load_tracker_module
import acc_help
import acc_model_status_bar
import agent_status_publisher
import openrouter_key
import tracker_sessions
import workflow_code_summaries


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


def test_missing_openrouter_key_skips_api_uses_agent_kind_and_white_logo(
    tmp_path, monkeypatch
):
    """Skip helper calls, name sessions with agent kind, and omit logo tint when key is absent.

    Parameters: tmp_path - isolated workspace and state; monkeypatch - isolated environment.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    tracker = load_tracker_module()
    env_file = tmp_path / ".env"
    log_file = tmp_path / "helper.log"
    helper = tmp_path / "kitty-terminal-description"
    _write_fake_helper(
        helper,
        {"status": "ok", "label": "Should Not Run", "category": "feature"},
        log_file,
    )

    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setenv("OPENROUTER_ENV_FILE", str(env_file))
    monkeypatch.setattr(tracker, "STATE_DIR", tmp_path)
    monkeypatch.setattr(tracker, "kitty_description_executable", lambda: str(helper))
    monkeypatch.setattr(tracker, "should_wrap_agent_launch", lambda *a, **k: False)
    monkeypatch.setattr(tracker, "launch_feature_key", lambda: "sess-no-key")

    titles: list[str] = []
    workers: list[object] = []
    monkeypatch.setattr(
        tracker, "set_terminal_prompt_title", lambda title, **_kw: titles.append(title)
    )
    monkeypatch.setattr(
        tracker,
        "subprocess",
        SimpleNamespace(
            **{
                **vars(tracker.subprocess),
                "Popen": lambda *args, **kwargs: workers.append((args, kwargs)),
            }
        ),
    )

    tracker.set_launch_prompt_title("codex", "fix startup crash", str(tmp_path))
    assert workers == []
    assert titles and titles[0].startswith("(codex) - ")

    title = tracker.summarized_prompt_title(
        "fix startup crash", str(tmp_path), feature_key="sess-no-key", kind="claude"
    )
    assert title.startswith("(claude) - ")
    assert not log_file.exists()

    assert (
        tracker_sessions.resolve_summary_label(
            str(tmp_path),
            "codex",
            feature_key="sess-no-key",
            raw_prompt="fix startup crash",
            root=tmp_path,
        )
        == "(codex)"
    )

    row = {
        "id": "acc-no-key",
        "kind": "codex",
        "project_path": str(tmp_path),
        "tmux_name": "acc-no-key",
        "launch_env": {"CODEX_AGENT_FEATURE_KEY": "sess-no-key"},
        "summary": "(codex)",
    }
    entries = agent_status_publisher.build_agent_status_entries(
        {},
        [row],
        state_dir=tmp_path,
        capture_pane=lambda _: "",
        tmux_has_session=lambda _: True,
        tmux_session_starts=lambda: {},
    )
    panel = acc_model_status_bar.build_model_status_payload(entries, [row])
    agent = panel["providers"][0]["agents"][0]
    assert "category" not in agent
    assert "category_color" not in agent

    monkeypatch.setattr(workflow_code_summaries.shutil, "which", lambda _: str(helper))
    assert (
        workflow_code_summaries.summarize_code_action("add feature", str(tmp_path))
        == ""
    )
    assert not log_file.exists()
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
