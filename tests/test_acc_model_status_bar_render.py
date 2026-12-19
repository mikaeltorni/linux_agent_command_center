"""test_acc_model_status_bar checks: render scenarios (split from tests/test_acc_model_status_bar.py)."""

from __future__ import annotations
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
import pytest
from acc_model_status_bar import PAYLOAD_FILENAME, build_model_status_payload, empty_payload, format_agent_phase_label, git_branch, payload_path, provider_meta, publish_model_status, read_model_status_payload, registered_codex_instance_count, render_plain, write_model_status_payload
from agent_activity_age import format_run_timer

from test_acc_model_status_bar_common import (
    NOW,
    _codex_multi_worktree_rows,
    _notes_document,
    _registry_rows,
    _status_rows,
    _workspace_registry_rows,
    isolate_project_metadata,
)


def test_render_plain_lists_providers_and_agents():
    payload = build_model_status_payload(_status_rows(), _registry_rows(), now=NOW)

    text = render_plain(payload)

    assert "Claude: 1 running / 2 live" in text
    assert "Add model status bar" in text
    assert render_plain(empty_payload(NOW)) == "No agent terminals are running."


def test_render_plain_lists_only_harnesses_with_minute_activity():
    payload = build_model_status_payload(_status_rows(), _registry_rows(), now=NOW)
    payload["harness_rates"] = [
        {"kind": "claude", "label": "Claude", "tokens_per_second": 0, "tokens_per_minute": 10, "tokens_per_hour": 10},
        {"kind": "codex", "label": "Codex", "tokens_per_second": 0, "tokens_per_minute": 0, "tokens_per_hour": 50},
        {"kind": "grok", "label": "Grok", "tokens_per_second": None, "tokens_per_minute": None, "tokens_per_hour": None},
        {"kind": "qwen", "label": "Qwen", "tokens_per_second": 12, "tokens_per_minute": 80, "tokens_per_hour": 80},
    ]

    text = render_plain(payload)

    assert "Claude 0/s 10/min" in text
    assert "Qwen 12/s 80/min" in text
    assert "Grok" not in text.split("\n")[0]
    assert "Codex 0/s" not in text


@pytest.mark.parametrize("kind", ["claude", "codex", "grok", "qwen", "openrouter"])
def test_known_providers_have_distinct_icons(kind):
    icons = {provider_meta(name)["icon"] for name in ("claude", "codex", "grok", "qwen", "openrouter")}

    assert provider_meta(kind)["icon"] in icons
    assert len(icons) == 5
