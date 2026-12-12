"""Cross-harness contracts for cached image inputs from Phrase Automation."""

from __future__ import annotations

import importlib.util
import json
import sys
from contextlib import contextmanager
from importlib.machinery import SourceFileLoader
from pathlib import Path
from types import SimpleNamespace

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


@pytest.mark.parametrize("command", ("ca", "cca", "ga", "cla", "oa", "na", "qa", "oca", "va"))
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


@pytest.mark.parametrize("command", ("ca", "cca", "ga", "cla", "oa", "na", "qa", "oca", "va"))
@pytest.mark.parametrize("clipboard_flag", ("-i", "--image-clipboard"))
def test_fresh_harness_parsers_accept_clipboard_image(command, clipboard_flag):
    """Accept the explicit clipboard shortcut on every fresh launcher parser.

    Parameters: command - launcher command; clipboard_flag - clipboard option spelling.
    Returns: None.
    """
    print(f"command={command}, clipboard_flag={clipboard_flag}")
    tracker = load_tracker()
    parser = tracker._build_parser()
    subparsers = next(action.choices for action in parser._actions if action.choices)
    action = next(
        action
        for action in subparsers[command]._actions
        if "--image-clipboard" in action.option_strings
    )
    assert "-i" in action.option_strings
    assert "-ic" not in action.option_strings
    args = tracker.parse_args([command, clipboard_flag, "inspect", "this", "image"])

    assert args.image_clipboard is True
    assert args.prompt == ["inspect", "this", "image"]
    assert tracker.parse_args([command, clipboard_flag]).prompt == []
    print(None)


@pytest.mark.parametrize(
    ("wayland", "targets", "mime", "payload", "suffix"),
    (
        (False, b"UTF8_STRING\nimage/png\n", "image/png", b"\x89PNG\r\n\x1a\ncontent", ".png"),
        (True, b"text/plain\nimage/jpeg\n", "image/jpeg", b"\xff\xd8\xffcontent", ".jpg"),
    ),
)
def test_capture_clipboard_image_saves_private_file(
    tmp_path, monkeypatch, wayland, targets, mime, payload, suffix
):
    """X11 and Wayland image payloads are captured as exact bytes with private mode."""
    tracker = load_tracker()
    calls = []
    monkeypatch.setattr(tracker, "STATE_DIR", tmp_path)
    if wayland:
        monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
        backend = "wl-paste"
    else:
        monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
        backend = "xclip"
    monkeypatch.setattr(tracker.shutil, "which", lambda name: f"/usr/bin/{name}" if name == backend else None)

    def fake_run(argv, **kwargs):
        calls.append(argv)
        return SimpleNamespace(returncode=0, stdout=targets if len(calls) == 1 else payload)

    monkeypatch.setattr(tracker.subprocess, "run", fake_run)
    path = Path(tracker.capture_clipboard_image())

    assert path.parent == tmp_path / "clipboard-images"
    assert path.suffix == suffix
    assert path.read_bytes() == payload
    assert path.stat().st_mode & 0o777 == 0o600
    assert path.parent.stat().st_mode & 0o777 == 0o700
    assert mime in " ".join(calls[1])


def test_clipboard_image_failure_stops_dispatch_before_launch(monkeypatch, capsys):
    """Non-image clipboard contents never launch an agent or write a queue row."""
    tracker = load_tracker()
    calls = []
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setattr(tracker.shutil, "which", lambda name: "/usr/bin/xclip" if name == "xclip" else None)
    monkeypatch.setattr(
        tracker.subprocess,
        "run",
        lambda argv, **kwargs: SimpleNamespace(returncode=0, stdout=b"UTF8_STRING\ntext/plain\n"),
    )
    args = tracker.parse_args(["qa", "--image-clipboard", "inspect", "clipboard"])
    args.func = lambda _args: calls.append("launched") or 0

    assert tracker.run_cli(args) == 1
    assert calls == []
    assert "no PNG or JPEG image" in capsys.readouterr().err


def test_invalid_clipboard_image_is_not_saved(tmp_path, monkeypatch):
    """Advertised image MIME alone cannot turn arbitrary clipboard bytes into a file."""
    tracker = load_tracker()
    calls = []
    monkeypatch.setattr(tracker, "STATE_DIR", tmp_path)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setattr(tracker.shutil, "which", lambda name: "/usr/bin/xclip" if name == "xclip" else None)

    def fake_run(argv, **kwargs):
        calls.append(argv)
        return SimpleNamespace(returncode=0, stdout=b"image/png\n" if len(calls) == 1 else b"not an image")

    monkeypatch.setattr(tracker.subprocess, "run", fake_run)

    with pytest.raises(ValueError, match="PNG data is invalid"):
        tracker.capture_clipboard_image()
    assert not (tmp_path / "clipboard-images").exists()


def test_clipboard_image_is_resolved_before_queued_launch(monkeypatch):
    """The queued runtime receives a stable path even if the clipboard changes."""
    tracker = load_tracker()
    captured = []
    monkeypatch.setattr(tracker, "capture_clipboard_image", lambda: "/cache/clipboard.png")
    args = tracker.parse_args(["qa", "--image-clipboard", "inspect", "this", "image"])
    args.func = lambda parsed: captured.append((parsed.images, parsed.prompt)) or 0

    assert tracker.run_cli(args) == 0
    assert captured == [(["/cache/clipboard.png"], ["inspect", "this", "image"])]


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
            "inspect both images, then explain",
            [first, second],
        )
        assert command == [
            f"/{kind}",
            "--image",
            first,
            "--image",
            second,
            "--",
        ]
        assert prompt == "inspect both images, then explain"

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

    command, prompt = tracker.apply_image_inputs(
        "vibe",
        ["/vibe"],
        "inspect both images",
        [first, second],
    )
    assert command == ["/vibe"]
    assert prompt.startswith("inspect both images")
    assert "user-provided image attachments" in prompt
    assert f"- @{first}" in prompt and f"- @{second}" in prompt


def test_vibe_mentions_quote_paths_with_spaces(tmp_path):
    """Vibe @-mentions quote whitespace paths the way its own picker does."""
    tracker = load_tracker()
    plain = str((tmp_path / "screen.png").resolve())
    spaced = str((tmp_path / "my screenshot.png").resolve())

    assert tracker._vibe_image_mention(plain) == f"@{plain}"
    assert tracker._vibe_image_mention(spaced) == f"@'{spaced}'"

    command, prompt = tracker.apply_image_inputs(
        "vibe", ["/vibe"], "inspect", [spaced]
    )
    assert command == ["/vibe"]
    assert f"- @'{spaced}'" in prompt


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

    for kind in ("codex", "openrouter", "nvidia", "claude", "cline", "grok", "vibe"):
        tracker.launch_agent(
            kind,
            "inspect this screenshot, then explain",
            interactive=kind in {"cline", "grok"},
            image_paths=[image],
        )

    native = {kind: command for kind, command in launches[:3]}
    for kind in ("codex", "openrouter", "nvidia"):
        assert native[kind][-4:] == ["--image", image, "--", "inspect this screenshot, then explain"]
    for kind, command in launches[3:]:
        assert "--image" not in command
        assert image in command[-1]
    vibe_command = dict(launches)["vibe"]
    assert f"@{image}" in vibe_command[-1]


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


@pytest.mark.parametrize(("launcher", "options", "expected"), [
    ("aa", ["-i"], "/goal Inspect this image"),
    ("ag", ["--image-clipboard", "-ng"], "Inspect this image"),
    ("ag", ["--image", "first", "--image", "second"], "/goal Inspect this image"),
    ("aa", ["-i"], ""),
    ("aa", [], "/goal Inspect this image"),
])
def test_antigravity_launcher_passes_image_inputs(monkeypatch, tmp_path, launcher, options, expected):
    """Carry attachments separately from the native startup prompt through aa/ag.

    Parameters: monkeypatch - runtime isolation; tmp_path - isolated image files;
        launcher - ACC shortcut; options - launcher options; expected - initial prompt.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} launcher={launcher} options={options} expected={expected}")
    tracker = load_tracker()
    images = [tmp_path / "test image.png", tmp_path / "test image.jpg"]
    for image in images:
        image.touch()
    launches = []
    monkeypatch.setattr(tracker, "goal_default_enabled", lambda: True)
    monkeypatch.setattr(tracker, "capture_clipboard_image", lambda: str(images[0]))
    monkeypatch.setattr(tracker, "set_launch_prompt_title", lambda *args: None)
    monkeypatch.setattr(tracker, "resolve_project_root", lambda *args: str(tmp_path))
    monkeypatch.setattr(tracker, "attach_phrase_automation_linkage", lambda *args, **kwargs: None)
    monkeypatch.setattr(tracker, "exec_agent_command",
                        lambda kind, path, env, command: launches.append((kind, command)))
    replacements = {"first": str(images[0]), "second": str(images[1])}
    prompt = ["Inspect", "this", "image"] if expected else []
    assert tracker.main([launcher, *[replacements.get(arg, arg) for arg in options], *prompt]) == 127
    kind, argv = launches[0]
    assert kind == "antigravity"
    assert argv[-2:] == ["-i", expected]
    if options:
        assert argv[1].startswith("--acc-initial-images=")
        count = 2 if "--image" in options else 1
        assert json.loads(argv[1].split("=", 1)[1]) == [str(path) for path in images[:count]]
        from tracker_sessions import antigravity_restore_options

        prefix, _ = antigravity_restore_options(argv)
        assert prefix == [argv[0], *argv[2:-2]]
    else:
        assert not any(arg.startswith("--acc-initial-images=") for arg in argv)
    print(None)
