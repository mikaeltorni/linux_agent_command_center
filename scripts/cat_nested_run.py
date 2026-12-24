"""codex-agent-tracker - recognize hooks sent by an agent CLI that another agent runs."""

import os
from pathlib import Path
import re
import sys

# A nested CLI inherits the outer ACC_RUN_ID, so these would act on the outer agent.
_RUN_HOOK_COMMANDS = {"turn-start", "turn-input", "turn-complete", "title", "clarify", "announce"}
_AGENT_CLIS = {
    "claude": "claude", "vibe": "vibe", "vibe-app-server": "vibe", "codex": "codex", "codex-native": "codex",
    "grok": "grok", "opencode": "opencode", "antigravity": "antigravity", "agy": "antigravity", "cline": "cline",
}
_INTERPRETER = re.compile(r"(?:python[\d.]*|node|bun|bash|sh|dash)")


def agent_cli_name(cmdline: list[str]) -> str:
    """Name the agent CLI a command line runs, directly or through its interpreter.

    Parameters: cmdline - process arguments, or one rewritten process title.
    Returns: the executable name, or an empty string for other programs.
    """
    print("cmdline=<redacted>", file=sys.stderr)
    words = " ".join(cmdline[:2]).split()[:2]
    names = [Path(word).name for word in words]
    if len(names) == 2 and _INTERPRETER.fullmatch(names[0]):
        names = names[1:]
    result = names[0] if names and names[0] in _AGENT_CLIS else ""
    print(result, file=sys.stderr)
    return result


def is_cli_helper(name: str, cmdline: list[str], parent_name: str) -> bool:
    """Tell a CLI's own launcher or server child from a second CLI.

    Parameters: name - child CLI name; cmdline - its arguments; parent_name - direct parent's CLI name, if any.
    Returns: whether both processes belong to one CLI.
    """
    print(f"name={name} cmdline=<redacted> parent_name={parent_name}", file=sys.stderr)
    result = _AGENT_CLIS.get(parent_name) == _AGENT_CLIS[name] and (
        name in {"vibe-app-server", "codex", "codex-native", "cline"}
        or (name == "opencode" and "serve" in cmdline[1:3])
    )
    print(result, file=sys.stderr)
    return result


def runs_inside_another_agent(pid: int, owner_pid: int) -> bool:
    """Tell whether a hook came from a CLI other than the one the wrapper started.

    A CLI below the wrapper is nested when another CLI started it. A CLI outside
    the wrapper's process tree was detached from the run and is always nested.

    Parameters: pid - hook process; owner_pid - registered wrapper process, or zero when unknown.
    Returns: whether the hook came from a nested or detached CLI.
    """
    print(f"pid={pid} owner_pid={owner_pid}", file=sys.stderr)
    ancestors = []
    seen = {pid}
    current = read_stat(pid)[0]
    while current > 1 and current not in seen:
        seen.add(current)
        cmdline = read_cmdline(current)
        ancestors.append((agent_cli_name(cmdline), cmdline))
        if current == owner_pid:
            break
        current = read_stat(current)[0]
    clis = 0
    parent_name = ""
    for name, cmdline in reversed(ancestors):
        if name and not is_cli_helper(name, cmdline, parent_name):
            clis += 1
        parent_name = name
    detached = owner_pid > 0 and owner_pid not in seen
    result = clis > (0 if detached else 1)
    print(result, file=sys.stderr)
    return result


def is_nested_run_hook(args) -> bool:
    """Decide whether a command is a hook that a nested CLI sent for the outer run.

    Parameters: args - parsed tracker command.
    Returns: whether the command must leave the outer run untouched.
    """
    command = getattr(args, "command", "") or ""
    print(f"command={command}", file=sys.stderr)
    token = os.environ.get("ACC_RUN_ID", "")
    # session-exec and raw-launch reuse args.command for the agent's argument list.
    if not isinstance(command, str) or command not in _RUN_HOOK_COMMANDS or not token:
        print(False, file=sys.stderr)
        return False
    agent = load_state().get("agents", {}).get(token) or {}
    result = runs_inside_another_agent(os.getpid(), int(agent.get("pid") or 0))
    if result:
        append_log(f"{command} ignored from nested agent CLI token={token}")
    print(result, file=sys.stderr)
    return result
