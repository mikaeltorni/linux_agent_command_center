"""Direct public checks for independent AFK snapshot formatting helpers."""

import acc_afk_snapshot as snapshot


def test_format_status_joins_published_fields_and_defaults_empty_records():
    """Format readable agent rows while ignoring malformed entries.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    document = {
        "entries": [
            {
                "tmux_name": "acc-one",
                "phase": "RUNNING",
                "kind": "codex",
                "project_path": "/tmp/project",
                "last_activity_ago": "2m",
            },
            {"key": "fallback"},
            "invalid",
        ]
    }
    assert snapshot.format_status(document) == (
        "acc-one: RUNNING · codex · /tmp/project · 2m\nfallback: UNKNOWN"
    )
    assert snapshot.format_status({"entries": "invalid"}) == "No agents"
    assert snapshot.format_status({}) == "No agents"
    structured = {"entries": [{
        "tmux_name": "acc-one", "phase": "RUNNING",
        "kind": [1, "x"], "project_path": {"x": 1},
    }]}
    assert snapshot.format_status(structured) == "acc-one: RUNNING · [1, 'x'] · {'x': 1}"
    empty = {"entries": [{"tmux_name": [], "phase": {}, "kind": []}]}
    assert snapshot.format_status(empty) == "Agent: UNKNOWN"
    print(None)


def test_quota_provider_status_returns_only_provider_objects():
    """Extract one provider account and default malformed publications to empty objects.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    account = {"enabled": True, "available": True}
    status = {"clis": {"codex": account, "vibe": []}}
    assert snapshot.quota_provider_status(status, "codex") == account
    assert snapshot.quota_provider_status(status, "vibe") == {}
    assert snapshot.quota_provider_status(status, "missing") == {}
    assert snapshot.quota_provider_status(None, "codex") == {}
    assert snapshot.quota_provider_status({"clis": []}, "codex") == {}
    print(None)


def test_session_identity_tag_applies_account_count_and_restrictions():
    """Show only unrestricted multi-account Codex identity badges.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    row = {"kind": " Codex ", "codex_instance": 2}
    assert snapshot.session_identity_tag(row, 2, set()) == ("2", "#a856e8")
    assert snapshot.session_identity_tag(row, 2, {"2"}) is None
    assert snapshot.session_identity_tag(row, 1, set()) is None
    assert snapshot.session_identity_tag({"kind": "vibe", "codex_instance": 2}, 2, set()) is None
    assert snapshot.session_identity_tag(None, 2, set()) is None
    print(None)
