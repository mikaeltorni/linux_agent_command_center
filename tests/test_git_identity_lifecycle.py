#!/usr/bin/env python3
"""Install/detect/uninstall contract for the ``git_identity`` component.

The component installs a *global* commit-msg sanitizer hook, so deselecting it
must be able to take that hook back off the machine. These tests drive the real
shell functions against a throwaway HOME with an isolated global git config.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Stubs mirror the installer environment: msg logs, run_as_target runs in-place
# (the tests already own the fake home), and git reads the sandboxed config.
_PRELUDE = r"""
set -euo pipefail
TARGET_HOME="$1"
SCRIPT_DIR="$2"
TARGET_USER="$(id -un)"
msg() { printf '%s\n' "$*" >&2; }
run_as_target() { "$@"; }
source "$SCRIPT_DIR/lib/git_identity.sh"
source "$SCRIPT_DIR/lib/lifecycle.sh"
"""


def _run(script: str, home: Path) -> subprocess.CompletedProcess[str]:
    """Run a bash snippet with the identity lib loaded against a fake home.

    Parameters: script - bash snippet to execute after the prelude; home - isolated fake home directory.
    Returns: CompletedProcess result from running bash.
    """
    print(f"script={script}, home={home}")
    env = os.environ.copy()
    env.update(
        HOME=str(home),
        GIT_CONFIG_GLOBAL=str(home / ".gitconfig"),
        GIT_CONFIG_NOSYSTEM="1",
    )
    home.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        ["bash", "-c", _PRELUDE + script, "_", str(home), str(ROOT)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    print(result)
    return result


def _git(home: Path, *args: str) -> str:
    """Read a value from the sandboxed global git config.

    Parameters: home - isolated fake home directory; args - git config key arguments to query.
    Returns: stripped git config value string.
    """
    print(f"home={home}, args={args}")
    env = os.environ.copy()
    env.update(
        HOME=str(home),
        GIT_CONFIG_GLOBAL=str(home / ".gitconfig"),
        GIT_CONFIG_NOSYSTEM="1",
    )
    proc = subprocess.run(
        ["git", "config", "--global", "--get", *args],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    result = proc.stdout.strip()
    print(result)
    return result


def test_sanitizer_hook_installs_detects_and_uninstalls(tmp_path: Path) -> None:
    """The hook is installed, detected, then fully removed with its pointer.

    Parameters: tmp_path - pytest temporary directory path.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    home = tmp_path / "home"
    installed = _run('install_commit_msg_sanitizer', home)
    assert installed.returncode == 0, installed.stderr

    hooks_dir = home / ".git-hooks"
    assert (hooks_dir / "commit-msg").is_file()
    assert (hooks_dir / "acc-commit-msg").is_file()
    assert _git(home, "core.hooksPath") == str(hooks_dir)

    detected = _run("detect_git_identity", home)
    assert detected.returncode == 0, detected.stderr

    removed = _run("uninstall_git_identity", home)
    assert removed.returncode == 0, removed.stderr
    assert not (hooks_dir / "commit-msg").exists()
    assert not (hooks_dir / "acc-commit-msg").exists()
    assert _git(home, "core.hooksPath") == ""

    gone = _run("detect_git_identity", home)
    assert gone.returncode != 0
    print(None)


def test_installed_hook_replaces_the_python_one_and_cleans_commits(tmp_path: Path) -> None:
    """An upgrade removes the old files, and Git runs the new hook.

    Parameters: tmp_path - pytest temporary directory path.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    home = tmp_path / "home"
    hooks_dir = home / ".git-hooks"
    hooks_dir.mkdir(parents=True)
    for name in ("sanitize_commit_msg.py", "commit-msg"):
        (hooks_dir / name).write_text("old\n", encoding="utf-8")
    assert _run("detect_git_identity", home).returncode == 0
    installed = _run("install_commit_msg_sanitizer", home)
    assert installed.returncode == 0, installed.stderr
    assert sorted(path.name for path in hooks_dir.iterdir()) == ["acc-commit-msg", "commit-msg"]
    committed = _run(
        f"git init -q {tmp_path}/repo && cd {tmp_path}/repo && git -c user.name=U -c user.email=u@example.com "
        "commit -q --allow-empty -m $'Title\\n\\nCo-Authored-By: Claude <noreply@anthropic.com>' && git log --format=%B",
        home,
    )
    assert committed.stdout.strip() == "Title", committed.stderr
    print(None)


def test_uninstall_keeps_author_identity_and_foreign_hooks_path(tmp_path: Path) -> None:
    """Uninstall never rewrites the user's identity or a foreign hooks path.

    Parameters: tmp_path - pytest temporary directory path.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    home = tmp_path / "home"
    home.mkdir(parents=True)
    foreign = home / "my-hooks"
    foreign.mkdir()
    setup = _run(
        'git config --global user.name "Real User"\n'
        'git config --global user.email "real@example.com"\n'
        f'git config --global core.hooksPath "{foreign}"\n',
        home,
    )
    assert setup.returncode == 0, setup.stderr

    removed = _run("uninstall_git_identity", home)

    assert removed.returncode == 0, removed.stderr
    assert _git(home, "core.hooksPath") == str(foreign)
    assert _git(home, "user.name") == "Real User"
    assert _git(home, "user.email") == "real@example.com"
    print(None)


def test_uninstall_leaves_unrelated_hooks_in_the_directory(tmp_path: Path) -> None:
    """Only this component's two files are removed from ~/.git-hooks.

    Parameters: tmp_path - pytest temporary directory path.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    home = tmp_path / "home"
    assert _run('install_commit_msg_sanitizer', home).returncode == 0
    other = home / ".git-hooks" / "pre-push"
    other.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")

    removed = _run("uninstall_git_identity", home)

    assert removed.returncode == 0, removed.stderr
    assert other.is_file()
    assert not (home / ".git-hooks" / "commit-msg").exists()
    print(None)


def test_component_row_declares_the_uninstall_function() -> None:
    """The manifest must expose the uninstall so the menu can deselect it.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    components = (ROOT / "installer" / "components.sh").read_text(encoding="utf-8")
    row = next(
        line for line in components.splitlines() if line.strip().startswith('"git_identity|')
    )
    fields = row.strip().strip('"').split("|")
    assert fields[3] == "configure_git_identity"
    assert fields[4] == "detect_git_identity"
    assert fields[5] == "uninstall_git_identity"
    lib = (ROOT / "lib" / "git_identity.sh").read_text(encoding="utf-8")
    assert "uninstall_git_identity()" in lib
    print(None)


def test_configure_git_identity_cleans_all_codex_account_configs(tmp_path: Path) -> None:
    """configure_git_identity removes deprecated commit_attribution from primary and account Codex configs.

    Parameters: tmp_path - pytest temporary directory path.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    home = tmp_path / "home"
    primary = home / ".codex" / "config.toml"
    account2 = home / ".codex-account-2" / "config.toml"
    primary.parent.mkdir(parents=True)
    account2.parent.mkdir(parents=True)
    sample = '[notice]\nhide_rate_limit_model_nudge = true\n\ncommit_attribution = ""\n'
    primary.write_text(sample, encoding="utf-8")
    account2.write_text(sample, encoding="utf-8")

    result = _run("configure_git_identity", home)

    assert result.returncode == 0, result.stderr
    for cfg in (primary, account2):
        text = cfg.read_text(encoding="utf-8")
        assert "commit_attribution" not in text
        assert "codex_git_commit = false" in text
        assert "hide_rate_limit_model_nudge = true" in text
    print(None)


def test_configure_git_identity_disables_vibe_commit_attribution(tmp_path: Path) -> None:
    """configure_git_identity sets include_commit_signature = false across Vibe instance configs.

    Parameters: tmp_path - pytest temporary directory path.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    home = tmp_path / "home"
    primary = home / ".vibe" / "config.toml"
    extra = home / ".vibe-account-2" / "config.toml"
    primary.parent.mkdir(parents=True)
    extra.parent.mkdir(parents=True)
    sample = 'theme = "tokyo-night"\n\n[[models]]\nalias = "mistral-large-4-0"\n'
    primary.write_text(sample, encoding="utf-8")
    extra.write_text(sample, encoding="utf-8")

    result = _run("configure_git_identity", home)

    assert result.returncode == 0, result.stderr
    for cfg in (primary, extra):
        text = cfg.read_text(encoding="utf-8")
        assert "include_commit_signature = false" in text
        assert 'theme = "tokyo-night"' in text
        assert text.index("include_commit_signature = false") < text.index("[[models]]")
    print(None)


def test_configure_git_identity_commits_without_agent_trailers(tmp_path: Path) -> None:
    """A real commit after setup has the owner's email and no agent co-author.

    Parameters: tmp_path - pytest temporary directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    home = tmp_path / "home"
    provider = home / ".codex-openrouter" / "config.toml"
    provider.parent.mkdir(parents=True)
    provider.write_text('model = "m"\n', encoding="utf-8")
    cursor = home / ".cursor" / "cli-config.json"
    cursor.parent.mkdir(parents=True)
    cursor.write_text('{"attribution": {"attributeCommitsToAgent": true}}', encoding="utf-8")

    result = _run(
        "git config --global user.name Owner; git config --global user.email owner@example.com\n"
        "configure_git_identity\n"
        'git init -q "$TARGET_HOME/repo"; cd "$TARGET_HOME/repo"\n'
        "git commit -q --allow-empty -m Title -m 'Co-Authored-By: Claude <noreply@anthropic.com>'\n"
        "git log -1 --format='LOG:%ae|%ce|%B' | tr -d '\\n'",
        home,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.endswith("LOG:owner@example.com|owner@example.com|Title")
    assert "codex_git_commit = false" in provider.read_text(encoding="utf-8")
    assert '"attributeCommitsToAgent": false' in cursor.read_text(encoding="utf-8")
    print(None)
