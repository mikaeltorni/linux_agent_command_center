#!/usr/bin/env python3
"""Shared helpers, fixtures, and constants for the test_session_worktree test modules.

Split out of tests/test_session_worktree.py, which remains a thin facade re-exporting
these names alongside the per-area test modules.
"""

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
