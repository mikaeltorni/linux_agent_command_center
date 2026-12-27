"""codex-agent-tracker — agent/queue listing and printing.
"""
import fcntl
import os
import re
import subprocess
import sys
from urllib import error, parse, request
from datetime import datetime, timezone
from pathlib import Path




def _agent_projection(agent: dict) -> dict:
    """Limit native timer and selection requests to fields used by the tracker.
    Parameters: agent - original tracked record.
    Returns: fields without messages, commands or credentials.
    """
    print("agent=<record>", file=sys.stderr)
    result = {key: agent.get(key) for key in (
        "started_at", "active_started_at", "active_turn", "show_until", "active_turn_id",
        "feature_key", "kind", "cwd", "discovered",
    )}
    print("result=<projection>", file=sys.stderr)
    return result


def _ordered_agents(state: dict, active: bool) -> list[dict]:
    """Apply console ordering without replacing references to mutable records.
    Parameters: state - tracker state, active - show only visible timers.
    Returns: selected live records in display order.
    """
    print(f"state=<tracker> active={active}", file=sys.stderr)
    agents = list(state.get("agents", {}).values())
    indices = acc_native.call(None, "session_owner", action="order", active=active,
                              agents=[_agent_projection(agent) for agent in agents])
    result = [agents[i] for i in indices]
    print("result=<agents>", file=sys.stderr)
    return result


def tracked_agents(state: dict) -> list[dict]:
    """Return all tracked agent records.
    Parameters: state - tracker snapshot.
    Returns: ordered references to matching agents.
    """
    print("state=<tracker>", file=sys.stderr)
    result = _ordered_agents(state, False)
    print("result=<agents>", file=sys.stderr)
    return result


def active_agents(state: dict) -> list[dict]:
    """Return agent records that are currently active.
    Parameters: state - tracker snapshot.
    Returns: ordered references to matching agents.
    """
    print("state=<tracker>", file=sys.stderr)
    result = _ordered_agents(state, True)
    print("result=<agents>", file=sys.stderr)
    return result


def print_agents(agents: list[dict], state: dict, *, output=None) -> None:
    """Render tracked agents to the requested console.

    Parameters: agents - tracked agent rows; state - usage snapshot; output - console stream, defaulting to stdout.
    Returns: None.
    """
    print(f"agents=<redacted> state=<redacted> output={type(output).__name__}", file=sys.stderr)
    lines = acc_native.call(
        None, "monitor_lines", agents=agents, usage=state.get("usage", {}),
        models=state.get("lmstudio", {}),
        displays={kind: config["display"] for kind, config in AGENT_TYPES.items()},
    )
    print(lines, end="", file=output)
    print(None, file=sys.stderr)


def queue_counts(state: dict) -> dict[str, int]:
    """Count Local queue items by status.
    Parameters: state - tracker state.
    Returns: counts by status.
    """
    print("state=<tracker>", file=sys.stderr)
    result = _queue_status(state, "counts")
    print(result, file=sys.stderr)
    return result


def github_push_destination(repo: Path) -> tuple[str, str]:
    """Read and classify the unique GitHub origin push destination.

    Parameters: repo - local checkout whose origin will be pushed.
    Returns: the resolved push URL and verified GitHub visibility.
    """
    print(f"repo={repo}")
    remote = subprocess.run(
        ["git", "-C", str(repo), "remote", "get-url", "--push", "--all", "origin"],
        check=True, capture_output=True, text=True, timeout=30,
    ).stdout.splitlines()
    if len(remote) != 1 or not re.fullmatch(
        r"(?:https://github\.com/|git@github\.com:)[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:\.git)?", remote[0]
    ):
        raise RuntimeError(f"cannot verify unique GitHub push destination for {repo}")
    visibility = subprocess.run(
        ["gh", "repo", "view", remote[0], "--json", "visibility", "--jq", ".visibility"],
        check=True, capture_output=True, text=True, timeout=30,
    ).stdout.strip()
    if visibility not in {"PUBLIC", "PRIVATE"}:
        raise RuntimeError(f"cannot verify repository visibility for {repo}")
    result = (remote[0], visibility)
    print(result)
    return result


def remote_contains_local_branches(repo: Path, expected_remote: str) -> bool:
    """Check that every local branch is contained in its corresponding remote branch.

    Parameters: repo - local checkout; expected_remote - previously verified private push URL.
    Returns: True when every local branch is already on its matching remote branch.
    """
    print(f"repo={repo} expected_remote={expected_remote}")
    fetch_urls = subprocess.run(
        ["git", "-C", str(repo), "remote", "get-url", "--all", "origin"],
        check=True, capture_output=True, text=True, timeout=30,
    ).stdout.splitlines()
    if fetch_urls != [expected_remote]:
        print(False)
        return False
    remote_output = subprocess.run(
        ["git", "-C", str(repo), "ls-remote", "--heads", "origin"],
        check=True, capture_output=True, text=True, timeout=30,
    ).stdout.splitlines()
    local_output = subprocess.run(
        ["git", "-C", str(repo), "for-each-ref", "--format=%(objectname)%09%(refname)", "refs/heads/"],
        check=True, capture_output=True, text=True, timeout=30,
    ).stdout.splitlines()
    try:
        remote_refs = dict(line.split("\t", 1)[::-1] for line in remote_output)
        local_refs = [line.split("\t", 1) for line in local_output]
        if not local_refs or any(len(row) != 2 for row in local_refs):
            print(False)
            return False
    except ValueError:
        print(False)
        return False
    for local_tip, ref in local_refs:
        remote_tip = remote_refs.get(ref)
        if not remote_tip:
            print(False)
            return False
        if remote_tip == local_tip:
            continue
        command = ["git", "-C", str(repo), "merge-base", "--is-ancestor", local_tip, remote_tip]
        ancestry = subprocess.run(command, capture_output=True, text=True, timeout=30)
        if ancestry.returncode == 128:
            subprocess.run(
                ["git", "-C", str(repo), "fetch", "--no-write-fetch-head", "--no-tags", "--no-auto-maintenance", "origin", ref],
                check=True, capture_output=True, text=True, timeout=300,
            )
            ancestry = subprocess.run(command, capture_output=True, text=True, timeout=30)
        if ancestry.returncode != 0:
            print(False)
            return False
    print(True)
    return True


def backup_private_repositories(projects_root: Path) -> bool:
    """Push local branches of verified private GitHub repositories.

    Thin wrapper delegating to _backup_private_repositories_impl.
    Parameters: projects_root.
    Returns: the _backup_private_repositories_impl result.
    """
    print(f"projects_root={projects_root}", file=sys.stderr)
    _result = _backup_private_repositories_impl(projects_root)
    print(_result, file=sys.stderr)
    return _result

def _backup_private_repositories_impl(projects_root: Path) -> bool:
    """Push local branches of verified private GitHub repositories.

    Parameters: projects_root - directory containing local project checkouts.
    Returns: True when every private branch was pushed or already backed up.
    """
    print(f"projects_root={projects_root}")
    try:
        if not projects_root.is_dir():
            raise RuntimeError(f"project directory is missing: {projects_root}")
        repositories = []
        def walk_error(error):
            """Propagate repository discovery failures.

            Parameters: error - filesystem traversal error.
            Returns: None.
            """
            print(f"error={error}")
            raise error
        for directory, children, files in os.walk(projects_root, onerror=walk_error):
            if ".git" in children or ".git" in files:
                repo = Path(directory)
                if ".git" in files:
                    pointer = (repo / ".git").read_text(encoding="utf-8").strip()
                    if pointer.startswith("gitdir: "):
                        target = Path(pointer[len("gitdir: "):])
                        if not target.is_absolute():
                            target = repo / target
                        if not target.is_dir():
                            print(f"Skipping archived worktree with missing Git directory: {repo}")
                            continue
                repositories.append(repo)
                if ".git" in children:
                    children.remove(".git")
        private = []
        failures = []
        for repo in repositories:
            try:
                remotes = subprocess.run(
                    ["git", "-C", str(repo), "remote"],
                    check=True, capture_output=True, text=True, timeout=30,
                ).stdout.splitlines()
                if not remotes:
                    print(f"Skipping local-only repository: {repo}")
                    continue
                remote, visibility = github_push_destination(repo)
                if visibility == "PUBLIC":
                    continue
                dirty = subprocess.run(
                    ["git", "-C", str(repo), "status", "--porcelain", "--untracked-files=normal"],
                    check=True, capture_output=True, text=True, timeout=30,
                ).stdout
                if dirty:
                    print(f"Leaving uncommitted changes locally: {repo}")
                private.append((repo, remote))
            except (OSError, subprocess.SubprocessError, RuntimeError) as exc:
                failures.append(f"{repo}: {exc}")
        for repo, remote in private:
            try:
                current, visibility = github_push_destination(repo)
                if current != remote:
                    raise RuntimeError(f"push destination changed during backup: {repo}")
                if visibility != "PRIVATE":
                    raise RuntimeError(f"repository is no longer verified private: {repo}")
                try:
                    subprocess.run(["git", "-C", str(repo), "push", "--all", "origin"],
                                   check=True, capture_output=True, text=True, timeout=300)
                except subprocess.CalledProcessError:
                    if not remote_contains_local_branches(repo, remote):
                        raise
                    print(f"All local branches already exist on their remote branches: {repo}")
            except (OSError, subprocess.SubprocessError, RuntimeError) as exc:
                failures.append(f"{repo}: {exc}")
        if failures:
            raise RuntimeError("; ".join(failures))
    except (OSError, subprocess.SubprocessError, RuntimeError) as exc:
        print(f"Shutdown cancelled: private repository backup failed: {exc}", file=sys.stderr)
        print(False)
        return False
    print(True)
    return True


def announce_start_async(
    label: str,
    voice: str,
    codex_home: str,
    project_name: str = "",
    model_name: str = "",
) -> None:
    """Queue start speech without delaying the agent runtime.

    Tracker state is registered synchronously before this call. Speech itself
    runs detached because cold synthesis can take several seconds and must not
    sit on the launcher's critical path.
    """
    if not voice:
        return
    spawn_agent_tts(
        [
            "announce",
            "--event",
            "start",
            "--voice",
            voice,
            "--codex-home",
            codex_home,
            "--label",
            label,
            "--project-name",
            project_name,
            "--model-name",
            model_name,
        ]
    )
    append_log(f"queued start announce label={label} project={project_name} voice={voice}")


def announce_finish_async(
    label: str,
    voice: str,
    codex_home: str,
    project_name: str = "",
    current_project_path: str = "",
    task_description: str = "",
    completion_message: str = "",
    model_name: str = "",
    terminal_pid: int | None = None,
) -> None:
    """Queue completion speech for a tracker-claimed lifecycle event.

    Parameters: label - provider label; voice - Kokoro voice; codex_home - runtime home;
        project_name - spoken name; current_project_path - working project;
        task_description - fallback task; completion_message - explicit wording;
        model_name - spoken model label; terminal_pid - tracked process.
    Returns: None.
    """
    print(f"label={label} voice={voice} codex_home={codex_home} project_name={project_name} "
          f"current_project_path={current_project_path} task_description=<private> "
          f"completion_message=<private> model_name={model_name} terminal_pid={terminal_pid}",
          file=sys.stderr)
    if not voice:
        print(None, file=sys.stderr)
        return
    spawn_agent_tts(
        [
            "announce",
            "--event",
            "finish",
            "--voice",
            voice,
            "--codex-home",
            codex_home,
            "--label",
            label,
            "--project-name",
            project_name,
            "--project-path",
            current_project_path,
            "--task-description",
            task_description,
            "--completion-message",
            completion_message,
            "--model-name",
            model_name,
        ],
        playback_deduped=True,
        **({"terminal_pid": terminal_pid} if terminal_pid is not None else {}),
    )
    append_log(f"queued finish announce label={label} project={project_name} voice={voice}")
    print(None, file=sys.stderr)


# Removed: blanket "All sessions finished working" announcement.
# Individual agent completion sounds are handled by announce_finish_once().
# def announce_all_finished_async() -> None:
#     voice = os.environ.get("CODEX_TTS_VOICE", os.environ.get("CODEX__TTS_VOICE", "af_aoede"))
#     codex_home = str(Path.home() / ".codex")
#     try:
#         subprocess.Popen(
#             [
#                 sys.executable,
#                 str(Path(__file__).resolve()),
#                 "voice",
#                 "--text",
#                 "All sessions finished working",
#                 "--voice",
#                 voice,
#                 "--codex-home",
#                 codex_home,
#             ],
#             stdin=subprocess.DEVNULL,
#             stdout=subprocess.DEVNULL,
#             stderr=subprocess.DEVNULL,
#             start_new_session=True,
#         )
#         append_voice_log("queued all agents finished voice")
#     except Exception as exc:
#         append_voice_log(f"queue all agents finished voice failed: {exc}")


def has_active_or_queued_work(state: dict) -> bool:
    """Return whether tracked or queued work remains.
    Parameters: state - tracker state.
    Returns: whether a queued or running item remains.
    """
    print("state=<tracker>", file=sys.stderr)
    result = _queue_status(state, "busy")
    print(result, file=sys.stderr)
    return result


def update_all_finished_announcement(state: dict) -> None:
    """Track whether all agents have been idle long enough to consider done.
    Parameters: state - tracker state.
    Returns: None.
    """
    print("state=<tracker>", file=sys.stderr)
    set_time = _queue_status(state, "idle", since=bool(state.get("all_done_since")))
    if set_time is not None:
        state["all_done_since"] = now() if set_time else None
        state["all_done_announced"] = False
    print(None, file=sys.stderr)
