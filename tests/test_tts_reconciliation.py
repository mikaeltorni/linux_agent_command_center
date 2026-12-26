"""ACC lifecycle integration for the optional standalone TTS hook owner."""

import os
from pathlib import Path

from codex_account_tools import run_instance_command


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
    monkeypatch.setenv('ACC_TRACKER_STATE_DIR', str(home / 'state'))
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
    from test_codex_account_instances_common import load_tracker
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


def test_optional_module_delegates_to_owner_and_propagates_failure(tmp_path):
    """Selecting TTS prepares the speech runtime without changing ACC ownership.

    Parameters: tmp_path - isolated linked repository.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    import subprocess
    from test_standalone_install import _extract_bash_function
    root = Path(__file__).resolve().parents[1]
    source = (root / 'scripts/install_standalone.sh').read_text()
    function = _extract_bash_function(source, 'install_tts_announcements')
    owner = tmp_path / 'tts'
    owner.mkdir()
    calls = tmp_path / 'calls'
    (owner / 'install.sh').write_text('printf "%s\\n" "$@" >> "$TTS_TEST_CALLS"\nexit "${TTS_TEST_STATUS:-0}"\n')
    script = '''set -euo pipefail
# Execute an isolated linked-owner call. Parameters: command arguments. Returns: the command status.
run_as_target() { printf 'parameters=%s\\n' "$*" >&2; local status=0; "$@" || status=$?; printf '%s\\n' "$status" >&2; return "$status"; }
# Accept the fixture owner. Parameters: repository metadata. Returns: zero.
ensure_linked_repository() { printf 'parameters=%s\\n' "$*" >&2; printf '0\\n' >&2; }
# Allowlist-gated wrapper used by the standalone installer; accepts the fixture owner. Parameters: repository metadata. Returns: zero.
acc_ensure_linked_repository() { printf 'parameters=%s\\n' "$*" >&2; printf '0\\n' >&2; }
# Discard installer messages. Parameters: message. Returns: zero.
msg() { printf 'parameters=%s\\n' "$*" >&2; printf '0\\n' >&2; }
''' + function + '\nsource "$TTS_TEST_MANIFEST"\nconfigure_tts_announcements\n'
    env = {**os.environ, 'TTS_ANNOUNCEMENTS_DIR': str(owner),
           'TTS_ANNOUNCEMENTS_REPO_URL': 'https://github.com/mikaeltorni/linux_codex_claude_code_tts_announcements.git',
           'TTS_TEST_CALLS': str(calls), 'TTS_TEST_MANIFEST': str(root / 'installer/components.sh')}
    result = subprocess.run(['bash', '-c', script], env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert calls.read_text() == '--prepare-speech\n'
    env['TTS_TEST_STATUS'] = '7'
    result = subprocess.run(['bash', '-c', script], env=env, capture_output=True, text=True)
    assert result.returncode == 7, result.stderr
    print(None)


def test_antigravity_has_its_own_voice(monkeypatch, tmp_path):
    """Check that Antigravity launch metadata uses its own voice.

    Parameters: monkeypatch - environment fixture; tmp_path - isolated home.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    from test_codex_account_instances_common import load_tracker
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("ATTS_VOICE", raising=False)
    monkeypatch.delenv("ATTS_ANTIGRAVITY_VOICE", raising=False)
    tracker = load_tracker()
    assert tracker.agent_metadata_env("antigravity", "/repo", "Repo", 1)["CODEX__TTS_VOICE"] == "af_alloy"
    print(None)
