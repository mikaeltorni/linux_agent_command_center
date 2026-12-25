#!/usr/bin/env python3
"""Tests for the Agent Command Center OpenRouter Codex (oa/openr) install helper.

Components:
  - test_openrouter_codex_lib_exists_with_expected_functions(): the helper
    library defines the installer-facing functions consumed by the component
    manifest.
  - test_openrouter_config_toml_targets_openrouter_provider(): the generated
    config.toml points an isolated Codex home at the OpenRouter HTTP provider
    with the configured model and the OPENROUTER_API_KEY env_key.
  - test_env_file_resolves_primary_checkout_from_linked_worktree(): installing
    from a linked task worktree still bakes the primary checkout's `.env` into
    the generated OpenRouter and NVIDIA launchers.
  - test_generated_openrouter_wrapper_never_bakes_a_worktree_path(): the baked
    credential path never points inside the shared `.worktrees/` store.
  - test_openrouter_component_registered(): the component manifest registers the
    openrouter_notify_hook row with its install/detect/uninstall functions.

Usage:
  python3 tests/test_openrouter_codex_lib.py
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest


ROOT_DIR = Path(__file__).resolve().parent.parent
OPENROUTER_LIB = ROOT_DIR / "lib" / "openrouter_codex.sh"
DEFAULTS = ROOT_DIR / "configs" / "lmstudio" / "defaults.sh"
COMPONENTS = ROOT_DIR / "installer" / "components.sh"


def _git(cwd: Path, *args: str) -> None:
    """Run a Git command while building an isolated worktree fixture."""
    subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    )


def test_openrouter_codex_lib_exists_with_expected_functions():
    """openrouter_codex.sh should define all installer-facing helper functions."""
    assert OPENROUTER_LIB.is_file()
    proc = subprocess.run(
        [
            "bash",
            "-c",
            "\n".join(
                [
                    "set -euo pipefail",
                    f"source {str(OPENROUTER_LIB)!r}",
                    "declare -F install_openrouter_codex_cli refresh_openrouter_notify_hook "
                    "setup_openrouter_notify_hook detect_openrouter_notify_hook "
                    "uninstall_openrouter_notify_hook write_openrouter_config_toml "
                    "write_openrouter_wrapper write_openrouter_plain_wrapper "
                    "_openrouter_env_file acc_project_env_file "
                    "acc_primary_checkout >/dev/null",
                ]
            ),
        ],
        cwd=ROOT_DIR,
        text=True,
        capture_output=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr


def test_openrouter_hook_refreshes_tracking_without_plain_openr_provisioning():
    """openrouter_notify_hook should not provision plain openr at refresh time."""
    source = OPENROUTER_LIB.read_text(encoding="utf-8")
    setup_body = source.split("setup_openrouter_notify_hook()", 1)[1].split("\n}", 1)[0]
    refresh_body = source.split("refresh_openrouter_notify_hook() {", 1)[1].split(
        "# regenerate_openrouter_model_catalog", 1
    )[0]
    assert "install_openrouter_codex_cli" not in setup_body
    assert "refresh_openrouter_notify_hook" in setup_body
    assert "write_openrouter_plain_wrapper" not in refresh_body
    assert "write_openrouter_wrapper" in refresh_body


def test_openrouter_config_toml_targets_openrouter_provider():
    """The generated config.toml wires the OpenRouter HTTP provider + model.

    With OPENROUTER_CODEX_MODEL unset, the default from defaults.sh must be a
    free OpenRouter id (:free) and must land in config.toml as model = "...".
    """
    with tempfile.TemporaryDirectory() as tmp:
        script = "\n".join(
            [
                "set -euo pipefail",
                "unset OPENROUTER_CODEX_MODEL || true",
                f'export TARGET_HOME={tmp!r}',
                "run_as_target() { \"$@\"; }",
                "msg() { :; }",
                "log() { :; }",
                'toml_string_array() { printf "[]"; }',
                f"source {str(DEFAULTS)!r}",
                "agent_command_center_apply_target_defaults",
                f"source {str(OPENROUTER_LIB)!r}",
                f'mkdir -p {tmp!r}/.codex-openrouter',
                f'write_openrouter_config_toml {tmp!r}/.codex-openrouter',
                # Emit resolved default then the config so the test asserts the
                # real OPENROUTER_CODEX_MODEL value, not a reimplemented id.
                'printf "RESOLVED_MODEL=%s\\n" "$OPENROUTER_CODEX_MODEL"',
                f'cat {tmp!r}/.codex-openrouter/config.toml',
            ]
        )
        proc = subprocess.run(
            ["bash", "-c", script],
            cwd=ROOT_DIR,
            text=True,
            capture_output=True,
            check=False,
            env={
                **{
                    k: v
                    for k, v in __import__("os").environ.items()
                    if k != "OPENROUTER_CODEX_MODEL"
                }
            },
        )
        assert proc.returncode == 0, proc.stderr
        out = proc.stdout
        resolved_line = next(
            (line for line in out.splitlines() if line.startswith("RESOLVED_MODEL=")),
            "",
        )
        assert resolved_line, f"missing RESOLVED_MODEL in output:\n{out}"
        resolved = resolved_line.split("=", 1)[1]
        # Free-of-charge OpenRouter ids are either ":free" suffixed or stealth
        # (cloaked) models, which are free while the cloak lasts.
        assert resolved.endswith(":free") or resolved.startswith(
            "stealth/"
        ), f"default must be a free OpenRouter id, got {resolved!r}"
        assert "hy3" not in resolved.lower(), f"old hy3 default still present: {resolved!r}"
        assert f'model = "{resolved}"' in out
        # Pinned free agent default (tools + reasoning_effort on OpenRouter free tier).
        assert resolved == "stealth/ox-alpha"
        assert 'model_provider = "openrouter"' in out
        assert "[model_providers.openrouter]" in out
        assert 'base_url = "https://openrouter.ai/api/v1"' in out
        assert 'env_key = "OPENROUTER_API_KEY"' in out


def _worktree_fixture(tmp_path):
    """Build a primary checkout plus a linked task worktree holding the libs.

    Returns (project, worktree). The project's `.env` is seeded so callers can
    assert the resolver points back at the long-lived checkout.
    """
    project = tmp_path / "agent_command_center"
    worktree = tmp_path / ".worktrees" / "agent_command_center-wt-fix-example"
    (project / "lib").mkdir(parents=True)
    for name in (
        "openrouter_codex.sh",
        "nvidia_codex.sh",
        "qwen_terminal.sh",
        "repo_paths.sh",
        "acc_rust_tools.sh",
    ):
        shutil.copy2(ROOT_DIR / "lib" / name, project / "lib" / name)
    _git(project, "init", "--quiet")
    _git(project, "config", "user.email", "tests@example.invalid")
    _git(project, "config", "user.name", "Tests")
    _git(project, "add", "lib")
    _git(project, "commit", "--quiet", "-m", "seed")
    worktree.parent.mkdir()
    _git(project, "worktree", "add", "--quiet", "-b", "fix/example", str(worktree))
    (project / ".env").write_text(
        "OPENROUTER_API_KEY=test-placeholder\n", encoding="utf-8"
    )
    return project, worktree


def _resolve_env_file(worktree, lib_name, function_name):
    """Source LIB_NAME from the worktree and print FUNCTION_NAME's resolution."""
    script = "\n".join(
        [
            "set -euo pipefail",
            f"export ACC_DIR={str(worktree)!r}",
            f"source {str(worktree / 'lib' / lib_name)!r}",
            function_name,
        ]
    )
    proc = subprocess.run(
        ["bash", "-c", script],
        cwd=worktree,
        text=True,
        capture_output=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    return proc.stdout.strip()


@pytest.mark.parametrize(
    ("lib_name", "function_name"),
    [
        ("openrouter_codex.sh", "_openrouter_env_file"),
        ("nvidia_codex.sh", "_nvidia_env_file"),
    ],
)
def test_env_file_resolves_primary_checkout_from_linked_worktree(
    tmp_path, lib_name, function_name
):
    """Installing from a task worktree must retain the primary checkout key path.

    Regression: launchers generated from a disposable worktree baked that
    worktree's `.env`, so `oa`/`na` failed with "API key is not set" as soon as
    the worktree was pruned.
    """
    project, worktree = _worktree_fixture(tmp_path)

    resolved = _resolve_env_file(worktree, lib_name, function_name)

    assert resolved == str(project / ".env")
    assert str(worktree) not in resolved


def test_generated_openrouter_wrapper_never_bakes_a_worktree_path(tmp_path):
    """The baked default credential path must point outside `.worktrees/`."""
    project, worktree = _worktree_fixture(tmp_path)

    resolved = _resolve_env_file(
        worktree, "openrouter_codex.sh", "_openrouter_env_file"
    )

    assert "/.worktrees/" not in resolved
    assert Path(resolved).is_file()


def test_openrouter_component_registered():
    """The component manifest registers the openrouter_notify_hook row."""
    text = COMPONENTS.read_text(encoding="utf-8")
    assert "openrouter_notify_hook|" in text
    assert "setup_openrouter_notify_hook" in text
    assert "detect_openrouter_notify_hook" in text
    assert "uninstall_openrouter_notify_hook" in text


if __name__ == "__main__":
    test_openrouter_codex_lib_exists_with_expected_functions()
    test_openrouter_config_toml_targets_openrouter_provider()
    test_openrouter_component_registered()
    print("ok")
