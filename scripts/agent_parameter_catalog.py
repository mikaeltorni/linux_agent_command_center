#!/usr/bin/env python3
"""Launcher parameter catalog and prompt helpers for Agent Command Center."""

from __future__ import annotations

import sys
from dataclasses import dataclass


NIGHT_MODE_PROMPT_SUFFIX = (
    "\n\n"
    "DO NOT ASK ANY QUESTIONS. We are running this overnight and it should be done by the morning."
)

TRAILING_TITLE_COMMANDS: tuple[str, ...] = (
    "ca", "cx", "aa", "ag", "va", "vx", "cca", "cla", "ga", "oa", "na", "qa", "oca", "ocr",
)


@dataclass(frozen=True)
class ParameterSpec:
    """Own one launcher parameter's flags, metavar, description, and registration contract."""

    flags: tuple[str, ...]
    dest: str
    description: str
    metavar: str = ""
    tooltip_description: str = ""
    trailing: bool = False
    commands: tuple[str, ...] = ()

    @property
    def primary_flag(self) -> str:
        """Return the canonical leading option string for this parameter.

        Parameters: self - parameter specification.
        Returns: first registered flag string.
        """
        print(f"self={object.__repr__(self)}", file=sys.stderr)
        result = self.flags[0]
        print(result, file=sys.stderr)
        return result

    @property
    def label(self) -> str:
        """Format flags and optional metavar for help tables and RCTRL tooltips.

        Parameters: self - parameter specification.
        Returns: display label such as '-nm/--night-mode' or '-t TITLE'.
        """
        print(f"self={object.__repr__(self)}", file=sys.stderr)
        joined = "/".join(self.flags)
        result = f"{joined} {self.metavar}".strip() if self.metavar else joined
        print(result, file=sys.stderr)
        return result

    @property
    def short_description(self) -> str:
        """Return the concise single-clause description used in compact tooltips.

        Parameters: self - parameter specification.
        Returns: tooltip_description when set, else the leading clause of description.
        """
        print(f"self={object.__repr__(self)}", file=sys.stderr)
        result = self.tooltip_description or self.description.split(";", 1)[0].strip()
        print(result, file=sys.stderr)
        return result


PARAMETER_SPECS: tuple[ParameterSpec, ...] = (
    ParameterSpec(
        flags=("--image",),
        dest="images",
        metavar="FILE",
        description="attach an image file to the prompt (repeatable)",
    ),
    ParameterSpec(
        flags=("-i", "--image-clipboard"),
        dest="image_clipboard",
        description="attach a clipboard PNG or JPEG image to the launch; Codex runtimes show it after prompt text on the same line",
    ),
    ParameterSpec(
        flags=("-g", "--goal"),
        dest="goal",
        description="force the default /goal prefix on",
    ),
    ParameterSpec(
        flags=("-ng", "--no-goal"),
        dest="no_goal",
        description="force the default /goal prefix off",
    ),
    ParameterSpec(
        flags=("-ns",),
        dest="no_skills",
        description="skip ACC-selected skill instructions for this run",
    ),
    ParameterSpec(
        flags=("-nn",),
        dest="no_note",
        description="do not create a Phrase Automation note for this launch",
    ),
    ParameterSpec(
        flags=("-nm", "--night-mode"),
        dest="night_mode",
        description="night mode: append DO NOT ASK ANY QUESTIONS overnight instruction to the end of the prompt",
    ),
    ParameterSpec(
        flags=("-sg", "--supergoal"),
        dest="supergoal_repo",
        metavar="REPO",
        description="run as a supergoal across repos; optional REPO argument",
    ),
    ParameterSpec(
        flags=("--model",),
        dest="model",
        metavar="MODEL",
        description="exact upstream model id passed to the runtime",
    ),
    ParameterSpec(
        flags=("--effort",),
        dest="reasoning_effort",
        metavar="TIER",
        description="explicit reasoning effort tier",
    ),
    ParameterSpec(
        flags=("-t",),
        dest="title_override",
        metavar="TITLE",
        description="override the AI-generated window title (trailing after PROMPT)",
        trailing=True,
        commands=TRAILING_TITLE_COMMANDS,
    ),
    ParameterSpec(
        flags=("-pers",),
        dest="reasoning_effort",
        description="enable Codex Persistent mode with GPT-6.3 Astra instead of a fixed reasoning tier",
    ),
    ParameterSpec(
        flags=("-r", "--recursive"),
        dest="recursive",
        description="recurse into sibling repositories",
    ),
    ParameterSpec(
        flags=("--session-id",),
        dest="session_id",
        metavar="SESSION_ID",
        description="resume one specific runtime session id",
    ),
    ParameterSpec(
        flags=("--id",),
        dest="session_id",
        metavar="SESSION_ID",
        description="registry id of the session to act on",
    ),
)


def parameter_specs() -> tuple[ParameterSpec, ...]:
    """Return the live ordered catalog of console launcher parameters.

    Parameters: none.
    Returns: tuple of ParameterSpec definitions.
    """
    print("parameters=none", file=sys.stderr)
    result = PARAMETER_SPECS
    print(f"count={len(result)}", file=sys.stderr)
    return result


def parameter_spec_for_flag(flag: str) -> ParameterSpec | None:
    """Look up a parameter specification by any of its option spellings.

    Parameters: flag - option string such as '-nm' or '--night-mode'.
    Returns: matching ParameterSpec, or None when unknown.
    """
    print(f"flag={flag}", file=sys.stderr)
    result = None
    for spec in parameter_specs():
        if flag in spec.flags:
            result = spec
            break
    print(result, file=sys.stderr)
    return result


def trailing_parameter_specs_for_command(command_name: str, *, allow_trailing_title: bool = False) -> tuple[ParameterSpec, ...]:
    """Return trailing post-prompt parameters applicable to one command.

    Parameters: command_name - base launcher command; allow_trailing_title - fallback flag when parser marks trailing title support.
    Returns: tuple of matching trailing ParameterSpec items.
    """
    print(f"command_name={command_name} allow_trailing_title={allow_trailing_title}", file=sys.stderr)
    matched: list[ParameterSpec] = []
    for spec in parameter_specs():
        if not spec.trailing:
            continue
        if (command_name and command_name in spec.commands) or (
            allow_trailing_title and spec.primary_flag == "-t"
        ):
            matched.append(spec)
    result = tuple(matched)
    print(f"count={len(result)}", file=sys.stderr)
    return result


def flag_docs_map() -> dict[str, str]:
    """Build a primary-flag to description dictionary from the live parameter catalog.

    Parameters: none.
    Returns: mapping of primary option strings to their descriptions.
    """
    print("parameters=none", file=sys.stderr)
    result = {spec.primary_flag: spec.description for spec in parameter_specs()}
    print(f"count={len(result)}", file=sys.stderr)
    return result


def register_parameter(parser, flag: str, **overrides) -> None:
    """Register one catalog parameter on an argparse parser or argument group.

    Parameters: parser - argparse parser or group; flag - primary flag key in PARAMETER_SPECS;
        overrides - argparse add_argument keyword overrides (for example action, default, type, const, help).
    Returns: None.
    """
    print(f"parser={parser} flag={flag} overrides={sorted(overrides)}", file=sys.stderr)
    spec = parameter_spec_for_flag(flag)
    if spec is None:
        raise KeyError(f"Unknown launcher parameter spec: {flag}")
    kwargs = {"dest": spec.dest, "help": spec.description}
    if spec.metavar:
        kwargs["metavar"] = spec.metavar
    kwargs.update(overrides)
    parser.add_argument(*spec.flags, **kwargs)
    print(None, file=sys.stderr)


def apply_night_mode_prompt(prompt: str, enabled: bool) -> str:
    """Append the overnight no-questions instruction once at the end of a prompt.

    Parameters: prompt - prepared task prompt; enabled - whether night mode is active.
    Returns: prompt ending with NIGHT_MODE_PROMPT_SUFFIX when enabled and nonempty.
    """
    print(f"prompt_len={len(prompt or '')} enabled={enabled}", file=sys.stderr)
    if not enabled or not prompt or not prompt.strip():
        print(f"result_len={len(prompt or '')}", file=sys.stderr)
        return prompt
    marker = NIGHT_MODE_PROMPT_SUFFIX.strip()
    if prompt.rstrip().endswith(marker):
        print(f"result_len={len(prompt)}", file=sys.stderr)
        return prompt
    result = prompt + NIGHT_MODE_PROMPT_SUFFIX
    print(f"result_len={len(result)}", file=sys.stderr)
    return result
