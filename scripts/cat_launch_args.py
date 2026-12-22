"""codex-agent-tracker — programming-prompt launch args and cline env helpers.
"""
import json
import os
import sys
import tempfile
from pathlib import Path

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



# Front-end labels persisted on notes created by fresh terminal launches.
AGENT_HARNESS_FOR_KIND = {
    "vibe": "va",
    "antigravity": "aa",
    "codex": "ca",
    "openrouter": "oa",
    "nvidia": "na",
    "claude": "cca",
    "cline": "cla",
    "grok": "ga",
    "qwen": "qa",
    "opencode": "oca",
}
# Codex-derived runtimes share the skill configuration format.  ``api`` is a
# legacy Codex launch surface and follows the same CA programming-prompt state.
CODEX_PROGRAMMING_PROMPT_HARNESS_FOR_KIND = {
    "codex": "ca",
    "api": "ca",
    "qwen": "qa",
    "openrouter": "oa",
    "nvidia": "na",
}


def programming_prompt_launch_args(kind: str, *, no_skills: bool = False) -> list[str]:
    """Select per-launch Codex instruction and skill configuration.

    Parameters: kind - runtime kind; no_skills - omit the normal skill filter.
    Returns: runtime configuration arguments for this launch.
    """
    print(f"kind={kind} no_skills={no_skills}", file=sys.stderr)
    harness_name = CODEX_PROGRAMMING_PROMPT_HARNESS_FOR_KIND.get(kind)
    result = []
    if kind == "codex" and os.environ.get(RATE_LIMIT_PROBE_ENV, "").strip().lower() in TRUTHY:
        result = ["-c", "cli_auth_credentials_store=\"file\"", "-c", "project_doc_max_bytes=0", "-c", "skills.include_instructions=false",
                  "-c", "skills.bundled.enabled=false", "-c", "skills.max_context_tokens=1",
                  "--enable", "skip_host_skill_discovery", "--disable", "plugins",
                  "--disable", "hooks", "--disable", "apps", "--disable", "multi_agent",
                  "--disable", "shell_tool", "--disable", "unified_exec", "--disable", "sleep_tool"]
        private_home = os.environ.get("ACC_RATE_LIMIT_CODEX_HOME", "")
        if private_home:
            instructions = str(Path(private_home) / "probe-instructions.txt")
            result.extend(["-c", f"model_instructions_file={json.dumps(instructions)}"])
    elif harness_name is not None and not no_skills:
        override = codex_skill_config_override(harness_name, settings_path=SETTINGS_FILE)
        if override is not None:
            result = ["-c", override]
    print(result, file=sys.stderr)
    return result
# Codex-derived runtimes expose the native repeatable ``--image`` input. The
# remaining interactive harnesses receive the same absolute paths in their
# prompt so their built-in file/image readers can inspect the cached files.
NATIVE_IMAGE_INPUT_KINDS = frozenset({"codex", "qwen", "openrouter", "nvidia"})
MAX_CLIPBOARD_IMAGE_BYTES = 20 * 1024 * 1024
# Cline-internal runtime env vars that must NOT leak into a fresh ``cla``-
# launched session.  When ACC is invoked from inside a Cline session (e.g.
# via Cline's own tool-use), the parent process exports
# ``CLINE_RUN_AS_HUB_DAEMON=1`` and ``CLINE_NO_INTERACTIVE=1``.  If these
# reach a new Cline process it tries to start a second hub daemon on the
# same port and dies with ``EADDRINUSE``, or silently runs non-interactively.
# Stripping them lets the new session connect to the existing hub daemon (or
# start one when none is running).
CLINE_HUB_ENV_VARS = ("CLINE_RUN_AS_HUB_DAEMON", "CLINE_NO_INTERACTIVE")
CLINE_STORAGE_ENV_VARS = (
    "CLINE_DIR", "CLINE_DATA_DIR", "CLINE_DB_DATA_DIR", "CLINE_SESSION_DATA_DIR",
    "CLINE_SANDBOX", "CLINE_SANDBOX_DATA_DIR", "CLINE_SESSION_BACKEND_MODE",
)


def cline_clean_env(base: dict[str, str] | None = None) -> dict[str, str]:
    """Return an env dict with Cline hub-daemon vars stripped for fresh launches.

    Args:
        base: Optional base environment to copy; defaults to ``os.environ``.

    Returns:
        A copy of *base* with :data:`CLINE_HUB_ENV_VARS` removed.
    """
    env = dict(base if base is not None else os.environ)
    for var in CLINE_HUB_ENV_VARS:
        env.pop(var, None)
    return env


def cline_history_env(project_path: str, env: dict[str, str], options: dict[str, str]) -> dict[str, str]:
    """Apply the saved Cline storage options to a standalone history read.

    Parameters: project_path - original working directory; env - saved environment overrides;
        options - parsed native launch flags by long name.
    Returns: Cline environment for history capture or validation.
    """
    print(f"project_path={project_path} env={object.__repr__(env)} options={options}", file=sys.stderr)
    cline_env = cline_clean_env({**os.environ, **env})
    cwd = Path(project_path).absolute()
    if options.get("--config"):
        cline_env["CLINE_DIR"] = str(cwd / options["--config"])
    if options.get("--data-dir") or cline_env.get("CLINE_SANDBOX", "").strip() == "1":
        sandbox = (options.get("--data-dir") or cline_env.get("CLINE_SANDBOX_DATA_DIR", "").strip()
                   or Path(tempfile.gettempdir()) / "cline-sandbox")
        data = cwd / options.get("--cwd", "") / sandbox
        cline_env.update(
            CLINE_SANDBOX="1",
            CLINE_SANDBOX_DATA_DIR=str(data),
            CLINE_DATA_DIR=str(data),
            CLINE_DB_DATA_DIR=str(data / "db"),
            CLINE_SESSION_DATA_DIR=str(data / "sessions"),
        )
    print({key: cline_env[key] for key in CLINE_STORAGE_ENV_VARS if key in cline_env}, file=sys.stderr)
    return cline_env


def cline_positional_prompt(prompt: str) -> str:
    """Shape *prompt* so Cline's CLI accepts it as a single positional task.

    Cline rejects a lone positional argument that contains no whitespace,
    treating a bare token such as ``hi`` as a mistyped command and exiting with
    ``Unknown command or unquoted prompt`` (it only accepts a one-argument
    prompt when ``/\\s/`` matches that argument). A trailing space — which Cline
    preserves where it strips a trailing newline — makes any single-word prompt
    parse as prompt text without changing its meaning to the model.

    Args:
        prompt: Prompt text destined for Cline as a positional argument.

    Returns:
        The prompt unchanged when it already contains whitespace, otherwise the
        prompt with a single trailing space appended.
    """
    if prompt and not any(char.isspace() for char in prompt):
        return f"{prompt} "
    return prompt
