"""Public baselines for Python-style named Unicode escapes in Spotify metadata."""

from types import SimpleNamespace

import acc_afk_spotify as spotify


def _reply(title, artist):
    """Build one playing MPRIS reply from quoted title and artist literals.

    Parameters: title - quoted title literal; artist - quoted artist literal.
    Returns: textual GVariant reply containing both fields.
    """
    print(f"title={title} artist={artist}")
    result = "({'PlaybackStatus': <'Playing'>, 'Metadata': <{'xesam:title': <" + title + ">, 'xesam:artist': <[" + artist + "]>}>},)"
    print("result=<redacted MPRIS>")
    return result


def _query(monkeypatch, reply):
    """Query public playback with one isolated subprocess reply.

    Parameters: monkeypatch - subprocess fixture; reply - textual MPRIS response.
    Returns: the public query_spotify_playback result.
    """
    print(f"monkeypatch={monkeypatch} reply=<redacted MPRIS>")
    monkeypatch.setattr(
        spotify.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout=reply),
    )
    result = spotify.query_spotify_playback()
    print(result)
    return result


def test_spotify_named_adjacent_and_non_bmp_escapes(monkeypatch):
    """Match Python named escapes beside ordinary, hex, Unicode, and non-BMP text.

    Parameters: monkeypatch - isolated MPRIS subprocess.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    cases = [
        (r"'\N{LATIN SMALL LETTER A}'", r"'\N{LATIN SMALL LETTER A}'", ["a"], "a - a"),
        (
            r"'A\N{LATIN SMALL LETTER B}\x43\u0044\U00000045F'",
            r"'\N{LATIN SMALL LETTER A}\x62\u0063\U00000064'",
            ["abcd"],
            "abcd - AbCDEF",
        ),
        (
            "'😀\\N{GRINNING FACE}\\U0001F600'",
            r"'\N{GRINNING FACE}\x21'",
            ["😀!"],
            "😀! - 😀😀😀",
        ),
        (r"'\N{LATIN SMALL LETTER A}}'", r"'\N{LATIN SMALL LETTER A}}'", ["a}"], "a} - a}"),
    ]
    for title, artist, artists, playback in cases:
        reply = _reply(title, artist)
        assert spotify.spotify_artists(reply) == artists, (title, artist)
        assert _query(monkeypatch, reply) == playback, (title, artist)
    print(None)


def test_spotify_unknown_and_malformed_names_keep_error_semantics(monkeypatch):
    """Preserve artist-list and whole-playback behavior for invalid Unicode names.

    Parameters: monkeypatch - isolated MPRIS subprocess.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    malformed = [
        r"\N{NOT A REAL UNICODE NAME}",
        r"\N{LATIN SMALL LETTER A",
        r"\N{}",
        r"\N LATIN SMALL LETTER A",
    ]
    for escaped in malformed:
        bad_title = _reply("'" + escaped + "'", "'Artist'")
        assert spotify.spotify_artists(bad_title) == ["Artist"], escaped
        assert _query(monkeypatch, bad_title) is None, escaped
        bad_artist = _reply("'Song'", "'" + escaped + "'")
        assert spotify.spotify_artists(bad_artist) == [], escaped
        assert _query(monkeypatch, bad_artist) == "Song", escaped
    print(None)
