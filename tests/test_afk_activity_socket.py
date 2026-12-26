"""Public checks for the AFK abstract activity datagram socket."""

import hashlib
import os
import socket

import acc_afk_activity_socket as activity


def test_activity_socket_drains_raw_authenticated_signals(tmp_path, monkeypatch):
    """Receive accepted bytes without blocking or accepting unrelated datagrams.

    Parameters: tmp_path - unique abstract-socket runtime; monkeypatch - environment fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    receiver = activity.activity_socket()
    try:
        assert receiver is not None
        assert not receiver.getblocking()
        address = "\0acc-afk-" + hashlib.sha256(os.fsencode(tmp_path)).hexdigest()
        expected = {b"activity", b"media", b"media:100.0", b"media:\xff"}
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sender:
            for data in [*expected, b"ignore"]:
                sender.sendto(data, address)
        assert activity.captured_activity(receiver) == expected
        assert activity.captured_activity(receiver) == set()
    finally:
        if receiver is not None:
            receiver.close()
    print(None)


def test_toggle_socket_uses_session_identity_and_accepts_only_toggle(tmp_path, monkeypatch):
    """Authenticate the toggle channel separately and leave other signals unread.

    Parameters: tmp_path - unique runtime and home; monkeypatch - environment fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    home = tmp_path / "home"
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("DISPLAY", ":99")
    receiver = activity.activity_socket("acc-afk-toggle-")
    try:
        assert receiver is not None
        identity = f"{tmp_path}\0{home}\0:99"
        address = "\0acc-afk-toggle-" + hashlib.sha256(os.fsencode(identity)).hexdigest()
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sender:
            sender.sendto(b"toggle", address)
            sender.sendto(b"activity", address)
        assert activity.captured_activity(receiver, toggle=True) == {b"toggle"}
        assert activity.captured_activity(receiver, toggle=True) == set()
    finally:
        if receiver is not None:
            receiver.close()
    print(None)
