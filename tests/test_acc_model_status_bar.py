"""Tests for the provider-grouped model status bar payload."""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from acc_model_status_bar import (  # noqa: E402
    PAYLOAD_FILENAME,
    build_model_status_payload,
    empty_payload,
    format_agent_phase_label,
    git_branch,
    payload_path,
    provider_meta,
    publish_model_status,
    read_model_status_payload,
    registered_codex_instance_count,
    render_plain,
    write_model_status_payload,
)
from agent_activity_age import format_run_timer  # noqa: E402

NOW = datetime(2026, 8, 9, 12, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def isolate_project_metadata(monkeypatch):
    """Start each case with fresh project metadata and no desktop notes file."""
    import acc_model_status_bar

    monkeypatch.setattr(acc_model_status_bar, "_PROJECT_CACHE", {})
    monkeypatch.delenv("PHRASE_AUTOMATION_NOTES_FILE", raising=False)


def _status_rows() -> list[dict[str, object]]:
    return [
        {
            "key": "1",
            "kind": "claude",
            "phase": "RUNNING",
            "phase_reason": "in-flight-footer",
            "tmux_name": "acc-claude-1",
            "active_turn": True,
        },
        {"key": "2", "kind": "claude", "phase": "WAITING", "tmux_name": "acc-claude-2"},
        {"key": "3", "kind": "codex", "phase": "DONE", "tmux_name": "acc-codex-1"},
    ]


def _registry_rows() -> list[dict[str, object]]:
    return [
        {
            "id": "s1",
            "tmux_name": "acc-claude-1",
            "summary": "Add model status bar",
            "project_name": "agent_command_center",
            "project_path": "/tmp/does-not-exist",
            "launch_env": {"CODEX_AGENT_MODEL_NAME": "Claude Opus 5", "CODEX_AGENT_INSTANCE": "2"},
        },
        {"id": "s3", "tmux_name": "acc-codex-1", "summary": "", "project_name": "phrase_automation"},
    ]


def _codex_multi_worktree_rows(tmp_path, session_id: str):
    """Build status/registry rows whose transcript names two sibling worktrees."""
    from test_session_worktree import (
        _other_repo_with_worktree,
        _repo_with_worktree,
        _write_codex_workdir_rollout,
    )

    repo, first = _repo_with_worktree(tmp_path)
    _, second = _other_repo_with_worktree(tmp_path)
    codex_home = tmp_path / "codex"
    _write_codex_workdir_rollout(codex_home, session_id, first, second)
    rows = [
        {
            "key": "1",
            "kind": "codex",
            "phase": "RUNNING",
            "tmux_name": "acc-codex-1",
            "active_turn": True,
        }
    ]
    registry = [
        {
            "id": "s1",
            "tmux_name": "acc-codex-1",
            "kind": "codex",
            "summary": "Edit two repos",
            "project_name": "installation_scripts",
            "project_path": str(repo),
            "runtime_session_id": session_id,
            "launch_env": {"CODEX_HOME": str(codex_home)},
        }
    ]
    return rows, registry, first, second


def test_payload_marks_multiple_session_worktrees(tmp_path):
    rows, registry, first, second = _codex_multi_worktree_rows(tmp_path, "payload-multi")
    payload = build_model_status_payload(rows, registry, now=NOW)
    agent = payload["providers"][0]["agents"][0]
    assert agent["worktree_count"] == 2
    assert str(first.resolve()) in agent["worktrees"]
    assert str(second.resolve()) in agent["worktrees"]
    assert "worktree_mark" not in agent
    text = render_plain(payload, now=NOW)
    assert "·" not in text


def test_payload_omits_mark_for_one_worktree_session(tmp_path):
    from test_session_worktree import _repo_with_worktree, _write_codex_workdir_rollout

    repo, worktree = _repo_with_worktree(tmp_path)
    codex_home = tmp_path / "codex"
    _write_codex_workdir_rollout(codex_home, "payload-one", worktree)
    rows = [
        {
            "key": "1",
            "kind": "codex",
            "phase": "RUNNING",
            "tmux_name": "acc-codex-1",
            "active_turn": True,
        }
    ]
    registry = [
        {
            "id": "s1",
            "tmux_name": "acc-codex-1",
            "kind": "codex",
            "summary": "Edit one repo",
            "project_name": "installation_scripts",
            "project_path": str(repo),
            "runtime_session_id": "payload-one",
            "launch_env": {"CODEX_HOME": str(codex_home)},
        }
    ]
    payload = build_model_status_payload(rows, registry, now=NOW)
    agent = payload["providers"][0]["agents"][0]
    assert agent["worktree_count"] == 1
    assert "worktree_mark" not in agent
    assert "·" not in render_plain(payload, now=NOW)


def test_payload_groups_by_provider_and_counts_running():
    payload = build_model_status_payload(_status_rows(), _registry_rows(), now=NOW)

    assert payload["total_live"] == 3
    assert payload["total_running"] == 1
    kinds = [provider["kind"] for provider in payload["providers"]]
    assert kinds == ["claude", "codex"]
    claude = payload["providers"][0]
    assert (claude["live"], claude["running"], claude["attention"]) == (2, 1, 1)
    assert claude["icon"] == "acc-provider-claude-symbolic"
    assert claude["agents"][0]["phase"] == "RUNNING"
    assert claude["agents"][0]["phase_reason"] == "in-flight-footer"
    assert claude["agents"][0]["title"] == "Add model status bar"
    assert claude["agents"][0]["model"] == "Claude Opus 5"
    assert claude["agents"][0]["instance"] == "2"


def test_agent_row_prefers_live_observed_model_over_launch_env():
    """Publish the model observed in the pane, not the launch-time env label.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    rows = [{"key": "1", "kind": "codex", "phase": "RUNNING", "tmux_name": "acc-codex-9", "active_turn": True}]
    registry = [
        {
            "id": "s9",
            "tmux_name": "acc-codex-9",
            "kind": "codex",
            "summary": "Fix live session error",
            "project_name": "agent_command_center",
            "observed_model": "gpt-6.3-astra",
            "launch_env": {"CODEX_AGENT_MODEL_NAME": "GPT-6.2 Sol"},
        },
        {
            "id": "s10",
            "tmux_name": "acc-codex-10",
            "kind": "codex",
            "summary": "Launched with Sol",
            "project_name": "agent_command_center",
            "launch_env": {"CODEX_AGENT_MODEL_NAME": "GPT-6.2 Sol"},
        },
    ]
    rows.append({"key": "2", "kind": "codex", "phase": "DONE", "tmux_name": "acc-codex-10"})
    payload = build_model_status_payload(rows, registry, now=NOW)
    agents = {agent["tmux_name"]: agent for provider in payload["providers"] for agent in provider["agents"]}
    assert agents["acc-codex-9"]["model"] == "GPT-6.3 Astra", agents["acc-codex-9"]["model"]
    assert agents["acc-codex-10"]["model"] == "GPT-6.2 Sol", agents["acc-codex-10"]["model"]
    print(None)


def test_agent_row_falls_back_to_project_name_and_registry_path():
    payload = build_model_status_payload(_status_rows(), _registry_rows(), now=NOW)

    codex_agent = payload["providers"][1]["agents"][0]
    assert codex_agent["title"] == "phrase_automation"
    assert codex_agent["worktree"] == ""
    assert codex_agent["session_id"] == "s3"


def test_done_row_publishes_stable_completion_time():
    """Pane activity after completion must not become a new completion id."""
    rows = _status_rows()
    finished = NOW - timedelta(minutes=5)
    rows[-1]["last_worked_at"] = finished.isoformat()
    rows[-1]["last_activity_at"] = NOW.isoformat()

    payload = build_model_status_payload(rows, _registry_rows(), now=NOW)
    codex_agent = payload["providers"][1]["agents"][0]
    assert codex_agent["last_worked_at"] == finished.isoformat()


def test_agent_row_publishes_only_confirmed_ready_identity():
    """Work-history timestamps cannot manufacture an unread completion."""
    rows = _status_rows()
    rows[-1]["last_worked_at"] = NOW.isoformat()
    payload = build_model_status_payload(rows, _registry_rows(), now=NOW)
    assert payload["providers"][1]["agents"][0]["ready_completed_at"] == ""

    finished = NOW - timedelta(seconds=5)
    rows[-1]["ready_completed_at"] = finished
    payload = build_model_status_payload(rows, _registry_rows(), now=NOW)
    assert payload["providers"][1]["agents"][0]["ready_completed_at"] == finished.isoformat()


def test_codex_account_identity_is_published_only_for_codex():
    rows = _status_rows()
    rows[-1]["codex_instance"] = "3"
    payload = build_model_status_payload(rows, _registry_rows(), now=NOW, codex_instance_count=3)

    assert payload["codex_instance_count"] == 3
    assert payload["providers"][1]["agents"][0]["codex_instance"] == 3
    assert payload["providers"][0]["agents"][0]["codex_instance"] is None


def test_codex_account_identity_uses_pinned_launch_env_when_status_lacks_it():
    registry = _registry_rows()
    registry[-1]["launch_env"] = {"ACC_CODEX_INSTANCE": "2"}
    payload = build_model_status_payload(_status_rows(), registry, now=NOW)

    assert payload["providers"][1]["agents"][0]["codex_instance"] == 2


def test_codex_account_count_reads_registry_without_seeding(tmp_path):
    registry = tmp_path / "codex-instances.json"
    assert registered_codex_instance_count(tmp_path) == 1
    assert not registry.exists()
    registry.write_text(json.dumps({"instances": [{"id": 1}, {"id": 2}, {"id": 3}]}))
    assert registered_codex_instance_count(tmp_path) == 3
    registry.write_text("broken")
    assert registered_codex_instance_count(tmp_path) == 1


def test_worktree_probe_overrides_registry_path():
    payload = build_model_status_payload(
        _status_rows(),
        _registry_rows(),
        now=NOW,
        worktree_for=lambda name: "/live/pane/cwd" if name == "acc-claude-1" else "",
    )

    assert payload["providers"][0]["agents"][0]["worktree"] == "/live/pane/cwd"


def test_entries_expose_as_dict_are_normalized():
    class Entry:
        def as_dict(self):
            return {"key": "9", "kind": "grok", "phase": "RUNNING", "tmux_name": "acc-grok-1"}

    payload = build_model_status_payload([Entry()], [], now=NOW)

    assert payload["providers"][0]["kind"] == "grok"
    assert payload["total_running"] == 1


def test_rows_without_kind_are_skipped():
    payload = build_model_status_payload([{"key": "x", "phase": "RUNNING"}], [], now=NOW)

    assert payload["providers"] == []
    assert payload["total_live"] == 0


def test_unknown_provider_gets_generic_icon():
    meta = provider_meta("brandnew")

    assert meta["icon"] == "acc-provider-generic-symbolic"
    assert meta["label"] == "Brandnew"


def test_antigravity_provider_uses_antigravity_symbolic_icon():
    """Verify Antigravity publishes its dedicated symbolic icon name.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    meta = provider_meta("antigravity")

    assert meta["icon"] == "acc-provider-antigravity-symbolic"
    assert meta["label"] == "Antigravity"
    print(None)


def test_git_branch_reads_worktree_pointer(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "feat/x", str(repo)], check=True)

    assert git_branch(str(repo)) == "feat/x"
    assert git_branch(str(tmp_path / "missing")) == ""
    assert git_branch("") == ""


def test_publish_and_read_round_trip(tmp_path):
    (tmp_path / "codex-instances.json").write_text(
        json.dumps({"instances": [{"id": 1}, {"id": 2}, {"id": 3}]})
    )
    rows = _status_rows()
    rows[-1]["codex_instance"] = "3"
    payload = publish_model_status(
        rows, _registry_rows(), now=NOW, state_dir=tmp_path, home=tmp_path
    )
    written = tmp_path / PAYLOAD_FILENAME

    assert written.exists()
    assert json.loads(written.read_text(encoding="utf-8")) == payload
    assert read_model_status_payload(written)["total_running"] == 1
    assert payload["codex_instance_count"] == 3
    assert payload["providers"][1]["agents"][0]["codex_instance"] == 3
    assert not list(tmp_path.glob("*.tmp"))


@pytest.mark.parametrize("with_note_ids", [True, False])
@pytest.mark.parametrize(
    ("session_id", "note_id", "window_id", "pointer"),
    [
        ("session-one", "note-one", 0x11, ["500", "400"]),
        ("session-two", "note-two", 0x22, ["1400", "400"]),
    ],
)
def test_published_menu_identity_selects_exact_window(
    tmp_path, monkeypatch, session_id, note_id, window_id, pointer, with_note_ids
):
    """A written menu row selects its own terminal across workspaces."""
    import acc_window_select
    from acc_window_index import IndexedWindow, publish_window_index
    from agent_status_publisher import AgentStatusEntry

    identities = [
        ("session-one", "note-one", "acc-one"),
        ("session-two", "note-two", "acc-two"),
    ]
    entries = [
        AgentStatusEntry(
            key=agent_note,
            phase="DONE",
            last_activity_at=NOW,
            kind="codex",
            tmux_name=tmux_name,
            note_id=agent_note if with_note_ids else "",
            ready_completed_at=NOW,
        )
        for _session, agent_note, tmux_name in identities
    ]
    registry = [
        {"id": agent_session, "tmux_name": tmux_name, "summary": "Same project"}
        for agent_session, _note, tmux_name in identities
    ]
    publish_model_status(entries, registry, now=NOW, state_dir=tmp_path, home=tmp_path)
    payload = read_model_status_payload(tmp_path / PAYLOAD_FILENAME)
    selected = next(
        agent for agent in payload["providers"][0]["agents"]
        if agent["session_id"] == session_id
    )
    expected_identity = note_id if with_note_ids else selected["tmux_name"]
    assert selected["note_id"] == expected_identity

    publish_window_index(
        [
            IndexedWindow(
                "note-one" if with_note_ids else "acc-one", 1, 0x11, 0, 100, 200, 800, 400
            ),
            IndexedWindow(
                "note-two" if with_note_ids else "acc-two", 1, 0x22, 3, 1000, 200, 800, 400
            ),
        ],
        tmp_path / "outline_window_index.json",
    )
    monkeypatch.setenv("AGENT_COMMAND_CENTER_STATE_DIR", str(tmp_path))
    calls = []

    def run(argv, **_kwargs):
        calls.append(list(argv))
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    assert acc_window_select.main(
        ["--note-id", selected["note_id"]],
        which=lambda _name: "/usr/bin/xdotool",
        run=run,
    ) == 0
    assert calls == [
        ["/usr/bin/xdotool", "windowactivate", "--sync", str(window_id)],
        ["/usr/bin/xdotool", "mousemove", "--sync", *pointer],
    ]


def test_payload_without_window_identity_is_not_selectable():
    """An unidentified agent cannot select an unrelated terminal."""
    payload = build_model_status_payload([{"kind": "codex", "phase": "DONE"}], [], now=NOW)
    agent = payload["providers"][0]["agents"][0]
    assert agent["note_id"] == ""


def test_read_missing_or_corrupt_payload_returns_empty(tmp_path):
    missing = read_model_status_payload(tmp_path / "nope.json")
    corrupt_path = tmp_path / "bad.json"
    corrupt_path.write_text("{not json", encoding="utf-8")

    assert missing["providers"] == []
    assert read_model_status_payload(corrupt_path)["total_live"] == 0
    assert empty_payload(NOW)["updated_at"] == "2026-08-09T12:00:00+00:00"


def test_payload_path_defaults_to_state_dir(tmp_path):
    assert payload_path(tmp_path) == tmp_path / PAYLOAD_FILENAME


def test_render_plain_lists_providers_and_agents():
    payload = build_model_status_payload(_status_rows(), _registry_rows(), now=NOW)

    text = render_plain(payload)

    assert "Claude: 1 running / 2 live" in text
    assert "Add model status bar" in text
    assert render_plain(empty_payload(NOW)) == "No agent terminals are running."


def test_render_plain_lists_only_harnesses_with_minute_activity():
    payload = build_model_status_payload(_status_rows(), _registry_rows(), now=NOW)
    payload["harness_rates"] = [
        {"kind": "claude", "label": "Claude", "tokens_per_second": 0, "tokens_per_minute": 10, "tokens_per_hour": 10},
        {"kind": "codex", "label": "Codex", "tokens_per_second": 0, "tokens_per_minute": 0, "tokens_per_hour": 50},
        {"kind": "grok", "label": "Grok", "tokens_per_second": None, "tokens_per_minute": None, "tokens_per_hour": None},
        {"kind": "qwen", "label": "Qwen", "tokens_per_second": 12, "tokens_per_minute": 80, "tokens_per_hour": 80},
    ]

    text = render_plain(payload)

    assert "Claude 0/s 10/min" in text
    assert "Qwen 12/s 80/min" in text
    assert "Grok" not in text.split("\n")[0]
    assert "Codex 0/s" not in text


def test_write_payload_is_atomic_and_stable(tmp_path):
    target = tmp_path / "nested" / PAYLOAD_FILENAME
    payload = build_model_status_payload(_status_rows(), _registry_rows(), now=NOW)

    write_model_status_payload(payload, path=target)
    first = target.read_text(encoding="utf-8")
    write_model_status_payload(payload, path=target)

    assert first == target.read_text(encoding="utf-8")


@pytest.mark.parametrize("kind", ["claude", "codex", "grok", "qwen", "openrouter"])
def test_known_providers_have_distinct_icons(kind):
    icons = {provider_meta(name)["icon"] for name in ("claude", "codex", "grok", "qwen", "openrouter")}

    assert provider_meta(kind)["icon"] in icons
    assert len(icons) == 5


def test_publisher_tick_writes_payload(tmp_path, monkeypatch):
    import agent_status_publisher as publisher

    state = {"agents": {}}
    monkeypatch.setattr(publisher, "build_agent_status_entries", lambda *a, **k: [])
    monkeypatch.setattr(publisher, "apply_outlines_from_entries", lambda *a, **k: None)

    publisher.publish_agent_status_tick(state, [], now=NOW, state_dir=tmp_path, apply_outlines=False)

    assert json.loads((tmp_path / PAYLOAD_FILENAME).read_text(encoding="utf-8"))["providers"] == []


def test_publisher_tick_survives_payload_failure(tmp_path, monkeypatch, caplog):
    import acc_model_status_bar
    import agent_status_publisher as publisher

    def boom(*_args, **_kwargs):
        raise RuntimeError("disk full")

    monkeypatch.setattr(acc_model_status_bar, "publish_model_status", boom)

    publisher.publish_model_status_bar([], [], now=NOW, state_dir=tmp_path)

    assert not (tmp_path / PAYLOAD_FILENAME).exists()


def _notes_document() -> dict[str, object]:
    return {
        "projects": [
            {
                "name": "ACC",
                "label": "ACC",
                "path": "/tmp/acc-projects/agent_command_center",
                "workspace": 5,
            },
            {
                "name": "PhraseAutomation",
                "label": "PHA",
                "path": "/tmp/acc-projects/phrase_automation",
                "workspace": 4,
            },
            {"name": "NoWorkspace", "path": "/tmp/acc-projects/other"},
        ]
    }


def _workspace_registry_rows(notes_file: Path) -> list[dict[str, object]]:
    return [
        {
            "id": "s1",
            "tmux_name": "acc-claude-1",
            "summary": "Add model status bar",
            "project_path": f"/tmp/acc-projects/.worktrees/agent_command_center-wt-feat-model-status-bar",
            "launch_env": {"PHRASE_AUTOMATION_NOTES_FILE": str(notes_file)},
        },
        {
            "id": "s3",
            "tmux_name": "acc-codex-1",
            "summary": "Notes menu",
            "project_path": "/tmp/acc-projects/phrase_automation",
            "launch_env": {"PHRASE_AUTOMATION_NOTES_FILE": str(notes_file)},
        },
    ]


def test_canonical_repo_path_maps_worktree_back_to_checkout():
    from acc_model_status_bar import canonical_repo_path

    assert (
        canonical_repo_path("/home/mk/projects/.worktrees/agent_command_center-wt-feat-x")
        == "/home/mk/projects/agent_command_center"
    )
    assert canonical_repo_path("/home/mk/projects/phrase_automation") == "/home/mk/projects/phrase_automation"
    assert canonical_repo_path("") == ""


def test_resolve_workspace_matches_ancestors_and_worktrees():
    from acc_model_status_bar import resolve_workspace

    mapping = {"/tmp/acc-projects/agent_command_center": 5}
    assert resolve_workspace("/tmp/acc-projects/agent_command_center/scripts", mapping) == 5
    assert resolve_workspace("/tmp/acc-projects/.worktrees/agent_command_center-wt-a", mapping) == 5
    assert resolve_workspace("/tmp/acc-projects/unknown", mapping) is None


def test_payload_tags_agents_with_notes_project_metadata(tmp_path, monkeypatch):
    """Check the public task clock behavior.

    Parameters: tmp_path - isolated test directory; monkeypatch - dependency patch fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    from acc_model_status_bar import build_model_status_payload as build

    monkeypatch.delenv("PHRASE_AUTOMATION_NOTES_FILE", raising=False)
    notes_file = tmp_path / "notes.json"
    notes_file.write_text(json.dumps(_notes_document()), encoding="utf-8")

    payload = build(_status_rows(), _workspace_registry_rows(notes_file), now=NOW)
    by_tmux = {
        agent["tmux_name"]: agent
        for provider in payload["providers"]
        for agent in provider["agents"]
    }
    assert by_tmux["acc-claude-1"]["workspace"] == 5
    assert by_tmux["acc-claude-1"]["project_tag"] == "ACC"
    assert by_tmux["acc-codex-1"]["workspace"] == 4
    assert by_tmux["acc-codex-1"]["project_tag"] == "PHA"
    # Agents without a registry entry stay untagged rather than guessing.
    assert by_tmux["acc-claude-2"]["workspace"] == 0
    assert by_tmux["acc-claude-2"]["project_tag"] == ""
    plain = render_plain(payload)
    assert "ACC --:--" in plain
    assert "PHA DONE" in plain
    assert "W5 " not in plain
    print(None)


def test_workspace_map_is_cached_until_the_notes_file_changes(tmp_path, monkeypatch):
    import acc_model_status_bar as mod

    monkeypatch.delenv("PHRASE_AUTOMATION_NOTES_FILE", raising=False)
    notes_file = tmp_path / "notes.json"
    notes_file.write_text(json.dumps(_notes_document()), encoding="utf-8")
    rows = _workspace_registry_rows(notes_file)

    assert mod.workspace_map_for_registry(rows)["/tmp/acc-projects/phrase_automation"] == 4
    reads: list[str] = []
    original = Path.read_text

    def _counting_read_text(self, *args, **kwargs):
        reads.append(str(self))
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", _counting_read_text)
    mod.workspace_map_for_registry(rows)
    assert reads == []


def test_workspace_map_survives_a_missing_or_broken_notes_file(tmp_path, monkeypatch):
    import acc_model_status_bar as mod

    monkeypatch.delenv("PHRASE_AUTOMATION_NOTES_FILE", raising=False)
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    assert mod.workspace_map_for_registry([{"launch_env": {"PHRASE_AUTOMATION_NOTES_FILE": str(broken)}}]) == {}
    missing = tmp_path / "missing.json"
    assert mod.workspace_map_for_registry([{"launch_env": {"PHRASE_AUTOMATION_NOTES_FILE": str(missing)}}]) == {}


def test_live_row_publishes_run_started_at_and_plain_clock():
    """A live run publishes ACC's start instant and renders the compact clock."""
    started = NOW - timedelta(minutes=12, seconds=34)
    rows = [
        {
            "key": "1",
            "kind": "claude",
            "phase": "RUNNING",
            "tmux_name": "acc-claude-1",
            "run_started_at": started.isoformat(),
            "run_active": True,
        }
    ]
    registry = [
        {
            "id": "s1",
            "tmux_name": "acc-claude-1",
            "summary": "Add model status bar",
            "project_name": "agent_command_center",
        }
    ]

    payload = build_model_status_payload(rows, registry, now=NOW)
    agent = payload["providers"][0]["agents"][0]

    assert agent["run_started_at"] == started.isoformat()
    assert agent["run_active"] is True
    expected = format_run_timer(12 * 60 + 34)
    assert expected == "12:34"
    assert format_agent_phase_label(agent, now=NOW) == expected
    assert "RUNNING" not in format_agent_phase_label(agent, now=NOW)
    plain = render_plain(payload, now=NOW)
    assert expected in plain
    assert "RUNNING" not in plain.split("\n", 1)[-1]


def test_model_row_carries_goal_state_for_panel_timer():
    """The panel receives ACC's goal flag without re-reading a goal store."""
    row = {"key": "goal", "kind": "codex", "phase": "RUNNING",
           "tmux_name": "acc-codex-goal", "run_active": True,
           "run_started_at": NOW.isoformat(), "goal_active": True}
    registry = [{"id": "goal", "kind": "codex", "tmux_name": "acc-codex-goal"}]
    agent = build_model_status_payload([row], registry, now=NOW)["providers"][0]["agents"][0]
    assert agent["goal_active"] is True


def test_idle_row_plain_render_keeps_phase_word():
    """DONE/idle rows keep their phase word and never grow a ticking clock."""
    rows = [
        {
            "key": "3",
            "kind": "codex",
            "phase": "DONE",
            "tmux_name": "acc-codex-1",
            "run_started_at": (NOW - timedelta(minutes=12, seconds=34)).isoformat(),
            "run_active": False,
        }
    ]
    registry = [
        {
            "id": "s3",
            "tmux_name": "acc-codex-1",
            "summary": "Idle session",
            "project_name": "phrase_automation",
        }
    ]

    payload = build_model_status_payload(rows, registry, now=NOW)
    agent = payload["providers"][0]["agents"][0]
    assert agent["run_active"] is False
    assert format_agent_phase_label(agent, now=NOW) == "DONE"
    plain = render_plain(payload, now=NOW)
    assert "DONE" in plain
    assert "12:34" not in plain
    assert "RUNNING" not in plain.split("\n", 1)[-1]


def test_publish_task_rename_pushes_title_and_category_immediately(tmp_path):
    """Update the owning payload row in place right after a rename.

    Parameters: tmp_path - isolated tracker state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    from acc_model_status_bar import publish_task_rename
    from agent_activity_age import TASK_COLORS

    registry = {"id": "renamed", "kind": "codex", "tmux_name": "acc-renamed",
                "project_path": str(tmp_path), "summary": "Old summary", "launch_env": {}}
    other = {"id": "other", "kind": "codex", "tmux_name": "acc-other",
             "project_path": str(tmp_path), "summary": "Other task", "launch_env": {}}
    rows = [{"kind": "codex", "phase": "DONE", "tmux_name": "acc-renamed"},
            {"kind": "codex", "phase": "DONE", "tmux_name": "acc-other"}]
    publish_model_status(rows, [registry, other], now=NOW, state_dir=tmp_path, harness_rates=[])
    target = payload_path(tmp_path)
    before = read_model_status_payload(target)
    agents = {a["session_id"]: a for p in before["providers"] for a in p["agents"]}
    assert "category" not in agents["renamed"]

    updated = {**registry, "summary": "largest bugfix ever"}
    assert publish_task_rename(updated, category="bugfix", state_dir=tmp_path)
    after = read_model_status_payload(target)
    agents = {a["session_id"]: a for p in after["providers"] for a in p["agents"]}
    assert agents["renamed"]["category"] == "bugfix"
    assert agents["renamed"]["category_color"] == TASK_COLORS["bugfix"]
    assert "largest bugfix ever" in agents["renamed"]["title"]
    assert "category" not in agents["other"]
    assert after["updated_at"] != before["updated_at"]

    # Unknown sessions and missing payloads are no-ops.
    assert not publish_task_rename({"id": "ghost", "tmux_name": "acc-ghost", "kind": "codex"},
                                   category="docs", state_dir=tmp_path)
    assert not publish_task_rename(updated, category="bugfix", state_dir=tmp_path / "empty")
    print(None)


@pytest.mark.parametrize(("request_offset", "expected_phase", "expected_running"), [
    (-3600, "DONE", 0),
    (1, "RUNNING", 1),
])
def test_vibe_idle_status_outlasts_an_older_workflow_request(
    tmp_path, request_offset, expected_phase, expected_running,
):
    """Keep an observed idle terminal idle unless a newer prompt arrived.

    Parameters: tmp_path - isolated tracker state; request_offset - seconds after
        the idle observation; expected_phase - taskbar phase; expected_running - provider count.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} request_offset={request_offset} expected_phase={expected_phase} expected_running={expected_running}")
    from acc_model_status_bar import publish_workflow_request
    from agent_workflow_status import record_workflow_request
    from test_workflow_progress import PHASES

    plan = tmp_path / "tmp" / "workflow" / "idle-vibe.md"
    owner = {"id": "idle-vibe", "tmux_name": "acc-vibe-idle", "kind": "vibe",
             "project_path": str(tmp_path), "launch_env": {"ACC_WORKFLOW_FILE": str(plan)}}
    idle = {"kind": "vibe", "tmux_name": owner["tmux_name"], "phase": "DONE",
            "phase_reason": "inactive-shell-timeout", "ready_completed_at": "",
            "active_turn": False, "run_active": False}
    target = payload_path(tmp_path)
    prior = build_model_status_payload([idle], [owner], now=NOW)
    write_model_status_payload(prior, path=target)

    assert record_workflow_request(plan, NOW.timestamp() + request_offset, new_plan=True)
    if request_offset < 0:
        plan.write_text(PHASES.replace("in_progress", "complete").replace("pending", "complete"))
    rebuilt = build_model_status_payload([idle], [owner], now=NOW)
    publish_workflow_request(owner, state_dir=tmp_path)
    refreshed = read_model_status_payload(target)
    write_model_status_payload(prior, path=target, registry_rows=[owner])
    rewritten = read_model_status_payload(target)

    for publication, payload in (
        ("build", rebuilt), ("direct refresh", refreshed), ("locked rewrite", rewritten),
    ):
        provider = payload["providers"][0]
        assert provider["agents"][0]["phase"] == expected_phase, publication
        assert provider["agents"][0]["ready_completed_at"] == "", publication
        assert provider["running"] == payload["total_running"] == expected_running, publication
        assert provider["live"] == 1, publication

    next_observation = NOW + timedelta(seconds=2)
    payload = build_model_status_payload([idle], [owner], now=next_observation)
    assert payload["providers"][0]["agents"][0]["phase"] == "DONE"
    assert payload["total_running"] == 0
    running = dict(idle, phase="RUNNING", phase_reason="in-flight-footer", run_active=True)
    payload = build_model_status_payload([running], [owner], now=next_observation)
    assert payload["providers"][0]["agents"][0]["phase"] == "RUNNING"
    assert payload["total_running"] == 1
    print(None)


def test_task_progress_uses_each_sessions_launch_plan(tmp_path):
    from test_workflow_progress import PHASES, MICRO
    plans = tmp_path / 'tmp/workflow'
    plans.mkdir(parents=True)
    first, second = plans / 'first.md', plans / 'second.md'
    first.write_text(PHASES + MICRO)
    second.write_text(PHASES + MICRO.replace('| complete | saved |', '| pending | later |'))
    rows = [{'key': s, 'kind': 'codex', 'phase': 'RUNNING', 'tmux_name': 'acc-' + s} for s in ('first', 'second')]
    registry = [{'id': s, 'tmux_name': 'acc-' + s, 'project_path': str(tmp_path), 'launch_env': {'ACC_WORKFLOW_FILE': str(plans / (s + '.md'))}} for s in ('first', 'second')]
    for _ in range(2):
        payload = build_model_status_payload(rows, registry, now=NOW)
        agents = payload['providers'][0]['agents']
        workflows = {agent['session_id']: agent['workflow'] for agent in agents}
        assert {k: workflows['first'][k] for k in ('label', 'completed', 'total', 'fraction')} == {'label': 'Write code 2 out of 4', 'completed': 4, 'total': 7, 'fraction': 4 / 7}
        assert len(workflows['first']['segments']) == 7
        assert workflows['second']['fraction'] == 3 / 7
    second.write_text(PHASES + MICRO)
    assert build_model_status_payload(rows, registry, now=NOW)['providers'][0]['agents'][1]['workflow']['fraction'] == 4 / 7


def test_progress_survives_quiet_done_estimate_then_disappears_on_confirmed_finish(tmp_path):
    from test_workflow_progress import PHASES, MICRO
    plans = tmp_path / 'tmp/workflow'
    plans.mkdir(parents=True)
    p = plans / 'first.md'
    p.write_text(PHASES + MICRO)
    row = {'key': 'first', 'kind': 'codex', 'phase': 'DONE', 'tmux_name': 'acc-first'}
    registry = [{'id': 'first', 'tmux_name': 'acc-first', 'project_path': str(tmp_path), 'launch_env': {'ACC_WORKFLOW_FILE': str(p)}}]
    def agent():
        return build_model_status_payload([row], registry, now=NOW)['providers'][0]['agents'][0]
    assert agent()['workflow']['fraction'] == 4 / 7
    row['ready_completed_at'] = NOW.isoformat()
    assert agent()['workflow'] is None
    assert agent()['ready_completed_at'] == NOW.isoformat()
    row['phase'] = 'RUNNING'
    row['ready_completed_at'] = ''
    assert agent()['workflow']['fraction'] == 4 / 7


@pytest.mark.parametrize('path', ['', 'relative.md', '/unrelated/first.md', 'other'])
def test_invalid_session_plan_path_uses_legacy_launch_project(tmp_path, path):
    from test_workflow_progress import PHASES
    legacy = tmp_path / 'tmp/workflow.md'
    legacy.parent.mkdir()
    legacy.write_text(PHASES)
    env_path = str(tmp_path / 'tmp/workflow/other.md') if path == 'other' else path
    row = {'kind': 'codex', 'phase': 'RUNNING', 'tmux_name': 'acc-first'}
    registry = [{'id': 'first', 'tmux_name': 'acc-first', 'project_path': str(tmp_path), 'launch_env': {'ACC_WORKFLOW_FILE': env_path}}]
    progress = build_model_status_payload([row], registry, now=NOW)['providers'][0]['agents'][0]['workflow']
    assert {k: progress[k] for k in ('label', 'completed', 'total', 'fraction')} == {'label': 'Write code', 'completed': 2, 'total': 4, 'fraction': 0.5}
    assert len(progress['segments']) == 4


def test_missing_plan_shows_awaiting_track_without_inventing_progress():
    """Keep a pending track while completion counts remain unknown.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    payload = build_model_status_payload(_status_rows(), _registry_rows(), now=NOW)
    for provider in payload['providers']:
        for agent in provider['agents']:
            assert agent['workflow']['label'] == 'Awaiting plan'
            assert agent['workflow']['available'] is False
            assert agent['workflow']['total'] == 0
    print(None)


def test_task_menu_segments_follow_measured_phase_actions(tmp_path):
    from test_workflow_progress import PHASES, MICRO
    from acc_model_status_bar import agent_workflow_payload
    p = tmp_path / 'tmp/workflow.md'
    p.parent.mkdir()
    p.write_text(PHASES + MICRO)
    result = agent_workflow_payload({'project_path': str(tmp_path)})
    assert result['segments'] == [
        {'phase': 'Plan', 'status': 'complete'},
        {'phase': 'Establish worktree', 'status': 'complete'},
        {'phase': 'Write code', 'status': 'complete'},
        {'phase': 'Write code', 'status': 'complete'},
        {'phase': 'Write code', 'status': 'in_progress'},
        {'phase': 'Write code', 'status': 'pending'},
        {'phase': 'Write documentation', 'status': 'pending'},
    ]
    p.write_text(PHASES.replace('| complete | isolated |', '| skipped | unused |'))
    assert agent_workflow_payload({'project_path': str(tmp_path)})['segments'] == [
        {'phase': 'Plan', 'status': 'complete'},
        {'phase': 'Establish worktree', 'status': 'skipped'},
        {'phase': 'Write code', 'status': 'in_progress'},
        {'phase': 'Write documentation', 'status': 'pending'},
    ]


def test_task_menu_count_matches_phase_caption_without_phase_name(tmp_path):
    from test_workflow_progress import PHASES, MICRO
    from acc_model_status_bar import agent_workflow_payload
    p = tmp_path / 'tmp/workflow.md'
    p.parent.mkdir()
    p.write_text(PHASES + MICRO)
    result = agent_workflow_payload({'project_path': str(tmp_path)})
    assert (result['phase_completed'], result['phase_total']) == (2, 4)
    # Legacy plans have no measured microsteps; count enabled phase rows.
    p.write_text(PHASES)
    result = agent_workflow_payload({'project_path': str(tmp_path)})
    assert (result['phase_completed'], result['phase_total']) == (2, 4)
    # A scoped worktree step retains the caption's actual 0/1 measurement.
    p.write_text(PHASES.replace('| complete | isolated |', '| in_progress | creating |')
        .replace('| in_progress | editing |', '| pending | later |') +
        '## Microsteps\n| 1 | Establish worktree | Create checkout | in_progress | starting |\n')
    result = agent_workflow_payload({'project_path': str(tmp_path)})
    assert (result['phase_completed'], result['phase_total']) == (0, 1)


def test_active_context_uses_exact_goal_or_latest_human_prompt(tmp_path):
    """Publish the selected thread's active goal or latest prompt only while running.

    Parameters: tmp_path - isolated account, transcript and goal database.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    import sqlite3
    home = tmp_path / "account"
    (home / "sessions").mkdir(parents=True)
    with sqlite3.connect(home / "goals_1.sqlite") as db:
        db.execute("CREATE TABLE thread_goals (thread_id TEXT, status TEXT, objective TEXT)")
        db.execute("INSERT INTO thread_goals VALUES (?, ?, ?)", ("thread-one", "active", "Build the first feature"))
        db.execute("INSERT INTO thread_goals VALUES (?, ?, ?)", ("unrelated", "active", "Wrong session"))
    records = [{"type": "event_msg", "payload": {"type": "user_message", "message": message}} for message in ("Original task", "Latest human instruction")]
    (home / "sessions" / "rollout-thread-one.jsonl").write_text("\n".join(json.dumps(record) for record in records))
    registry = [{"id": "s1", "kind": "codex", "tmux_name": "agent-one", "runtime_session_id": "thread-one", "launch_env": {"CODEX_HOME": str(home)}}]
    active = [{"key": "s1", "kind": "codex", "phase": "RUNNING", "tmux_name": "agent-one"}]
    result = build_model_status_payload(active, registry, now=NOW)["providers"][0]["agents"][0]
    assert result["session_context"] == {"kind": "goal", "text": "Build the first feature"}
    with sqlite3.connect(home / "goals_1.sqlite") as db:
        db.execute("UPDATE thread_goals SET status = 'complete' WHERE thread_id = 'thread-one'")
    result = build_model_status_payload(active, registry, now=NOW)["providers"][0]["agents"][0]
    assert result["session_context"] == {"kind": "prompt", "text": "Latest human instruction"}
    active[0]["phase"] = "DONE"
    result = build_model_status_payload(active, registry, now=NOW)["providers"][0]["agents"][0]
    assert not result.get("session_context")
    print(None)


def test_published_context_compacts_image_tags_and_paths(tmp_path):
    """Publish session context without raw image attachment paths.

    Parameters: tmp_path - isolated account, transcript and goal database.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    import sqlite3
    home = tmp_path / "account"
    (home / "sessions").mkdir(parents=True)
    records = [{"type": "event_msg", "payload": {"type": "user_message", "message": message}} for message in (
        "Original task",
        '1 should be included in our mt stack installation <image name="🖼 1" path="/tmp/codex-clipboard-Ex3n1.png"> </image>',
    )]
    (home / "sessions" / "rollout-thread-img.jsonl").write_text("\n".join(json.dumps(record) for record in records))
    registry = [{"id": "s1", "kind": "codex", "tmux_name": "agent-one", "runtime_session_id": "thread-img", "launch_env": {"CODEX_HOME": str(home)}}]
    active = [{"key": "s1", "kind": "codex", "phase": "RUNNING", "tmux_name": "agent-one"}]
    result = build_model_status_payload(active, registry, now=NOW)["providers"][0]["agents"][0]
    assert result["session_context"] == {"kind": "prompt", "text": "1 should be included in our mt stack installation 🖼 1"}
    assert "/tmp/" not in result["session_context"]["text"]
    with sqlite3.connect(home / "goals_1.sqlite") as db:
        db.execute("CREATE TABLE thread_goals (thread_id TEXT, status TEXT, objective TEXT)")
        db.execute("INSERT INTO thread_goals VALUES (?, ?, ?)", ("thread-img", "active", "investigate the image\n\nReferenced image files:\n- [Image #1]: /tmp/att/image.png"))
    result = build_model_status_payload(active, registry, now=NOW)["providers"][0]["agents"][0]
    assert result["session_context"]["kind"] == "goal"
    assert result["session_context"]["text"] == "investigate the image Referenced image files: - 🖼 1"
    assert "/tmp/" not in result["session_context"]["text"]
    print(None)


def test_active_goal_uses_default_codex_home_when_not_overridden(tmp_path, monkeypatch):
    """Find an active goal in the default Codex account without an environment override.

    Parameters: tmp_path - isolated user home; monkeypatch - temporary HOME override.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    import sqlite3
    monkeypatch.setenv("HOME", str(tmp_path))
    home = tmp_path / ".codex"
    home.mkdir()
    with sqlite3.connect(home / "goals_1.sqlite") as db:
        db.execute("CREATE TABLE thread_goals (thread_id TEXT, status TEXT, objective TEXT)")
        db.execute("INSERT INTO thread_goals VALUES (?, ?, ?)", ("default-thread", "active", "Goal in default account"))
    rows = [{"key": "one", "kind": "codex", "phase": "RUNNING", "tmux_name": "agent-one"}]
    registry = [{"id": "one", "kind": "codex", "tmux_name": "agent-one", "runtime_session_id": "default-thread"}]
    result = build_model_status_payload(rows, registry, now=NOW)["providers"][0]["agents"][0]
    assert result["session_context"] == {"kind": "goal", "text": "Goal in default account"}
    print(None)


def test_plain_prompt_replaces_completed_goal_in_published_context(tmp_path, monkeypatch):
    """Publish a plain native follow-up even with a warm cache and old goal flag.

    Parameters: tmp_path - isolated account and taskbar output; monkeypatch - fixed cache clock.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    import sqlite3

    import acc_model_status_bar
    from acc_model_status_bar import publish_workflow_request
    from agent_workflow_status import restart_registered_workflow

    monkeypatch.setattr("acc_model_status_bar.time.monotonic", lambda: 100)
    home = tmp_path / "account"
    (home / "sessions").mkdir(parents=True)
    plan = tmp_path / "tmp/workflow/goal-followup.md"
    transcript = home / "sessions/rollout-goal-followup.jsonl"
    database = home / "goals_1.sqlite"
    registry = {"id": "goal-followup", "kind": "codex", "tmux_name": "acc-goal-followup",
                "project_path": str(tmp_path), "runtime_session_id": "goal-followup",
                "copy_prompt": "/goal Ship the feature",
                "launch_env": {"CODEX_HOME": str(home), "ACC_WORKFLOW_FILE": str(plan)}}
    row = {"kind": "codex", "phase": "RUNNING", "tmux_name": "acc-goal-followup", "goal_active": True}
    target = tmp_path / PAYLOAD_FILENAME
    with sqlite3.connect(database) as db:
        db.execute("CREATE TABLE thread_goals (thread_id TEXT, status TEXT, objective TEXT)")
        db.execute("INSERT INTO thread_goals VALUES ('goal-followup', 'active', 'Ship the feature')")
    payload = publish_model_status([row], [registry], now=NOW, state_dir=tmp_path, harness_rates=[])
    assert payload["providers"][0]["agents"][0]["session_context"] == {
        "kind": "goal", "text": "Ship the feature",
    }

    with sqlite3.connect(database) as db:
        db.execute("UPDATE thread_goals SET status = 'complete'")
    payload = publish_model_status([row], [registry], now=NOW, state_dir=tmp_path, harness_rates=[])
    previous_context = payload["providers"][0]["agents"][0]["session_context"]
    stale_cache = acc_model_status_bar._CONTEXT_PROMPT_CACHE.copy()

    records = [
        {"type": "event_msg", "payload": {"type": "task_complete", "turn_id": "old-goal"}},
        {"type": "event_msg", "payload": {"type": "task_started", "turn_id": "plain"}},
        {"type": "response_item", "payload": {
            "type": "message", "role": "user", "content": [{"type": "input_text", "text": "<codex_internal_context>goal</codex_internal_context>"}],
            "internal_chat_message_metadata_passthrough": {"content_item_kinds": ["goal.internal_context"]},
        }},
        {"type": "response_item", "payload": {
            "type": "message", "role": "user", "content": [{"type": "input_text", "text": "Check the shipped changes"}],
            "internal_chat_message_metadata_passthrough": {"content_item_kinds": ["user.text"]},
        }},
    ]
    transcript.write_text("".join(json.dumps(record) + "\n" for record in records))
    assert restart_registered_workflow(registry, NOW.timestamp(), tmp_path, turn_id="plain")
    expected = {"kind": "prompt", "text": "Check the shipped changes"}
    agent = read_model_status_payload(target)["providers"][0]["agents"][0]
    assert agent["session_context"] == expected
    assert agent["goal_active"] is False
    assert previous_context is None
    assert not publish_workflow_request(registry, state_dir=tmp_path)

    # The periodic publisher may have its own cache when a prompt hook writes the update.
    monkeypatch.setattr(acc_model_status_bar, "_CONTEXT_PROMPT_CACHE", stale_cache)
    payload = publish_model_status([row], [registry], now=NOW, state_dir=tmp_path, harness_rates=[])
    assert payload["providers"][0]["agents"][0]["session_context"] == expected
    print(None)


def test_vibe_goal_mode_prompt_is_presented_as_an_active_goal():
    """A vibe launch in goal mode reports an active goal, not a plain prompt.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    import acc_model_status_bar
    registry_entry = {
        "id": "vibe-goal", "kind": "vibe", "tmux_name": "acc-vibe-goal",
        "runtime_session_id": "vibe-goal", "copy_prompt": "Goal: fix tests",
        "launch_env": {},
    }
    result = acc_model_status_bar._session_context_presentation(registry_entry, False)
    assert result == {"goal_active": True,
                      "session_context": {"kind": "goal", "text": "fix tests"}}
    plain = dict(registry_entry, copy_prompt="fix tests")
    result = acc_model_status_bar._session_context_presentation(plain, False)
    assert result == {"goal_active": False,
                      "session_context": {"kind": "prompt", "text": "fix tests"}}
    print(None)


def test_vibe_native_attachments_render_on_the_afk_card(tmp_path, monkeypatch):
    """Render the current Vibe turn and its native attachments on the AFK card.

    Parameters: tmp_path - isolated tracker and Vibe state; monkeypatch - desktop graphics override.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    from unittest.mock import MagicMock
    import acc_afk_indicator

    monkeypatch.setattr(acc_afk_indicator, "tk", MagicMock())

    name = "acc-vibe-native-images"
    home = tmp_path / "vibe"
    journal = home / "logs/session/unified/native/journal/0000000000000001.jsonl"
    journal.parent.mkdir(parents=True)
    row = {"tmux_name": name, "kind": "vibe", "phase": "RUNNING", "active_turn": True}
    registry = {"id": "session", "tmux_name": name, "kind": "vibe", "runtime_session_id": "native",
                "copy_prompt": "Goal: check this screenshot", "launch_env": {"VIBE_HOME": str(home)}}
    attachment = {"type": "resource", "resource": {
        "uri": "file:///tmp/private-screenshot.png", "mimeType": "image/png", "blob": "aW1hZ2U="}}
    other_resource = {"type": "resource", "resource": {"uri": "file:///tmp/notes", "mimeType": "text/plain"}}
    enriched = ("Goal: check this screenshot\n\n"
                "The user-provided image attachments below are part of this task. Before solving it, "
                "inspect every path below with your image or file-reading tool:\n- @/tmp/private-screenshot.png")
    cases = (
        ([{"type": "text", "text": enriched}, attachment, other_resource], "goal", "🖼 1 check this screenshot"),
        ([attachment, {"type": "image", "mimeType": "image/jpeg", "data": "aW1hZ2U="}], "prompt", "🖼 1,2"),
        ([{"type": "text", "text": "next prompt"}], "prompt", "next prompt"),
    )
    for content, kind, expected in cases:
        command = {"type": "user_message", "content": content}
        event = {"type": "core_input", "payload": {"input": {"command": command}}}
        with journal.open("a", encoding="utf-8") as file:
            file.write(json.dumps(event) + "\n")
        build = publish_model_status([row], [registry], now=NOW, state_dir=tmp_path, harness_rates=[])
        bar = read_model_status_payload(tmp_path / PAYLOAD_FILENAME)
        assert build["providers"] == bar["providers"]
        card = acc_afk_indicator.workspace_snapshot({"entries": [row]}, bar, {})["entries"][0]
        assert card["session_context"] == {"kind": kind, "text": expected}
        assert card["goal_active"] is (kind == "goal")
        canvas = MagicMock()
        canvas.winfo_width.return_value = 2400
        canvas.winfo_height.return_value = 1200
        acc_afk_indicator.draw_dashboard(canvas, {"entries": [card]})
        assert any(call.kwargs.get("text") == expected for call in canvas.create_text.call_args_list)
    print(None)


def test_payload_lists_vibe_session_worktrees_from_transcript(tmp_path, monkeypatch):
    """Vibe rows resolve linked worktrees from the Vibe journal/chunks.

    Parameters: tmp_path - isolated repo and Vibe home; monkeypatch - env patcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    from test_session_worktree import _repo_with_worktree, _write_vibe_transcripts

    repo, worktree = _repo_with_worktree(tmp_path)
    vibe_home = tmp_path / "vibe"
    session_id = "vibe-payload-1"
    _write_vibe_transcripts(vibe_home, session_id, worktree, repo)
    monkeypatch.setenv("VIBE_HOME", str(vibe_home))
    rows = [
        {
            "key": "vibe-1",
            "kind": "vibe",
            "phase": "RUNNING",
            "tmux_name": "acc-vibe-1",
            "active_turn": True,
        }
    ]
    registry = [
        {
            "id": "s-vibe-1",
            "tmux_name": "acc-vibe-1",
            "kind": "vibe",
            "summary": "Write random code",
            "project_name": "installation_scripts",
            "project_path": str(repo),
            "runtime_session_id": session_id,
            "launch_env": {"CODEX_HOME": str(vibe_home)},
        }
    ]
    payload = build_model_status_payload(rows, registry, now=NOW)
    agent = payload["providers"][0]["agents"][0]
    assert agent["worktree_count"] == 1
    assert str(worktree.resolve()) in agent["worktrees"]
    print(None)


def test_payload_lists_antigravity_session_worktrees_from_transcript(tmp_path, monkeypatch):
    """Antigravity rows resolve linked worktrees from Antigravity transcript tool calls.

    Parameters: tmp_path - isolated repo and Antigravity home; monkeypatch - env patcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    from test_session_worktree import _repo_with_worktree, _write_antigravity_transcript

    repo, worktree = _repo_with_worktree(tmp_path)
    ag_home = tmp_path / "antigravity-cli"
    session_id = "ag-payload-1"
    _write_antigravity_transcript(ag_home, session_id, worktree, repo)
    monkeypatch.setenv("ANTIGRAVITY_HOME", str(ag_home))
    rows = [
        {
            "key": "antigravity-1",
            "kind": "antigravity",
            "phase": "RUNNING",
            "tmux_name": "acc-antigravity-1",
            "active_turn": True,
        }
    ]
    registry = [
        {
            "id": "s-ag-1",
            "tmux_name": "acc-antigravity-1",
            "kind": "antigravity",
            "summary": "Fix CLI window",
            "project_name": "linux_agent_command_center",
            "project_path": str(repo),
            "runtime_session_id": session_id,
            "launch_env": {},
        }
    ]
    payload = build_model_status_payload(rows, registry, now=NOW)
    antigravity = next(p for p in payload["providers"] if p["kind"] == "antigravity")
    agent = antigravity["agents"][0]
    assert agent["worktree_count"] == 1
    assert str(worktree.resolve()) in agent["worktrees"]
    print(None)


def test_antigravity_row_displays_transcript_worktree_and_branch(tmp_path, monkeypatch):
    """An Antigravity row without a pane probe shows the linked worktree branch, not the launch branch.

    Parameters: tmp_path - isolated repo and Antigravity home; monkeypatch - env patcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    from test_session_worktree import _repo_with_worktree, _write_antigravity_transcript

    repo, worktree = _repo_with_worktree(tmp_path)
    ag_home = tmp_path / "antigravity-cli"
    session_id = "ag-display-1"
    _write_antigravity_transcript(ag_home, session_id, worktree, repo)
    monkeypatch.setenv("ANTIGRAVITY_HOME", str(ag_home))
    rows = [
        {
            "key": "antigravity-1",
            "kind": "antigravity",
            "phase": "RUNNING",
            "tmux_name": "acc-antigravity-1",
            "active_turn": True,
        }
    ]
    registry = [
        {
            "id": "s-ag-1",
            "tmux_name": "acc-antigravity-1",
            "kind": "antigravity",
            "summary": "Fix missing worktree display",
            "project_name": "installation_scripts",
            "project_path": str(repo),
            "runtime_session_id": session_id,
            "launch_env": {},
        }
    ]
    payload = build_model_status_payload(rows, registry, now=NOW)
    agent = payload["providers"][0]["agents"][0]
    assert agent["worktree"] == str(worktree.resolve())
    assert agent["branch"] == "actual_worktree"
    assert agent["branch"] != git_branch(str(repo))
    print(None)


def test_codex_row_displays_transcript_worktree_branch_without_probe(tmp_path):
    """A Codex row without a pane probe shows the rollout-resolved worktree branch.

    Parameters: tmp_path - isolated repo and Codex home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    from test_session_worktree import _repo_with_worktree, _write_codex_workdir_rollout

    repo, worktree = _repo_with_worktree(tmp_path)
    codex_home = tmp_path / "codex"
    _write_codex_workdir_rollout(codex_home, "cx-display-1", worktree)
    rows = [
        {
            "key": "1",
            "kind": "codex",
            "phase": "RUNNING",
            "tmux_name": "acc-codex-1",
            "active_turn": True,
        }
    ]
    registry = [
        {
            "id": "s1",
            "tmux_name": "acc-codex-1",
            "kind": "codex",
            "summary": "Edit one repo",
            "project_name": "installation_scripts",
            "project_path": str(repo),
            "runtime_session_id": "cx-display-1",
            "launch_env": {"CODEX_HOME": str(codex_home)},
        }
    ]
    payload = build_model_status_payload(rows, registry, now=NOW)
    agent = payload["providers"][0]["agents"][0]
    assert agent["worktree"] == str(worktree.resolve())
    assert agent["branch"] == "actual_worktree"
    print(None)


def test_display_worktree_prefers_live_linked_pane_over_transcript(tmp_path):
    """A pane cwd inside a linked worktree outranks the transcript-resolved worktree.

    Parameters: tmp_path - isolated repo and Codex home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    from test_session_worktree import _add_worktree, _repo_with_worktree, _write_codex_workdir_rollout

    repo, first = _repo_with_worktree(tmp_path)
    second = _add_worktree(repo, "second_task")
    codex_home = tmp_path / "codex"
    _write_codex_workdir_rollout(codex_home, "cx-probe-1", first, second)
    rows = [
        {
            "key": "1",
            "kind": "codex",
            "phase": "RUNNING",
            "tmux_name": "acc-codex-1",
            "active_turn": True,
        }
    ]
    registry = [
        {
            "id": "s1",
            "tmux_name": "acc-codex-1",
            "kind": "codex",
            "summary": "Edit two worktrees",
            "project_name": "installation_scripts",
            "project_path": str(repo),
            "runtime_session_id": "cx-probe-1",
            "launch_env": {"CODEX_HOME": str(codex_home)},
        }
    ]
    payload = build_model_status_payload(
        rows, registry, now=NOW, worktree_for=lambda name: str(first)
    )
    agent = payload["providers"][0]["agents"][0]
    assert agent["worktree"] == str(first)
    assert agent["branch"] == "actual_worktree"
    print(None)


def test_display_worktree_main_pane_does_not_mask_transcript(tmp_path, monkeypatch):
    """A pane still on the main checkout must not hide the transcript worktree.

    Parameters: tmp_path - isolated repo and Antigravity home; monkeypatch - env patcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    from test_session_worktree import _repo_with_worktree, _write_antigravity_transcript

    repo, worktree = _repo_with_worktree(tmp_path)
    ag_home = tmp_path / "antigravity-cli"
    session_id = "ag-main-pane-1"
    _write_antigravity_transcript(ag_home, session_id, worktree, repo)
    monkeypatch.setenv("ANTIGRAVITY_HOME", str(ag_home))
    rows = [
        {
            "key": "antigravity-1",
            "kind": "antigravity",
            "phase": "RUNNING",
            "tmux_name": "acc-antigravity-1",
            "active_turn": True,
        }
    ]
    registry = [
        {
            "id": "s-ag-1",
            "tmux_name": "acc-antigravity-1",
            "kind": "antigravity",
            "summary": "Fix missing worktree display",
            "project_name": "installation_scripts",
            "project_path": str(repo),
            "runtime_session_id": session_id,
            "launch_env": {},
        }
    ]
    payload = build_model_status_payload(
        rows, registry, now=NOW, worktree_for=lambda name: str(repo)
    )
    agent = payload["providers"][0]["agents"][0]
    assert agent["worktree"] == str(worktree.resolve())
    assert agent["branch"] == "actual_worktree"
    print(None)


def test_display_worktree_falls_back_to_project_path_without_runtime_id():
    """A session without a native runtime id keeps the launch checkout as worktree.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    rows = [{"key": "1", "kind": "codex", "phase": "RUNNING", "tmux_name": "acc-codex-9"}]
    registry = [
        {
            "id": "s9",
            "tmux_name": "acc-codex-9",
            "kind": "codex",
            "summary": "No runtime id",
            "project_name": "agent_command_center",
            "project_path": "/tmp/acc-projects/agent_command_center",
            "launch_env": {},
        }
    ]
    payload = build_model_status_payload(rows, registry, now=NOW)
    agent = payload["providers"][0]["agents"][0]
    assert agent["worktree"] == "/tmp/acc-projects/agent_command_center"
    assert agent["branch"] == ""
    print(None)


@pytest.mark.parametrize("model", ["GPT 6 point 2 Sol", "GPT 6.2 Sol", "gpt-6.2-sol"])
def test_dock_payload_uses_dotted_model_version(model):
    """Render a model name with its visual version in the dock menu.

    Parameters: model - saved speech label, dotted label, or model ID.
    Returns: None.
    """
    print(f"model={model}")
    registry = _registry_rows()
    registry[-1]["launch_env"] = {"CODEX_AGENT_MODEL_NAME": model}
    payload = build_model_status_payload(_status_rows(), registry, now=NOW)
    codex = next(provider for provider in payload["providers"] if provider["kind"] == "codex")
    assert codex["agents"][0]["model"] == "GPT-6.2 Sol"
    print(None)


def test_vibe_agent_rows_publish_the_session_model(tmp_path):
    """Vibe instances publish their model like codex instances do.

    Parameters: tmp_path - isolated Vibe home fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    home = tmp_path / "vibe"
    root = home / "logs" / "session" / "unified" / "vibe-1"
    root.mkdir(parents=True)
    (root / "meta.json").write_text(
        json.dumps({"session_id": "vibe-1", "config": {"active_model": "mistral-large-4-0"}}),
        encoding="utf-8",
    )
    rows = [
        {"key": "9", "kind": "vibe", "phase": "RUNNING", "tmux_name": "acc-vibe-1", "active_turn": True},
        {"key": "10", "kind": "vibe", "phase": "DONE", "tmux_name": "acc-vibe-2"},
    ]
    registry = [
        {"id": "v1", "tmux_name": "acc-vibe-1", "kind": "vibe", "project_name": "agent_command_center",
         "project_path": "/tmp/does-not-exist", "runtime_session_id": "vibe-1",
         "launch_env": {"VIBE_HOME": str(home)}},
        {"id": "v2", "tmux_name": "acc-vibe-2", "kind": "vibe", "project_name": "notes",
         "project_path": "/tmp/does-not-exist",
         "launch_env": {"VIBE_ACTIVE_MODEL": "zai-glm-5-3-flash"}},
    ]
    payload = build_model_status_payload(rows, registry, now=NOW)
    vibe_provider = next(p for p in payload["providers"] if p["kind"] == "vibe")
    models = {agent["tmux_name"]: agent["model"] for agent in vibe_provider["agents"]}
    assert models["acc-vibe-1"] == "Mistral Large 4"
    assert models["acc-vibe-2"] == "GLM-5.3 Flash"
    print(models)
    print(None)


def test_vibe_bar_row_publishes_session_reasoning_effort(tmp_path):
    """A vibe status row without a snapshot effort still shows the session's thinking level.

    Parameters: tmp_path - isolated tracker state with a fake Vibe home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    home = tmp_path / "vibe"
    journal = home / "logs" / "session" / "unified" / "vibe-bar" / "journal"
    journal.mkdir(parents=True)
    (journal / "0000000000000001.jsonl").write_text(
        json.dumps({"type": "projection_delta", "payload": {"session_api": {"agent_config": {"completion": {"model": "mistral-large-4-0", "reasoning_effort": "high"}}}}}) + "\n",
        encoding="utf-8",
    )
    owner = {
        "id": "vibe-bar",
        "kind": "vibe",
        "tmux_name": "acc-vibe-bar",
        "summary": "Agent count merge",
        "project_name": "agent_command_center",
        "runtime_session_id": "vibe-bar",
        "launch_env": {"VIBE_HOME": str(home)},
    }
    row = {
        "key": "vibe-bar",
        "kind": "vibe",
        "phase": "RUNNING",
        "tmux_name": "acc-vibe-bar",
        "active_turn": True,
        "run_active": True,
        "run_started_at": NOW.isoformat(),
    }
    payload = build_model_status_payload([row], [owner], now=NOW)
    agent = payload["providers"][0]["agents"][0]
    assert agent["model"] == "Mistral Large 4"
    assert agent["reasoning_effort"] == "high"
    print(None)


def test_vibe_bar_row_keeps_snapshot_effort_over_session(tmp_path):
    """A snapshot-published vibe effort is not overwritten by the transcript fallback.

    Parameters: tmp_path - isolated tracker state with a fake Vibe home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    home = tmp_path / "vibe"
    journal = home / "logs" / "session" / "unified" / "vibe-snap" / "journal"
    journal.mkdir(parents=True)
    (journal / "0000000000000001.jsonl").write_text(
        json.dumps({"type": "projection_delta", "payload": {"session_api": {"agent_config": {"completion": {"reasoning_effort": "high"}}}}}) + "\n",
        encoding="utf-8",
    )
    owner = {
        "id": "vibe-snap",
        "kind": "vibe",
        "tmux_name": "acc-vibe-snap",
        "runtime_session_id": "vibe-snap",
        "launch_env": {"VIBE_HOME": str(home)},
    }
    row = {
        "key": "vibe-snap",
        "kind": "vibe",
        "phase": "RUNNING",
        "tmux_name": "acc-vibe-snap",
        "active_turn": True,
        "reasoning_effort": "max",
    }
    payload = build_model_status_payload([row], [owner], now=NOW)
    agent = payload["providers"][0]["agents"][0]
    assert agent["reasoning_effort"] == "max"
    print(None)
