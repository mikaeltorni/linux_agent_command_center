"""codex-agent-tracker — console monitor loop and idle quota probes.
"""
import fcntl
import io
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager, nullcontext, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path

from acc_logging_utils import drop_stderr_traces




class DiscardedText(io.TextIOBase):
    """Text stream that drops Python prints in memory.

    A print to ``/dev/null`` is a system call that releases the interpreter
    lock, so each trace line let a busy worker thread run for a whole switch
    interval and multiplied status latency many times over.
    """

    encoding = "utf-8"

    def __init__(self, descriptor: int) -> None:
        """Remember the null descriptor offered to code that needs a real file.

        Parameters: self - sink; descriptor - open null-device descriptor.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} descriptor={descriptor}")
        super().__init__()
        self._descriptor = descriptor
        print(None)

    # The stream methods below implement print itself and must not call it.
    def fileno(self) -> int:
        """Return the null descriptor.

        Parameters: self - sink.
        Returns: descriptor that discards child output.
        """
        return self._descriptor

    def writable(self) -> bool:
        """Report that text is accepted.

        Parameters: self - sink.
        Returns: True.
        """
        return True

    def write(self, text: str) -> int:
        """Drop text without a system call.

        Parameters: self - sink; text - discarded text.
        Returns: number of characters accepted.
        """
        return len(text)


@contextmanager
def monitor_console():
    """Keep one dashboard stream while discarding stdout and routine stderr traces.

    Parameters: none.
    Returns: context yielding the original dashboard console.
    """
    print("parameters=none")
    original = sys.stdout
    try:
        descriptor = original.fileno()
    except (AttributeError, OSError, ValueError):
        descriptor = None
    original.flush()
    with os.fdopen(os.dup(1), "w", encoding=original.encoding or "utf-8") as native_console, open(os.devnull, "w") as diagnostics:
        console = native_console if descriptor == 1 else original
        os.dup2(diagnostics.fileno(), 1)
        try:
            sink = DiscardedText(diagnostics.fileno())
            with redirect_stdout(sink), drop_stderr_traces(sink):
                yield console
        finally:
            try:
                console.flush()
            finally:
                os.dup2(native_console.fileno(), 1)
    print(None)


@contextmanager
def background_idle_codex_probes():
    """Run the quiet automatic worker during the monitor lifetime.

    Parameters: none.
    Returns: context covering the background worker.
    """
    print("parameters=none", file=sys.stderr)
    worker = None
    try:
        worker = subprocess.Popen(
            [sys.executable, str(Path(__file__).resolve()), "_auto-rate-limit-worker"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    except OSError as exc:
        append_log(f"automatic Codex worker failed to start: {exc}")
    try:
        yield
    finally:
        if worker is not None:
            worker.terminate()
            try:
                worker.wait(timeout=5)
            except subprocess.TimeoutExpired:
                worker.kill()
                worker.wait()
    print(None, file=sys.stderr)


ANTIGRAVITY_QUOTA_PROBES = (
    ("gemini-4-hydrogen-low", {"5h": 18_000, "week": 604_800}),
    ("claude-sonnet-5-5-low", {"Claude/GPT 5h": 18_000, "Claude/GPT week": 604_800}),
)


def _antigravity_idle_windows(entry, labels, now):
    """Identify unstarted or elapsed quota windows in a verified reading.

    Parameters: entry - Antigravity quota snapshot; labels - bucket labels and periods;
        now - current Unix time.
    Returns: qualifying quota window labels.
    """
    print(f"entry={entry} labels={labels} now={now}", file=sys.stderr)
    windows = []
    observed = entry.get("observed_at")
    if (entry.get("source") == "antigravity_usage" and entry.get("enabled") is True
            and entry.get("available") is True and not entry.get("stale") and not entry.get("error")
            and type(observed) in (float, int) and 0 <= now - observed <= 180):
        for window in entry.get("windows") or []:
            label = window.get("label")
            if label not in labels:
                continue
            reset = window.get("resets_at")
            full = window.get("used_percent") == 0
            elapsed = type(reset) in (float, int) and reset <= now
            placeholder = (type(reset) in (float, int)
                           and abs(reset - observed - labels[label]) <= 90)
            if elapsed or (full and (reset is None or placeholder)):
                windows.append(label)
    print(windows, file=sys.stderr)
    return windows


def _spawn_antigravity_probe(model):
    """Start one native quota-window request in a private, tool-free profile.

    Parameters: model - native Hydrogen Low or Sonnet Low slug.
    Returns: whether the child process was started.
    """
    print(f"model={model}", file=sys.stderr)
    binary = Path.home() / ".local/share/linux_codex_claude_code_setup/antigravity/agy"
    result = False
    if os.access(binary, os.X_OK):
        private_home = None
        try:
            private_home = Path(tempfile.mkdtemp(prefix="acc-antigravity-probe-", dir="/tmp"))
            agent_dir = private_home / ".gemini/config/agents/quota-probe"
            agent_dir.mkdir(parents=True)
            (agent_dir / "agent.md").write_text(
                "---\nname: quota-probe\ndescription: Quota probe\nmainAgent: true\nsubagent: false\n"
                "tools: []\nskills: []\n---\n",
                encoding="utf-8",
            )
            # Preserve the desktop keyring connection while excluding user
            # settings, workspace instructions, and alternate API credentials.
            runtime_dir = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
            env = {
                "HOME": str(private_home),
                "PATH": os.defpath,
                "XDG_RUNTIME_DIR": runtime_dir,
                "DBUS_SESSION_BUS_ADDRESS": os.environ.get("DBUS_SESSION_BUS_ADDRESS") or f"unix:path={runtime_dir}/bus",
                "XDG_CONFIG_HOME": str(private_home / ".config"),
                "XDG_DATA_HOME": str(private_home / ".local/share"),
                "XDG_STATE_HOME": str(private_home / ".local/state"),
                "XDG_CACHE_HOME": str(private_home / ".cache"),
                "AGY_CLI_DISABLE_AUTO_UPDATE": "true",
            }
            env.update({key: os.environ[key] for key in ("DISPLAY", "WAYLAND_DISPLAY", "LANG", "USER")
                        if key in os.environ})
            subprocess.Popen(
                ["/bin/sh", "-c", """probe_home=$1; shift
trap 'rm -rf -- "$probe_home"' EXIT
timeout --kill-after=5s 60 "$@"
""", "acc-antigravity-probe", str(private_home),
                 str(binary), "--agent", "quota-probe", "--model", model, "--sandbox",
                 "--disable-slash-commands", "--print-timeout", "45s", "--output-format", "json", "-p", "Say OK."],
                cwd=private_home, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, start_new_session=True,
            )
            result = True
        except OSError as exc:
            if private_home is not None:
                shutil.rmtree(private_home, ignore_errors=True)
            append_log(f"Antigravity quota probe failed to start: {exc}")
    print(result, file=sys.stderr)
    return result


def _antigravity_has_active_work():
    """Check tracked Antigravity launches before using the shared login.

    Parameters: none.
    Returns: whether a live launch is working or has no confirmed lifecycle state.
    """
    print("parameters=none", file=sys.stderr)
    sessions = [row for row in live_wrapped_sessions() if row.get("kind") == "antigravity"]
    result = False
    if sessions:
        records = {row.get("feature_key"): row for row in load_state().get("agents", {}).values()
                   if row.get("kind") == "antigravity" and row.get("feature_key")}
        for session in sessions:
            feature = (session.get("launch_env") or {}).get("ACC_FEATURE_KEY")
            agent = records.get(feature, {})
            started = parse_time(agent.get("started_at"))
            ready = bool(agent.get("active_completed_at")) or (
                started is not None and time.time() - started.timestamp() >= 60
            )
            if agent.get("active_turn") is not False or not ready:
                result = True
                break
    print(result, file=sys.stderr)
    return result


def _automatic_antigravity_probes():
    """Start eligible Antigravity quota pools with durable retry limits.

    Parameters: none.
    Returns: whether the quota check ran successfully.
    """
    print("parameters=none", file=sys.stderr)
    entry = read_rate_limit_status().get("clis", {}).get("antigravity") or {}
    now = time.time()
    eligible = [model for model, labels in ANTIGRAVITY_QUOTA_PROBES
                if _antigravity_idle_windows(entry, labels, now)]
    if not eligible or _antigravity_has_active_work():
        print(True, file=sys.stderr)
        return True
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    path = STATE_DIR / "antigravity-rate-limit-attempts.json"
    with path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            attempts = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
            if not isinstance(attempts, dict):
                raise ValueError("invalid Antigravity attempt ledger")
        except (OSError, ValueError) as exc:
            append_log(f"automatic Antigravity probes deferred: {exc}")
            print(False, file=sys.stderr)
            return False
        for model in eligible:
            last = attempts.get(model, 0)
            if type(last) not in (int, float) or not math.isfinite(last) or now - last < 600:
                continue
            attempts[model] = now
            stage = path.with_suffix(".tmp")
            stage.write_text(json.dumps(attempts), encoding="utf-8")
            os.replace(stage, path)
            _spawn_antigravity_probe(model)
    print(True, file=sys.stderr)
    return True


def cmd_auto_rate_limit_worker(args) -> int:
    """Check locally published Codex and Antigravity windows every two seconds.

    Parameters: args - parsed internal worker arguments.
    Returns: zero after its monitor stops.
    """
    print(f"args={args}", file=sys.stderr)
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    parent = os.getppid()
    with (STATE_DIR / "auto-rate-limit-worker.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        previous = {}
        directory = STATE_DIR / "auto-rate-limit-work"
        directory.mkdir(mode=0o700, exist_ok=True)
        while os.getppid() == parent:
            try:
                _automatic_codex_probes(str(directory), previous)
            except Exception as exc:
                append_log(f"automatic Codex probe check failed error={exc}")
            try:
                _automatic_antigravity_probes()
            except Exception as exc:
                append_log(f"automatic Antigravity probe check failed error={exc}")
            time.sleep(2)
    print(0, file=sys.stderr)
    return 0


def cmd_monitor(_args) -> int:
    """Run the dashboard without sending internal traces through tmux.

    Parameters: _args - parsed zero-operand monitor options.
    Returns: monitor exit status.
    """
    print(f"_args={_args}")
    runtime_guard = RuntimeSourceGuard(loaded_runtime_source_paths())
    print("Codex/Local tracker monitor. Detach tmux with Ctrl-b, then d.", flush=True)
    # The monitor owns this process and its workers. Full diagnostic prints
    # must not compete with interactive panes on the shared tmux server.
    # Log records and failures keep stderr; join workers before restoring stdout.
    with monitor_console() as output:
        with background_status_publisher(load_state, list_sessions, agent_completion_text), background_activity_publisher(), background_github_activity_monitor(), background_idle_codex_probes():
            result = _monitor_loop(runtime_guard, output=output)
    print(result)
    return result


def _monitor_loop(runtime_guard: RuntimeSourceGuard, *, output=None) -> int:
    """Run scanning, announcements and queue management beside the publisher.

    Parameters: runtime_guard - source-change monitor; output - dashboard console, defaulting to stdout.
    Returns: successful exit code after replacement or requested shutdown.
    """
    print(f"runtime_guard={runtime_guard} output={output}")
    output = sys.stdout if output is None else output
    while True:
        if reexec_monitor_if_runtime_changed(runtime_guard, output=output):
            print(0)
            return 0
        with locked_state() as state:
            clean_stale_agents(state)
            scan_live_agents(state)
            clean_stale_queue_items(state)
            mark_running_queue_done(state)
            update_all_finished_announcement(state)
            update_lmstudio_process_state(state)
            prompt_starts = watch_session_logs_once(state)
            stop_rate_limited_turns(state)
            announce_rate_limits_once(state, list_sessions())
            process_pending_qwen_interrupts(state)
            stopped_announced = update_stopped_agents_from_panes(
                state,
                list_sessions(),
                run_agent_tts=run_agent_tts,
                agent_tts_available=agent_tts_available,
                append_log=append_log,
            )
            titles_fixed = _maybe_rescan_live_titles(state)
            agents = active_agents(state)
            counts = queue_counts(state)
            shutdown_requested = bool(state.get("shutdown_requested"))
            should_poweroff = shutdown_requested and not agents

        deliver_overdue_native_completions()
        print("\033[2J\033[H", end="", file=output)
        print(f"Agent Command Center - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}", file=output)
        print(f"State: {STATE_FILE}", file=output)
        print(file=output)
        if agents:
            print(f"{len(agents)} tracked session(s) running:", file=output)
            print_agents(agents, state, output=output)
        else:
            print("No tracked sessions running.", file=output)
        print(file=output)
        print(f"Local queue: queued {counts.get('queued', 0)}, running {counts.get('running', 0)}, done {counts.get('done', 0)}, failed {counts.get('failed', 0)}, cancelled {counts.get('cancelled', 0)}", file=output)
        print("Shutdown armed: " + ("yes" if shutdown_requested else "no"), file=output)
        print(f"Prompt starts detected this tick: {prompt_starts}", file=output)
        print(f"Stopped announcements this tick: {stopped_announced}", file=output)
        print(f"Titles rewritten this tick: {titles_fixed}", file=output)
        print("Shutdown request: codex-agents-shutdown-when-done", file=output)
        print("Commands: ca | cx | cca | cla | cr | ccr | clr | cra | ccra | clra | cac | ccc | clac | qa | qr | qra | qac | agent-command-center queue list", file=output)
        output.flush()

        if should_poweroff:
            poweroff()
            print(0)
            return 0
        time.sleep(1)
