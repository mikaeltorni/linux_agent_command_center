"""Public compatibility differentials for the five AFK snapshot readers."""

import json
from unittest.mock import Mock

import pytest

import acc_afk_snapshot as snapshot
from test_afk_indicator_common import _install_fake_command


def _calls(path):
    """Read fake-command invocations from an isolated log.

    Parameters: path - temporary JSON-lines call log.
    Returns: decoded argv and locale records.
    """
    print(f"path={path}")
    result = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
    print(result)
    return result


@pytest.fixture
def command_env(monkeypatch, tmp_path):
    """Provide isolated fake desktop commands and their call log.

    Parameters: monkeypatch - PATH fixture; tmp_path - isolated command directory.
    Returns: command installer and call-log path.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    directory = tmp_path / "bin"
    directory.mkdir()
    calls = tmp_path / "calls.jsonl"
    monkeypatch.setenv("PATH", f"{directory}:/usr/bin:/bin")

    def install(name, output=b"", mode="success", exit_code=0, delay=0.0):
        """Install one fake command with deterministic output or failure.

        Parameters: name - command name; output - raw stdout bytes; mode - success/exit/timeout behavior;
            exit_code - failure status; delay - timeout-mode sleep seconds.
        Returns: the executable path.
        """
        print(f"name={name} output={output!r} mode={mode} exit_code={exit_code} delay={delay}")
        script = f"""import json, os, sys, time
with open({str(calls)!r}, "a", encoding="utf-8") as stream:
    stream.write(json.dumps({{"argv": sys.argv, "lc_all": os.environ.get("LC_ALL")}}) + "\\n")
mode = {mode!r}
if mode != "closed-timeout":
    os.write(1, bytes.fromhex({output.hex()!r}))
if mode == "exit":
    sys.exit({exit_code})
if mode == "timeout":
    time.sleep({delay!r})
if mode == "closed-timeout":
    os.close(1)
    time.sleep({delay!r})
"""
        path = _install_fake_command(directory, name, script)
        print(path)
        return path

    print(f"install={install} calls={calls}")
    return install, calls


@pytest.mark.parametrize(
    "value",
    [
        None, "", "15", "  +1_5  ", "١٥", "１５", "४", "1__5", "_15", "15_",
        "0", "-2", "+0", "1_0", "\x1c15\x1c", "\u200b15\u200b", "²", "4.0",
        "0x10", "1e2", pytest.param("9" * 4301, id="beyond-int-digit-limit"),
    ],
)
def test_screensaver_environment_int_matches_python(monkeypatch, value):
    """Match Python environment integer conversion and positive-delay validation.

    Parameters: monkeypatch - environment fixture; value - raw environment value or None.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} value={value!r}")
    monkeypatch.setattr(snapshot, "DEFAULT_SCREENSAVER_SECONDS", 60, raising=False)
    if value is None:
        monkeypatch.delenv("ACC_AFK_SCREENSAVER_SECONDS", raising=False)
    else:
        monkeypatch.setenv("ACC_AFK_SCREENSAVER_SECONDS", value)
    try:
        parsed = int(value) if value is not None else None
    except ValueError:
        parsed = None
    expected = parsed if parsed is not None and parsed > 0 else 60
    assert snapshot.read_screensaver_delay() == expected
    print(None)


@pytest.mark.parametrize(
    "settings,audio,expected,audio_called",
    [
        ({"afk_timeout_seconds": 100, "afk_muted_timeout_seconds": 100}, True, 100, False),
        ({"afk_timeout_seconds": 100, "afk_muted_timeout_seconds": 200}, False, 100, True),
        ({"afk_timeout_seconds": 100, "afk_muted_timeout_seconds": 200}, True, 200, True),
        ({"afk_timeout_seconds": 100, "afk_muted_timeout_seconds": 0}, True, 100, False),
        ({}, True, 300, False),
    ],
)
def test_timeout_preserves_short_circuit_and_monkeypatches(monkeypatch, tmp_path, settings, audio, expected, audio_called):
    """Preserve public helper substitution and conditional audio reading order.

    Parameters: monkeypatch - helper fixture; tmp_path - isolated path; settings - fake publication;
        audio - fake mute result; expected - selected delay; audio_called - whether audio must be read.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} settings={settings} audio={audio} expected={expected} audio_called={audio_called}")
    path = tmp_path / "settings.json"
    order = []
    monkeypatch.setattr(snapshot, "read_snapshot", lambda candidate: order.append("read") or settings)
    monkeypatch.setattr(snapshot, "default_audio_sink_muted", lambda: order.append("audio") or audio)
    assert snapshot.read_afk_timeout(path) == expected
    assert order == ["read"] + (["audio"] if audio_called else [])
    print(None)


def test_timeout_native_error_precedes_audio(monkeypatch, tmp_path):
    """Propagate snapshot/native failure before attempting an audio read.

    Parameters: monkeypatch - native and audio fixture; tmp_path - isolated path.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    audio = Mock(return_value=True)
    monkeypatch.setattr(snapshot, "read_snapshot", lambda path: {"afk_timeout_seconds": 100})
    monkeypatch.setattr(snapshot, "default_audio_sink_muted", audio)
    monkeypatch.setattr(snapshot.acc_native, "call", Mock(side_effect=RuntimeError("boom")))
    with pytest.raises(RuntimeError, match="boom"):
        snapshot.read_afk_timeout(tmp_path / "settings.json")
    audio.assert_not_called()
    print(None)


@pytest.mark.parametrize(
    "output,mode,expected,error",
    [
        (b"Mute: yes\n", "success", True, None),
        (b"\x1cMute: yes\x1c", "success", True, None),
        (b"Mute: no\n", "success", False, None),
        (b"mute: yes\n", "success", False, None),
        (b"Mute: yes\n", "exit", False, None),
        (b"\xff", "exit", None, UnicodeDecodeError),
        (b"", "timeout", False, None),
        (b"", "closed-timeout", False, None),
        (b"\xff", "success", None, UnicodeDecodeError),
        (b"", "missing", False, None),
    ],
)
def test_audio_reader_output_and_failures(command_env, output, mode, expected, error):
    """Match pactl parsing, command failures, timeouts, and decoding errors.

    Parameters: command_env - fake command fixture; output - raw stdout; mode - command behavior;
        expected - normal result; error - required exception type.
    Returns: None.
    """
    print(f"command_env={command_env} output={output!r} mode={mode} expected={expected} error={error}")
    install, calls = command_env
    if mode != "missing":
        install("pactl", output, mode, exit_code=7, delay=1.2)
    if error is not None:
        with pytest.raises(error):
            snapshot.default_audio_sink_muted()
    else:
        assert snapshot.default_audio_sink_muted() is expected
    records = _calls(calls)
    if mode == "success":
        assert records[0]["argv"][1:] == ["get-sink-mute", "@DEFAULT_SINK@"]
        assert records[0]["lc_all"] == "C"
    print(None)


@pytest.mark.parametrize(
    "output,mode,expected,error",
    [
        (b"(uint64 123,)\n", "success", 123, None),
        ("(uint64 ١٥,)\n".encode(), "success", 15, None),
        ("(uint64 １５,)\x1c".encode(), "success", 15, None),
        (b"(uint64 123,) trailing", "success", None, None),
        (b"garbage", "success", None, None),
        (b"(uint64 123,)", "exit", None, None),
        (b"\xff", "exit", None, UnicodeDecodeError),
        (b"", "closed-timeout", None, None),
        (b"\xff", "success", None, UnicodeDecodeError),
        (b"(uint64 " + b"9" * 4301 + b",)", "success", None, ValueError),
        (b"", "missing", None, None),
    ],
)
def test_idle_reader_output_and_failures(command_env, output, mode, expected, error):
    """Match Mutter idle parsing, Python integer conversion, and command errors.

    Parameters: command_env - fake command fixture; output - raw stdout; mode - command behavior;
        expected - normal result; error - required exception type.
    Returns: None.
    """
    print(f"command_env={command_env} output={output!r} mode={mode} expected={expected} error={error}")
    install, calls = command_env
    if mode != "missing":
        install("gdbus", output, mode, exit_code=7, delay=2.2)
    if error is not None:
        with pytest.raises(error):
            snapshot.idle_milliseconds()
    else:
        assert snapshot.idle_milliseconds() == expected
    if mode != "missing":
        assert len(_calls(calls)) == 1
    print(None)


@pytest.mark.parametrize(
    "output,mode,expected,error",
    [
        (b"DP-0 connected 1920x1080+0+0\nDP-4 connected primary 3840x2160+0+2160\n", "success", "3840x2160+0+2160", None),
        (b"DP-0 connected 1920x1080+0+0\nDP-1 connected 1280x720+1920+0\n", "success", "1920x1080+0+0", None),
        (b"DP-0 connected primary invalid\nDP-1 connected 1280x720+1920+0\n", "success", "1280x720+1920+0", None),
        ("DP-4 connected primary １９２０x１０８０+0+0\n".encode(), "success", "１９２０x１０８０+0+0", None),
        (b"DP\x1cX connected primary 1920x1080+0+0\n", "success", None, None),
        (b"DP-0 connected primary 1920x1080+0+0\n", "exit", None, None),
        (b"\xff", "exit", None, UnicodeDecodeError),
        (b"", "timeout", None, None),
        (b"\xff", "success", None, UnicodeDecodeError),
        (b"", "missing", None, None),
    ],
)
def test_primary_geometry_order_and_failures(command_env, output, mode, expected, error):
    """Match primary-first xrandr search, fallback order, and command errors.

    Parameters: command_env - fake command fixture; output - raw stdout; mode - command behavior;
        expected - normal geometry; error - required exception type.
    Returns: None.
    """
    print(f"command_env={command_env} output={output!r} mode={mode} expected={expected} error={error}")
    install, calls = command_env
    if mode != "missing":
        install("xrandr", output, mode, exit_code=7, delay=2.2)
    if error is not None:
        with pytest.raises(error):
            snapshot.primary_geometry()
    else:
        assert snapshot.primary_geometry() == expected
    if mode != "missing":
        records = _calls(calls)
        assert len(records) == 1
        assert records[0]["argv"][1:] == ["--current"]
    print(None)
