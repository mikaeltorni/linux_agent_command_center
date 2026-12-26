"""acc_afk_indicator.py — Spotify playback polling, provider icon and playback title.
"""
import ast
import threading
import time
import re
import subprocess

import acc_native


_spotify_title = None
_spotify_checked = 0.0
_spotify_refreshing = False


def spotify_artists(metadata):
    """Read the ordered artist names from Spotify's MPRIS metadata.

    Parameters: metadata - textual GVariant response from the player.
    Returns: nonempty artist names in their published order.
    """
    print(f"metadata=<redacted MPRIS>")
    if "\\N{" in metadata:
        result = []
        match = re.search(r"[\"']xesam:artist[\"']:\s*<(\[(?:(?:'(?:\\.|[^'\\])*'|\"(?:\\.|[^\"\\])*\")\s*,?\s*)*\])>", metadata)
        if match:
            try:
                values = ast.literal_eval(match.group(1))
                result = [value.strip() for value in values if isinstance(value, str) and value.strip()]
            except (ValueError, SyntaxError):
                pass
    else:
        result = acc_native.call(None, "afk_spotify", action="artists", metadata=metadata)
    print(result)
    return result


def query_spotify_playback():
    """Query Spotify's MPRIS player for its playing artist and title off the UI thread.

    Parameters: none.
    Returns: artist and title, title alone, or None if paused, unavailable, or untitled.
    """
    print("parameters=none")
    try:
        result = subprocess.run(["gdbus", "call", "--session", "--dest", "org.mpris.MediaPlayer2.spotify", "--object-path", "/org/mpris/MediaPlayer2", "--method", "org.freedesktop.DBus.Properties.GetAll", "org.mpris.MediaPlayer2.Player"], capture_output=True, text=True, timeout=1, check=False)
        if "\\N{" in result.stdout:
            playing = re.search(r"['\"]PlaybackStatus['\"]:\s*<(['\"])Playing\1>", result.stdout)
            match = re.search(r"['\"]xesam:title['\"]:\s*<((?:'[^'\\]*(?:\\.[^'\\]*)*'|\"[^\"\\]*(?:\\.[^\"\\]*)*\"))>", result.stdout)
            title = ast.literal_eval(match.group(1)).strip() if result.returncode == 0 and playing and match else None
            artists = spotify_artists(result.stdout) if title else []
            result = (f"{', '.join(artists)} - {title}" if artists else title) if title and title != "Spotify Premium" else None
        else:
            result = acc_native.call(
                None, "afk_spotify", action="playback",
                returncode=result.returncode, stdout=result.stdout,
            )
    except (OSError, subprocess.SubprocessError, ValueError, SyntaxError):
        result = None
    print(result)
    return result


def refresh_spotify_playback():
    """Refresh the cached title without blocking the desktop event loop.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    global _spotify_title, _spotify_checked, _spotify_refreshing
    try:
        _spotify_title = query_spotify_playback()
        _spotify_checked = time.monotonic()
    finally:
        _spotify_refreshing = False
    print(None)


def spotify_playback_title(force=False):
    """Return the latest Spotify title, querying synchronously when forced.

    Parameters: force - True to query the player on the calling thread and return the fresh title in the same frame, e.g. when the window opens or a media key is pressed; False keeps at most one background query per 5-second throttle window.
    Returns: most recently observed playing title or None.
    """
    print(f"force={force}")
    global _spotify_refreshing
    if force:
        if not _spotify_refreshing:
            refresh_spotify_playback()
    elif not _spotify_refreshing and time.monotonic() - _spotify_checked >= 5:
        _spotify_refreshing = True
        threading.Thread(target=refresh_spotify_playback, daemon=True, name="acc-spotify-status").start()
    result = _spotify_title
    print(result)
    return result
