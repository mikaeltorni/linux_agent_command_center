"""Public title, per-session status, panel and Kitty color checks."""
import json
from test_agent_tracker_runtime import load_tracker_module


def test_task_colors_follow_session_titles(tmp_path, monkeypatch):
    """Keep simultaneous sessions distinct even when titles match.
    Parameters: tmp_path - isolated tracker state; monkeypatch - local title provider.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    tracker = load_tracker_module()
    from agent_status_publisher import build_agent_status_entries
    from acc_model_status_bar import build_model_status_payload
    from agent_activity_age import activity_ages_for_entries, RUN_TIMER_RGB
    from kitty_outline import build_frame_age_line

    monkeypatch.setattr(tracker, "STATE_DIR", tmp_path)
    helper = tmp_path / "kitty-terminal-description"
    monkeypatch.setattr(tracker, "kitty_description_executable", lambda: str(helper))
    rows = []
    colors = {"feature": "4ade80", "bugfix": "f87171", "docs": "60a5fa",
              "query": "22d3ee", "config": "fbbf24", "refactor": "c084fc",
              "test": "f472b6", "prompt": "2dd4bf", "other": "cbd5e1",
              "performance": "38bdf8", "unknown": ""}
    for kind in colors:
        response = json.dumps(dict(status="ok", label="Same label", category=kind))
        helper.write_text(f"#!/bin/sh\necho '{response}'\n")
        helper.chmod(0o700)
        key = f"acc-{kind}"
        title = tracker.summarized_prompt_title("First task", str(tmp_path), feature_key=key)
        assert title.startswith("Same label"), title
        helper.unlink()
        assert tracker.summarized_prompt_title("Later", str(tmp_path), feature_key=key) == title
        rows.append(dict(id=key, kind="codex", project_path=str(tmp_path), tmux_name=key,
                         launch_env={"CODEX_AGENT_FEATURE_KEY": key}, summary="Same label"))
    entries = build_agent_status_entries({}, rows, state_dir=tmp_path, capture_pane=lambda _: "",
                                         tmux_has_session=lambda _: True, tmux_session_starts=lambda: {})
    panel = build_model_status_payload(entries, rows)
    agents = {a["tmux_name"]: a for p in panel["providers"] for a in p["agents"]}
    snapshots = [entry.as_dict() for entry in entries]
    ages = activity_ages_for_entries(snapshots)
    for kind, color in colors.items():
        key = f"acc-{kind}"
        assert agents[key].get("category", "") == (kind if color else ""), kind
        assert agents[key].get("category_color", "") == color, kind
        channels = " ".join(map(str, bytes.fromhex(color or "7d828c")))
        assert build_frame_age_line(key, ages[key]).startswith(f"AGE {key} {channels} "), kind
    active = dict(snapshots[0], run_active=True, run_started_at="2026-01-01T00:00:00Z")
    assert activity_ages_for_entries([active])[active["tmux_name"]].rgb == RUN_TIMER_RGB
    print(None)
