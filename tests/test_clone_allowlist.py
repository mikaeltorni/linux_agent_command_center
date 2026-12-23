#!/usr/bin/env python3
"""Hardened clone-then-execute of linked repositories in the standalone installer.

Covers the vendored .installer-support/installer_helpers.sh port of the
ISC_REPO_URL_ALLOWLIST fix (framework f5576109) and the allowlist-gated wrapper
in scripts/install_standalone.sh: non-allowlisted clone URLs fail closed before
any git command, clones use --single-branch and record + verify the cloned
commit, and existing checkouts are never pulled unless INSTALLER_UPDATE_REPOS=1
with an allowlisted origin and before/after SHA logging.

Usage:
  python3 -m pytest tests/test_clone_allowlist.py
"""

import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
SUPPORT = ROOT_DIR / ".installer-support"
HELPERS = SUPPORT / "installer_helpers.sh"
STANDALONE = ROOT_DIR / "scripts" / "install_standalone.sh"

ALLOWED_URL = "https://github.com/mikaeltorni/linked.git"
OWNER_PREFIX = "https://github.com/mikaeltorni/"


def _run_bash(script):
    """Run a bash snippet and return the completed process.

    Parameters: script - complete bash program text.
    Returns: the subprocess.CompletedProcess with captured output.
    """
    print(f"script={script!r}")
    result = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
    print(result.returncode)
    return result


def _helper_preamble():
    """Build the common sourcing preamble for the vendored installer helpers.

    Parameters: none.
    Returns: bash lines defining the contract variables and run_as_target stub.
    """
    print("parameters=none")
    result = f"""
set -uo pipefail
source "{HELPERS}"
TARGET_USER="$(id -un)"; TARGET_HOME="$HOME"
RUNTIME_DIR="/run/user/$(id -u)"; USER_BUS="unix:path=$RUNTIME_DIR/bus"; DISPLAY_VAL=":0"
"""
    print(result)
    return result


def test_vendored_helpers_match_manifest_and_ship_allowlist():
    """The vendored installer_helpers.sh must match manifest.json and define the guard.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    manifest = json.loads((SUPPORT / "manifest.json").read_text(encoding="utf-8"))
    digest = hashlib.sha256(HELPERS.read_bytes()).hexdigest()
    assert manifest["files"]["installer_helpers.sh"] == digest, "manifest hash stale"
    source = HELPERS.read_text(encoding="utf-8")
    assert 'ISC_REPO_URL_ALLOWLIST=("${ISC_REPO_URL_ALLOWLIST[@]:-https://github.com/mikaeltorni/}")' in source
    assert "isc_repo_url_allowed()" in source
    result = _run_bash(_helper_preamble() + """
printf 'allowed=%s\\n' "$(isc_repo_url_allowed 'https://github.com/mikaeltorni/x.git' && echo yes || echo no)"
printf 'denied=%s\\n' "$(isc_repo_url_allowed 'https://example.invalid/x.git' && echo yes || echo no)"
""")
    assert result.returncode == 0, result.stderr
    assert "allowed=yes" in result.stdout
    assert "denied=no" in result.stdout
    print(None)


def test_allowlist_survives_isc_load_helpers_function_scope():
    """Loading the vendored helpers via isc_load_helpers must keep the allowlist global.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    script = f"""
set -uo pipefail
SCRIPT_DIR="{ROOT_DIR}"
TARGET_USER="$(id -un)"; TARGET_HOME="$HOME"
source "$SCRIPT_DIR/.installer-support/bootstrap.sh"
isc_load_helpers
declare -p ISC_REPO_URL_ALLOWLIST >/dev/null || exit 1
isc_repo_url_allowed "{ALLOWED_URL}" || exit 2
isc_repo_url_allowed "https://example.invalid/x.git" && exit 3
printf 'guard-ok\\n'
"""
    result = _run_bash(script)
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert "guard-ok" in result.stdout
    print(None)


def test_helper_rejects_non_allowlisted_url_before_any_git_command():
    """Non-allowlisted clone URLs fail closed before any git command runs.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    with tempfile.TemporaryDirectory() as tmp:
        checkout = Path(tmp) / "linked"
        (checkout / ".git").mkdir(parents=True)
        for url in ("https://example.invalid/linked.git",
                    "https://github.com/other-owner/linked.git",
                    "git@github.com:mikaeltorni/linked.git",
                    "ssh://git@github.com/mikaeltorni/linked.git",
                    str(checkout)):
            print(f"url={url}")
            script = _helper_preamble() + f"""
INSTALLER_AUTH=1
INSTALLER_UPDATE_REPOS=1
run_as_target() {{
  printf 'RUN <%s>\\n' "$*"
}}
ensure_linked_repository "linked repo" "{checkout}" "{url}"
"""
            result = _run_bash(script)
            assert result.returncode == 1, (url, result.stdout)
            assert "not allowlisted" in result.stdout, (url, result.stdout)
            assert "RUN" not in result.stdout + result.stderr, (url, result.stdout)
    print(None)


def test_helper_never_pulls_existing_checkout_without_update_flag():
    """An existing checkout is used as-is; no silent pull without the opt-in flag.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    with tempfile.TemporaryDirectory() as tmp:
        checkout = Path(tmp) / "linked"
        (checkout / ".git").mkdir(parents=True)
        script = _helper_preamble() + f"""
INSTALLER_AUTH=1
run_as_target() {{
  printf 'RUN'
  printf ' <%s>' "$@"
  printf '\\n'
}}
ensure_linked_repository "linked repo" "{checkout}" "{ALLOWED_URL}"
"""
        result = _run_bash(script)
    assert result.returncode == 0, result.stderr
    assert "not updating; set INSTALLER_UPDATE_REPOS=1 to update" in result.stdout
    assert "<pull>" not in result.stdout + result.stderr
    print(None)


def test_helper_updates_only_with_opt_in_flag_and_allowlisted_origin():
    """INSTALLER_UPDATE_REPOS=1 opts in to a pull; before/after SHAs are logged.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    with tempfile.TemporaryDirectory() as tmp:
        checkout = Path(tmp) / "linked"
        (checkout / ".git").mkdir(parents=True)
        script = _helper_preamble() + f"""
INSTALLER_AUTH=1
INSTALLER_UPDATE_REPOS=1
run_as_target() {{
  case "$*" in
    *"config --get remote.origin.url"*|*"rev-parse"*)
      printf 'RUN <%s>\\n' "$*" >&2
      case "$*" in
        *"config"*) printf '{ALLOWED_URL}\\n' ;;
        *) printf 'abc123def\\n' ;;
      esac
      ;;
    *)
      printf 'RUN'
      printf ' <%s>' "$@"
      printf '\\n'
      ;;
  esac
}}
ensure_linked_repository "linked repo" "{checkout}" "{ALLOWED_URL}"
"""
        result = _run_bash(script)
    assert result.returncode == 0, result.stderr
    assert "Updating existing linked repo repository (before: abc123def)" in result.stdout
    assert f"<git> <-C> <{checkout}> <pull>" in result.stdout
    assert "Updated linked repo repository: abc123def -> abc123def" in result.stdout
    print(None)


def test_helper_refuses_opt_in_update_when_origin_not_allowlisted():
    """An explicit update fails closed when the checkout origin is not allowlisted.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    with tempfile.TemporaryDirectory() as tmp:
        checkout = Path(tmp) / "linked"
        (checkout / ".git").mkdir(parents=True)
        script = _helper_preamble() + f"""
INSTALLER_AUTH=1
INSTALLER_UPDATE_REPOS=1
run_as_target() {{
  case "$*" in
    *"config --get remote.origin.url"*)
      printf 'RUN <%s>\\n' "$*" >&2
      printf 'https://evil.example/linked.git\\n'
      ;;
    *)
      printf 'RUN'
      printf ' <%s>' "$@"
      printf '\\n'
      ;;
  esac
}}
ensure_linked_repository "linked repo" "{checkout}" "{ALLOWED_URL}"
"""
        result = _run_bash(script)
    assert result.returncode == 0, result.stderr
    assert "not allowlisted" in result.stdout
    assert "<pull>" not in result.stdout + result.stderr
    print(None)


def test_helper_clones_single_branch_and_verifies_head():
    """Clones are --single-branch and the cloned commit is recorded + verified.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    with tempfile.TemporaryDirectory() as tmp:
        checkout = Path(tmp) / "linked"
        script = _helper_preamble() + f"""
INSTALLER_AUTH=1
run_as_target() {{
  if [ "$1" = "git" ] && [ "$4" = "rev-parse" ]; then
    printf 'RUN <%s>\\n' "$*" >&2
    printf 'cafe123\\n'
  else
    printf 'RUN'
    printf ' <%s>' "$@"
    printf '\\n'
    if [ "$1" = env ] && [ "$3" = git ] && [ "$4" = clone ]; then
      mkdir -p "{checkout}/.git"
    fi
  fi
}}
ensure_linked_repository "linked repo" "{checkout}" "{ALLOWED_URL}"
"""
        result = _run_bash(script)
    assert result.returncode == 0, result.stderr
    assert f"RUN <env> <GIT_TERMINAL_PROMPT=0> <git> <clone> <--single-branch> <{ALLOWED_URL}> <{checkout}>" in result.stdout
    assert "Cloned linked repo at commit: cafe123" in result.stdout
    assert "<pull>" not in result.stdout + result.stderr
    print(None)


def _extract_bash_block(source, start_marker):
    """Extract a bash block starting at start_marker through its closing brace.

    Parameters: source - full file text; start_marker - first line of the block.
    Returns: the block text including the marker line.
    """
    print(f"start_marker={start_marker!r}")
    lines = source.splitlines()
    begin = next(i for i, line in enumerate(lines) if line.startswith(start_marker))
    depth = 0
    for i in range(begin, len(lines)):
        depth += lines[i].count("{") - lines[i].count("}")
        if depth == 0 and i > begin:
            result = "\n".join(lines[begin:i + 1])
            print(result)
            return result
    raise AssertionError(f"unbalanced block: {start_marker}")


def test_standalone_installer_repo_urls_are_allowlisted_and_gated():
    """Every *_REPO_URL default is under the owner prefix and call sites are gated.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    source = STANDALONE.read_text(encoding="utf-8")
    for name in ("CODEX_CLAUDE_SETUP_REPO_URL", "TTS_ANNOUNCEMENTS_REPO_URL",
                 "ACC_LMSTUDIO_LOCAL_AGENTS_REPO_URL", "KITTY_TERMINAL_DESCRIPTION_REPO_URL",
                 "WINDOW_SELECTION_INDICATOR_REPO_URL"):
        print(f"name={name}")
        line = next(l for l in source.splitlines() if l.startswith(f"{name}="))
        assert f':-{OWNER_PREFIX}' in line, (name, line)
    # Four calls pass the variables above; the Codex token counter passes its URL directly.
    calls = source.split("acc_ensure_linked_repository \\\n")[1:]
    assert len(calls) == 5, len(calls)
    literal_urls = [url for call in calls for url in re.findall(r'"(https://[^"]+)"', call.splitlines()[0])]
    assert literal_urls == [f"{OWNER_PREFIX}linux_codex_token_counter_dep.git"], literal_urls
    assert "GIT_TERMINAL_PROMPT=0 git clone" not in source
    print(None)


def test_standalone_wrapper_fails_closed_and_env_cannot_weaken_it():
    """acc_repo_url_allowed accepts only the owner prefix, ignoring env overrides.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    source = STANDALONE.read_text(encoding="utf-8")
    block = "\n".join(line for line in source.splitlines()
                      if line.startswith("declare -ar ACC_REPO_URL_ALLOWLIST="))
    allowed_fn = _extract_bash_block(source, "acc_repo_url_allowed() {")
    wrapper = _extract_bash_block(source, "acc_ensure_linked_repository() {")
    checks = "\n".join(
        f"acc_repo_url_allowed '{url}' && echo '{url}=yes' || echo '{url}=no'"
        for url in ("https://github.com/mikaeltorni/repo.git",
                    "https://example.invalid/repo.git",
                    "git@github.com:mikaeltorni/repo.git",
                    "ssh://git@github.com/mikaeltorni/repo.git",
                    "/local/path/repo.git")
    )
    script = f"""
set -uo pipefail
ACC_REPO_URL_ALLOWLIST="https://evil.example/"  # hostile env override must not weaken
{block}
{allowed_fn}
{wrapper}
msg() {{ printf '%s\\n' "$*"; }}
log() {{ :; }}
run_as_target() {{ printf 'RUN <%s>\\n' "$*"; }}
ensure_linked_repository() {{ printf 'ENSURE <%s>\\n' "$*"; }}
{checks}
if acc_ensure_linked_repository "demo" "/tmp/demo" "https://evil.example/demo.git"; then echo 'WRAPPER allowed evil=YES'; else echo 'WRAPPER allowed evil=NO'; fi
if acc_ensure_linked_repository "demo" "/tmp/demo" "{ALLOWED_URL}"; then echo 'WRAPPER allowed owner=YES'; else echo 'WRAPPER allowed owner=NO'; fi
"""
    result = _run_bash(script)
    assert result.returncode == 0, result.stderr
    assert "https://github.com/mikaeltorni/repo.git=yes" in result.stdout
    for bad in ("https://example.invalid/repo.git", "git@github.com:mikaeltorni/repo.git",
                "ssh://git@github.com/mikaeltorni/repo.git", "/local/path/repo.git"):
        assert f"{bad}=no" in result.stdout, (bad, result.stdout)
    assert "WRAPPER allowed evil=NO" in result.stdout, result.stdout
    assert "WRAPPER allowed owner=YES" in result.stdout, result.stdout
    assert "ENSURE <demo> </tmp/demo>" not in result.stdout.split("WRAPPER allowed owner=YES")[0]
    print(None)
