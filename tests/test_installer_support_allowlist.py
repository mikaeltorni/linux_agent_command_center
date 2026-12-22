#!/usr/bin/env python3
"""Tests for the vendored framework installer helpers' repo-URL allowlist.

`.installer-support/installer_helpers.sh` is the licensed framework copy
(linux_installation_scripts_functions @ f5576109). These tests lock the
ISC_REPO_URL_ALLOWLIST port: only HTTPS URLs under the owner's GitHub account
prefix (https://github.com/mikaeltorni/) may be cloned or pulled, and any
other URL fails closed before any git command runs. The manifest.json pins
must match the vendored files (regen after the port).

Usage:
  python3 -m pytest tests/test_installer_support_allowlist.py
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import tempfile
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parent.parent
SUPPORT = ROOT_DIR / ".installer-support"
HELPERS = SUPPORT / "installer_helpers.sh"
MANIFEST = SUPPORT / "manifest.json"

ALLOWED_URL = "https://github.com/mikaeltorni/linux_codex_claude_code_setup.git"


def _run_helpers(script: str) -> subprocess.CompletedProcess[str]:
    """Run a bash snippet with the vendored installer_helpers.sh sourced.

    Parameters:
      script: bash lines appended after the source line and contract stubs.
    Returns:
      The completed subprocess (returncode, stdout, stderr).
    """
    lines = [
        "set -uo pipefail",
        "isc_log() { :; }",
        "log() { :; }",
        f'source "{HELPERS}"',
        'TARGET_USER="$(id -un)"',
        'TARGET_HOME="$HOME"',
        'RUNTIME_DIR="/run/user/$(id -u)"',
        'USER_BUS="unix:path=$RUNTIME_DIR/bus"',
        'DISPLAY_VAL=":0"',
        script,
    ]
    return subprocess.run(
        ["bash", "-c", "\n".join(lines)],
        cwd=ROOT_DIR,
        text=True,
        capture_output=True,
        check=False,
    )


def test_vendored_helpers_carry_repo_url_allowlist():
    """The vendored copy declares ISC_REPO_URL_ALLOWLIST + isc_repo_url_allowed."""
    source = HELPERS.read_text(encoding="utf-8")
    assert 'declare -gar ISC_REPO_URL_ALLOWLIST=("${ISC_REPO_URL_ALLOWLIST[@]:-https://github.com/mikaeltorni/}")' in source
    assert "isc_repo_url_allowed()" in source
    assert "if ! isc_repo_url_allowed \"$repo_url\"; then" in source


def test_manifest_pins_match_vendored_files():
    """manifest.json sha256 pins (and source_revision) match the vendored files."""
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    files = {
        path.name: path.read_bytes()
        for path in SUPPORT.iterdir()
        if path.is_file() and path.name != "manifest.json"
    }
    assert set(files) == set(manifest["files"])
    for name, content in files.items():
        assert hashlib.sha256(content).hexdigest() == manifest["files"][name], name
    revision = hashlib.sha256(
        b"".join(name.encode() + b"\0" + content for name, content in sorted(files.items()))
    ).hexdigest()
    assert manifest["source_revision"] == "sha256:" + revision


def test_isc_repo_url_allowed_accepts_only_owner_https_prefix():
    """Only https://github.com/mikaeltorni/... URLs are allowlisted."""
    proc = _run_helpers(
        "\n".join(
            [
                'for good in "https://github.com/mikaeltorni/repo.git" "https://github.com/mikaeltorni/"; do',
                '  isc_repo_url_allowed "$good" || { echo "REJECTED-ALLOWED:$good"; exit 1; }',
                "done",
                'for bad in "https://evil.example.com/repo.git" "https://github.com/other-owner/repo.git" '
                '"https://github.com/mikaeltorni.evil.com/repo.git" "git@github.com:mikaeltorni/repo.git" '
                '"ssh://git@github.com/mikaeltorni/repo.git" "http://github.com/mikaeltorni/repo.git" "/local/path"; do',
                '  if isc_repo_url_allowed "$bad"; then echo "ACCEPTED-BAD:$bad"; exit 1; fi',
                "done",
            ]
        )
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout


def test_ensure_linked_repository_rejects_non_allowlisted_url_before_git():
    """A non-allowlisted clone URL fails closed before any git command runs."""
    with tempfile.TemporaryDirectory() as tmp:
        checkout = Path(tmp) / "linked"
        (checkout / ".git").mkdir(parents=True)
        proc = _run_helpers(
            "\n".join(
                [
                    "INSTALLER_AUTH=1",
                    'run_as_target() { printf \'RUN <%s>\\n\' "$*"; }',
                    f'ensure_linked_repository "linked repo" "{checkout}" "https://evil.example.com/repo.git"',
                ]
            )
        )
    assert proc.returncode == 1, proc.stdout
    assert "not allowlisted" in proc.stdout, proc.stdout
    assert "RUN" not in proc.stdout + proc.stderr


def test_ensure_linked_repository_never_pulls_existing_checkout_silently():
    """Existing checkouts are used as-is; no silent git pull without the opt-in."""
    with tempfile.TemporaryDirectory() as tmp:
        checkout = Path(tmp) / "linked"
        (checkout / ".git").mkdir(parents=True)
        proc = _run_helpers(
            "\n".join(
                [
                    "INSTALLER_AUTH=1",
                    'unset INSTALLER_UPDATE_REPOS',
                    'run_as_target() { printf \'RUN <%s>\\n\' "$*"; return 0; }',
                    f'ensure_linked_repository "linked repo" "{checkout}" "{ALLOWED_URL}"',
                    'echo "rc=$?"',
                ]
            )
        )
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert "rc=0" in proc.stdout
    assert "pull" not in proc.stdout + proc.stderr


def test_ensure_linked_repository_update_requires_allowlisted_origin():
    """INSTALLER_UPDATE_REPOS=1 pulls only when the checkout origin is allowlisted."""
    with tempfile.TemporaryDirectory() as tmp:
        checkout = Path(tmp) / "linked"
        (checkout / ".git").mkdir(parents=True)
        base = "\n".join(
            [
                "INSTALLER_AUTH=1",
                "INSTALLER_UPDATE_REPOS=1",
                'run_as_target() {',
                '  case "$*" in',
                '    *"config --get remote.origin.url"*) printf \'https://github.com/mikaeltorni/repo.git\\n\' ;;',
                '    *"rev-parse HEAD"*) printf \'abc123\\n\' ;;',
                '    *) printf \'RUN <%s>\\n\' "$*" ; return 0 ;;',
                "  esac",
                "}",
            ]
        )
        pulled = _run_helpers(base + f'\nensure_linked_repository "linked repo" "{checkout}" "{ALLOWED_URL}"')
        assert pulled.returncode == 0, pulled.stderr + pulled.stdout
        assert "pull" in pulled.stdout

        evil_origin = _run_helpers(
            base.replace(
                "printf 'https://github.com/mikaeltorni/repo.git\\n'",
                "printf 'https://evil.example.com/repo.git\\n'",
            )
            + f'\nensure_linked_repository "linked repo" "{checkout}" "{ALLOWED_URL}"'
        )
        assert evil_origin.returncode == 0, evil_origin.stderr + evil_origin.stdout
        assert "not allowlisted" in evil_origin.stdout
        assert "pull" not in evil_origin.stdout


if __name__ == "__main__":
    tests = [t for name, t in sorted(globals().items()) if name.startswith("test_") and callable(t)]
    failed = 0
    for test_fn in tests:
        try:
            test_fn()
            print(f"  PASS: {test_fn.__doc__}")
        except Exception as exc:
            failed += 1
            print(f"  FAIL: {test_fn.__doc__} - {exc}")
    raise SystemExit(failed)
