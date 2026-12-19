"""test_worktree_transfer checks: menu scenarios (split from tests/test_worktree_transfer.py)."""

from __future__ import annotations
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
import pytest
from worktree_transfer import TRANSFER_READ_HISTORY_INSTRUCTION, TRANSFER_USER_INSTRUCTION_HEADER, TRANSFER_WORKTREE_INSTRUCTION_TEMPLATE, build_transfer_prompt, capture_session_transcript, harness_kind, prepare_transfer_plan, transfer_launch_allowed, write_transfer_transcript


def test_transfer_menu_reuses_shared_harness_catalog(monkeypatch):
    """The browser menu and direct command expose the same supported agents."""
    import importlib.util
    from importlib.machinery import SourceFileLoader

    tracker_path = Path(__file__).resolve().parents[1] / "scripts" / "codex-agent-tracker"
    loader = SourceFileLoader("tracker_transfer_agent_menu", str(tracker_path))
    spec = importlib.util.spec_from_loader("tracker_transfer_agent_menu", loader)
    assert spec is not None and spec.loader is not None
    tracker = importlib.util.module_from_spec(spec)
    loader.exec_module(tracker)
    seen: dict[str, object] = {}

    def select(
        source,
        options,
        callback,
        *,
        codex_instances,
        models_by_harness,
        efforts_for_selection,
    ):
        seen["source"] = source
        seen["options"] = options
        seen["codex_instances"] = codex_instances
        seen["models_by_harness"] = models_by_harness
        seen["efforts"] = efforts_for_selection("ca", "gpt-6-astra")
        return callback(
            source,
            "ca",
            "check the final migration",
            2,
            "gpt-6-astra",
            "max",
        )

    monkeypatch.setattr(tracker, "select_transfer_agent_interactive", select)
    monkeypatch.setattr(
        tracker,
        "_transfer_codex_instance_options",
        lambda: [("CX1 — primary", 1, False), ("CX2 — work", 2, True)],
    )
    monkeypatch.setattr(
        tracker,
        "_transfer_model_options",
        lambda: {"ca": [("GPT-6 Astra", "gpt-6-astra", True)]},
    )

    def transfer(args):
        seen["args"] = args
        return 0

    monkeypatch.setattr(tracker, "cmd_transfer", transfer)

    result = tracker.cmd_transfer_menu(
        tracker.parse_args(["transfer-menu", "--source-session", "source-id"])
    )

    assert result == 0
    assert seen["source"] == "source-id"
    options = seen["options"]
    assert ("Codex", "ca") in options
    assert ("Claude Code", "cca") in options
    assert seen["codex_instances"][-1] == ("CX2 — work", 2, True)
    assert seen["models_by_harness"]["ca"] == [
        ("GPT-6 Astra", "gpt-6-astra", True)
    ]
    assert ("Max", "max", False) in seen["efforts"]
    args = seen["args"]
    assert args.source_session == "source-id"
    assert args.harness == "ca"
    assert args.codex_instance == 2
    assert args.model == "gpt-6-astra"
    assert args.effort == "max"
    assert args.prompt == "check the final migration"


def test_transfer_account_options_do_not_display_account_email(monkeypatch):
    """Transfer account labels show login state without exposing its email."""
    import importlib.util
    from importlib.machinery import SourceFileLoader

    tracker_path = Path(__file__).resolve().parents[1] / "scripts" / "codex-agent-tracker"
    loader = SourceFileLoader("tracker_transfer_account_labels", str(tracker_path))
    spec = importlib.util.spec_from_loader("tracker_transfer_account_labels", loader)
    assert spec is not None and spec.loader is not None
    tracker = importlib.util.module_from_spec(spec)
    loader.exec_module(tracker)
    monkeypatch.setattr(
        tracker,
        "list_instances",
        lambda: [
            {
                "id": 2,
                "label": "work",
                "account": "work@example.com",
                "logged_in": True,
                "selected": True,
            }
        ],
    )

    options = tracker._transfer_codex_instance_options()

    assert options == [("CX2 — work — logged in", 2, True)]
    assert "work@example.com" not in options[0][0]


def test_transfer_model_options_use_shared_provider_catalogs(monkeypatch):
    """Transfer rows retain catalog labels and highlight configured models in every catalog.

    Parameters: monkeypatch - scoped runtime model configuration.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    import importlib.util
    from importlib.machinery import SourceFileLoader

    tracker_path = Path(__file__).resolve().parents[1] / "scripts" / "codex-agent-tracker"
    loader = SourceFileLoader("tracker_transfer_model_menu", str(tracker_path))
    spec = importlib.util.spec_from_loader("tracker_transfer_model_menu", loader)
    assert spec is not None and spec.loader is not None
    tracker = importlib.util.module_from_spec(spec)
    loader.exec_module(tracker)
    configured = {
        "codex": "gpt-6.2-astra",
        "openrouter": "stealth/ox-alpha",
        "cline": "provider/cline-fixture",
        "qwen": "local-fixture",
        "opencode": "provider/opencode-fixture",
    }
    monkeypatch.setenv("CLINE_MODEL", "provider/cline-fixture")
    monkeypatch.setenv("QWEN_CODEX_LMSTUDIO_MODEL", "local-fixture")
    monkeypatch.setenv("OPENCODE_MODEL", "provider/opencode-fixture")
    monkeypatch.setattr(
        tracker,
        "default_model_for_kind",
        lambda kind: configured.get(kind, ""),
    )

    options = tracker._transfer_model_options()

    assert (
        "GPT-6.2 Astra — previous flagship; ultra reasoning",
        "gpt-6.2-astra",
        True,
    ) in options["ca"]
    assert ("Gemini 4 Neon", "gemini-4-neon-medium", True) in options["aa"]
    assert ("GLM-5.3", "glm-5-3", False) in options["va"]
    assert options["oa"][0] == (
        "Configured — stealth/ox-alpha",
        "stealth/ox-alpha",
        True,
    )
    assert any(
        model == "fable[1m]"
        for _label, model, _selected in options["cca"]
    )
    assert ("Configured Cline model", "provider/cline-fixture", True) in options["cla"]
    assert ("Configured Local model", "local-fixture", True) in options["qa"]
    assert ("Configured OpenCode model", "provider/opencode-fixture", True) in options["oca"]
    print(None)


def test_transfer_effort_options_follow_provider_and_model_limits():
    """Reasoning rows come from shared capabilities and mark provider defaults.

    Parameters: none.
    Returns: None.
    """
    print(f"parameters=none")
    import importlib.util
    from importlib.machinery import SourceFileLoader

    tracker_path = Path(__file__).resolve().parents[1] / "scripts" / "codex-agent-tracker"
    loader = SourceFileLoader("tracker_transfer_effort_menu", str(tracker_path))
    spec = importlib.util.spec_from_loader("tracker_transfer_effort_menu", loader)
    assert spec is not None and spec.loader is not None
    tracker = importlib.util.module_from_spec(spec)
    loader.exec_module(tracker)

    gpt6 = tracker._transfer_effort_options("ca", "gpt-6-astra")

    assert [row[1] for row in tracker._transfer_effort_options("va", "glm-5-3")] == ["low", "high", "max"]
    assert tracker._transfer_effort_options("va", "") == []
    assert gpt6[0] == ("Low", "low", False)
    assert [value for _label, value, selected in gpt6 if selected] == ["medium"]
    assert [value for _label, value, _selected in gpt6][-2:] == ["max", "ultra"]
    assert tracker._transfer_effort_options("ga", "grok-composer-2.5-fast") == []
    assert tracker._transfer_effort_options("cca", "opus[1m]")[-1][1] == "max"
    print(None)
