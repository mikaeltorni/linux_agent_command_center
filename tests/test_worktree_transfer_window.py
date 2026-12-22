"""test_worktree_transfer checks: window scenarios (split from tests/test_worktree_transfer.py)."""

from __future__ import annotations
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
import pytest
from worktree_transfer import TRANSFER_READ_HISTORY_INSTRUCTION, TRANSFER_USER_INSTRUCTION_HEADER, TRANSFER_WORKTREE_INSTRUCTION_TEMPLATE, build_transfer_prompt, capture_session_transcript, harness_kind, prepare_transfer_plan, transfer_launch_allowed, write_transfer_transcript


@pytest.mark.parametrize("confirm", [False, True])
@pytest.mark.parametrize(
    ("source_kind", "target", "account", "status_age"),
    [("codex", "va", None, 0), ("vibe", "ca", 1, 0), ("vibe", "ca", 2, 0),
     ("vibe", None, None, 3600)],
)
def test_transfer_window_uses_desktop_picker_before_launch(
    monkeypatch, tmp_path, confirm, source_kind, target, account, status_age,
):
    """Cancel without opening a console or confirm exactly one receiver.

    Parameters: monkeypatch - launch overrides; tmp_path - isolated tracker state;
        confirm - whether the user selects; source_kind - focused runtime;
        target - expected destination harness or None; account - expected CX pin;
        status_age - age of the poller snapshot in seconds.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} confirm={confirm} source_kind={source_kind} target={target} account={account} status_age={status_age}")
    import importlib.util
    import json
    import time
    from importlib.machinery import SourceFileLoader

    tracker_path = Path(__file__).resolve().parents[1] / "scripts" / "codex-agent-tracker"
    loader = SourceFileLoader("tracker_transfer_window", str(tracker_path))
    spec = importlib.util.spec_from_loader("tracker_transfer_window", loader)
    assert spec is not None and spec.loader is not None
    tracker = importlib.util.module_from_spec(spec)
    loader.exec_module(tracker)
    monkeypatch.setattr(tracker, "STATE_DIR", tmp_path)
    monkeypatch.setattr(
        tracker,
        "resolve_transfer_session_by_window_title",
        lambda title: {
            "id": "source-id",
            "summary": "Provider migration",
            "kind": source_kind,
            "transfer_worktree": "/repo/.worktrees/demo",
        }
        if title == "AI - Demo - old provider"
        else None,
    )
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    state_dir = tmp_path / "agentic-cli-status"
    state_dir.mkdir()
    (state_dir / "status.json").write_text(json.dumps({
        "generated_at": time.time() - status_age,
        "clis": {
            "vibe": {"enabled": True, "available": True, "windows": [
                {"label": "month", "used_percent": 50},
            ]},
            "grok": {"enabled": False, "available": True},
            "claude_code": {"enabled": True, "available": False},
            "openrouter": {"enabled": True, "available": True, "stale": True},
            "codex": {
                "enabled": True, "available": True,
                "instances": [
                    {"id": 1, "available": True, "authenticated": True, "windows": [
                        {"label": "5h", "used_percent": 100},
                        {"label": "week", "used_percent": 0},
                    ]},
                    {"id": 2, "available": True, "authenticated": True, "windows": [
                        {"label": "5h", "used_percent": 100, "resets_at": time.time() - 10},
                        {"label": "week", "used_percent": None},
                    ]},
                    {"id": 3, "available": True, "authenticated": False},
                    {"id": 4, "available": True, "authenticated": True},
                ],
            },
        },
    }), encoding="utf-8")
    monkeypatch.setattr(tracker, "list_instances", lambda: [
        {"id": instance, "label": "work", "logged_in": instance != 4}
        for instance in (1, 2, 3, 4)
    ])
    events = []

    selection = ("gpt-6.1-sol", "max") if target == "ca" else (None, None)

    def pick(title, destinations, models, efforts, capture_image):
        """Check the offered cross-harness rows and simulate a selection.

        Parameters: title - menu title; destinations - displayed choices; models - catalog; efforts - tier lookup;
            capture_image - clipboard image reader.
        Returns: the selected harness, account, instructions, model, effort and images, or None.
        """
        print(f"title={title} destinations={destinations} models={models} efforts={efforts} capture_image={capture_image}")
        assert title == "Transfer Provider migration"
        assert capture_image is tracker.capture_clipboard_image
        expected = {
            "codex": [("va", None)], "vibe": [("ca", 1), ("ca", 2)],
        }[source_kind] if target else []
        assert [(row[1], row[2]) for row in destinations] == expected
        if target and source_kind == "codex":
            assert [row[3] for row in destinations] == [[("monthly", 50)]]
        elif target:
            assert [row[3] for row in destinations] == [[("5h", 0), ("weekly", 100)], [("5h", 100)]]
        events.append("menu")
        if target == "ca":
            assert "gpt-6.1-sol" in [row[1] for row in models[target]]
            assert [row[1] for row in efforts(target, "gpt-6.1-sol")] == [
                "low", "medium", "high", "xhigh", "max",
            ]
        result = (target, account, "Continue here", *selection, ["/cache/shot.png"]) if confirm and target else None
        print(result)
        return result

    def launch(session_id, harness, prompt, codex_instance, model, effort, image_paths):
        """Capture the existing transfer pipeline's dispatch.

        Parameters: session_id - source id; harness - receiver; prompt - guidance;
            codex_instance - CX account; model - model override; effort - effort override; image_paths - attached images.
        Returns: transfer status.
        """
        print(f"session_id={session_id} harness={harness} prompt={prompt} codex_instance={codex_instance} model={model} effort={effort} image_paths={image_paths}")
        events.append((session_id, harness, prompt, codex_instance, model, effort, image_paths))
        assert "KITTY_WINDOW_ID" not in tracker.os.environ
        print(0)
        return 0

    monkeypatch.setenv("KITTY_WINDOW_ID", "34")
    monkeypatch.setattr(tracker, "pick_focused_transfer_destination", pick, raising=False)
    monkeypatch.setattr(tracker, "_launch_transfer_selection", launch)
    monkeypatch.setattr(
        tracker, "spawn_terminal_with_command",
        lambda *_args, **_kwargs: pytest.fail("the picker opened a terminal"),
    )

    result = tracker.cmd_transfer_window(
        tracker.parse_args(
            ["transfer-window", "--title", "AI - Demo - old provider"]
        )
    )

    assert result == 0
    assert events == (
        ["menu", ("source-id", target, "Continue here", account, *selection, ["/cache/shot.png"])]
        if confirm and target else ["menu"]
    )
    print(None)


def test_focused_transfer_quota_markup_uses_shared_gradient():
    """Render exhausted, intermediate, full and unknown limits distinctly.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    from tracker_sessions import focused_transfer_quota_markup

    markup = focused_transfer_quota_markup([("5h", 0), ("weekly", 50), ("monthly", 100)])
    for label, percentage, color in [
        ("5h", 0, "#ff0000"), ("weekly", 50, "#f8e45c"), ("monthly", 100, "#8ff0a4"),
    ]:
        assert f'background="{color}"> {label} {percentage}% </span>' in markup
    assert focused_transfer_quota_markup([]) == "Usage unavailable"
    print(None)


def test_transfer_window_ignores_duplicate_until_closed(monkeypatch, tmp_path):
    """Keep a single transfer active for a source and release it on close.

    Parameters: monkeypatch - collaborator fixture; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from importlib.machinery import SourceFileLoader

    tracker_path = Path(__file__).resolve().parents[1] / "scripts" / "codex-agent-tracker"
    loader = SourceFileLoader("tracker_transfer_window_lock", str(tracker_path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    tracker = importlib.util.module_from_spec(spec)
    loader.exec_module(tracker)
    monkeypatch.setattr(tracker, "STATE_DIR", tmp_path)
    monkeypatch.setattr(
        tracker, "resolve_transfer_session_by_window_title",
        lambda title: {"id": "source-id", "kind": "codex"},
    )
    args = tracker.parse_args(["transfer-window", "--title", "Source window"])
    launches = []

    def pick(title, destinations, models, efforts, capture_image):
        """Simulate a still-open transfer and press its hotkey again.

        Parameters: title - menu title; destinations - displayed choices; models - catalog; efforts - tier lookup;
            capture_image - clipboard image reader.
        Returns: None to close the menu.
        """
        print(f"title={title} destinations={destinations} models={models} efforts={efforts} capture_image={capture_image}")
        launches.append(title)
        if len(launches) == 1:
            assert tracker.cmd_transfer_window(args) == 0
        print(None)

    monkeypatch.setattr(tracker, "pick_focused_transfer_destination", pick, raising=False)
    assert tracker.cmd_transfer_window(args) == 0
    assert len(launches) == 1
    assert tracker.cmd_transfer_window(args) == 0
    assert len(launches) == 2
    print(None)


def test_transfer_window_refuses_unknown_title(monkeypatch, capsys):
    """A non-ACC focused terminal cannot be used as an accidental source."""
    import importlib.util
    from importlib.machinery import SourceFileLoader

    tracker_path = Path(__file__).resolve().parents[1] / "scripts" / "codex-agent-tracker"
    loader = SourceFileLoader("tracker_transfer_window_missing", str(tracker_path))
    spec = importlib.util.spec_from_loader("tracker_transfer_window_missing", loader)
    assert spec is not None and spec.loader is not None
    tracker = importlib.util.module_from_spec(spec)
    loader.exec_module(tracker)
    monkeypatch.setattr(
        tracker, "resolve_transfer_session_by_window_title", lambda _title: None
    )
    monkeypatch.setattr(
        tracker,
        "spawn_terminal_with_command",
        lambda *_args, **_kwargs: pytest.fail("must not open a terminal"),
    )

    args = tracker.parse_args(["transfer-window", "--title", "plain shell"])
    assert tracker.cmd_transfer_window(args) == 2
    assert "no ACC session matches focused window title" in capsys.readouterr().err


def test_transfer_window_reopens_after_receiver_console_detaches(monkeypatch, tmp_path):
    """Block a repeat while the exact linked receiver's console is attached.

    Parameters: monkeypatch - launch and client fixtures; tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import importlib.util
    from importlib.machinery import SourceFileLoader

    import tracker_sessions

    tracker_path = Path(__file__).resolve().parents[1] / "scripts" / "codex-agent-tracker"
    loader = SourceFileLoader("tracker_transfer_receiver_guard", str(tracker_path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    tracker = importlib.util.module_from_spec(spec)
    loader.exec_module(tracker)
    monkeypatch.setattr(tracker, "STATE_DIR", tmp_path)
    monkeypatch.setattr(tracker, "resolve_transfer_session_by_window_title", lambda title: {
        "id": title, "kind": "codex", "tmux_name": f"acc-{title}",
    })
    tracker_sessions.record_session(
        kind="vibe", project_path=str(tmp_path), project_name="Demo",
        summary="Receiver", tmux_name="acc-receiver", session_id="receiver",
        launch_env={tracker.ACC_TRANSFER_SOURCE_TMUX_ENV: "acc-source"},
    )
    clients = {"acc-receiver": [(99, "/dev/pts/99")]}
    monkeypatch.setattr(tracker_sessions, "_tmux_client_sessions", lambda: clients)
    menu_titles = []
    monkeypatch.setattr(tracker, "pick_focused_transfer_destination",
                        lambda title, destinations, *_, **_options: menu_titles.append(title))
    source = tracker.parse_args(["transfer-window", "--title", "source"])
    other = tracker.parse_args(["transfer-window", "--title", "other"])
    assert tracker.cmd_transfer_window(source) == 0
    assert menu_titles == []
    assert tracker.cmd_transfer_window(other) == 0
    assert menu_titles == ["Transfer other"]
    clients.clear()
    assert tracker.cmd_transfer_window(source) == 0
    assert menu_titles == ["Transfer other", "Transfer source"]
    print(None)


@pytest.mark.parametrize("clipboard_ok", [True, False])
@pytest.mark.parametrize("entrypoint", ["copy-window", "transfer"])
@pytest.mark.parametrize("has_transcript", [True, False])
def test_copy_window_exports_transfer_prompt_without_launching(
    monkeypatch, tmp_path, clipboard_ok, entrypoint, has_transcript,
):
    """Copy exports F6 context, never launch argv or source-closing authority."""
    import importlib.util
    from importlib.machinery import SourceFileLoader

    tracker_path = Path(__file__).resolve().parents[1] / "scripts" / "codex-agent-tracker"
    loader = SourceFileLoader("tracker_copy_window", str(tracker_path))
    spec = importlib.util.spec_from_loader("tracker_copy_window", loader)
    assert spec is not None and spec.loader is not None
    tracker = importlib.util.module_from_spec(spec)
    loader.exec_module(tracker)
    source = {
        "id": "source-id",
        "tmux_name": "acc-source",
        "transfer_worktree": str(tmp_path),
        "copy_prompt": "obsolete original prompt",
        "launch_command": ["bash", "-c", "LIVE=wrong-shell-command"],
    }
    monkeypatch.setattr(tracker, "resolve_transfer_session", lambda _id: source)
    import worktree_transfer
    monkeypatch.setattr(
        worktree_transfer, "capture_session_transcript",
        lambda session: "user: finish the parser\nassistant: regression test still pending"
        if has_transcript else None,
    )
    monkeypatch.setattr(
        tracker, "annotate_agent_prompt", lambda kind, prompt: prompt + "\n\nselected skills",
    )
    monkeypatch.setattr(tracker, "append_log", lambda _message: None)
    monkeypatch.setattr(
        tracker,
        "resolve_transfer_session_by_window_title",
        lambda title: source
        if title == "AI - Demo - codex"
        else None,
    )
    copied: list[str] = []
    notified: list[bool] = []
    monkeypatch.setattr(
        tracker,
        "copy_prompt_to_clipboard",
        lambda prompt: copied.append(prompt) or clipboard_ok,
    )
    monkeypatch.setattr(
        tracker,
        "notify_prompt_copied",
        lambda: notified.append(True) or True,
    )
    monkeypatch.setattr(
        tracker,
        "spawn_terminal_with_command",
        lambda *_args, **_kwargs: pytest.fail("copy must not open a terminal"),
    )
    for name in ("launch_agent", "mark_phrase_automation_note_transferred", "_clear_inherited_transfer_identity"):
        monkeypatch.setattr(tracker, name, lambda *a, **kw: pytest.fail("copy changed source state"))
    original_cwd = Path.cwd()

    args = tracker.parse_args(
        ["copy-window", "--title", "AI - Demo - codex"] if entrypoint == "copy-window"
        else ["transfer", "--source-session", "source-id", "--copy"]
    )
    result = args.func(args)

    assert Path.cwd() == original_cwd
    if not has_transcript:
        assert result == 2
        assert copied == notified == []
        return
    assert result == (0 if clipboard_ok else 1)
    assert len(copied) == 1
    transcript_path = next((tmp_path / "tmp").glob("transfer-transcript*"))
    assert "regression test still pending" in transcript_path.read_text()
    assert copied[0] == build_transfer_prompt(
        worktree_path=str(tmp_path), transcript_path=str(transcript_path), close_source=False,
    ) + "\n\nselected skills"
    assert "close-transfer-source" not in copied[0]
    assert "wrong-shell-command" not in copied[0]
    assert notified == ([True] if clipboard_ok else [])


def test_copy_window_refuses_unknown_title(monkeypatch, capsys):
    """A non-ACC focused terminal cannot be copied accidentally."""
    import importlib.util
    from importlib.machinery import SourceFileLoader

    tracker_path = Path(__file__).resolve().parents[1] / "scripts" / "codex-agent-tracker"
    loader = SourceFileLoader("tracker_copy_window_missing", str(tracker_path))
    spec = importlib.util.spec_from_loader("tracker_copy_window_missing", loader)
    assert spec is not None and spec.loader is not None
    tracker = importlib.util.module_from_spec(spec)
    loader.exec_module(tracker)
    monkeypatch.setattr(
        tracker, "resolve_transfer_session_by_window_title", lambda _title: None
    )

    args = tracker.parse_args(["copy-window", "--title", "plain shell"])
    assert tracker.cmd_copy_window(args) == 2
    assert "no ACC session matches focused window title" in capsys.readouterr().err


@pytest.mark.parametrize("command", ["transfer-window", "copy-window"])
def test_desktop_window_action_resolves_only_the_supplied_session(monkeypatch, command):
    """Use the exact taskbar source for desktop transfer and copy.
    Parameters: monkeypatch - isolated dependency replacements; command - desktop public command.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} command={command}")
    import importlib.util
    from unittest.mock import Mock
    from importlib.machinery import SourceFileLoader

    tracker_path = Path(__file__).resolve().parents[1] / "scripts" / "codex-agent-tracker"
    loader = SourceFileLoader("tracker_exact_window_source", str(tracker_path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    tracker = importlib.util.module_from_spec(spec)
    loader.exec_module(tracker)
    picked = Mock(return_value=0)
    copied = Mock(return_value=0)
    resolve_title = Mock(side_effect=AssertionError("Must not use the focused title"))
    source = {"id": "hover-exact", "summary": "Same title as another console"}
    monkeypatch.setattr(tracker, "get_session", lambda session_id: source if session_id == source["id"] else None)
    monkeypatch.setattr(tracker, "resolve_transfer_session_by_window_title", resolve_title)
    monkeypatch.setattr(tracker, "_show_focused_transfer", picked)
    monkeypatch.setattr(tracker, "cmd_transfer", copied)

    args = tracker.parse_args([command, "--session-id", "hover-exact"])
    assert args.func(args) == 0
    if command == "transfer-window":
        picked.assert_called_once_with(source)
        copied.assert_not_called()
    else:
        sent = copied.call_args.args[0]
        assert (sent.source_session, sent.copy_only) == ("hover-exact", True)
        picked.assert_not_called()

    missing = tracker.parse_args([command, "--session-id", "missing"])
    assert missing.func(missing) == 2
    assert picked.call_count + copied.call_count == 1
    resolve_title.assert_not_called()
    print(None)


def test_desktop_antigravity_tier(monkeypatch, tmp_path):
    """Send the selected native tier through the desktop command.
    Parameters: monkeypatch - isolated receiver; tmp_path - lock directory.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import runpy
    module = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/codex-agent-tracker"))
    command = module["cmd_transfer_window"]
    launches = []
    monkeypatch.setitem(command.__globals__, "STATE_DIR", tmp_path)
    monkeypatch.setitem(command.__globals__, "get_session", lambda sid: {"id": sid, "kind": "vibe"})
    monkeypatch.setitem(command.__globals__, "_focused_transfer_destinations",
                        lambda kind: [("Google Antigravity", "aa", None, [])])
    monkeypatch.setitem(command.__globals__, "pick_focused_transfer_destination",
                        lambda *_, **_options: ("aa", None, "", "gemini-4-neon-medium", "high", ["/cache/shot.png"]))
    monkeypatch.setitem(command.__globals__, "cmd_transfer", lambda args: launches.append(args) or 0)
    assert command(module["parse_args"](["transfer-window", "--session-id", "demo"])) == 0
    assert [(args.model, args.effort, args.images) for args in launches] == [
        ("gemini-4-neon-high", "", ["/cache/shot.png"])]
    print(None)
