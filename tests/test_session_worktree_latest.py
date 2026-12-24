"""test_session_worktree checks: latest scenarios (split from tests/test_session_worktree.py)."""

from __future__ import annotations
import json
import os
import subprocess
from pathlib import Path
import pytest
import session_worktree
import tracker_sessions

from test_session_worktree_common import (
    _add_worktree,
    _codex_apply_patch_record,
    _codex_exec_command_record,
    _codex_exec_output_record,
    _codex_title_entry,
    _git,
    _grok_tool_call,
    _nested_instance_worktree,
    _other_repo_with_worktree,
    _repo_with_worktree,
    _write_antigravity_transcript,
    _write_codex_rollout,
    _write_codex_workdir_rollout,
    _write_vibe_transcripts,
)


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


def test_evidence_scan_resolves_each_path_once(monkeypatch, tmp_path):
    """Repeated records reuse one lookup per scan, and a later scan looks again.

    Parameters: monkeypatch - counts root lookups; tmp_path - isolated candidate path.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    import session_worktree

    target = str(tmp_path / "linked")
    lookups = []

    def resolve(path):
        """Record one lookup.

        Parameters: path - candidate path.
        Returns: the linked root.
        """
        print(f"path={path}")
        lookups.append(str(path))
        print(target)
        return target

    def load(files, *, tail_only):
        """Supply repeated tool records.

        Parameters: files - transcript paths; tail_only - bounded read flag.
        Returns: twenty identical records.
        """
        print(f"files={files} tail_only={tail_only}")
        records = [{"cwd": target}] * 20
        print(records)
        return records

    monkeypatch.setattr(session_worktree, "linked_worktree_root", resolve)
    counts, last_seen = session_worktree._provider_worktree_evidence(
        "claude", [], tail_only=False, loader=load)
    assert counts == {target: 20}
    assert last_seen == {target: 20}
    assert lookups == [target]
    session_worktree._provider_worktree_evidence("claude", [], tail_only=False, loader=load)
    assert lookups == [target, target]
    print(None)


def test_rollout_search_reuses_recent_paths(tmp_path, monkeypatch):
    """Repeated lookups must not walk the session tree until the paths expire.

    Parameters: tmp_path - isolated Codex home; monkeypatch - clock and search fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    root = tmp_path / "sessions"
    root.mkdir()
    clock = [100.0]
    walks = []
    original = Path.rglob

    def counted(path, pattern):
        """Record one tree walk.

        Parameters: path - searched directory; pattern - filename pattern.
        Returns: matching paths.
        """
        print(f"path={path} pattern={pattern}")
        walks.append(pattern)
        result = list(original(path, pattern))
        print(result)
        return result

    monkeypatch.setattr(Path, "rglob", counted)
    monkeypatch.setattr(session_worktree.time, "monotonic", lambda: clock[0])

    def find():
        """Search for the test session.

        Parameters: none.
        Returns: rollout names, newest first.
        """
        print("parameters=none")
        result = [p.name for p in session_worktree._session_files("sid", str(tmp_path))]
        print(result)
        return result

    # A missing rollout is searched again at once, so new sessions are not delayed.
    assert find() == []
    first = root / "a-sid.jsonl"
    first.write_text("{}\n", encoding="utf-8")
    assert find() == find() == ["a-sid.jsonl"]
    assert len(walks) == 2

    second = root / "b-sid.jsonl"
    second.write_text("{}\n", encoding="utf-8")
    os.utime(first, (1, 1))
    clock[0] += session_worktree._ROLLOUT_PATHS_TTL_SECONDS + 1
    assert find() == ["b-sid.jsonl", "a-sid.jsonl"]
    assert len(walks) == 3

    # Order follows current modification times, and a deleted path forces a search.
    os.utime(second, (0, 0))
    assert find() == ["a-sid.jsonl", "b-sid.jsonl"]
    assert len(walks) == 3
    first.unlink()
    assert find() == ["b-sid.jsonl"]
    assert len(walks) == 4
    print(None)
