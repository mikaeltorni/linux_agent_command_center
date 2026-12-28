"""Public question updates during a concurrent lifecycle scan."""
from acc_model_status_bar import publish_question_updates, read_model_status_payload, write_model_status_payload


def test_newer_question_survives_scan(tmp_path):
    """Preserve picker state and provider counts until the answer arrives.
    Parameters: tmp_path - isolated publication directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    target = tmp_path / "status.json"
    row = {"phase": "RUNNING", "session_id": "one", "tmux_name": "pane"}
    scan = {"providers": [{"agents": [row], "running": 1}], "total_running": 1,
            "lifecycle_observed_at": "2026-01-01T10:00:00Z"}
    write_model_status_payload(scan, path=target)
    publish_question_updates(target, {("one", "pane"): (True, "2026-01-01T10:00:01Z")})
    write_model_status_payload(scan, path=target, registry_rows=[])
    for expected in [0, 1]:
        result = read_model_status_payload(target)
        provider = result["providers"][0]
        assert result["total_running"] == provider["running"] == expected
        assert provider["agents"][0]["phase"] == ("RUNNING" if expected else "ATTN")
        if not expected:
            publish_question_updates(target, {("one", "pane"): (False, "2026-01-01T10:00:02Z")})
    print(None)
