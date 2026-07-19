"""Cross-harness contracts for cached image inputs from Phrase Automation."""

from __future__ import annotations

import importlib.util
import sys
from contextlib import contextmanager
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
TRACKER = ROOT / "scripts" / "codex-agent-tracker"


def load_tracker():
    """Load the extensionless tracker dispatcher for isolated command tests."""
    name = "acc_image_input_tracker"
    sys.path.insert(0, str(ROOT / "scripts"))
    loader = SourceFileLoader(name, str(TRACKER))
    spec = importlib.util.spec_from_loader(name, loader)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("command", ("ca", "cca", "ga", "cla", "oa", "na", "qa", "oca"))
def test_fresh_harness_parsers_accept_repeated_images(tmp_path, command):
    """Every Phrase Automation harness accepts images before a multi-word prompt."""
    tracker = load_tracker()
    first = tmp_path / "first image.png"
    second = tmp_path / "second.jpg"
    first.write_bytes(b"png")
    second.write_bytes(b"jpg")

    args = tracker.parse_args(
        [
            command,
            "--image",
            str(first),
            "--image",
            str(second),
            "inspect",
            "both",
            "images",
        ]
    )

    assert args.images == [str(first.resolve()), str(second.resolve())]
    assert args.prompt == ["inspect", "both", "images"]


def test_missing_image_is_rejected_before_an_agent_launch(tmp_path, capsys):
    """A stale cache reference fails clearly instead of becoming prompt text."""
    tracker = load_tracker()

    with pytest.raises(SystemExit, match="2"):
        tracker.parse_args(["ga", "--image", str(tmp_path / "missing.png"), "inspect"])

    assert "image file does not exist" in capsys.readouterr().err


def test_codex_family_gets_native_images_and_other_harnesses_get_context(tmp_path):
    """Native Codex attachments and tool-readable fallback prompts share one helper."""
    tracker = load_tracker()
    first = str((tmp_path / "first.png").resolve())
    second = str((tmp_path / "second.png").resolve())

    for kind in ("codex", "qwen", "openrouter", "nvidia"):
        command, prompt = tracker.apply_image_inputs(
            kind,
            [f"/{kind}"],
            "inspect both images",
            [first, second],
        )
        assert command == [
            f"/{kind}",
            "--image",
            first,
            "--image",
            second,
        ]
        assert prompt == "inspect both images"

    for kind in ("claude", "cline", "grok", "opencode"):
        command, prompt = tracker.apply_image_inputs(
            kind,
            [f"/{kind}"],
            "inspect both images",
            [first, second],
        )
        assert command == [f"/{kind}"]
        assert prompt.startswith("inspect both images")
        assert "user-provided image attachments" in prompt
        assert first in prompt and second in prompt


def test_launch_agent_applies_images_before_runtime_prompt(tmp_path, monkeypatch):
    """The shared launcher applies image inputs to every non-OpenCode runtime."""
    tracker = load_tracker()
    image = str((tmp_path / "screen.png").resolve())
    launches = []

    @contextmanager
    def fake_locked_state():
        """Provide isolated launch state without touching tracker files."""
        yield {"agents": {}, "qwen_queue": [], "settings": {}}

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda _path: "Repo")
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda *_args: 1)
    monkeypatch.setattr(tracker, "agent_metadata_env", lambda *_args: {})
    monkeypatch.setattr(tracker, "attach_phrase_automation_linkage", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, _path, _env, command: launches.append((kind, command)),
    )

    for kind in ("codex", "openrouter", "nvidia", "claude", "cline", "grok"):
        tracker.launch_agent(
            kind,
            "inspect this screenshot",
            interactive=kind in {"cline", "grok"},
            image_paths=[image],
        )

    native = {kind: command for kind, command in launches[:3]}
    for kind in ("codex", "openrouter", "nvidia"):
        assert native[kind][-3:] == ["--image", image, "inspect this screenshot"]
    for kind, command in launches[3:]:
        assert "--image" not in command
        assert image in command[-1]


def test_qwen_queue_retains_images_until_the_gpu_slot_is_ready(tmp_path, monkeypatch):
    """Queued Local launches keep validated image paths with the pending turn."""
    tracker = load_tracker()
    image = str((tmp_path / "screen.png").resolve())
    state = {"agents": {}, "qwen_queue": [], "settings": {}}

    @contextmanager
    def fake_locked_state():
        """Expose one persistent queue state to the enqueue operation."""
        yield state

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda _path: "Repo")
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(tracker, "persisted_lmstudio_model", lambda: "")
    monkeypatch.setattr(tracker, "attach_phrase_automation_linkage", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(tracker, "wait_for_qwen_slot_and_exec", lambda _item_id: 0)

    assert tracker.queue_qwen_turn(
        "inspect this screenshot",
        image_paths=[image],
    ) == 0

    assert state["qwen_queue"][0]["image_paths"] == [image]


def test_opencode_builder_adds_tool_readable_image_context(tmp_path):
    """OpenCode's separate command builder receives the same image contract."""
    tracker = load_tracker()
    image = str((tmp_path / "screen.png").resolve())

    command = tracker.build_opencode_launch_command(
        prompt="inspect this screenshot",
        image_paths=[image],
    )

    assert "--prompt" in command
    assert image in command[-1]
