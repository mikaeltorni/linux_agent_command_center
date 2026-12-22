"""acc_afk_indicator.py — activity socket reader and captured activity snapshot.
"""
import hashlib
import socket
import struct
import os
from pathlib import Path




def activity_socket(channel="acc-afk-"):
    """Open a local, per-session authenticated datagram receiver.

    Parameters: channel - abstract socket name prefix for activity or toggles.
    Returns: a nonblocking socket, or None when unavailable.
    """
    print(f"channel={channel}")
    runtime = os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    identity = runtime
    if channel == "acc-afk-toggle-":
        identity = f"{runtime}\0{Path.home()}\0{os.environ.get('DISPLAY', ':0')}"
    address = "\0" + channel + hashlib.sha256(os.fsencode(identity)).hexdigest()
    receiver = None
    try:
        receiver = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM | socket.SOCK_NONBLOCK)
        receiver.setsockopt(socket.SOL_SOCKET, socket.SO_PASSCRED, 1)
        receiver.bind(address)
    except OSError:
        if receiver is not None:
            receiver.close()
        receiver = None
    print(receiver)
    return receiver


def captured_activity(receiver, toggle=False):
    """Consume pending activity signals from the current user.

    Parameters: receiver - optional local datagram socket, toggle - read one hotkey request instead of a batch of input events.
    Returns: the set of authenticated activity kinds received.
    """
    print(f"receiver={receiver} toggle={toggle}")
    result = set()
    if receiver is not None:
        for _ in range(1 if toggle else 256):
            try:
                data, credentials, _, _ = receiver.recvmsg(32, socket.CMSG_SPACE(struct.calcsize("3i")))
            except (BlockingIOError, OSError):
                break
            for level, kind, value in credentials:
                if level == socket.SOL_SOCKET and kind == socket.SCM_CREDENTIALS and len(value) >= struct.calcsize("3i"):
                    _, uid, _ = struct.unpack("3i", value[:struct.calcsize("3i")])
                    accepted = data == b"toggle" if toggle else (
                        data in (b"activity", b"media") or data.startswith(b"media:")
                    )
                    if uid == os.getuid() and accepted:
                        result.add(data)
    print(result)
    return result
