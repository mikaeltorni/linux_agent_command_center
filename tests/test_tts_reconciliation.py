"""ACC lifecycle integration for the optional standalone TTS hook owner."""

import os
from pathlib import Path

from codex_account_instances import run_instance_command


def test_instance_creation_reconciles_installed_tts(tmp_path, monkeypatch):
    """Each new instance invokes the installed reconciler after home creation.

    Parameters: tmp_path - isolated home; monkeypatch - environment patcher.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}, monkeypatch={monkeypatch}')
    home = tmp_path / 'home'
    binary = home / '.local/bin/tts-reconcile'
    binary.parent.mkdir(parents=True)
    binary.write_text('#!/bin/bash\nfor account in "$HOME"/.codex-account-*; do\n  test -d "$account" || continue\n  printf "managed\\n" > "$account/tts-reconciled"\ndone\n')
    binary.chmod(0o755)
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.setenv('CODEX_AGENT_TRACKER_STATE_DIR', str(home / 'state'))
    monkeypatch.delenv('CODEX_HOME', raising=False)
    assert run_instance_command(['create', '--no-login']) == 0
    assert (home / '.codex-account-2/tts-reconciled').read_text() == 'managed\n'
    assert run_instance_command(['create', '--no-login']) == 0
    assert (home / '.codex-account-3/tts-reconciled').read_text() == 'managed\n'
    print(None)


def test_tracker_uses_owner_voice_preferences_and_preserves_fallbacks(tmp_path, monkeypatch):
    """Use the installed TTS owner's resolver before generated wrapper defaults.

    Parameters: tmp_path - isolated home; monkeypatch - environment patcher.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}, monkeypatch={monkeypatch}')
    from test_codex_account_instances import load_tracker
    tracker = load_tracker()
    home = tmp_path / 'home'
    library = home / '.local/share/codex-claude-tts-announcements/lib/agent_tts/voices.py'
    library.parent.mkdir(parents=True)
    # A minimal owner stub isolates ACC's delegation; the TTS repository checks
    # JSON parsing and persistence through its public installer/reconciler.
    library.write_text('''def saved_voice(kind):
    """Return a controlled saved voice.
    Parameters: kind - requested runtime family.
    Returns: the configured fixture voice, or an empty string.
    """
    print(f"kind={kind}")
    result = "am_onyx" if kind == "codex" else ""
    print(result)
    return result
''')
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.delenv('ATTS_VOICE', raising=False)
    monkeypatch.delenv('ATTS_CODEX_VOICE', raising=False)
    assert tracker.voice_for_kind('codex', {'CODEX__TTS_VOICE': 'af_bella'}) == 'am_onyx'
    assert tracker.voice_for_kind('codex', {'ATTS_VOICE': 'af_sky'}) == 'af_sky'
    assert tracker.voice_for_kind('codex', {'ATTS_CODEX_VOICE': 'af_heart'}) == 'af_heart'
    assert tracker.voice_for_kind('cline', {}) == 'af_nova'
    assert tracker.voice_for_kind('grok', {}) == 'af_kore'
    print(None)
