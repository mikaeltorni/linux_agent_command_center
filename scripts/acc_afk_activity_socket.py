"""acc_afk_indicator.py — native activity socket reader and captured activity snapshot."""

import base64
import os
import socket

import acc_native


def activity_socket(channel="acc-afk-"):
    """Open a local, per-session authenticated datagram receiver.

    Parameters: channel - abstract socket name prefix for activity or toggles.
    Returns: a nonblocking socket, or None when unavailable.
    """
    print(f"channel={channel}")
    fd = acc_native.call(None, "afk_activity_socket", action="open", channel=channel)
    receiver = None
    if fd is not None:
        try:
            receiver = socket.socket(fileno=fd)
            receiver.setblocking(False)
        except OSError:
            if receiver is None:
                os.close(fd)
            else:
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
        encoded = acc_native.call(
            None, "afk_activity_socket", action="capture",
            fd=receiver.fileno(), toggle=toggle,
        )
        result = {base64.b64decode(data) for data in encoded}
    print(result)
    return result
