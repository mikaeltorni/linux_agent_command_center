"""test_codex_failover checks: transfers wait for a route to settle after a taskbar click."""

import codex_failover

from test_codex_failover_common import _codex_row, state


def _quota(now, target):
    """Build a poller snapshot whose exhausted CX1 tile publishes one destination.

    Parameters: now - reference epoch; target - CX1's published failover target, or None for Off.
    Returns: the status document with CX1 weekly-blocked and CX2/CX3 available.
    """
    print(f"now={now} target={target}")
    accounts = [
        {"id": 1, "authenticated": True, "available": True, "failover_target": target,
         "windows": [{"label": "week", "used_percent": 100, "resets_at": now + 6000}]},
        *({"id": i, "authenticated": True, "available": True,
           "windows": [{"label": "5h", "used_percent": 10, "resets_at": now + 6000}]} for i in (2, 3)),
    ]
    result = {"clis": {"codex": {"enabled": True, "instances": accounts}}}
    print(result)
    return result


def test_transfer_waits_two_seconds_after_the_last_route_change(state, monkeypatch):
    """Clicking CX1 from Off to CX2 and on to CX3 moves the console only to CX3, 2s after the last click.

    Parameters: state - isolated registry and poller roots; monkeypatch - settle-delay fixture.
    Returns: None.
    """
    print(f"state={state} monkeypatch={monkeypatch}")
    monkeypatch.setattr(codex_failover, "TRANSFER_SETTLE_SECONDS", 2.0)
    row = _codex_row(state, note_id="settle")
    moves = []

    def tick(now, target):
        """Run one tracker failover tick against CX1's current published destination.

        Parameters: now - tick epoch; target - CX1's published failover target.
        Returns: the attempted switch records.
        """
        print(f"now={now} target={target}")
        result = codex_failover.auto_failover_once(
            [row], quota=_quota(1000, target), now=now, tmux_has_session=lambda name: True,
            retarget_fn=lambda sid, instance: moves.append(instance) or 0)
        print(result)
        return result

    assert tick(1000.0, None) == []
    # First click: Off -> CX2. The transfer must not start immediately.
    assert tick(1000.2, "CX2") == []
    assert tick(1001.0, "CX2") == []
    # Second click within the window: CX2 -> CX3 restarts the 2s wait.
    assert tick(1001.5, "CX3") == []
    assert tick(1003.0, "CX3") == []
    assert moves == []
    assert tick(1003.5, "CX3") == [dict(session_id=row["id"], from_instance=1, to_instance=3, status=0)]
    assert moves == [3]
    print(None)


def test_switching_back_to_off_cancels_the_pending_transfer(state, monkeypatch):
    """A click that returns the route to Off inside the window leaves the console in place.

    Parameters: state - isolated registry and poller roots; monkeypatch - settle-delay fixture.
    Returns: None.
    """
    print(f"state={state} monkeypatch={monkeypatch}")
    monkeypatch.setattr(codex_failover, "TRANSFER_SETTLE_SECONDS", 2.0)
    row = _codex_row(state, note_id="cancel")
    moves = []
    tick = lambda now, target: codex_failover.auto_failover_once(
        [row], quota=_quota(1000, target), now=now, tmux_has_session=lambda name: True,
        retarget_fn=lambda sid, instance: moves.append(instance) or 0)
    assert tick(1000.0, "CX2") == []
    assert tick(1001.0, None) == []
    assert tick(1005.0, None) == []
    # Re-enabling the same destination later starts a fresh window.
    assert tick(1006.0, "CX2") == []
    assert tick(1007.9, "CX2") == []
    assert moves == []
    assert tick(1008.0, "CX2")[0]["to_instance"] == 2
    print(None)


def test_inactive_gap_resets_the_settle_timer_and_provider_handoff_waits(state, monkeypatch):
    """Dropping out of active rows resets the settle timer, and provider handoffs also wait 2s.

    Parameters: state - isolated registry and poller roots; monkeypatch - fixture.
    Returns: None.
    """
    print(f"state={state} monkeypatch={monkeypatch}")
    monkeypatch.setattr(codex_failover, "TRANSFER_SETTLE_SECONDS", 2.0)
    row = _codex_row(state, note_id="gap-and-provider")
    moves = []
    # Start settling CX1 -> CX2, then disappear from active rows on the next tick.
    assert codex_failover.auto_failover_once(
        [row], quota=_quota(1000, "CX2"), now=1000.0, tmux_has_session=lambda name: True,
        retarget_fn=lambda sid, instance: moves.append(instance) or 0,
    ) == []
    assert codex_failover.auto_failover_once(
        [], quota=_quota(1000, "CX2"), now=1001.0, tmux_has_session=lambda name: True,
        retarget_fn=lambda sid, instance: moves.append(instance) or 0,
    ) == []
    # Returning at t=1005 must start a fresh 2s window rather than firing immediately.
    assert codex_failover.auto_failover_once(
        [row], quota=_quota(1000, "CX2"), now=1005.0, tmux_has_session=lambda name: True,
        retarget_fn=lambda sid, instance: moves.append(instance) or 0,
    ) == []
    assert codex_failover.auto_failover_once(
        [row], quota=_quota(1000, "CX2"), now=1006.9, tmux_has_session=lambda name: True,
        retarget_fn=lambda sid, instance: moves.append(instance) or 0,
    ) == []
    assert moves == []
    # Provider handoff (CX1 -> VB1) also waits 2s before transferring.
    provider_quota = _quota(1000, "VB1")
    provider_quota["clis"]["vibe"] = {
        "enabled": True, "available": True,
        "windows": [{"label": "week", "used_percent": 10, "resets_at": 7000}],
    }
    handoffs = []
    monkeypatch.setattr(codex_failover, "_transfer_to_cli",
                        lambda sid, kind, instance, root: handoffs.append((kind, instance)) or 0)
    assert codex_failover.auto_failover_once(
        [row], quota=provider_quota, now=1010.0, tmux_has_session=lambda name: True,
    ) == []
    assert codex_failover.auto_failover_once(
        [row], quota=provider_quota, now=1011.9, tmux_has_session=lambda name: True,
    ) == []
    assert handoffs == []
    assert codex_failover.auto_failover_once(
        [row], quota=provider_quota, now=1012.0, tmux_has_session=lambda name: True,
    ) == [dict(session_id=row["id"], from_instance="CX1", to_instance="VB1", status=0)]
    assert handoffs == [("vibe", 1)]
    print(None)
