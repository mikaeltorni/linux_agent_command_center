"""codex-agent-tracker — instruction injection, image inputs and EnvironmentCommands.
"""
#!/usr/bin/python3
import argparse
import json
import os
import shutil
import subprocess
import sys
import secrets
from pathlib import Path




def inject_programming_instructions(
    prompt: str,
    project_path: str,
    kind: str = "codex",
    append_log=None,
) -> str:
    """Retain the old helper signature while forwarding prompts unchanged.

    Older integrations and tests may still import this compatibility surface.
    Programming-prompt lifecycle changes are handled by :func:`cmd_programming_prompts`;
    launch paths must never append a harness command here.
    """
    del project_path, kind
    if append_log is not None:
        append_log("programming prompt launch injection disabled")
    return prompt


def existing_image_path(value: str) -> str:
    """Validate and canonicalize one ``--image`` argument.

    Parameters: value - user-supplied local image path.
    Returns: absolute, symlink-resolved path to a regular file.

    Raises:
        argparse.ArgumentTypeError: If the path is missing or is not a file.
    """
    print("value=<private path>", file=sys.stderr)
    candidate = Path(value).expanduser()
    try:
        resolved = candidate.resolve(strict=True)
    except (OSError, RuntimeError):
        append_log("image input rejected reason=missing")
        raise argparse.ArgumentTypeError(
            f"image file does not exist: {value}"
        ) from None
    if not resolved.is_file():
        append_log("image input rejected reason=not_file")
        raise argparse.ArgumentTypeError(f"image path is not a file: {value}")
    print("result=<private path>", file=sys.stderr)
    return str(resolved)


def capture_clipboard_image() -> str:
    """Save a PNG or JPEG clipboard image for one fresh agent launch.

    The image lives in private tracker state so a queued agent can read it even
    after the user copies something else. Returns its absolute path, or raises
    ``ValueError`` with a user-facing reason before any agent starts.
    Parameters: none.
    Returns: the private image file path.
    """
    print("parameters=none", file=sys.stderr)
    if os.environ.get("WAYLAND_DISPLAY"):
        backends = (
            ("wl-paste", ("--list-types",), ("--no-newline", "--type")),
            ("xclip", ("-selection", "clipboard", "-t", "TARGETS", "-o"), None),
        )
    else:
        backends = (
            ("xclip", ("-selection", "clipboard", "-t", "TARGETS", "-o"), None),
            ("wl-paste", ("--list-types",), ("--no-newline", "--type")),
        )
    selected = None
    for name, list_types, read_type in backends:
        executable = shutil.which(name)
        if executable:
            selected = (executable, name, list_types, read_type)
            break
    if not selected:
        raise ValueError("clipboard reader not found; install xclip or wl-clipboard")
    executable, name, list_types, read_type = selected
    try:
        types_result = subprocess.run(
            [executable, *list_types],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=5,
            check=False,
        )
        if types_result.returncode != 0:
            raise ValueError("could not read clipboard image types")
        advertised = set(types_result.stdout.decode("ascii", "ignore").split())
        image_type = next(
            (mime for mime in ("image/png", "image/jpeg") if mime in advertised), None
        )
        if image_type is None:
            raise ValueError("no PNG or JPEG image is on the clipboard")
        if name == "xclip":
            image_command = [
                executable, "-selection", "clipboard", "-t", image_type, "-o"
            ]
        else:
            image_command = [executable, *read_type, image_type]
        image_result = subprocess.run(
            image_command,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError("could not read the clipboard image") from exc
    if image_result.returncode != 0:
        raise ValueError("could not read the clipboard image")
    payload = image_result.stdout
    if not payload or len(payload) > MAX_CLIPBOARD_IMAGE_BYTES:
        raise ValueError("clipboard image is empty or exceeds 20 MiB")
    if image_type == "image/png" and not payload.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("clipboard PNG data is invalid")
    if image_type == "image/jpeg" and not payload.startswith(b"\xff\xd8\xff"):
        raise ValueError("clipboard JPEG data is invalid")
    extension = ".png" if image_type == "image/png" else ".jpg"
    image_dir = STATE_DIR / "clipboard-images"
    try:
        image_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        image_path = image_dir / f"{secrets.token_hex(16)}{extension}"
        file_descriptor = os.open(
            image_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600
        )
        with os.fdopen(file_descriptor, "wb") as output:
            output.write(payload)
    except OSError as exc:
        raise ValueError("could not save the clipboard image") from exc
    append_log(f"clipboard image saved mime={image_type} bytes={len(payload)}")
    print("result=<private path>", file=sys.stderr)
    return str(image_path)


def _vibe_image_mention(path: str) -> str:
    """Render one absolute image path as a Vibe ``@`` file mention.

    Vibe turns an @-mentioned image file in the prompt into a native image
    attachment; bare paths stay plain text. Paths with whitespace are quoted
    the way Vibe's own mention picker inserts them.

    Parameters: path - validated absolute image path.
    Returns: the @-mention token for the prompt.
    """
    print("path=<private>", file=sys.stderr)
    result = acc_native.call(None, "provider_launch", action="mention", path=path)
    print("result=<private mention>", file=sys.stderr)
    return result


def apply_image_inputs(
    kind: str,
    command: list[str],
    prompt: str,
    image_paths: list[str],
) -> tuple[list[str], str]:
    """Apply cached images to a runtime command without forking launch paths.

    Codex-derived runtimes receive their native repeatable ``--image`` option.
    Their image option accepts multiple values, so ``--`` ends that option
    before the launch path appends the positional prompt. Vibe receives
    ``@``-mentions of each absolute cache path so its image files become native
    attachments. Antigravity receives a launch-only attachment argument consumed
    by its interactive terminal bridge. Other harnesses receive a plain prompt appendix directing
    their built-in file/image reader to each absolute cache path.

    Parameters: kind - ACC runtime kind; command - command prefix before the prompt or resume subcommand; prompt - enriched agent prompt; image_paths - validated absolute image paths in user-selected order.
    Returns: a new ``(command, prompt)`` pair containing the image inputs.
    """
    print(f"kind={kind} command=<private> prompt=<private> image_paths=<private>", file=sys.stderr)
    index, operands, suffix, mode = acc_native.call(
        None, "provider_launch", action="images", kind=kind,
        native=kind in NATIVE_IMAGE_INPUT_KINDS, paths=image_paths or [],
        header=IMAGE_CONTEXT_HEADER, initial=INITIAL_IMAGES_OPTION,
    )
    updated_command = list(command)
    if index is None:
        updated_command.extend(operands)
    else:
        updated_command[index:index] = operands
    if mode:
        verb = "prepared" if mode == "terminal" else "attached"
        append_log(f"image inputs {verb} kind={kind} count={len(image_paths)} mode={mode}")
    result = updated_command, prompt + suffix if suffix else prompt
    print("result=<private launch>", file=sys.stderr)
    return result


def _complete_harness_selector_parsers(subparsers) -> None:
    """Complete model and effort options on every shared harness frontend.

    Parameters: subparsers - dispatcher command parsers.
    Returns: None.
    """
    print(f"subparsers={object.__repr__(subparsers)}", file=sys.stderr)
    for profile in HARNESS_SELECTORS.values():
        for command in profile.commands:
            parser = subparsers.choices[command]
            parser.set_defaults(model_catalog=profile.catalog)
            if "--model" not in parser._option_string_actions:
                parser.add_argument("--model", default="")
            if command not in {"ccra", "clra"}:
                _attach_options(parser, [{"flags": "prompt_extras"}])
            destination = profile.effort_destination
            if not any(action.dest == destination for action in parser._actions):
                if destination == "opencode_variant":
                    _attach_options(parser, [{"flags": "opencode_variant"}])
                else:
                    _attach_options(parser, [{"flags": "reasoning_effort", "default": parser.get_default(destination)}])
            if destination not in parser._defaults:
                parser.set_defaults(**{destination: None})
    for command in ("va", "cap"):
        if command in subparsers.choices:
            _attach_options(subparsers.choices[command], [{"flags": "prompt_extras"}])
    for command in TRAILING_TITLE_COMMANDS:
        if command in subparsers.choices:
            subparsers.choices[command].acc_trailing_title = True
    print(None, file=sys.stderr)


def launch_note_text(
    args,
    raw_prompt: str,
    *,
    commit_mode: bool = False,
    resume: bool = False,
) -> str | None:
    """Return the prompt to register as a Phrase Automation note, or ``None``.

    Commit flows, resumes, and runs launched with ``-nn`` must not
    create a note; every other terminal launch registers its raw prompt.

    Parameters: args - parsed launch options; raw_prompt - original prompt;
        commit_mode - commit flow indicator; resume - conversation continuation indicator.
    Returns: the raw prompt or None when note creation is suppressed.
    """
    print(f"args=<private> raw_prompt=<private> commit_mode={commit_mode} resume={resume}", file=sys.stderr)
    if commit_mode or resume:
        print(None, file=sys.stderr)
        return None
    if getattr(args, "no_note", False):
        append_log("phrase-automation linkage skipped: -nn requested")
        print(None, file=sys.stderr)
        return None
    print("result=<private prompt>", file=sys.stderr)
    return raw_prompt


def cmd_w(args) -> int:
    """Exit 0 when the selected CLI window ids are already recorded done.

    Parameters: args - parsed dispatcher arguments with selector.
    Returns: 0 when those instances are done, otherwise 1.
    """
    print(f"args={args}")
    from acc_cli_windows import wait_for_selected_cli_windows

    code = wait_for_selected_cli_windows(getattr(args, "selector", None))
    print(code)
    return code


class EnvironmentCommands:
    """Register environment controls for automatic discovery in ACC help."""

    def __init__(self, subparsers):
        """Attach the registry to the dispatcher parser.

        Parameters: self - registry; subparsers - dispatcher subparser action.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} subparsers={subparsers}", file=sys.stderr)
        self.subparsers = subparsers
        print(None, file=sys.stderr)

    def add(self, name, description, handler, aliases=()):
        """Register one environment command and its help metadata.

        Parameters: self - registry; name - command name; description - help text; handler - dispatcher callback; aliases - alternate command names.
        Returns: the new argument parser for adding operands.
        """
        print(f"self={self} name={name} description={description} handler={handler} aliases={aliases}", file=sys.stderr)
        parser = self.subparsers.add_parser(name, help=description, aliases=list(aliases))
        parser.acc_environment_description = description
        parser.set_defaults(func=handler)
        print(parser, file=sys.stderr)
        return parser
