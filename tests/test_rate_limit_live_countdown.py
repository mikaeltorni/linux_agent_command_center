"""Public banner checks for live reset countdowns on healthy harnesses."""

from __future__ import annotations

import rate_limit_timer as R

NOW = 1_000_000.0


def _status_for_codex_instances(rows: list[dict]) -> dict:
    """Build a poller document with independently timed Codex accounts.

    Parameters: rows - Codex instance rows published by the rate-limit poller.
    Returns: a poller status document keyed by the Codex CLI.
    """
    print(f"rows={rows}")
    selected = rows[0] if rows else {}
    result = {
        "clis": {
            "codex": {
                "enabled": True,
                "windows": selected.get("windows", []),
                "instances": rows,
            }
        }
    }
    print(result)
    return result


def _status_for_harness(cli: str, windows: list[dict]) -> dict:
    """Build a poller document for one single-login harness.

    Parameters: cli - poller CLI identifier; windows - that harness's reset windows.
    Returns: a poller status document keyed by the requested CLI.
    """
    print(f"cli={cli} windows={windows}")
    result = {"clis": {cli: {"enabled": True, "windows": windows}}}
    print(result)
    return result


def test_instance_two_healthy_banner_has_a_ticking_reset_countdown():
    """Show account two's own reset countdown without marking it limited.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    status = _status_for_codex_instances(
        [
            {
                "id": 1,
                "selected": True,
                "windows": [
                    {"label": "5h", "used_percent": 5.0, "resets_at": NOW + 600},
                ],
            },
            {
                "id": 2,
                "windows": [
                    {"label": "5h", "used_percent": 0.0, "resets_at": NOW + 7200},
                    {"label": "week", "used_percent": 47.0, "resets_at": NOW + 6 * 86400},
                ],
            },
        ]
    )
    entries = [{"kind": "codex", "note_id": "cx2", "codex_instance": "2"}]

    banners = R.terminal_banners_for_entries(entries, status=status, now=NOW)

    banner = banners["cx2"]
    assert banner.prefix == "CX2 · 5h reset"
    assert banner.deadline == NOW + 7200
    assert banner.rgb == R.CODEX_INSTANCE_RGB
    assert banner.limited is False
    earlier = R.timer_text(banner.prefix, banner.deadline, now=NOW)
    later = R.timer_text(banner.prefix, banner.deadline, now=NOW + 60)
    assert earlier != later
    print(None)


def test_healthy_single_login_harness_banner_remains_identity_only():
    """Keep healthy single-login harnesses on their identity-only banner.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    status = _status_for_harness(
        "grok",
        [{"label": "week", "used_percent": 25.0, "resets_at": NOW + 2 * 86400}],
    )
    entries = [{"kind": "grok", "note_id": "grok1"}]

    banners = R.terminal_banners_for_entries(entries, status=status, now=NOW)

    banner = banners["grok1"]
    assert banner.prefix == "GK1"
    assert banner.deadline == 0
    assert banner.rgb == R.CODEX_INSTANCE_RGB
    assert banner.limited is False
    print(None)


def test_healthy_banner_without_future_reset_remains_static():
    """Keep an identity-only banner when reset timing is unavailable.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    status = _status_for_codex_instances(
        [
            {
                "id": 2,
                "selected": True,
                "windows": [{"label": "5h", "used_percent": 0.0}],
            }
        ]
    )
    entries = [{"kind": "codex", "note_id": "cx2", "codex_instance": "2"}]

    banners = R.terminal_banners_for_entries(entries, status=status, now=NOW)

    assert banners["cx2"].prefix == "CX2"
    assert banners["cx2"].deadline == 0
    assert banners["cx2"].limited is False
    print(None)
