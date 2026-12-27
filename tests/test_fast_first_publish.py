"""Startup regressions: the first taskbar publish must not compete with optional work."""

import json
import os
import threading
import time

import agent_status_publisher as publisher
import tracker_sessions as registry_ops
from test_agent_tracker_runtime import load_tracker_module
from worktree_behind import WorktreeBehindCache


def test_optional_workers_wait_for_first_publish(monkeypatch, tmp_path):
    """Optional collectors start only after the first status tick has finished.

    Parameters: monkeypatch - isolated publisher hooks; tmp_path - tracker state directory.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    seen = []

    def tick(state, rows, **options):
        """Record which publisher threads are alive during the first slow tick.

        Parameters: state - tracker state; rows - registry; options - tick parameters.
        Returns: an empty snapshot.
        """
        print(f"state={state} rows={rows} options={options}")
        if not seen:
            time.sleep(0.3)
            seen.append(sorted(t.name for t in threading.enumerate() if t.name.startswith("acc-")))
        result = {"entries": []}
        print(result)
        return result

    monkeypatch.setattr(publisher, "publish_agent_status_tick", tick)
    with publisher.background_status_publisher(lambda: {}, lambda: [], startup_grace=5.0):
        running = {t.name for t in threading.enumerate()}
    assert seen == [["acc-status-publisher"]]
    assert {"acc-reasoning-effort", "acc-workflow-starts"} <= running
    print(None)


def test_failed_or_blocked_first_publish_releases_optional_workers(monkeypatch, tmp_path):
    """A failing tick releases immediately and a blocked one only until the grace ends.

    Parameters: monkeypatch - isolated publisher hooks; tmp_path - tracker state directory.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    release = threading.Event()

    def fail(*args, **options):
        """Fail like a transient snapshot error.

        Parameters: args - tick inputs; options - tick parameters.
        Returns: never; raises OSError.
        """
        print(f"args={args} options={options}")
        raise OSError("temporary")

    def block(*args, **options):
        """Hold the tick like a wedged external probe.

        Parameters: args - tick inputs; options - tick parameters.
        Returns: an empty snapshot after release.
        """
        print(f"args={args} options={options}")
        release.wait(5)
        result = {"entries": []}
        print(result)
        return result

    for tick, grace, low, high in ((fail, 5.0, 0.0, 2.0), (block, 0.4, 0.35, 3.0)):
        release.clear()
        monkeypatch.setattr(publisher, "publish_agent_status_tick", tick)
        started = time.monotonic()
        with publisher.background_status_publisher(lambda: {}, lambda: [], startup_grace=grace):
            waited = time.monotonic() - started
            names = {t.name for t in threading.enumerate()}
            release.set()
        assert low <= waited < high, (tick.__name__, waited)
        assert "acc-reasoning-effort" in names
    print(None)


def test_monitor_discards_worker_prints_without_system_calls():
    """Discarded Python prints must not write a descriptor and so yield the interpreter lock.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    import sys
    tracker = load_tracker_module()
    real_write, writes = os.write, []
    with tracker.monitor_console():
        sink = sys.stdout
        assert sink.write("trace\n") == 6
        sink.flush()
        assert sink.writable()
        assert not hasattr(sink, "buffer")
        descriptor = sink.fileno()
        real_write(descriptor, b"child output")
        writes.append(os.fstat(descriptor).st_rdev == os.stat(os.devnull).st_rdev)
    assert writes == [True]
    print(None)


def test_unchanged_registry_is_normalized_once(monkeypatch, tmp_path):
    """Polling an unchanged registry reuses normalized rows, yet callers stay isolated.

    Parameters: monkeypatch - normalization spy; tmp_path - registry root.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    path = registry_ops.registry_path(tmp_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    def save(name):
        """Atomically replace the registry like its production writers.

        Parameters: name - project name carried by a legacy launch key.
        Returns: None.
        """
        print(f"name={name}")
        staged = path.with_suffix(".new")
        staged.write_text(json.dumps({"sessions": {"a": {
            "id": "a", "last_opened_at": "2026", "launch_env": {"CODEX_AGENT_PROJECT_NAME": name}}}}))
        os.replace(staged, path)
        print(None)

    calls = []
    real = registry_ops.acc_native.call
    monkeypatch.setattr(
        registry_ops.acc_native, "call",
        lambda *args, **kwargs: calls.append(kwargs.get("action")) or real(*args, **kwargs),
    )
    save("one")
    first = registry_ops.list_sessions(tmp_path)
    assert first[0]["launch_env"]["ACC_AGENT_PROJECT_NAME"] == "one"
    first[0]["launch_env"]["ACC_AGENT_PROJECT_NAME"] = "mutated"
    first.clear()
    assert registry_ops.list_sessions(tmp_path)[0]["launch_env"]["ACC_AGENT_PROJECT_NAME"] == "one"
    assert calls == ["list"]
    save("two")
    assert registry_ops.list_sessions(tmp_path)[0]["launch_env"]["ACC_AGENT_PROJECT_NAME"] == "two"
    assert calls == ["list", "list"]
    path.unlink()
    assert registry_ops.list_sessions(tmp_path) == []
    print(None)


def test_worktree_refreshes_are_bounded(tmp_path):
    """Priming many checkouts must not run one Git probe per checkout at once.

    Parameters: tmp_path - parent of the primed checkout paths.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    lock, active, peak, done = threading.Lock(), [0], [0], []

    def probe(path, *, runner=None):
        """Track overlapping probes.

        Parameters: path - checkout; runner - unused Git runner.
        Returns: a fixed count.
        """
        print(f"path={path} runner={runner}")
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        time.sleep(0.02)
        with lock:
            active[0] -= 1
            done.append(path)
        print(1)
        return 1

    cache = WorktreeBehindCache(compute_count=probe)
    paths = [tmp_path / str(index) for index in range(24)]
    cache.prime(paths)
    deadline = time.monotonic() + 5
    while len(done) < 24 and time.monotonic() < deadline:
        time.sleep(0.02)
    assert len(done) == 24
    assert peak[0] <= 4
    print(None)


def test_publisher_rests_as_long_as_a_slow_pass(monkeypatch, tmp_path):
    """A pass slower than the polling interval is followed by an equal rest.

    Parameters: monkeypatch - isolated publisher hooks; tmp_path - tracker state directory.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    passes, finished = [], threading.Event()

    def tick(state, rows, **options):
        """Take longer than the polling interval and record when the pass ran.

        Parameters: state - tracker state; rows - registry; options - tick parameters.
        Returns: an empty snapshot.
        """
        print(f"state={state} rows={rows} options={options}")
        started = time.monotonic()
        time.sleep(0.3)
        passes.append((started, time.monotonic()))
        if len(passes) == 3:
            finished.set()
        result = {"entries": []}
        print(result)
        return result

    monkeypatch.setattr(publisher, "publish_agent_status_tick", tick)
    with publisher.background_status_publisher(lambda: {}, lambda: [], startup_grace=5.0):
        assert finished.wait(10)
    rests = [later[0] - earlier[1] for earlier, later in zip(passes, passes[1:])]
    assert min(rests) >= 0.28, rests
    print(None)
