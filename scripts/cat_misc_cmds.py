"""codex-agent-tracker — programming-prompts management commands.
"""
import os
import sys
import termios
import tty

from programming_prompts import (
    HARNESS_BY_NAME,
    HARNESS_NAMES,
    HARNESS_SPECS,
    ProgrammingPromptError,
    apply_action as apply_programming_prompt_action,
    annotate_prompt_with_selected_skills,
    codex_skill_config_override,
    skill_in_use,
)




def require_afk_timeout(seconds):
    """Validate a converted AFK delay.

    Parameters: seconds - requested integer delay.
    Returns: the accepted delay.
    """
    print(f"seconds={seconds}")
    if seconds <= 0:
        raise ValueError("AFK timeout must be a positive number of seconds")
    print(seconds)
    return seconds


def set_afk_timeout(seconds, clear, muted=False):
    """Apply a base or muted AFK timeout update to persistent settings.

    Parameters: seconds - requested delay or None; clear - reset flag; muted - select the muted override.
    Returns: the selected effective timeout in seconds.
    """
    print(f"seconds={seconds} clear={clear} muted={muted}")
    settings = load_settings()
    key = "afk_muted_timeout_seconds" if muted else "afk_timeout_seconds"
    if clear:
        settings.pop(key, None)
        save_settings(settings)
    elif seconds is not None:
        settings[key] = require_afk_timeout(seconds)
        save_settings(settings)
    result = settings.get(key, settings.get("afk_timeout_seconds", 300))
    print(result)
    return result


def cmd_afk_time(args) -> int:
    """Read, set, or reset the base or muted AFK display delay in seconds.

    Parameters: args - parsed delay, clear flag and muted selector.
    Returns: zero on success or two for an invalid timeout.
    """
    print(f"args={args}")
    try:
        result = set_afk_timeout(args.seconds, args.clear, args.muted)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        print(2)
        return 2
    label = "AFK timeout while muted" if args.muted else "AFK timeout"
    print(f"{label}: {result} seconds")
    print(0)
    return 0


def configure_cx_weekly_floor(percent: float | None, clear: bool) -> float:
    """Apply a persistent weekly floor setting or report the effective threshold.

    Parameters: percent - converted percentage, or None for a query; clear - remove the saved floor.
    Returns: the effective remaining percentage, where zero means off.
    """
    print(f"percent={percent} clear={clear}", file=sys.stderr)
    if percent is not None or clear:
        settings = load_settings()
        if clear:
            settings.pop(CODEX_WEEKLY_FLOOR_KEY, None)
        else:
            settings[CODEX_WEEKLY_FLOOR_KEY] = require_weekly_floor(percent)
        save_settings(settings)
    floor, _ = codex_weekly_floor(STATE_DIR)
    print(floor, file=sys.stderr)
    return floor


def cmd_cx_weekly_floor(args) -> int:
    """Query, set or clear the account quota floor using parsed arguments.

    Parameters: args - parsed percentage and clear flag.
    Returns: zero on success or two for an invalid floor.
    """
    print(f"args={args}", file=sys.stderr)
    try:
        floor = configure_cx_weekly_floor(args.percent, args.clear)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        print(2, file=sys.stderr)
        return 2
    print(f"Codex weekly floor: {f'{floor:g}% remaining' if floor else 'off'}")
    print(0, file=sys.stderr)
    return 0


def cmd_goal_default(args) -> int:
    """Read or update the persistent auto-``/goal`` setting.

    With no action (or ``status``) it prints the current value. ``on``/``off``
    set it, ``toggle`` flips it. The change is stored on disk and applies to the
    very next launch, so no service restart is needed.
    """
    action = getattr(args, "action", "status") or "status"
    if action == "on":
        set_goal_default(True)
    elif action == "off":
        set_goal_default(False)
    elif action == "toggle":
        set_goal_default(not goal_default_enabled())
    state = "on" if goal_default_enabled() else "off"
    print(f"goal default: {state}")
    return 0


def cmd_programming_prompts(args) -> int:
    """Enable, disable, or report native programming prompts per harness.

    ``acc pp enable -ca -cca`` changes only the selected harnesses. When no
    selector flags are supplied, ``ACC_PP_CA``-style environment variables
    select the operation; ``AGENT_COMMAND_CENTER_PP_*`` is also accepted. With
    no environment selectors, every user-facing harness is updated. Add
    ``-v2`` to target all currently discovered V2 skills, ``--skill
    srp,logging`` to target individual skills, or ``--both`` to select ORIGINAL
    and V2 together. ``-linux`` targets the always-on Linux desktop
    configuration rules.
    The lifecycle helper never mutates the launch prompt.
    """
    action = getattr(args, "action", "status") or "status"
    selectors = getattr(args, "harnesses", []) or []
    if getattr(args, "check", False):
        return _report_programming_prompt_usage(
            getattr(args, "skill_selectors", []) or [],
            selectors,
        )
    if getattr(args, "linux", False):
        version = "linux"
    elif getattr(args, "version2", False):
        version = "v2"
    else:
        version = "original"
    try:
        result = apply_programming_prompt_action(
            action,
            selectors=selectors,
            version=version,
            both=getattr(args, "both", False),
            skill_selectors=getattr(args, "skill_selectors", []),
            settings_path=SETTINGS_FILE,
            append_log=append_log,
        )
    except ProgrammingPromptError as exc:
        append_log(f"programming prompt operation failed action={action} error={exc}")
        if action in {"enable", "disable"}:
            try:
                status = apply_programming_prompt_action(
                    "status",
                    version=version,
                    both=getattr(args, "both", False),
                    skill_selectors=getattr(args, "skill_selectors", []),
                    settings_path=SETTINGS_FILE,
                    append_log=append_log,
                )
                print(status.render())
            except ProgrammingPromptError:
                pass
        print(f"agent-command-center pp: {exc}", file=sys.stderr)
        return 2
    print(result.render())
    return 0


def _report_programming_prompt_usage(
    skill_selectors: list[str],
    harnesses: list[str],
) -> int:
    """Answer ``acc pp status --skill NAME --check`` for scripted callers.

    Skills are copied into a harness only when they are applied, so an agent
    that edits a ``SKILL.md`` must know whether that skill is live before
    deciding to reapply it. This prints one machine-readable line per selected
    skill on stdout and reports the answer through the exit status, so a shell
    caller can branch on it without parsing the human status report.

    Args:
        skill_selectors: Repeatable ``--skill`` values, optionally comma-joined
            and optionally ``family:name`` qualified.
        harnesses: Harness selector flags narrowing the question; empty means
            every harness in the catalog.

    Returns:
        ``0`` when every selected skill is in use, ``1`` when at least one is
        not, and ``2`` when a selector is invalid.
    """
    names = [
        part.strip()
        for selector in skill_selectors
        for part in str(selector).split(",")
        if part.strip()
    ]
    if not names:
        print(
            "agent-command-center pp: --check requires --skill NAME",
            file=sys.stderr,
        )
        return 2
    idle = False
    for name in names:
        try:
            in_use, active = skill_in_use(
                name,
                harnesses=harnesses,
                settings_path=SETTINGS_FILE,
            )
        except ProgrammingPromptError as exc:
            append_log(f"programming prompt check failed skill={name} error={exc}")
            print(f"agent-command-center pp: {exc}", file=sys.stderr)
            return 2
        state = "in-use" if in_use else "not-in-use"
        print(f"{name} {state} harnesses={','.join(active) if active else '-'}")
        append_log(f"programming prompt check skill={name} state={state}")
        if not in_use:
            idle = True
    return 1 if idle else 0


def _pp_status_badge(enabled: bool) -> str:
    """Return a plain prompt state for the interactive menu."""
    return "ON" if enabled else "OFF"


def _render_programming_prompt_menu(result, selected: int, notice: str = "") -> str:
    """Render the arrow-key programming-prompt configuration screen."""
    lines = [
        "\033[2J\033[H",
        "PROGRAMMING PROMPTS",
        "",
        "UP/DOWN select | 1 toggle V1 | 2 toggle V2 | 3 toggle LINUX | Q quit",
        "",
        "HARNESS NAME        | V1 (ORIGINAL) | V2  | LINUX",
        "--------------------+---------------+-----+------",
    ]
    for index, spec in enumerate(HARNESS_SPECS):
        marker = ">" if index == selected else " "
        original = _pp_status_badge(result.statuses.get(spec.name, False))
        v2 = _pp_status_badge(result.v2_statuses.get(spec.name, False))
        linux = _pp_status_badge(result.version_statuses("linux").get(spec.name, False))
        lines.append(
            f"{marker} {spec.name:<4} {spec.title:<15} | {original:<3}           | {v2:<3} | {linux:<3}"
        )
    lines.extend(
        [
            "",
            "1/2/3 toggles the selected harness; every family may be ON together.",
        ]
    )
    if notice:
        lines.extend(["", "Message: " + notice.replace("\n", "\n        ")])
    # The menu runs with the input TTY in raw mode.  A bare LF advances the
    # cursor without returning it to column zero, so use CRLF for every row.
    return "\r\n".join(lines) + "\r\n"


def _read_programming_prompt_menu_key() -> str:
    """Read one raw terminal key, including common arrow-key sequences."""
    first = os.read(sys.stdin.fileno(), 1)
    if not first:
        return "quit"
    if first in {b"1", b"2", b"3", b"q", b"Q", b"\x03", b"\x1b"}:
        if first != b"\x1b":
            return {b"1": "original", b"2": "v2", b"3": "linux", b"\x03": "quit"}.get(first, "quit")
        sequence = os.read(sys.stdin.fileno(), 2)
        return {b"[A": "up", b"[B": "down", b"OA": "up", b"OB": "down"}.get(sequence, "")
    if first in {b"\r", b"\n"}:
        return ""
    return ""


def cmd_programming_prompts_configure(_args) -> int:
    """Run the arrow-key menu for independently toggling every prompt family."""
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        print(
            "agent-command-center pp configure: an interactive TTY is required "
            "(use `acc pp enable|disable [-v2]` for non-interactive changes).",
            file=sys.stderr,
        )
        return 2

    selected = 0
    notice = ""
    file_descriptor = sys.stdin.fileno()
    previous_terminal = termios.tcgetattr(file_descriptor)
    try:
        tty.setraw(file_descriptor)
        while True:
            result = apply_programming_prompt_action(
                "status",
                settings_path=SETTINGS_FILE,
                append_log=append_log,
            )
            sys.stdout.write(_render_programming_prompt_menu(result, selected, notice))
            sys.stdout.flush()
            key = _read_programming_prompt_menu_key()
            if key == "quit":
                break
            if key == "up":
                selected = (selected - 1) % len(HARNESS_SPECS)
                notice = ""
                continue
            if key == "down":
                selected = (selected + 1) % len(HARNESS_SPECS)
                notice = ""
                continue
            if key not in {"original", "v2", "linux"}:
                continue

            harness_name = HARNESS_NAMES[selected]
            enabled = result.version_statuses(key).get(harness_name, False)
            try:
                apply_programming_prompt_action(
                    "disable" if enabled else "enable",
                    selectors=[harness_name],
                    version=key,
                    settings_path=SETTINGS_FILE,
                    append_log=append_log,
                )
                notice = f"{key.upper()} {'disabled' if enabled else 'enabled'} for {harness_name}."
            except ProgrammingPromptError as exc:
                notice = str(exc)
    except KeyboardInterrupt:
        pass
    finally:
        termios.tcsetattr(file_descriptor, termios.TCSADRAIN, previous_terminal)
        sys.stdout.write("\033[0m\nProgramming prompt configuration closed.\n")
        sys.stdout.flush()
    return 0
