"""Public taskbar transitions while the normal lifecycle publisher is busy."""

import json
import threading
from datetime import datetime, timezone

import pytest

import acc_model_status_bar as model
import agent_status_publisher as publisher
from test_agent_status_publisher_common import VIBE_PICKER

ANSWERED = (
    "▾ Answered  Token meter dim → Option B\n"
    "  ↳ Option B\n□ Thinking\n⠋ Generating… (2m52s Esc/Ctrl+C to interrupt)\n"
    "─────────────\n>\n─────────────\nproject\n"
)


@pytest.mark.parametrize("opening", [False, True], ids=["answered", "new-picker"])
def test_question_changes_during_blocked_scan(tmp_path, monkeypatch, opening):
    """Show or clear the Vibe question even if an older lifecycle scan finishes late.

    Parameters: tmp_path - isolated tracker root; monkeypatch - worker and pane isolation; opening - show a new picker.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} opening={opening}")
    name = "acc-vibe-picker"
    peer = "acc-vibe-peer"
    rows = [{"kind": "vibe", "tmux_name": key, "id": key} for key in (name, peer)]
    entries = [dict(row, phase="ATTN", phase_reason="awaiting-user-answer",
                    active_turn=True, run_active=False) for row in rows]
    panes = {name: VIBE_PICKER, peer: VIBE_PICKER}
    if opening:
        entries[0].update(phase="RUNNING", phase_reason="in-flight-footer", run_active=True)
        panes[name] = ANSWERED
    expected = "ATTN" if opening else "RUNNING"
    blocked, release, changed = threading.Event(), threading.Event(), threading.Event()
    path = tmp_path / model.PAYLOAD_FILENAME
    write = model._write_model_document

    def observe(payload, target):
        """Signal only after the new taskbar file is visible.
        Parameters: payload - taskbar document; target - output file.
        Returns: written path.
        """
        print(f"payload=<taskbar> target={target}")
        result = write(payload, target)
        if any(a["tmux_name"] == name and a["phase"] == expected
               for p in payload["providers"] for a in p["agents"]):
            changed.set()
        print(result)
        return result

    def tick(state, registry, **options):
        """Publish the initial rows and hold the next full scan.
        Parameters: state - isolated state; registry - test sessions; options - publisher settings.
        Returns: previous lifecycle entries.
        """
        print(f"state=<tracker> registry=<sessions> options={list(options)}")
        if path.exists():
            blocked.set()
            release.wait(5)
        else:
            model.publish_model_status(entries, registry, state_dir=tmp_path, harness_rates=[])
        print("<snapshot>")
        return {"entries": entries}

    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setattr(publisher, "capture_visible_panes", lambda names: dict(panes))
    monkeypatch.setattr(publisher, "publish_agent_status_tick", tick)
    monkeypatch.setattr(publisher, "_refresh_harness_rates", lambda stop, rates: None)
    monkeypatch.setattr(publisher.TaskTimeHistory, "backfill", lambda *args, **kwargs: 0)
    monkeypatch.setattr(model, "_write_model_document", observe)
    with publisher.background_status_publisher(lambda: {}, lambda: rows):
        try:
            assert blocked.wait(2)
            before = datetime.now(timezone.utc)
            panes.update({name: ANSWERED + VIBE_PICKER if opening else ANSWERED, peer: ""})
            assert changed.wait(1), "Awaiting answers did not change while the scan was blocked"
            for late in (False, True):
                if late:
                    model.publish_model_status(entries, rows, state_dir=tmp_path, now=before, harness_rates=[])
                payload = json.loads(path.read_text())
                tiles = {a["tmux_name"]: a for p in payload["providers"] for a in p["agents"]}
                assert tiles[name]["phase"] == expected, late
                assert (tiles[name]["phase_reason"] == "awaiting-user-answer") is opening, late
                assert tiles[name]["run_active"] is (not opening)
                assert tiles[peer]["phase"] == "ATTN"
                assert tiles[peer]["phase_reason"] == "awaiting-user-answer"
                assert payload["total_running"] == payload["providers"][0]["running"] == (0 if opening else 1)
        finally:
            release.set()
    print(None)
