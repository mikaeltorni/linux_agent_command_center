#!/usr/bin/env python3
"""Tests for resolving a resumed agent session's active Git worktree."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

import session_worktree
import tracker_sessions


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


def _repo_with_worktree(tmp_path: Path) -> tuple[Path, Path]:
    repo = tmp_path / "installation_scripts"
    worktree = repo.parent / "actual_worktree"
    repo.mkdir(parents=True)
    _git(repo, "init", "--quiet")
    _git(repo, "config", "user.email", "tests@example.invalid")
    _git(repo, "config", "user.name", "Tests")
    (repo / "README.md").write_text("seed\n", encoding="utf-8")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "--quiet", "-m", "seed")
    _git(repo, "worktree", "add", "--quiet", "-b", "actual_worktree", str(worktree), "HEAD")
    return repo, worktree


def _add_worktree(repo: Path, name: str) -> Path:
    """Add and return another linked worktree for ``repo`` named ``name``."""
    worktree = repo.parent / name
    _git(repo, "worktree", "add", "--quiet", "-b", name, str(worktree), "HEAD")
    return worktree


def _write_codex_workdir_rollout(codex_home: Path, session_id: str, *paths: Path) -> None:
    """Write one Codex tool-input rollout naming each ``path`` as workdir."""
    transcript = codex_home / "sessions" / f"rollout-{session_id}.jsonl"
    transcript.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    for path in paths:
        lines.append(
            json.dumps(
                {
                    "payload": {
                        "type": "custom_tool_call",
                        "input": f'tools.exec_command({{cmd: "pwd", workdir: "{path}"}})',
                    }
                }
            )
        )
    transcript.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _other_repo_with_worktree(tmp_path: Path, name: str = "other_task") -> tuple[Path, Path]:
    """Create a second sibling repository with one linked worktree."""
    other_repo = tmp_path / "other_repo"
    other_repo.mkdir()
    _git(other_repo, "init", "--quiet")
    _git(other_repo, "config", "user.email", "tests@example.invalid")
    _git(other_repo, "config", "user.name", "Tests")
    (other_repo / "README.md").write_text("seed\n", encoding="utf-8")
    _git(other_repo, "add", "README.md")
    _git(other_repo, "commit", "--quiet", "-m", "seed")
    return other_repo, _add_worktree(other_repo, name)


def test_worktree_count_mark_requires_two_linked_roots():
    assert session_worktree.worktree_count_mark(0) == ""
    assert session_worktree.worktree_count_mark(1) == ""
    assert session_worktree.worktree_count_mark(2) == "·2"
    assert session_worktree.worktree_count_mark(3) == "·3"
    assert session_worktree.with_worktree_count_mark("repo_feat-one", 1) == "repo_feat-one"
    assert session_worktree.with_worktree_count_mark("repo_feat-one", 2) == "repo_feat-one ·2"


def test_session_remembers_all_tool_worktrees_across_repositories(tmp_path):
    repo, first = _repo_with_worktree(tmp_path)
    _other_repo, second = _other_repo_with_worktree(tmp_path)
    codex_home = tmp_path / "codex"
    _write_codex_workdir_rollout(codex_home, "multi-repo", first, second)

    roots = session_worktree.linked_worktrees_for_kind(
        "codex", "multi-repo", str(repo), str(codex_home)
    )
    assert roots == sorted((str(first.resolve()), str(second.resolve())))
    assert session_worktree.worktree_count_mark(len(roots)) == "·2"
    assert session_worktree.latest_worktree_for_kind(
        "codex", "multi-repo", str(repo), str(codex_home)
    ) == str(second.resolve())


def test_one_worktree_session_has_no_count_mark(tmp_path):
    repo, worktree = _repo_with_worktree(tmp_path)
    codex_home = tmp_path / "codex"
    _write_codex_workdir_rollout(codex_home, "one-tree", worktree)

    roots = session_worktree.linked_worktrees_for_kind(
        "codex", "one-tree", str(repo), str(codex_home)
    )
    assert roots == [str(worktree.resolve())]
    assert session_worktree.worktree_count_mark(len(roots)) == ""


def test_main_checkout_session_has_no_count_mark(tmp_path):
    repo, _worktree = _repo_with_worktree(tmp_path)
    codex_home = tmp_path / "codex"
    _write_codex_workdir_rollout(codex_home, "main-only", repo)

    roots = session_worktree.linked_worktrees_for_kind(
        "codex", "main-only", str(repo), str(codex_home)
    )
    assert roots == []
    assert session_worktree.worktree_count_mark(len(roots)) == ""


def test_linked_worktree_list_names_each_repo_and_worktree(tmp_path):
    repo, first = _repo_with_worktree(tmp_path)
    other_repo, second = _other_repo_with_worktree(tmp_path)
    codex_home = tmp_path / "codex"
    _write_codex_workdir_rollout(codex_home, "list-multi", first, second)

    text = session_worktree.session_worktree_list_text(
        "codex", "list-multi", str(repo), str(codex_home)
    )
    assert repo.name in text
    assert other_repo.name in text
    assert first.name in text
    assert second.name in text
    assert str(first.resolve()) in text
    assert str(second.resolve()) in text
    assert text.count("\n") == 1


def test_linked_worktree_list_does_not_invent_rows(tmp_path):
    repo, worktree = _repo_with_worktree(tmp_path)
    codex_home = tmp_path / "codex"
    _write_codex_workdir_rollout(codex_home, "list-one", worktree)
    text = session_worktree.session_worktree_list_text(
        "codex", "list-one", str(repo), str(codex_home)
    )
    assert worktree.name in text
    assert text.count("\n") == 0
    empty = session_worktree.format_linked_worktree_list([])
    assert empty == ""


def test_latest_worktree_uses_latest_tool_call_directory(tmp_path):
    repo, worktree = _repo_with_worktree(tmp_path)
    codex_home = tmp_path / "codex"
    session_file = codex_home / "sessions" / "2026" / "07" / "11" / "rollout-session.jsonl"
    session_file.parent.mkdir(parents=True)
    session_file.write_text(
        "\n".join(
            [
                json.dumps({"type": "session_meta", "payload": {"cwd": str(repo)}}),
                json.dumps(
                    {
                        "type": "response_item",
                        "payload": {
                            "type": "custom_tool_call",
                            "input": (
                                'tools.exec_command({cmd: "git status", '
                                f'workdir: "{worktree}"}})'
                            ),
                        },
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    assert session_worktree.latest_worktree_for_session(
        "session", str(repo), str(codex_home)
    ) == str(worktree.resolve())


def test_latest_worktree_falls_back_to_project_when_no_linked_worktree(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "--quiet")
    codex_home = tmp_path / "codex"
    session_file = codex_home / "sessions" / "2026" / "07" / "11" / "rollout-session.jsonl"
    session_file.parent.mkdir(parents=True)
    session_file.write_text(
        json.dumps(
            {
                "type": "response_item",
                "payload": {"input": 'workdir: "/tmp/unrelated"'},
            }
        )
        + "\n",
        encoding="utf-8",
    )

    assert session_worktree.latest_worktree_for_session(
        "session", str(repo), str(codex_home)
    ) == str(repo.resolve())


def test_first_real_codex_log_gets_full_scan_after_early_empty_lookup(tmp_path):
    """A pre-transcript lookup must not consume the session's one cold full scan."""
    repo, worktree = _repo_with_worktree(tmp_path)
    codex_home = tmp_path / "codex"
    session_id = "late-log-session"

    assert session_worktree.latest_worktree_for_session(
        session_id, str(repo), str(codex_home)
    ) == str(repo.resolve())

    session_file = (
        codex_home / "sessions" / "2026" / "07" / "19" / "rollout-late-log-session.jsonl"
    )
    session_file.parent.mkdir(parents=True)
    session_file.write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "type": "response_item",
                        "payload": {
                            "type": "custom_tool_call",
                            "input": f'workdir: "{worktree}"',
                        },
                    }
                ),
                json.dumps({"type": "progress", "content": "x" * 300_000}),
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    assert session_worktree.latest_worktree_for_session(
        session_id, str(repo), str(codex_home)
    ) == str(worktree.resolve())


def test_codex_restore_command_selects_default_project_explicitly():
    entry = {
        "kind": "codex",
        "launch_command": ["/bin/codex", "--yolo", "/goal hello"],
    }
    assert tracker_sessions.build_restore_command(
        entry,
        runtime_session_id="session-123",
        resume_path="/repo/default_project",
    ) == [
        "/bin/codex",
        "--yolo",
        "--cd",
        "/repo/default_project",
        "resume",
        "session-123",
    ]


def test_session_restore_context_ignores_stale_codex_worktree(tmp_path):
    repo, worktree = _repo_with_worktree(tmp_path)
    codex_home = tmp_path / "codex"
    session_file = codex_home / "sessions" / "2026" / "07" / "11" / "rollout-session.jsonl"
    session_file.parent.mkdir(parents=True)
    session_file.write_text(
        json.dumps(
            {
                "type": "response_item",
                "payload": {"input": f'workdir: "{worktree}"'},
            }
        )
        + "\n",
        encoding="utf-8",
    )
    entry = {
        "kind": "codex",
        "project_path": str(repo),
        "launch_env": {"CODEX_HOME": str(codex_home), "CODEX_AGENT_PROJECT_NAME": "installation_scripts"},
    }

    restore_path, restore_env = tracker_sessions.session_restore_context(entry, "session")

    assert restore_path == str(repo.resolve())
    assert restore_env["CODEX_AGENT_PROJECT_PATH"] == str(repo.resolve())
    assert restore_env["CODEX_AGENT_PROJECT_NAME"] == "installation_scripts"


def test_latest_worktree_for_kind_claude_uses_transcript_cwd(tmp_path, monkeypatch):
    """Claude Code per-record cwd must select a linked worktree for titles."""
    repo, worktree = _repo_with_worktree(tmp_path)
    claude_home = tmp_path / "claude"
    session_id = "claude-session-1"
    slug_dir = claude_home / "projects" / "-home-mk-projects-installation_scripts"
    slug_dir.mkdir(parents=True)
    transcript = slug_dir / f"{session_id}.jsonl"
    transcript.write_text(
        "\n".join(
            [
                json.dumps({"type": "user", "cwd": str(repo), "message": "start"}),
                json.dumps({"type": "assistant", "cwd": str(worktree), "message": "moved"}),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(claude_home))

    assert session_worktree.latest_worktree_for_kind(
        "claude", session_id, str(repo)
    ) == str(worktree.resolve())


def test_claude_tool_target_selects_worktree_when_record_cwd_stays_main(
    tmp_path, monkeypatch
):
    """Executed Claude tool paths beat the TUI's unchanged launch-directory cwd."""
    repo, worktree = _repo_with_worktree(tmp_path)
    claude_home = tmp_path / "claude"
    session_id = "claude-tool-target"
    slug_dir = claude_home / "projects" / "-home-mk-projects-installation_scripts"
    slug_dir.mkdir(parents=True)
    transcript = slug_dir / f"{session_id}.jsonl"
    transcript.write_text(
        json.dumps(
            {
                "type": "assistant",
                "cwd": str(repo),
                "message": {
                    "role": "assistant",
                    "content": [
                        {
                            "type": "tool_use",
                            "name": "Bash",
                            "input": {
                                "command": f"cd {worktree} && git status --short"
                            },
                        },
                        {
                            "type": "tool_use",
                            "name": "Read",
                            "input": {"file_path": f"{worktree}/README.md"},
                        },
                    ],
                },
            }
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(claude_home))

    assert session_worktree.latest_worktree_for_kind(
        "claude", session_id, str(repo)
    ) == str(worktree.resolve())


def test_claude_cold_scan_reads_worktree_evidence_before_tail_window(
    tmp_path, monkeypatch
):
    """A tracker restart scans the full transcript, not only its final 256 KiB."""
    repo, worktree = _repo_with_worktree(tmp_path)
    claude_home = tmp_path / "claude"
    session_id = "claude-long-transcript"
    slug_dir = claude_home / "projects" / "-home-mk-projects-installation_scripts"
    slug_dir.mkdir(parents=True)
    transcript = slug_dir / f"{session_id}.jsonl"
    records = [
        {
            "type": "assistant",
            "cwd": str(repo),
            "message": {
                "role": "assistant",
                "content": [
                    {
                        "type": "tool_use",
                        "name": "Edit",
                        "input": {"file_path": f"{worktree}/README.md"},
                    }
                ],
            },
        },
        {"type": "progress", "cwd": str(repo), "content": "x" * 300_000},
        {"type": "assistant", "cwd": str(repo), "message": "done"},
    ]
    transcript.write_text(
        "\n".join(json.dumps(record) for record in records) + "\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(claude_home))

    assert session_worktree.latest_worktree_for_kind(
        "claude", session_id, str(repo)
    ) == str(worktree.resolve())


def test_claude_cold_scan_prefers_latest_linked_tool_target(tmp_path, monkeypatch):
    """A deliberate move to a second worktree must beat older frequent activity."""
    repo, first_worktree = _repo_with_worktree(tmp_path)
    latest_worktree = _add_worktree(repo, "latest_worktree")
    claude_home = tmp_path / "claude"
    session_id = "claude-moved-worktree"
    slug_dir = claude_home / "projects" / "-home-mk-projects-installation_scripts"
    slug_dir.mkdir(parents=True)
    records = []
    for index in range(5):
        records.append(
            {
                "type": "assistant",
                "cwd": str(repo),
                "message": {
                    "role": "assistant",
                    "content": [
                        {
                            "type": "tool_use",
                            "name": "Read",
                            "input": {
                                "file_path": f"{first_worktree}/src/old-{index}.py"
                            },
                        }
                    ],
                },
            }
        )
    records.append(
        {
            "type": "assistant",
            "cwd": str(repo),
            "message": {
                "role": "assistant",
                "content": [
                    {
                        "type": "tool_use",
                        "name": "Read",
                        "input": {"file_path": f"{latest_worktree}/src/current.py"},
                    }
                ],
            },
        }
    )
    (slug_dir / f"{session_id}.jsonl").write_text(
        "\n".join(json.dumps(record) for record in records) + "\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(claude_home))

    assert session_worktree.latest_worktree_for_kind(
        "claude", session_id, str(repo)
    ) == str(latest_worktree.resolve())


def test_linked_worktree_root_rejects_non_worktree_git_file(tmp_path):
    """A submodule-style ``.git`` file must not masquerade as a worktree root."""
    candidate = tmp_path / "nested-repository"
    gitdir = tmp_path / "main" / ".git" / "modules" / "nested-repository"
    candidate.mkdir()
    gitdir.mkdir(parents=True)
    (candidate / ".git").write_text(f"gitdir: {gitdir}\n", encoding="utf-8")

    assert session_worktree.linked_worktree_root(candidate) == ""


def test_linked_worktree_root_skips_unreadable_git_marker(tmp_path, monkeypatch):
    """Permission denied on a parent ``.git`` must not abort the walk."""
    nested = tmp_path / "docker" / "overlay" / "abc"
    nested.mkdir(parents=True)
    marker = tmp_path / "docker" / ".git"
    marker.write_text("gitdir: /nope\n", encoding="utf-8")
    real_is_dir = session_worktree.Path.is_dir

    def fake_is_dir(self):
        if Path(self) == marker:
            raise PermissionError(13, "Permission denied", str(self))
        return real_is_dir(self)

    monkeypatch.setattr(session_worktree.Path, "is_dir", fake_is_dir)
    assert session_worktree.linked_worktree_root(nested) == ""


def test_scan_survives_unreadable_docker_git_and_keeps_real_worktree(tmp_path, monkeypatch):
    """A tool path under an unreadable ``.git`` must not hide a real worktree."""
    repo, worktree = _repo_with_worktree(tmp_path)
    docker = tmp_path / "docker" / "overlay" / "layer"
    docker.mkdir(parents=True)
    marker = tmp_path / "docker" / ".git"
    marker.write_text("gitdir: /nope\n", encoding="utf-8")
    real_is_dir = session_worktree.Path.is_dir

    def fake_is_dir(self):
        if Path(self) == marker:
            raise PermissionError(13, "Permission denied", str(self))
        return real_is_dir(self)

    monkeypatch.setattr(session_worktree.Path, "is_dir", fake_is_dir)
    codex_home = tmp_path / "codex"
    _write_codex_workdir_rollout(codex_home, "docker-mix", docker, worktree)
    assert session_worktree.linked_worktrees_for_kind(
        "codex", "docker-mix", str(repo), str(codex_home)
    ) == [str(worktree.resolve())]


def test_latest_worktree_for_kind_grok_uses_validated_history_paths(tmp_path, monkeypatch):
    """Grok tool-input paths count only when they are linked worktrees."""
    repo, worktree = _repo_with_worktree(tmp_path)
    grok_home = tmp_path / "grok"
    session_id = "grok-session-1"
    # Launch-dir key is URL-encoded in real stores; any single path segment works.
    session_dir = grok_home / "sessions" / "launch-dir" / session_id
    session_dir.mkdir(parents=True)
    (session_dir / "chat_history.jsonl").write_text(
        "\n".join(
            [
                json.dumps({"role": "user", "content": f"see /tmp/not-a-worktree/file.py"}),
                json.dumps(
                    {
                        "role": "assistant",
                        "tool_calls": [
                            {
                                "name": "read_file",
                                "arguments": json.dumps(
                                    {"target_file": f"{worktree}/src/main.py"}
                                ),
                            }
                        ],
                    }
                ),
                json.dumps(
                    {
                        "role": "assistant",
                        "tool_calls": [
                            {
                                "name": "run_terminal_command",
                                "arguments": json.dumps(
                                    {"command": f"cd {worktree} && git status"}
                                ),
                            }
                        ],
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("GROK_HOME", str(grok_home))

    assert session_worktree.latest_worktree_for_kind(
        "grok", session_id, str(repo)
    ) == str(worktree.resolve())


def test_latest_worktree_for_kind_ignores_unrelated_path_mentions(tmp_path, monkeypatch):
    """Incidental absolute paths outside linked worktrees must not hijack titles."""
    repo, worktree = _repo_with_worktree(tmp_path)
    del worktree  # only need the main repo linked set
    grok_home = tmp_path / "grok"
    session_id = "grok-noise"
    session_dir = grok_home / "sessions" / "launch-dir" / session_id
    session_dir.mkdir(parents=True)
    (session_dir / "updates.jsonl").write_text(
        json.dumps({"text": "read /etc/passwd and /home/other/project/file"})
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("GROK_HOME", str(grok_home))

    assert session_worktree.latest_worktree_for_kind(
        "grok", session_id, str(repo)
    ) == str(repo.resolve())


def test_latest_worktree_prefers_non_main_over_later_main_paths(tmp_path, monkeypatch):
    """A later main-repo path must not demote an earlier linked worktree (Grok flap)."""
    repo, worktree = _repo_with_worktree(tmp_path)
    codex_home = tmp_path / "codex"
    session_file = codex_home / "sessions" / "2026" / "07" / "18" / "rollout-session.jsonl"
    session_file.parent.mkdir(parents=True)
    session_file.write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "type": "response_item",
                        "payload": {
                            "type": "custom_tool_call",
                            "input": f'workdir: "{worktree}"',
                        },
                    }
                ),
                # Later chatter under the main checkout must not win.
                json.dumps(
                    {
                        "type": "response_item",
                        "payload": {
                            "type": "custom_tool_call",
                            "input": f'workdir: "{repo}/src/main.py"',
                        },
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    assert session_worktree.latest_worktree_for_session(
        "session", str(repo), str(codex_home)
    ) == str(worktree.resolve())


def test_latest_worktree_for_kind_grok_prefers_frequent_non_main(tmp_path, monkeypatch):
    """Grok needs repeated tool targets; passive worktree-list output is noise."""
    repo, worktree = _repo_with_worktree(tmp_path)
    grok_home = tmp_path / "grok"
    session_id = "grok-sticky"
    session_dir = grok_home / "sessions" / "launch-dir" / session_id
    session_dir.mkdir(parents=True)
    (session_dir / "chat_history.jsonl").write_text(
        "\n".join(
            [
                json.dumps({"content": f"listed {worktree}"}),
                json.dumps({"content": f"edit {repo}/a.py"}),
                json.dumps({"content": f"edit {repo}/b.py"}),
                json.dumps({"content": f"edit {repo}/c.py"}),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("GROK_HOME", str(grok_home))
    assert session_worktree.latest_worktree_for_kind(
        "grok", session_id, str(repo)
    ) == str(repo.resolve())

    # Repeated worktree paths win over main noise.
    (session_dir / "updates.jsonl").write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "method": "session/update",
                        "params": {
                            "sessionId": session_id,
                            "update": {
                                "sessionUpdate": "tool_call",
                                "rawInput": {"path": f"{worktree}/src/a.py"},
                            },
                        }
                    }
                ),
                json.dumps(
                    {
                        "method": "session/update",
                        "params": {
                            "sessionId": session_id,
                            "update": {
                                "sessionUpdate": "tool_call",
                                "rawInput": {"path": f"{worktree}/src/b.py"},
                            },
                        }
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    assert session_worktree.latest_worktree_for_kind(
        "grok", session_id, str(repo)
    ) == str(worktree.resolve())


def test_grok_ignores_worktree_paths_in_tool_output(tmp_path, monkeypatch):
    """Printed worktree listings cannot outweigh the worktree a tool targeted."""
    repo, worktree = _repo_with_worktree(tmp_path)
    noise_worktree = _add_worktree(repo, "listed_worktree")
    grok_home = tmp_path / "grok"
    session_id = "grok-structured-input"
    session_dir = grok_home / "sessions" / "launch-dir" / session_id
    session_dir.mkdir(parents=True)
    records = [
        {
            "method": "session/update",
            "params": {
                "sessionId": session_id,
                "update": {
                    "sessionUpdate": "tool_call",
                    "rawInput": {"command": f"cd {worktree} && git status"},
                },
            }
        },
        {
            "method": "session/update",
            "params": {
                "sessionId": session_id,
                "update": {
                    "sessionUpdate": "tool_call",
                    "rawInput": {"target_file": f"{worktree}/README.md"},
                },
            }
        },
        {
            "method": "session/update",
            "params": {
                "sessionId": session_id,
                "update": {
                    "sessionUpdate": "tool_call_update",
                    "content": " ".join([str(noise_worktree)] * 50),
                },
            }
        },
    ]
    (session_dir / "updates.jsonl").write_text(
        "\n".join(json.dumps(record) for record in records) + "\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("GROK_HOME", str(grok_home))

    assert session_worktree.latest_worktree_for_kind(
        "grok", session_id, str(repo)
    ) == str(worktree.resolve())


def test_codex_workdir_can_select_sibling_repository_worktree(tmp_path):
    """Owner routing may move a launched task into another repository's worktree."""
    launch_repo, _launch_worktree = _repo_with_worktree(tmp_path / "launch")
    owner_repo, owner_worktree = _repo_with_worktree(tmp_path / "owner")
    codex_home = tmp_path / "codex"
    session_file = codex_home / "sessions" / "2026" / "07" / "19" / "rollout-session.jsonl"
    session_file.parent.mkdir(parents=True)
    session_file.write_text(
        json.dumps(
            {
                "type": "response_item",
                "payload": {
                    "type": "custom_tool_call",
                    "input": f'workdir: "{owner_worktree}"',
                },
            }
        )
        + "\n",
        encoding="utf-8",
    )

    assert owner_repo != launch_repo
    assert session_worktree.latest_worktree_for_session(
        "session", str(launch_repo), str(codex_home)
    ) == str(owner_worktree.resolve())


def _grok_tool_call(session_id: str, raw_input: dict) -> dict:
    """Build one Grok updates.jsonl tool_call record for tests."""
    return {
        "method": "session/update",
        "params": {
            "sessionId": session_id,
            "update": {
                "sessionUpdate": "tool_call",
                "rawInput": raw_input,
            },
        },
    }


def test_grok_subagent_runtime_id_climbs_to_parent_worktree(tmp_path, monkeypatch):
    """ACC often binds a plan-writer subagent id; parent goal holds real worktree tools.

    Live Grok /goal launches bind ``runtime_session_id`` to a short-lived
    subagent while the implementer parent session owns linked-worktree tool
    activity. Resolution must climb to that parent so titles show the worktree
    basename instead of ``no worktree``.
    """
    repo, worktree = _repo_with_worktree(tmp_path)
    grok_home = tmp_path / "grok"
    parent_id = "parent-goal-session"
    subagent_id = "plan-writer-subagent"
    launch = grok_home / "sessions" / "launch-dir"
    parent_dir = launch / parent_id
    sub_dir = launch / subagent_id
    parent_dir.mkdir(parents=True)
    sub_dir.mkdir(parents=True)
    # Grok stores subagent metadata under the parent session.
    meta_dir = parent_dir / "subagents" / subagent_id
    meta_dir.mkdir(parents=True)
    (meta_dir / "meta.json").write_text(
        json.dumps(
            {
                "subagent_id": subagent_id,
                "parent_session_id": parent_id,
                "child_session_id": subagent_id,
                "subagent_type": "general-purpose",
                "description": "goal plan writer",
            }
        ),
        encoding="utf-8",
    )
    # Subagent has no linked-worktree tool targets (or only noise).
    (sub_dir / "updates.jsonl").write_text(
        json.dumps(_grok_tool_call(subagent_id, {"command": f"ls {repo}"})) + "\n",
        encoding="utf-8",
    )
    # Parent implementer repeatedly targets the linked worktree.
    parent_records = [
        _grok_tool_call(parent_id, {"target_file": f"{worktree}/src/a.py"}),
        _grok_tool_call(parent_id, {"command": f"cd {worktree} && git status"}),
        _grok_tool_call(parent_id, {"target_file": f"{worktree}/src/b.py"}),
    ]
    (parent_dir / "updates.jsonl").write_text(
        "\n".join(json.dumps(record) for record in parent_records) + "\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("GROK_HOME", str(grok_home))

    assert session_worktree.latest_worktree_for_kind(
        "grok", subagent_id, str(repo)
    ) == str(worktree.resolve())


def test_grok_subagent_title_uses_parent_worktree_basename(tmp_path, monkeypatch):
    """Title composition must surface the parent worktree for a subagent runtime id."""
    repo, worktree = _repo_with_worktree(tmp_path)
    grok_home = tmp_path / "grok"
    parent_id = "title-parent-goal"
    subagent_id = "title-subagent-runtime"
    launch = grok_home / "sessions" / "launch-dir"
    parent_dir = launch / parent_id
    sub_dir = launch / subagent_id
    parent_dir.mkdir(parents=True)
    sub_dir.mkdir(parents=True)
    meta_dir = parent_dir / "subagents" / subagent_id
    meta_dir.mkdir(parents=True)
    (meta_dir / "meta.json").write_text(
        json.dumps({"parent_session_id": parent_id, "child_session_id": subagent_id}),
        encoding="utf-8",
    )
    (sub_dir / "updates.jsonl").write_text("{}\n", encoding="utf-8")
    (parent_dir / "updates.jsonl").write_text(
        "\n".join(
            json.dumps(_grok_tool_call(parent_id, {"path": f"{worktree}/x.py"}))
            for _ in range(2)
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("GROK_HOME", str(grok_home))
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _name: False)

    entry = {
        "kind": "grok",
        "summary": "Assign worktree to grok instances",
        "project_path": str(repo),
        "project_name": repo.name,
        "runtime_session_id": subagent_id,
        "tmux_name": "acc-grok-title-test",
        "launch_env": {},
    }
    title = tracker_sessions.session_window_title(entry)
    assert worktree.name in title
    assert "no worktree" not in title


def test_grok_main_checkout_only_stays_no_worktree(tmp_path, monkeypatch):
    """Tool activity confined to the main checkout must not invent a worktree label."""
    repo, worktree = _repo_with_worktree(tmp_path)
    del worktree
    grok_home = tmp_path / "grok"
    session_id = "grok-main-only"
    session_dir = grok_home / "sessions" / "launch-dir" / session_id
    session_dir.mkdir(parents=True)
    records = [
        _grok_tool_call(session_id, {"target_file": f"{repo}/README.md"}),
        _grok_tool_call(session_id, {"command": f"cd {repo} && git status"}),
        _grok_tool_call(session_id, {"target_file": f"{repo}/src/main.py"}),
    ]
    (session_dir / "updates.jsonl").write_text(
        "\n".join(json.dumps(record) for record in records) + "\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("GROK_HOME", str(grok_home))
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _name: False)

    assert session_worktree.latest_worktree_for_kind(
        "grok", session_id, str(repo)
    ) == str(repo.resolve())
    title = tracker_sessions.session_window_title(
        {
            "kind": "grok",
            "summary": "Stay on main",
            "project_path": str(repo),
            "runtime_session_id": session_id,
            "tmux_name": "acc-grok-main-only",
            "launch_env": {},
        }
    )
    assert "no worktree" in title


def test_claude_linked_worktree_title_unaffected_by_grok_parent_climb(
    tmp_path, monkeypatch
):
    """Claude linked-worktree titles must keep working (no regression)."""
    repo, worktree = _repo_with_worktree(tmp_path)
    claude_home = tmp_path / "claude"
    session_id = "claude-regression-session"
    slug_dir = claude_home / "projects" / "-home-test-installation_scripts"
    slug_dir.mkdir(parents=True)
    (slug_dir / f"{session_id}.jsonl").write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "type": "assistant",
                        "cwd": str(worktree),
                        "message": {
                            "role": "assistant",
                            "content": [
                                {
                                    "type": "tool_use",
                                    "name": "Read",
                                    "input": {"file_path": f"{worktree}/README.md"},
                                }
                            ],
                        },
                    }
                ),
                json.dumps(
                    {
                        "type": "assistant",
                        "cwd": str(worktree),
                        "message": {
                            "role": "assistant",
                            "content": [
                                {
                                    "type": "tool_use",
                                    "name": "Edit",
                                    "input": {"file_path": f"{worktree}/src/a.py"},
                                }
                            ],
                        },
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(claude_home))
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _name: False)

    assert session_worktree.latest_worktree_for_kind(
        "claude", session_id, str(repo)
    ) == str(worktree.resolve())
    title = tracker_sessions.session_window_title(
        {
            "kind": "claude",
            "summary": "Claude keeps worktree",
            "project_path": str(repo),
            "runtime_session_id": session_id,
            "tmux_name": "acc-claude-regression",
            "launch_env": {},
        }
    )
    assert worktree.name in title
    assert "no worktree" not in title


def _nested_instance_worktree(
    tmp_path: Path,
    *,
    instance: str = "codex-account-2",
    task: str = "fix-remove-rate-limit-5h",
) -> tuple[Path, Path]:
    """Create a launch checkout plus a nested linked Git worktree.

    Layout matches the live ACC store:
    ``<projects>/.worktrees/<project>/<instance>_<task>``.
    """
    projects = tmp_path / "projects"
    repo = projects / "agent_command_center"
    worktree = (
        projects / ".worktrees" / "agent_command_center" / f"{instance}_{task}"
    )
    repo.mkdir(parents=True)
    _git(repo, "init", "--quiet")
    _git(repo, "config", "user.email", "tests@example.invalid")
    _git(repo, "config", "user.name", "Tests")
    (repo / "README.md").write_text("seed\n", encoding="utf-8")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "--quiet", "-m", "seed")
    worktree.parent.mkdir(parents=True)
    _git(
        repo,
        "worktree",
        "add",
        "--quiet",
        "-b",
        f"fix/{instance}_{task}",
        str(worktree),
        "HEAD",
    )
    return repo, worktree


def _write_codex_rollout(
    codex_home: Path, session_id: str, records: list[dict]
) -> Path:
    """Write a Codex JSONL rollout whose filename contains ``session_id``."""
    session_file = (
        codex_home
        / "sessions"
        / "2026"
        / "09"
        / "09"
        / f"rollout-{session_id}.jsonl"
    )
    session_file.parent.mkdir(parents=True)
    session_file.write_text(
        "\n".join(json.dumps(record) for record in records) + "\n",
        encoding="utf-8",
    )
    return session_file


def _codex_exec_command_record(cmd: str, workdir: str) -> dict:
    """Build a live-shaped Codex ``custom_tool_call`` for ``exec_command``.

    Codex pins ``workdir`` to the launch checkout even when ``cmd`` cds into
    a linked worktree — the bug this suite covers.
    """
    return {
        "type": "response_item",
        "payload": {
            "type": "custom_tool_call",
            "name": "exec",
            "input": (
                "const r = await tools.exec_command({\n"
                f"  cmd: {json.dumps(cmd)},\n"
                f'  workdir: "{workdir}",\n'
                "  yield_time_ms: 10000,\n"
                "  max_output_tokens: 12000\n"
                "});\n"
                "text(r.output);"
            ),
        },
    }


def _codex_apply_patch_record(file_path: str) -> dict:
    """Build a live-shaped Codex ``apply_patch`` tool input naming ``file_path``."""
    patch = (
        "*** Begin Patch\n"
        f"*** Update File: {file_path}\n"
        "@@\n-old\n+new\n"
        "*** End Patch"
    )
    return {
        "type": "response_item",
        "payload": {
            "type": "custom_tool_call",
            "name": "exec",
            "input": (
                f"const patch = {json.dumps(patch)};\n"
                "text(await tools.apply_patch(patch));"
            ),
        },
    }


def _codex_exec_output_record(stdout: str) -> dict:
    """Build a Codex ``custom_tool_call_output`` whose stdout may list paths."""
    return {
        "type": "response_item",
        "payload": {
            "type": "custom_tool_call_output",
            "output": [
                {"type": "input_text", "text": "Script completed\nOutput:\n"},
                {"type": "input_text", "text": stdout},
            ],
        },
    }


def _codex_title_entry(
    *,
    repo: Path,
    session_id: str,
    codex_home: Path,
    summary: str = "Remove rate limit notice",
) -> dict:
    """Return a registry-like Codex session row for title composition."""
    return {
        "kind": "codex",
        "summary": summary,
        "project_path": str(repo),
        "project_name": repo.name,
        "runtime_session_id": session_id,
        "tmux_name": f"acc-codex-{session_id[:12]}",
        "launch_env": {"CODEX_HOME": str(codex_home)},
    }


@pytest.mark.parametrize("has_tool_evidence", [True, False])
def test_worktree_launch_keeps_assignment_after_pane_moves_to_main(
    tmp_path, monkeypatch, has_tool_evidence
):
    """Transferred forecast sessions launch in the same tree the scanner returns."""
    repo, worktree = _nested_instance_worktree(tmp_path, task="forecast")
    codex_home = tmp_path / "codex"
    session_id = "forecast-transfer-session"
    records = [_codex_exec_command_record("git status", str(repo))]
    if has_tool_evidence:
        records.insert(0, _codex_exec_command_record("git status", str(worktree)))
    _write_codex_rollout(codex_home, session_id, records)
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _name: True)
    monkeypatch.setattr(tracker_sessions, "tmux_pane_cwd", lambda _name: str(repo))
    entry = _codex_title_entry(
        repo=worktree, session_id=session_id, codex_home=codex_home,
        summary="Update forecast data",
    )

    # Equality with project_path means a real linked tree here, even when
    # the scanner falls back to the launch directory before tool evidence.
    assert tracker_sessions._session_worktree_path(entry) == str(worktree)
    title = tracker_sessions.session_window_title(entry)
    assert worktree.name in title
    assert "no worktree" not in title


def test_codex_cmd_nested_worktree_selects_title_when_workdir_stays_launch(
    tmp_path, monkeypatch
):
    """Live Codex shape: launch ``workdir`` plus ``cd $WT`` / apply-patch paths.

    Reconstructs the ``Remove rate limit notice`` record: ``custom_tool_call``
    ``workdir`` stays on the launch checkout while the exec ``cmd`` (and an
    apply-patch file path) name a nested live linked worktree. The composed
    Kitty/tmux title must use that worktree's basename, not ``no worktree``.
    """
    repo, worktree = _nested_instance_worktree(tmp_path)
    codex_home = tmp_path / "codex-account-2"
    session_id = "codex-nested-cmd-session"
    cmd = (
        f"WT={worktree}\n"
        'cd "$WT"\n'
        "pwd -P\n"
        "git status --short"
    )
    _write_codex_rollout(
        codex_home,
        session_id,
        [
            _codex_exec_command_record(cmd, str(repo)),
            _codex_apply_patch_record(f"{worktree}/README.md"),
        ],
    )
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _name: False)

    resolved = session_worktree.latest_worktree_for_kind(
        "codex", session_id, str(repo), str(codex_home)
    )
    assert resolved == str(worktree.resolve())

    title = tracker_sessions.session_window_title(
        _codex_title_entry(repo=repo, session_id=session_id, codex_home=codex_home)
    )
    assert worktree.name in title
    assert "no worktree" not in title


def test_codex_main_checkout_cmd_and_workdir_stay_no_worktree(
    tmp_path, monkeypatch
):
    """Tool activity confined to the primary checkout must keep ``no worktree``."""
    repo, worktree = _nested_instance_worktree(tmp_path)
    del worktree
    codex_home = tmp_path / "codex-account-2"
    session_id = "codex-main-only-session"
    _write_codex_rollout(
        codex_home,
        session_id,
        [
            _codex_exec_command_record(
                f"cd {repo} && git status --short", str(repo)
            ),
            _codex_apply_patch_record(f"{repo}/README.md"),
        ],
    )
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _name: False)

    assert session_worktree.latest_worktree_for_kind(
        "codex", session_id, str(repo), str(codex_home)
    ) == str(repo.resolve())
    title = tracker_sessions.session_window_title(
        _codex_title_entry(
            repo=repo,
            session_id=session_id,
            codex_home=codex_home,
            summary="Stay on main checkout",
        )
    )
    assert "no worktree" in title


def test_codex_tool_output_worktree_listing_does_not_select_title(
    tmp_path, monkeypatch
):
    """``git worktree list`` stdout must not steal the title from tool inputs."""
    repo, listed = _nested_instance_worktree(
        tmp_path, instance="codex-account-2", task="listed-noise-worktree"
    )
    codex_home = tmp_path / "codex-account-2"
    session_id = "codex-output-noise-session"
    listing = (
        f"{repo}  abcdef0 [master]\n"
        f"{listed}  1234567 [fix/codex-account-2_listed-noise-worktree]\n"
    )
    _write_codex_rollout(
        codex_home,
        session_id,
        [
            _codex_exec_command_record("git worktree list --porcelain", str(repo)),
            _codex_exec_output_record(listing),
        ],
    )
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _name: False)

    assert session_worktree.latest_worktree_for_kind(
        "codex", session_id, str(repo), str(codex_home)
    ) == str(repo.resolve())
    title = tracker_sessions.session_window_title(
        _codex_title_entry(
            repo=repo,
            session_id=session_id,
            codex_home=codex_home,
            summary="List worktrees only",
        )
    )
    assert listed.name not in title
    assert "no worktree" in title


def _write_vibe_transcripts(vibe_home: Path, session_id: str, worktree: Path, repo: Path) -> None:
    """Write a Vibe journal record and a chunk entry naming ``worktree``.

    Parameters: vibe_home - fake VIBE_HOME; session_id - runtime id;
        worktree - linked worktree to reference; repo - main checkout.
    Returns: None.
    """
    print(f"vibe_home={vibe_home} session_id={session_id} worktree={worktree} repo={repo}")
    root = vibe_home / "logs" / "session" / "unified" / session_id
    journal = root / "journal"
    chunks = root / "chunks"
    journal.mkdir(parents=True)
    chunks.mkdir(parents=True)
    (journal / "0000000000000001.jsonl").write_text(
        "\n".join(
            [
                json.dumps({"type": "user", "payload": {"method": "turn/start", "params": {"entries": []}}}),
                json.dumps(
                    {
                        "type": "action_request",
                        "payload": {
                            "kind": "tool",
                            "request": {
                                "call": {
                                    "name": "file_system.bash",
                                    "type": "function",
                                    "arguments": {"command": f"cd {worktree} && git status --short"},
                                }
                            },
                        },
                    }
                ),
                json.dumps(
                    {
                        "type": "action_request",
                        "payload": {
                            "kind": "tool",
                            "request": {
                                "call": {
                                    "name": "file_system.write_file",
                                    "type": "function",
                                    "arguments": {"path": f"{worktree}/README.md", "content": "x"},
                                }
                            },
                        },
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (chunks / "aaaa.json").write_text(
        json.dumps(
            [
                {
                    "message": {
                        "role": "assistant",
                        "content": [
                            {"type": "text", "text": f"working in {repo}"},
                            {
                                "type": "tool_call",
                                "id": "call-1",
                                "name": "file_system.bash",
                                "arguments": {
                                    "type": "json",
                                    "value": {"command": f"cd {worktree} && pytest -q"},
                                },
                            },
                        ],
                    },
                    "source": "assistant",
                    "turn_index": 0,
                },
                {
                    "message": {
                        "role": "tool",
                        "name": "file_system.bash",
                        "tool_call_id": "call-1",
                        "content": [{"type": "text", "text": "ok"}],
                    },
                    "source": "tool",
                    "turn_index": 0,
                },
            ]
        ),
        encoding="utf-8",
    )
    print(None)


def test_latest_worktree_for_kind_vibe_scans_journal_and_chunks(tmp_path, monkeypatch):
    """Vibe journal tool calls and chunk tool_call parts select the linked worktree.

    Parameters: tmp_path - isolated repo and Vibe home; monkeypatch - env patcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    repo, worktree = _repo_with_worktree(tmp_path)
    vibe_home = tmp_path / "vibe"
    session_id = "vibe-session-1"
    _write_vibe_transcripts(vibe_home, session_id, worktree, repo)
    monkeypatch.setenv("VIBE_HOME", str(vibe_home))

    assert session_worktree.latest_worktree_for_kind(
        "vibe", session_id, str(repo), str(vibe_home)
    ) == str(worktree.resolve())
    assert session_worktree.linked_worktrees_for_kind(
        "vibe", session_id, str(repo), str(vibe_home)
    ) == [str(worktree.resolve())]
    print(None)


def test_latest_worktree_for_kind_vibe_falls_back_to_main_checkout(tmp_path, monkeypatch):
    """A Vibe session without worktree evidence keeps the launch checkout.

    Parameters: tmp_path - isolated repo and Vibe home; monkeypatch - env patcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    repo, _worktree = _repo_with_worktree(tmp_path)
    vibe_home = tmp_path / "vibe"
    session_id = "vibe-session-plain"
    root = vibe_home / "logs" / "session" / "unified" / session_id / "journal"
    root.mkdir(parents=True)
    (root / "0000000000000001.jsonl").write_text(
        json.dumps(
            {
                "type": "action_request",
                "payload": {
                    "kind": "tool",
                    "request": {
                        "call": {
                            "name": "file_system.bash",
                            "type": "function",
                            "arguments": {"command": f"cd {repo} && git status --short"},
                        }
                    },
                },
            }
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("VIBE_HOME", str(vibe_home))

    assert session_worktree.latest_worktree_for_kind(
        "vibe", session_id, str(repo), str(vibe_home)
    ) == str(repo.resolve())
    assert session_worktree.linked_worktrees_for_kind(
        "vibe", session_id, str(repo), str(vibe_home)
    ) == []
    print(None)


def test_vibe_session_window_title_uses_linked_worktree(tmp_path, monkeypatch):
    """A vibe session title shows its transcript worktree instead of ``no worktree``.

    Parameters: tmp_path - isolated repo and Vibe home; monkeypatch - env patcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    repo, worktree = _repo_with_worktree(tmp_path)
    vibe_home = tmp_path / "vibe"
    session_id = "vibe-title-1"
    _write_vibe_transcripts(vibe_home, session_id, worktree, repo)
    monkeypatch.setenv("VIBE_HOME", str(vibe_home))
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _name: False)

    title = tracker_sessions.session_window_title(
        {
            "id": session_id,
            "kind": "vibe",
            "project_path": str(repo),
            "runtime_session_id": session_id,
            "summary": "Write random code",
            "launch_env": {"CODEX_HOME": str(vibe_home)},
        }
    )
    assert worktree.name in title
    assert "no worktree" not in title
    print(title)


def _write_antigravity_transcript(
    antigravity_home: Path,
    session_id: str,
    worktree: Path,
    repo: Path,
    *,
    compact_only: bool = False,
    ignored_worktree: Path | None = None,
    second_worktree: Path | None = None,
) -> Path:
    """Create realistic Antigravity brain transcript logs for worktree tests.

    Parameters: antigravity_home - test Antigravity CLI home; session_id - native
        conversation id; worktree - primary linked worktree touched by tool calls;
        repo - main repository checkout; compact_only - write only transcript.jsonl;
        ignored_worktree - optional linked worktree mentioned only in outputs/chat;
        second_worktree - optional later linked worktree touched by a second tool call.
    Returns: the created transcript file path.
    """
    print(
        f"antigravity_home={antigravity_home} session_id={session_id} worktree={worktree} "
        f"repo={repo} compact_only={compact_only} ignored_worktree={ignored_worktree} "
        f"second_worktree={second_worktree}"
    )
    logs_dir = antigravity_home / "brain" / session_id / ".system_generated" / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    records = [
        {
            "step_index": 0,
            "source": "USER_EXPLICIT",
            "type": "USER_INPUT",
            "content": f"<USER_REQUEST>check {ignored_worktree or repo}</USER_REQUEST>",
        },
        {
            "step_index": 1,
            "source": "MODEL",
            "type": "PLANNER_RESPONSE",
            "thinking": f"Mentioning {ignored_worktree or repo} in thinking only.",
            "content": f"Discussing {ignored_worktree or repo} in assistant text.",
            "tool_calls": [
                {
                    "name": "run_command",
                    "args": {
                        "CommandLine": json.dumps(f"git -C {worktree} status -sb"),
                        "WaitMsBeforeAsync": "5000",
                    },
                }
            ],
        },
        {
            "step_index": 2,
            "source": "MODEL",
            "type": "GENERIC",
            "content": f"Command output:\nworktree {ignored_worktree or repo}\n",
        },
    ]
    if second_worktree is not None:
        records.append(
            {
                "step_index": 3,
                "source": "MODEL",
                "type": "PLANNER_RESPONSE",
                "tool_calls": [
                    {
                        "name": "edit_file",
                        "args": {
                            "Path": str(second_worktree / "scripts" / "demo.py"),
                            "Target": "a",
                            "Replacement": "b",
                        },
                    }
                ],
            }
        )
    filename = "transcript.jsonl" if compact_only else "transcript_full.jsonl"
    target = logs_dir / filename
    target.write_text(
        "\n".join(json.dumps(record) for record in records) + "\n",
        encoding="utf-8",
    )
    if not compact_only:
        # Compact log intentionally omits tool_calls to verify transcript_full.jsonl wins.
        (logs_dir / "transcript.jsonl").write_text(
            json.dumps({"step_index": 0, "type": "USER_INPUT", "content": "compact"}) + "\n",
            encoding="utf-8",
        )
    print(target)
    return target


def test_latest_worktree_for_kind_antigravity_scans_transcript_tool_calls(tmp_path, monkeypatch):
    """Antigravity scans PLANNER_RESPONSE tool_calls, ignores outputs, and tracks multiple worktrees.

    Parameters: tmp_path - isolated repos and Antigravity home; monkeypatch - env patcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    repo, worktree = _repo_with_worktree(tmp_path)
    _other_repo, ignored_wt = _other_repo_with_worktree(tmp_path)
    second_wt = _add_worktree(repo, "repo-wt-second")
    ag_home = tmp_path / "antigravity-cli"
    session_id = "4370679c-7dfc-4aee-a9bf-991b90862e28"
    _write_antigravity_transcript(
        ag_home,
        session_id,
        worktree,
        repo,
        ignored_worktree=ignored_wt,
        second_worktree=second_wt,
    )
    monkeypatch.setenv("ANTIGRAVITY_HOME", str(ag_home))

    assert session_worktree.latest_worktree_for_kind(
        "antigravity", session_id, str(repo), ""
    ) == str(second_wt.resolve())
    assert session_worktree.linked_worktrees_for_kind(
        "antigravity", session_id, str(repo), ""
    ) == sorted([str(worktree.resolve()), str(second_wt.resolve())])
    print(None)


def test_latest_worktree_for_kind_antigravity_compact_fallback_and_validation(tmp_path, monkeypatch):
    """Antigravity falls back to transcript.jsonl, stays on main without worktree, and rejects traversal ids.

    Parameters: tmp_path - isolated repo and Antigravity home; monkeypatch - env patcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    repo, worktree = _repo_with_worktree(tmp_path)
    ag_home = tmp_path / "antigravity-cli"
    monkeypatch.setenv("ANTIGRAVITY_HOME", str(ag_home))

    compact_id = "compact-only-session"
    _write_antigravity_transcript(ag_home, compact_id, worktree, repo, compact_only=True)
    assert session_worktree.latest_worktree_for_kind(
        "antigravity", compact_id, str(repo), ""
    ) == str(worktree.resolve())

    plain_id = "antigravity-plain-session"
    plain_logs = ag_home / "brain" / plain_id / ".system_generated" / "logs"
    plain_logs.mkdir(parents=True)
    (plain_logs / "transcript_full.jsonl").write_text(
        json.dumps(
            {
                "type": "PLANNER_RESPONSE",
                "tool_calls": [
                    {"name": "read_file", "args": {"Path": str(repo / "README.md")}}
                ],
            }
        )
        + "\n",
        encoding="utf-8",
    )
    assert session_worktree.latest_worktree_for_kind(
        "antigravity", plain_id, str(repo), ""
    ) == str(repo.resolve())
    assert session_worktree.linked_worktrees_for_kind(
        "antigravity", plain_id, str(repo), ""
    ) == []

    assert session_worktree.latest_worktree_for_kind(
        "antigravity", "../escape", str(repo), ""
    ) == str(repo.resolve())
    assert session_worktree.linked_worktrees_for_kind(
        "antigravity", "../escape", str(repo), ""
    ) == []
    print(None)


def test_antigravity_session_window_title_and_live_rescan(tmp_path, monkeypatch):
    """Antigravity window title and live rescan replace no worktree with the active linked worktree.

    Parameters: tmp_path - isolated repo and Antigravity home; monkeypatch - env patcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    repo, worktree = _repo_with_worktree(tmp_path)
    second_wt = _add_worktree(repo, "repo-wt-two")
    ag_home = tmp_path / "antigravity-cli"
    session_id = "04717898-7487-4e09-a4c8-95f8cbbe6380"
    transcript = _write_antigravity_transcript(
        ag_home, session_id, worktree, repo, second_worktree=second_wt
    )
    with transcript.open("a", encoding="utf-8") as stream:
        stream.write(
            json.dumps({
                "step_index": 4,
                "source": "MODEL",
                "type": "PLANNER_RESPONSE",
                "tool_calls": [
                    {"name": "write_file", "args": {"Path": str(worktree / "first.py"), "Content": "ok"}},
                ],
            }) + "\n"
        )
    monkeypatch.setenv("ANTIGRAVITY_HOME", str(ag_home))
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _name: True)
    monkeypatch.setattr(tracker_sessions, "tmux_pane_cwd", lambda _name: str(repo))

    entry = {
        "id": "f8ca68c340924fbca182da5f884a6018",
        "tmux_name": "acc-antigravity-f8ca68c34092",
        "kind": "antigravity",
        "project_path": str(repo),
        "runtime_session_id": session_id,
        "summary": "Review queue stuck investigation",
        "launch_env": {},
    }
    title = tracker_sessions.session_window_title(entry)
    assert worktree.name in title or second_wt.name in title
    assert "no worktree" not in title
    assert "·2" in title

    applied = []
    monkeypatch.setattr(tracker_sessions, "remember_session_monitors", lambda *_a, **_kw: None)
    monkeypatch.setattr(tracker_sessions, "_place_discovered_session_project", lambda _e: None)
    updated = tracker_sessions.rescan_live_session_titles(
        list_entries=lambda: [entry],
        is_live=lambda _name: True,
        read_title=lambda _name: "Review queue stuck investigation - no worktree",
        write_title=lambda name, new_title: applied.append((name, new_title)),
    )
    assert updated == 1
    assert applied == [("acc-antigravity-f8ca68c34092", title)]
    print(None)


def test_workflow_review_worktrees_antigravity_transcript_edit_fallback(tmp_path, monkeypatch):
    """Antigravity review attribution falls back to edit_file/write_file tool calls when plan omits section.

    Parameters: tmp_path - isolated repos, Antigravity home, and plan; monkeypatch - env patcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    repo, read_only_wt = _repo_with_worktree(tmp_path)
    edited_wt = _add_worktree(repo, "repo-wt-edited")
    second_edited_wt = _add_worktree(repo, "repo-wt-edited-two")
    ag_home = tmp_path / "antigravity-cli"
    monkeypatch.setenv("ANTIGRAVITY_HOME", str(ag_home))
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path / "state"))

    plan = tmp_path / "state" / "workflow" / "ag-ed.md"
    plan.parent.mkdir(parents=True)
    plan.write_text("# Workflow\n\n## Tasks\n| 1 | Investigate | complete | ok |\n", encoding="utf-8")

    # 1. Read-only transcript (read_file + run_command only) must NOT attribute a review worktree.
    ro_id = "ag-readonly-session"
    ro_logs = ag_home / "brain" / ro_id / ".system_generated" / "logs"
    ro_logs.mkdir(parents=True)
    (ro_logs / "transcript_full.jsonl").write_text(
        "\n".join([
            json.dumps({
                "type": "PLANNER_RESPONSE",
                "tool_calls": [
                    {"name": "read_file", "args": {"Path": str(read_only_wt / "README.md")}},
                    {"name": "run_command", "args": {"CommandLine": f"git -C {read_only_wt} status"}},
                    {"name": "write_file", "args": {"Path": str(plan), "Content": "# plan"}},
                    {"name": "edit_file", "args": {"Path": str(repo / "README.md"), "Target": "a", "Replacement": "b"}},
                ],
            }),
        ]) + "\n",
        encoding="utf-8",
    )
    ro_row = {
        "id": "ag-ro",
        "kind": "antigravity",
        "project_path": str(repo),
        "runtime_session_id": ro_id,
        "launch_env": {"ACC_WORKFLOW_FILE": str(plan.with_name("ag-ro.md"))},
    }
    plan.with_name("ag-ro.md").write_text("# Workflow\n", encoding="utf-8")
    assert session_worktree.workflow_review_worktrees(ro_row) == ()

    # 2. Transcript with edit_file and write_file in linked worktrees attributes only those edited worktrees.
    ed_id = "ag-edited-session"
    ed_logs = ag_home / "brain" / ed_id / ".system_generated" / "logs"
    ed_logs.mkdir(parents=True)
    (ed_logs / "transcript_full.jsonl").write_text(
        "\n".join([
            json.dumps({
                "type": "PLANNER_RESPONSE",
                "tool_calls": [
                    {"name": "read_file", "args": {"Path": str(read_only_wt / "README.md")}},
                    {"name": "edit_file", "args": {"Path": json.dumps(str(edited_wt / "a.py")), "Target": "x", "Replacement": "y"}},
                    {"name": "write_file", "args": {"Path": str(second_edited_wt / "b.py"), "Content": "ok"}},
                    {"name": "write_file", "args": {"Path": str(plan), "Content": "# plan"}},
                ],
            }),
            json.dumps({
                "type": "GENERIC",
                "content": f"Output mentioning {read_only_wt}",
            }),
        ]) + "\n",
        encoding="utf-8",
    )
    ed_row = {
        "id": "ag-ed",
        "kind": "antigravity",
        "project_path": str(repo),
        "runtime_session_id": ed_id,
        "launch_env": {"ACC_WORKFLOW_FILE": str(plan)},
    }
    assert session_worktree.workflow_review_worktrees(ed_row) == tuple(
        sorted([str(edited_wt.resolve()), str(second_edited_wt.resolve())])
    )

    # 3. Explicit ## Edited worktrees in the plan takes precedence over transcript fallback.
    plan.write_text(f"# Workflow\n\n## Edited worktrees\n- `{read_only_wt.resolve()}`\n", encoding="utf-8")
    assert session_worktree.workflow_review_worktrees(ed_row) == (str(read_only_wt.resolve()),)

    # 4. Path-traversal runtime_session_id is rejected safely.
    bad_row = {
        "id": "ag-bad",
        "kind": "antigravity",
        "runtime_session_id": "../escape",
        "launch_env": {},
    }
    assert session_worktree.workflow_review_worktrees(bad_row) == ()
    print(None)
