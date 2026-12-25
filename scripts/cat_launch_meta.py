"""codex-agent-tracker — launch feature keys, metadata env and process readers.
"""
import importlib.util
import os
import sys
import time
from pathlib import Path




_LAUNCH_FEATURE_KEY = ""


def launch_feature_key() -> str:
    """Return this launcher process's stable feature-label session key.

    Minted once per launcher process (``ca``/``cca``/``qa``/resume commands) and
    exported as ``ACC_FEATURE_KEY`` so the launched agent, its wrapper's
    ``start`` call, and its notify hooks all read back the *same* key. That key
    scopes the stored feature label to this one session, so concurrent launches
    in the same project can no longer overwrite each other's title/finish label
    (a later launch used to clobber the project-wide label and the earlier
    session's finish announcement then spoke the wrong task).

    Always mints fresh instead of trusting an inherited ``ACC_FEATURE_KEY``:
    an agent launching another agent (e.g. via a shell tool) must not reuse its
    parent's key, or the child's title would replace the parent's spoken label.

    Returns:
        The process-stable feature key, also exported to ``os.environ``.
    """
    global _LAUNCH_FEATURE_KEY
    if not _LAUNCH_FEATURE_KEY:
        _LAUNCH_FEATURE_KEY = f"launch-{os.getpid()}-{time.time_ns()}"
        os.environ["ACC_FEATURE_KEY"] = _LAUNCH_FEATURE_KEY
        append_log(f"minted launch feature key {_LAUNCH_FEATURE_KEY}")
    return _LAUNCH_FEATURE_KEY


def agent_metadata_env(
    kind: str,
    project_path: str,
    project_name: str,
    instance_number: int,
    completion_message: str = "",
) -> dict[str, str]:
    """Build wrapper metadata, isolating synthetic Codex probes when requested.

    Thin wrapper delegating to _agent_metadata_env_impl.
    Parameters: kind, project_path, project_name, instance_number, completion_message.
    Returns: the _agent_metadata_env_impl result.
    """
    print(f"kind={kind}, project_path={project_path}, project_name={project_name}, instance_number={instance_number}, completion_message={completion_message}", file=sys.stderr)
    _result = _agent_metadata_env_impl(kind, project_path, project_name, instance_number, completion_message)
    print(_result, file=sys.stderr)
    return _result

def _agent_metadata_env_impl(
    kind: str,
    project_path: str,
    project_name: str,
    instance_number: int,
    completion_message: str = "",
) -> dict[str, str]:
    """Build wrapper metadata, isolating synthetic Codex probes when requested.

    Parameters: kind - runtime kind; project_path - project directory; project_name - project label; instance_number - project-local number; completion_message - optional speech text.
    Returns: environment values passed to the runtime.
    """
    print(f"kind={kind} project_path={project_path} project_name={project_name} instance_number={instance_number} completion_message={completion_message}", file=sys.stderr)
    label = f"{project_name} instance {instance_number}"
    env = {
        "ACC_LABEL": label,
        "ACC_PROJECT_PATH": project_path,
        "ACC_AGENT_PROJECT_NAME": project_name,
        "ACC_INSTANCE": str(instance_number),
        "ACC_DISPLAY": AGENT_TYPES[kind]["display"],
        "ACC_COMPLETION_MESSAGE": completion_message,
        "ACC_FEATURE_KEY": launch_feature_key(),
        "ACC_MODEL_NAME": model_metadata_label(kind, default_model_for_kind(kind)),
        "CODEX_HOME": AGENT_TYPES[kind].get("codex_home", str(Path.home() / ".codex")),
    }
    if os.environ.get(RATE_LIMIT_PROBE_ENV, "").strip().lower() in TRUTHY:
        env[RATE_LIMIT_PROBE_ENV] = "1"
        env["ACC_SKIP_TRACKER"] = "1"
        env["ATTS_SUPPRESS_ANNOUNCEMENTS"] = "1"
        append_log("rate-limit probe metadata preserves quiet child settings")
    if kind == "vibe":
        env["VIBE_HOME"] = vibe_home_at_project(os.environ.get("VIBE_HOME", ""), project_path)
        env["CODEX_HOME"] = env["VIBE_HOME"]
        storage_root = os.environ.get("VIBE_SESSION_LOGGING__SAVE_DIR")
        if storage_root:
            env["VIBE_SESSION_LOGGING__SAVE_DIR"] = str(
                Path(project_path).absolute() / Path(storage_root).expanduser()
            )
    if kind == "codex":
        selected = resolve_selected_instance()
        env["CODEX_HOME"] = str(selected["home"])
        if os.environ.get(RATE_LIMIT_PROBE_ENV, "").strip().lower() in TRUTHY:
            env["CODEX_HOME"] = os.environ.get("ACC_RATE_LIMIT_CODEX_HOME") or env["CODEX_HOME"]
        env[ACC_CODEX_INSTANCE_ENV] = str(selected["id"])
        append_log(
            "selected Codex account instance "
            f"{selected['id']} home={selected['home']}"
        )
    model_env_name = AGENT_TYPES[kind].get("model_env")
    model_env_value = os.environ.get(model_env_name, "").strip() if model_env_name else ""
    if model_env_name and model_env_value:
        env[model_env_name] = model_env_value
        append_log(
            "included runtime model selector in persistent session metadata "
            f"kind={kind} env={model_env_name}"
        )
    phrase_link_fields: list[str] = []
    for name in (
        "KBW_IN_PROGRESS_NOTE_ID",
        "KBW_NOTES_FILE",
        ACC_TRANSFER_SOURCE_TMUX_ENV,
    ):
        value = os.environ.get(name, "").strip()
        if value:
            env[name] = value
            phrase_link_fields.append(name)
    if phrase_link_fields:
        append_log(
            "included phrase-automation link in persistent session metadata "
            f"fields={','.join(phrase_link_fields)}"
        )
    if kind == "codex":
        env["CODEX__TTS_VOICE"] = os.environ.get("CODEX_TTS_VOICE", os.environ.get("CODEX__TTS_VOICE", "af_aoede"))
    elif kind == "api":
        env["CODEX__TTS_VOICE"] = os.environ.get("API_TTS_VOICE", os.environ.get("CODEX__TTS_VOICE", "af_aoede"))
    elif kind == "claude":
        claude_home = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude").expanduser()
        env["CLAUDE_CONFIG_DIR"] = str(Path(project_path).absolute() / claude_home)
        env["CODEX__TTS_VOICE"] = os.environ.get("CLAUDE_TTS_VOICE", "af_sky")
        env["IS_DEMO"] = "1"
        if pxpipe_proxy_available():
            env["ANTHROPIC_BASE_URL"] = PXPIPE_PROXY_URL
    elif kind == "cline":
        env["CODEX__TTS_VOICE"] = os.environ.get("CLINE_TTS_VOICE", "af_nova")
        env.update({key: os.environ[key] for key in CLINE_STORAGE_ENV_VARS if os.environ.get(key)})
    elif kind == "grok":
        grok_home = Path(os.environ.get("GROK_HOME") or env["CODEX_HOME"]).expanduser()
        env["GROK_HOME"] = env["CODEX_HOME"] = str(Path(project_path).absolute() / grok_home)
        grok_voice = os.environ.get("GROK_TTS_VOICE", "af_kore")
        env["GROK_TTS_VOICE"] = grok_voice
        env["CODEX__TTS_VOICE"] = grok_voice
        grok_model = default_model_for_kind("grok")
        if grok_model:
            env["GROK_CODEX_MODEL"] = grok_model
    elif kind == "openrouter":
        openrouter_voice = os.environ.get("OPENROUTER_CODEX_TTS_VOICE", "af_jessica")
        env["OPENROUTER_CODEX_TTS_VOICE"] = openrouter_voice
        env["CODEX__TTS_VOICE"] = openrouter_voice
    elif kind == "nvidia":
        nvidia_voice = os.environ.get("NVIDIA_CODEX_TTS_VOICE", "af_sarah")
        env["NVIDIA_CODEX_TTS_VOICE"] = nvidia_voice
        env["CODEX__TTS_VOICE"] = nvidia_voice
    elif kind == "opencode":
        data_home = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share").expanduser()
        env["XDG_DATA_HOME"] = str(Path(project_path).absolute() / data_home)
        opencode_voice = os.environ.get("OPENCODE_TTS_VOICE", "af_heart")
        env["OPENCODE_TTS_VOICE"] = opencode_voice
        env["CODEX__TTS_VOICE"] = opencode_voice
    elif kind == "antigravity":
        env["CODEX__TTS_VOICE"] = voice_for_kind(kind, {"CODEX__TTS_VOICE": "af_alloy"})
    else:
        env["CODEX__TTS_VOICE"] = os.environ.get("QWEN_CODEX_TTS_VOICE", "af_heart")
        if kind == "qwen":
            for qwen_env in ("ACC_LMSTUDIO_MODEL", "LMLA_MAIN_MODEL"):
                qwen_val = os.environ.get(qwen_env, "").strip()
                if qwen_val:
                    env[qwen_env] = qwen_val
    print({key: "<redacted>" if any(word in key.upper() for word in ("TOKEN", "SECRET", "PASSWORD", "CREDENTIAL", "AUTH")) else value for key, value in env.items()}, file=sys.stderr)
    return env


def read_cmdline(pid: int) -> list[str]:
    """Read a process command line from procfs."""
    try:
        raw = Path(f"/proc/{pid}/cmdline").read_bytes()
    except Exception:
        return []
    return [part.decode("utf-8", "replace") for part in raw.split(b"\0") if part]


def read_environ(pid: int) -> dict[str, str]:
    """Read selected process environment values from procfs."""
    try:
        raw = Path(f"/proc/{pid}/environ").read_bytes()
    except Exception:
        return {}
    env = {}
    for part in raw.split(b"\0"):
        if b"=" not in part:
            continue
        key, value = part.split(b"=", 1)
        env[key.decode("utf-8", "replace")] = value.decode("utf-8", "replace")
    return env


def read_stat(pid: int) -> tuple[int, int]:
    """Read process hierarchy and start-time data from procfs."""
    try:
        text = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
        after_comm = text.rsplit(") ", 1)[1].split()
        return int(after_comm[1]), int(after_comm[19])
    except Exception:
        return 0, 0


def proc_uid(pid: int) -> int | None:
    """Read the owner UID for a process."""
    try:
        for line in Path(f"/proc/{pid}/status").read_text(encoding="utf-8").splitlines():
            if line.startswith("Uid:"):
                return int(line.split()[1])
    except Exception:
        return None
    return None


def installed_tts_voice(kind: str) -> str:
    """Read a saved choice through the standalone TTS owner's resolver.

    Parameters: kind - runtime family.
    Returns: saved voice id, or an empty string when the optional owner is absent.
    """
    print(f"kind={kind}", file=sys.stderr)
    library = Path(agent_tts_bin()).resolve().parent.parent / "lib/agent_tts/voices.py"
    if not library.is_file():
        library = Path.home() / ".local/share/codex-claude-tts-announcements/lib/agent_tts/voices.py"
    result = ""
    if library.is_file():
        spec = importlib.util.spec_from_file_location("acc_tts_voice_preferences", library)
        if spec is not None and spec.loader is not None:
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            result = module.saved_voice(kind)
    print(result, file=sys.stderr)
    return result


def voice_for_kind(kind: str, env: dict[str, str]) -> str:
    """Resolve explicit overrides, saved TTS choices, then existing ACC defaults.

    Parameters: kind - runtime family; env - observed process environment.
    Returns: the selected voice id.
    """
    # Process environments may carry provider credentials. Print only the
    # voice-related values rather than exposing those credentials in diagnostics.
    print(f"kind={kind}, env_voice_values={ {key: value for key, value in env.items() if key.endswith('_VOICE')} }", file=sys.stderr)
    voice_key = f"ATTS_{kind.upper()}_VOICE"
    result = (env.get("ATTS_VOICE") or os.environ.get("ATTS_VOICE")
              or env.get(voice_key) or os.environ.get(voice_key)
              or installed_tts_voice(kind) or env.get("CODEX__TTS_VOICE"))
    if not result:
        defaults = {"qwen": ("QWEN_CODEX_TTS_VOICE", "af_heart"),
                    "claude": ("CLAUDE_TTS_VOICE", "af_sky"),
                    "cline": ("CLINE_TTS_VOICE", "af_nova"),
                    "grok": ("GROK_TTS_VOICE", "af_kore"),
                    "openrouter": ("OPENROUTER_CODEX_TTS_VOICE", "af_jessica"),
                    "nvidia": ("NVIDIA_CODEX_TTS_VOICE", "af_sarah")}
        legacy, default = defaults.get(kind, ("CODEX_TTS_VOICE", "af_aoede"))
        result = env.get(legacy) or os.environ.get(legacy) or default
    print(result, file=sys.stderr)
    return result


def codex_home_for_kind(kind: str, env: dict[str, str]) -> str:
    """Return the Codex home directory for an agent kind."""
    if env.get("CODEX_HOME"):
        return env["CODEX_HOME"]
    if kind == "qwen":
        return str(Path.home() / ".codex-qwen")
    if kind == "api":
        return str(Path.home() / ".codex-api")
    if kind == "cline":
        return str(Path.home() / ".cline")
    if kind == "grok":
        return str(Path.home() / ".grok")
    if kind == "openrouter":
        return str(Path.home() / ".codex-openrouter")
    if kind == "nvidia":
        return str(Path.home() / ".codex-nvidia")
    return str(Path.home() / ".codex")
