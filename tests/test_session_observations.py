"""Public session update checks for monitored panes."""

import json

import tracker_sessions as sessions


def test_effort_respects_pane_provider_and_timestamp(tmp_path):
    """Retain the latest valid sample for the matching pane.
    Parameters: tmp_path - isolated tracker root.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    for kind in ("codex", "api", "claude"):
        sessions.record_session(kind=kind, project_path="/repo", project_name="repo",
                                summary="sample", tmux_name="pane", session_id=kind, root=tmp_path)
    for pane, effort, timestamp in [
        ("pane", "high", 9), ("pane", "low", 8), ("other", "low", 10), ("pane", "bad", 11)
    ]:
        sessions.save_observed_reasoning_efforts(
            {(kind, pane): effort for kind in ("codex", "api", "claude")}, tmp_path, timestamp
        )
    for kind in ("codex", "api"):
        row = sessions.get_session(kind, tmp_path)
        assert row["observed_reasoning_effort"] == "high", kind
        assert row["observed_reasoning_effort_at"] == 9, kind
    assert "observed_reasoning_effort" not in sessions.get_session("claude", tmp_path)
    print(None)


def test_opencode_model_preserves_settings_and_override(tmp_path):
    """Keep prior role settings and use the explicit variant when supplied.
    Parameters: tmp_path - isolated tracker root.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    config = {"model": "provider/old#high", "agents": {"plan": {"color": "blue"}}}
    sessions.record_session(kind="opencode", project_path="/repo", project_name="repo",
                            summary="sample", tmux_name="pane", session_id="oc", root=tmp_path,
                            launch_command=["opencode", "--auto"],
                            launch_env={"OPENCODE_CONFIG_CONTENT": json.dumps(config)})
    for model, expected in [("p/new", "p/new#high"), ("p/new#low", "p/new#low")]:
        row = sessions.record_observed_model("pane", model, tmp_path)
        env = row["launch_env"]
        assert env["OPENCODE_MODEL"] == model
        assert json.loads(env["OPENCODE_CONFIG_CONTENT"]) == {
            "model": expected,
            "agents": {"plan": {"model": expected, "color": "blue"}, "build": {"model": expected}},
        }
    print(None)
