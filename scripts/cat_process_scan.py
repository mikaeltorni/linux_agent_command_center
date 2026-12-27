"""codex-agent-tracker — live process scanning and runtime session id resolution.
"""
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path




def all_processes() -> dict[int, dict]:
    """Collect process metadata used for agent discovery.
    Parameters: none
    Returns: process records by PID.
    """
    print("parameters=none", file=sys.stderr)
    rows = acc_native.call(None, "scan_snapshot", action="inventory")
    processes = {row["pid"]: row for row in rows}
    print("processes=<redacted>", file=sys.stderr)
    return processes


def has_ancestor(pid: int, ancestor_pids: set[int], parent_by_pid: dict[int, int]) -> bool:
    """Return whether a process descends from a target PID.
    Parameters: pid - child PID; ancestor_pids - target PIDs; parent_by_pid - parent map.
    Returns: whether a target occurs on the parent chain.
    """
    print(f"pid={pid} ancestor_pids={ancestor_pids} parent_by_pid={parent_by_pid}", file=sys.stderr)
    result = acc_native.call(None, "scan_snapshot", action="ancestor", pid=pid,
                             targets=list(ancestor_pids), parents=list(parent_by_pid.items()))
    print(result, file=sys.stderr)
    return result


def classify_process(proc: dict) -> dict | None:
    """Classify a process as a supported agent runtime.

    Parameters: proc - process record populated with the matched environment.
    Returns: agent metadata or None for unrelated commands.
    """
    print("proc=<redacted process>", file=sys.stderr)
    cmdline = proc["cmdline"]
    launch = acc_native.call(None, "scan_candidate", words=cmdline, home=str(Path.home()))
    if launch is None:
        print(None, file=sys.stderr)
        return None

    from tracker_sessions import normalize_legacy_launch_env
    env = normalize_legacy_launch_env(read_environ(proc["pid"]))
    proc["env"] = env
    # Python wrapper names also accept non-ASCII digits such as codex４.
    digits = "".join(ch for ch in launch["wrapper"] or "" if not ch.isascii() and ch.isdigit())
    kind, wrapper_label = acc_native.call(
        None, "scan_identity", launch=launch, codex_home=env.get("CODEX_HOME", ""), digits=digits,
    )
    display = AGENT_TYPES.get(kind, AGENT_TYPES["codex"])["display"]
    label = env.get("ACC_LABEL") or wrapper_label or display
    joined = " ".join(cmdline)

    cwd = ""
    try:
        cwd = str(Path(f"/proc/{proc['pid']}/cwd").resolve())
    except Exception:
        cwd = env.get("PWD", "")

    result = {
        "kind": kind,
        "label": label,
        "cwd": cwd,
        "command": joined,
        "started_at": now(),
        "voice": voice_for_kind(kind, env),
        "codex_home": codex_home_for_kind(kind, env),
        "lmstudio_model": env.get("ACC_LMSTUDIO_MODEL", ""),
        "model_name": env.get("ACC_MODEL_NAME", ""),
        "project_path": env.get("ACC_PROJECT_PATH", ""),
        "project_name": env.get("ACC_AGENT_PROJECT_NAME", ""),
        "instance_number": env.get("ACC_INSTANCE", ""),
        "agent_display": env.get("ACC_DISPLAY", display),
        "feature_key": env.get("ACC_FEATURE_KEY", ""),
    }
    print("result=<redacted agent>", file=sys.stderr)
    return result


def scan_live_agents(state: dict) -> list[str]:
    """Discover live agent processes and update tracker state.
    Parameters: state - mutable tracker state.
    Returns: newly discovered labels.
    """
    print("state=<redacted>", file=sys.stderr)
    processes = all_processes()
    candidates = {pid: info for pid, proc in processes.items() if (info := classify_process(proc))}
    chosen = acc_native.call(
        None, "scan_snapshot", action="select",
        parents=[(pid, proc["ppid"]) for pid, proc in processes.items()],
        candidates=[(pid, processes[pid]["start_ticks"]) for pid in candidates],
        tracked=[int(agent.get("pid") or 0) for agent in state.get("agents", {}).values()],
    )
    added = []
    for pid, token in chosen:
        info = candidates[pid]
        state["agents"][token] = {
            "token": token,
            "pid": pid,
            "started_at": info["started_at"],
            "label": info["label"],
            "kind": info["kind"],
            "cwd": info["cwd"],
            "command": info["command"],
            "voice": info["voice"],
            "codex_home": info["codex_home"],
            "lmstudio_model": info.get("lmstudio_model", ""),
            "model_name": info.get("model_name", ""),
            "project_path": info.get("project_path", ""),
            "project_name": info.get("project_name", ""),
            "instance_number": info.get("instance_number", ""),
            "agent_display": info.get("agent_display", ""),
            "feature_key": info.get("feature_key", ""),
            "discovered": True,
        }
        added.append(info["label"])
    if added:
        append_log("discovered: " + ", ".join(added))
    print("added=<redacted>", file=sys.stderr)
    return added


def session_roots() -> list[Path]:
    """Return the rollout directories watched for turn lifecycle events.

    Parameters: none.
    Returns: unique session roots for Codex accounts and provider launchers.
    """
    print("parameters=none", file=sys.stderr)
    roots = [
        Path.home() / ".codex" / "sessions",
        Path.home() / ".codex-qwen" / "sessions",
        Path.home() / ".codex-api" / "sessions",
    ]
    roots.extend(Path(row["home"]).expanduser() / "sessions" for row in list_instances())
    roots.extend(session_root_for_kind(kind) for kind in ("openrouter", "nvidia"))
    result = list(dict.fromkeys(roots))
    print(result, file=sys.stderr)
    return result


def session_root_for_kind(kind: str, codex_home: str | None = None) -> Path:
    """Locate a provider's native rollout directory.

    Parameters: kind - harness kind; codex_home - explicitly recorded native home.
    Returns: session directory in the explicit home or the harness default.
    """
    print(f"kind={kind} codex_home={codex_home}", file=sys.stderr)
    home = codex_home
    if not home and kind in LAUNCHER_MODEL_KINDS:
        home = AGENT_TYPES[kind]["codex_home"]
    result = Path(home or Path.home() / ".codex").expanduser() / "sessions"
    print(result, file=sys.stderr)
    return result


def session_kind(path: Path) -> str:
    """Identify a rollout's provider by its native session directory.

    Parameters: path - rollout path returned by the watcher.
    Returns: provider kind, defaulting to Codex for its account directories.
    """
    print(f"path={path}", file=sys.stderr)
    result = next(
        (kind for kind in LAUNCHER_MODEL_KINDS
         if Path(AGENT_TYPES[kind]["codex_home"]).name in path.parts),
        "codex",
    )
    print(result, file=sys.stderr)
    return result


def list_session_files() -> list[Path]:
    """List known session log files in discovery order.
    Parameters: none.
    Returns: discovered rollout paths.
    """
    print("parameters=none", file=sys.stderr)
    paths = acc_native.call(None, "runtime_recovery", action="rollouts",
                            roots=[str(root) for root in session_roots()])
    files = [Path(path) for path in paths]
    print("paths=<redacted>", file=sys.stderr)
    return files


def latest_grok_session_id(
    project_path: str,
    codex_home: str | None = None,
    *,
    since_epoch: float | None = None,
    exclude_ids: set[str] | None = None,
) -> str:
    """Return the newest unclaimed Grok session id for one project directory.

    Prefers root/implementer sessions over subagents (plan-writer, etc.) so
    ACC binds the transcript that receives linked-worktree tool activity.
    Falls back to a subagent only when no non-subagent candidate qualifies.
    Parameters: project_path - working directory; codex_home - Grok home override;
        since_epoch - earliest launch time; exclude_ids - already claimed identifiers.
    Returns: selected conversation identifier or an empty string.
    """
    print(f"project_path={project_path} codex_home={codex_home} since_epoch={since_epoch} exclude_ids=<redacted>", file=sys.stderr)
    from urllib.parse import quote

    root = Path(codex_home or AGENT_TYPES["grok"]["codex_home"]) / "sessions"
    try:
        encoded = quote(str(Path(project_path).resolve()), safe="")
    except OSError:
        encoded = quote(project_path, safe="")
    blocked = [str(item or "").strip() for item in (exclude_ids or ())]
    try:
        result = acc_native.call(
            None, "runtime_recovery", action="grok_capture", root=str(root / encoded),
            since=since_epoch, blocked=blocked,
        )
    except RuntimeError as exc:
        append_log(f"grok session lookup failed project={project_path} error={exc}")
        result = ""
    print("session=<redacted>", file=sys.stderr)
    return result


def latest_claude_session_id(project_path: str) -> str:
    """Return the newest Claude session id for one project.
    Parameters: project_path - project directory.
    Returns: latest matching conversation ID or empty text.
    """
    print(f"project_path={project_path}", file=sys.stderr)
    result = acc_native.call(
        None, "runtime_recovery", action="claude_match", project=project_path,
        rows=[(str(row.get("cwd") or ""), str(row.get("session_id") or ""))
              for row in claude_all_sessions(limit=80)],
    )
    print("session=<redacted>", file=sys.stderr)
    return result


def _codex_session_id_for_launch(
    entry: dict,
    codex_home: str,
    project_path: str,
    *,
    since_epoch: float | None,
    exclude_ids: set[str],
) -> str:
    """Find one Codex rollout by its creation metadata and opening prompt.

    Several launches can share a project and CODEX_HOME. A newest-file lookup
    can silently attach a concurrent launch to the wrong conversation. Return
    no id when the available evidence matches multiple rollouts.

    Parameters: entry - launch metadata; codex_home - account directory; project_path - project directory; since_epoch - earliest launch time; exclude_ids - already claimed IDs.
    Returns: one unambiguous matching conversation ID or empty text.
    """
    print(f"entry=<launch> codex_home={codex_home} project_path={project_path} since_epoch={since_epoch} exclude_ids=<private>", file=sys.stderr)
    root = session_root_for_kind("codex", codex_home)
    result = acc_native.call(None, "runtime_recovery", action="select_launch", launch={
        "root": str(root), "project": project_path, "since": since_epoch,
        "blocked": sorted(exclude_ids), **_rollout_evidence(entry),
    })
    print("session=<redacted>", file=sys.stderr)
    return result


def lookup_runtime_session_id(
    kind: str,
    project_path: str,
    env: dict | None = None,
    *,
    entry: dict | None = None,
) -> str:
    """Find a native conversation for the project and, when supplied, its launch.

    Parameters: kind - harness kind; project_path - original working directory;
        env - saved runtime environment; entry - registered launch or None.
    Returns: native conversation ID or an empty string when lookup fails.
    """
    print(f"kind={kind} project_path={project_path} "
          f"env={object.__repr__(env)} entry={object.__repr__(entry)}", file=sys.stderr)
    launch_env = dict(env or {})
    saved_env = (entry or {}).get("launch_env") or {}
    since_epoch = _entry_created_at_epoch(entry) if entry else None
    claims = claimed_runtime_session_ids(
        project_path, kind, exclude_session_id=str(entry.get("id") or ""),
    ) if entry else ()
    keys = ("GROK_HOME", "CODEX_HOME", "XDG_DATA_HOME")
    handler, storage, exclusions = acc_native.call(
        None, "runtime_recovery", action="lookup", kind=kind, registered=bool(entry),
        provider=kind in LAUNCHER_MODEL_KINDS,
        default_home=str(AGENT_TYPES.get(kind, {}).get("codex_home") or ""),
        current={key: str(launch_env.get(key) or "") for key in keys},
        saved={key: str(saved_env.get(key) or "") for key in keys},
        previous=str((entry or {}).get("pre_launch_runtime_session_id") or ""),
        claimed=list(claims),
    )
    exclude_ids = set(exclusions)
    if handler == "grok":
        result = latest_grok_session_id(
            project_path,
            str(Path(project_path).absolute() / Path(storage).expanduser()),
            since_epoch=since_epoch,
            exclude_ids=exclude_ids,
        )
    elif handler == "opencode":
        result = latest_opencode_session_id(
            project_path,
            data_home=storage,
            since_epoch=since_epoch,
            exclude_ids=exclude_ids,
        )
    elif handler == "cline":
        _, options = cline_storage_options(list((entry or {}).get("launch_command") or []))
        history_env = cline_history_env(project_path, {**launch_env, **saved_env}, options)
        result = latest_cline_session_id(project_path, env=history_env)
    elif handler == "claude":
        result = latest_claude_session_id(project_path)
    elif handler == "launch":
        result = _codex_session_id_for_launch(
            entry,
            storage,
            project_path,
            since_epoch=since_epoch,
            exclude_ids=exclude_ids,
        )
    elif handler == "latest":
        result = latest_session_id(kind, project_path, storage)
    else:
        result = ""
    print("session=<redacted>", file=sys.stderr)
    return result


def _entry_created_at_epoch(entry: dict) -> float | None:
    """Parse a registry row ``created_at`` timestamp to epoch seconds.
    Parameters: entry - launch metadata.
    Returns: creation time in seconds or None.
    """
    print("entry=<launch>", file=sys.stderr)
    raw = str(entry.get("created_at") or "").strip()
    if not raw:
        result = None
        print(result, file=sys.stderr)
        return result
    try:
        result = datetime.fromisoformat(raw.replace('Z', '+00:00')).timestamp()
        print(result, file=sys.stderr)
        return result
    except ValueError:
        result = None
        print(result, file=sys.stderr)
        return result


def _rollout_evidence(entry: dict) -> dict:
    """Collect only the launch fields needed for transcript matching.
    Parameters: entry - registered launch.
    Returns: native arguments and original prompt.
    """
    print("entry=<launch>", file=sys.stderr)
    result = {"command": [str(arg) for arg in entry.get("launch_command") or []],
              "prompt": str(entry.get("copy_prompt") or "")}
    print("result=<private evidence>", file=sys.stderr)
    return result


def runtime_session_id_exists(entry: dict, session_id: str) -> bool:
    """Validate an upstream session identifier for an ACC registry row.

    Parameters: entry - saved launch; session_id - candidate identifier.
    Returns: whether this conversation can be restored.
    """
    print(f"entry=<redacted launch>, session_id=<redacted>", file=sys.stderr)
    _result = _runtime_session_id_exists_impl(entry, session_id)
    print(_result, file=sys.stderr)
    return _result


def _cline_restore_exists(project_path: str, launch_env: dict, options: dict, runtime_id: str) -> bool:
    """Probe the selected local Cline paths before invoking the history command.
    Parameters: project_path - original directory; launch_env - saved environment;
        options - storage flags; runtime_id - normalized candidate.
    Returns: whether local records or the history command confirm this ID.
    """
    print(f"project_path={project_path} launch_env=<private> options=<storage> runtime_id=<private>",
          file=sys.stderr)
    from acc_runtime_history import cline_local_session_exists

    cline_env = cline_history_env(project_path, launch_env, options)
    paths = acc_native.call(
        None, "runtime_recovery", action="cline_paths", cwd=str(Path(project_path).absolute()),
        home=str(Path.home()), settings={key: cline_env.get(key, "") for key in
                                        (*CLINE_STORAGE_ENV_VARS, "CLINE_HUB_ADDRESS")},
    )
    if paths and cline_local_session_exists(runtime_id, *map(Path, paths)):
        print(True, file=sys.stderr)
        return True
    try:
        result = subprocess.run(
            [AGENT_TYPES["cline"]["command"], "history", "--json"],
            cwd=project_path,
            env=cline_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=10,
            check=False,
        )
        entries = json.loads(result.stdout or "[]") if result.returncode == 0 else []
    except (OSError, ValueError, subprocess.TimeoutExpired):
        print(False, file=sys.stderr)
        return False
    result = any(str(item.get("sessionId") or "") == runtime_id for item in entries if isinstance(item, dict))
    print(result, file=sys.stderr)
    return result


def _runtime_session_id_exists_impl(entry: dict, session_id: str) -> bool:
    """Validate an upstream session identifier for an ACC registry row.

    Parameters: entry - session registry row; session_id - upstream identifier.
    Returns: whether the exact session can be safely selected for restore.
    """
    print(f"entry={object.__repr__(entry)} session_id=<redacted>", file=sys.stderr)
    kind = str(entry.get("kind") or "")
    options = {}
    explicit = ""
    candidate = str(session_id or "").strip()
    if kind == "cline" and candidate:
        _, options = cline_storage_options(list(entry.get("launch_command") or []))
        explicit = options.get("--id") or ""
    elif kind == "claude" and candidate:
        _, explicit = claude_resume_options(list(entry.get("launch_command") or []))
    handler, runtime_id = acc_native.call(
        None, "runtime_recovery", action="validate", kind=kind, id=candidate,
        previous=str(entry.get("pre_launch_runtime_session_id") or ""), explicit=explicit or "",
        stored=str(entry.get("runtime_session_id") or ""), provider=kind in LAUNCHER_MODEL_KINDS,
    )
    if not handler or handler == "stored":
        result = bool(handler)
        print(result, file=sys.stderr)
        return result
    if handler == "antigravity":
        from antigravity_status import saved_conversation_exists

        result = saved_conversation_exists(Path.home(), runtime_id)
        print(result, file=sys.stderr)
        return result
    if handler == "opencode":
        from opencode_status import valid_session

        result = valid_session(entry, runtime_id, _entry_created_at_epoch(entry))
        print(result, file=sys.stderr)
        return result
    project_path = str(entry.get("project_path") or "")
    launch_env = dict(entry.get("launch_env") or {})
    codex_home = launch_env.get("CODEX_HOME") or AGENT_TYPES.get(kind, {}).get("codex_home", "")
    created_at = _entry_created_at_epoch(entry)
    if handler == "grok":
        from urllib.parse import quote

        try:
            encoded = quote(str(Path(project_path).resolve()), safe="")
        except OSError:
            encoded = quote(project_path, safe="")
        grok_home = Path(launch_env.get("GROK_HOME") or codex_home).expanduser()
        session_dir = Path(project_path).absolute() / grok_home / "sessions" / encoded / runtime_id
        if not session_dir.is_dir():
            print(False, file=sys.stderr)
            return False
        result = acc_native.call(None, "runtime_recovery", action="recent",
                                 paths=[str(session_dir)], since=created_at)
        print(result, file=sys.stderr)
        return result
    if handler in {"claude", "explicit"}:
        from session_worktree import _claude_session_files

        matches = _claude_session_files(runtime_id, launch_env.get("CLAUDE_CONFIG_DIR") or "")
        if handler == "explicit":
            result = len(matches) == 1
            print(result, file=sys.stderr)
            return result
        result = acc_native.call(None, "runtime_recovery", action="recent",
                                 paths=[str(path) for path in matches], since=created_at)
        print(result, file=sys.stderr)
        return result
    if handler == "cline":
        result = _cline_restore_exists(project_path, launch_env, options, runtime_id)
        print(result, file=sys.stderr)
        return result
    if handler == "rollout":
        root = session_root_for_kind(kind, codex_home)
        evidence = _rollout_evidence(entry) if kind == "codex" else {"command": [], "prompt": None}
        result = acc_native.call(None, "runtime_recovery", action="rollout_exists", root=str(root),
                                 id=runtime_id, since=created_at, **evidence)
        print(result, file=sys.stderr)
        return result
    print(False, file=sys.stderr)
    return False

def resolve_runtime_session_id_for_restore(entry: dict) -> str:
    """Resolve a runtime session id for restore, preferring a validated stored id.
    Parameters: entry - session registry row.
    Returns: validated or newly located runtime ID.
    """
    print("entry=<session>", file=sys.stderr)
    stored_id = str(entry.get("runtime_session_id") or "").strip()
    if stored_id and runtime_session_id_exists(entry, stored_id):
        print("session=<redacted>", file=sys.stderr)
        return stored_id
    print("session=<redacted>", file=sys.stderr)
    return lookup_runtime_session_id(
        str(entry.get("kind") or ""),
        str(entry.get("project_path") or ""),
        dict(entry.get("launch_env") or {}),
        entry=entry,
    )


def maybe_capture_wrapped_runtime_session_id(kind: str, project_path: str, env: dict | None = None) -> None:
    """Persist a validated upstream runtime session id for the active wrapped tmux session.
    Parameters: kind - harness; project_path - working directory; env - launch environment.
    Returns: None.
    """
    print(f"kind={kind} project_path={project_path} env=<redacted>", file=sys.stderr)
    if not session_run_active():
        print(None, file=sys.stderr)
        return
    tmux_name = current_tmux_session_name()
    if not tmux_name or not tmux_name.startswith("acc-"):
        print(None, file=sys.stderr)
        return
    entry = get_session_by_tmux_name(tmux_name)
    if not entry:
        print(None, file=sys.stderr)
        return
    candidate = lookup_runtime_session_id(kind, project_path, env, entry=entry)
    persist_runtime_session_id_for_entry(
        entry,
        candidate,
        validator=runtime_session_id_exists,
    )
    print(None, file=sys.stderr)
