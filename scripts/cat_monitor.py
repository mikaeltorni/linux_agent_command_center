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

import acc_native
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
                # Rust writes directly to fd 2, bypassing Python's redirected stream.
                # Older libraries can still be loaded during a rolling update.
                set_traces = getattr(acc_native._library(), "acc_set_monitor_traces", None)
                previous = set_traces(0) if set_traces else None
                try:
                    yield console
                finally:
                    if set_traces:
                        set_traces(previous)
        finally:
            try:
                console.flush()
            finally:
                os.dup2(native_console.fileno(), 1)
    print(None)


# Programs beside the installed tracker, with their arguments.
NATIVE_WORKERS = (("acc-rate-limit-worker", str(Path(__file__).resolve())), ("acc-github-activity",), ("acc-opencode-free",))
_running_workers: list[subprocess.Popen] = []


def worker_path(name: str) -> Path:
    """Locate a native program beside the installed tracker.

    Parameters: name - program name.
    Returns: its path.
    """
    print(f"name={name}", file=sys.stderr)
    path = Path(__file__).resolve().with_name(name)
    print(path, file=sys.stderr)
    return path


def stop_native_workers() -> None:
    """Stop the workers, which would otherwise survive a re-executed monitor.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none", file=sys.stderr)
    for worker in _running_workers:
        worker.terminate()
    while _running_workers:
        worker = _running_workers.pop()
        try:
            worker.wait(timeout=5)
        except subprocess.TimeoutExpired:
            worker.kill()
            worker.wait()
    print(None, file=sys.stderr)


@contextmanager
def background_native_workers():
    """Run the native background programs during the monitor lifetime.

    Parameters: none.
    Returns: context covering the workers.
    """
    print("parameters=none", file=sys.stderr)
    for name, *arguments in NATIVE_WORKERS:
        try:
            _running_workers.append(subprocess.Popen(
                [str(worker_path(name)), *arguments],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            ))
        except OSError as exc:
            append_log(f"{name} failed to start: {exc}")
    try:
        yield
    finally:
        stop_native_workers()
    print(None, file=sys.stderr)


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
        with background_status_publisher(load_state, list_sessions, agent_completion_text), background_activity_publisher(), background_native_workers():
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
        if reexec_monitor_if_runtime_changed(runtime_guard, output=output, before_exec=stop_native_workers):
            print(0)
            return 0
        try:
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
                counts = queue_counts(state, line=True)
                shutdown_requested = bool(state.get("shutdown_requested"))
                should_poweroff = shutdown_requested and not agents

            deliver_overdue_native_completions()
        except DamagedStateError as exc:
            # Keep running, so the dashboard recovers once the table is reset.
            print(f"\033[2J\033[H{exc}", file=output, flush=True)
            time.sleep(1)
            continue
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
        print(f"Local queue: {counts}", file=output)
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
