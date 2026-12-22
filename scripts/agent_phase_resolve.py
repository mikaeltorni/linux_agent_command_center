"""Pure agent lifecycle phase resolution for ACC-owned status publication.

Derives RUNNING / ATTN / DONE / DRAFT / STOPPED / INTERRUPTED from tracker
metadata, live tmux pane activity, and optional attention pulses. Shared by the
publisher (writes the consumer snapshot) and unit tests — no I/O.

Blocked STOPPED/INTERRUPTED detection reuses :mod:`stale_pane_monitor` so ACC
keeps a single blocked-phase state machine.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from acc_logging_utils import get_logger, log_call
from agent_model_catalog import CODEX_STATUS_EFFORTS
from stale_pane_monitor import (
    interruption_has_resumed,
    INTERRUPTED_RUN_PHASE,
    STOPPED_RUN_PHASE,
    pane_run_phase,
)

logger = get_logger(__name__)

PHASE_INIT = "INIT"
PHASE_RUNNING = "RUNNING"
PHASE_ATTN = "ATTN"
PHASE_DONE = "DONE"
PHASE_DRAFT = "DRAFT"
PHASE_STOPPED = STOPPED_RUN_PHASE
PHASE_INTERRUPTED = INTERRUPTED_RUN_PHASE

# RUNNING reasons, named so consumers can tell *positive* run evidence from the
# change-inferred kind. The positive two saw the run itself: the CLI's in-flight
# footer, or a tracker-recorded turn writing to the pane. The others infer a run
# from the pane merely changing, which a session restore also does while it
# repaints its resumed transcript.
REASON_IN_FLIGHT_FOOTER = "in-flight-footer"
REASON_ACTIVE_TURN_PANE_WRITE = "active-turn-pane-write"
REASON_RECENT_PANE_ACTIVITY = "recent-pane-activity"
POSITIVE_RUN_EVIDENCE_REASONS = frozenset(
    {REASON_IN_FLIGHT_FOOTER, REASON_ACTIVE_TURN_PANE_WRITE}
)


@dataclass(frozen=True)
class LifecycleDecision:
    """Resolved phase together with the evidence that won precedence."""

    phase: str
    reason: str

# --- Focused sibling modules -------------------------------------------
# The monolithic body of this script lives in the sibling modules below.
# Each sibling is exec'd into this module's own namespace so every public
# name, module attribute and CLI entrypoint keeps working unchanged.
import os as _s_os
from importlib.machinery import SourceFileLoader as _s_loader  # Reuses saved bytecode.
_s_here = _s_os.path.dirname(_s_os.path.realpath(__file__))
for _s_part in ['agent_phase_resolve_defaults', 'agent_phase_resolve_footer', 'agent_phase_resolve_goal', 'agent_phase_resolve_box', 'agent_phase_resolve_livebox', 'agent_phase_resolve_placeholders', 'agent_phase_resolve_vibe', 'agent_phase_resolve_draft', 'agent_phase_resolve_resolve']:
    _s_path = _s_os.path.join(_s_here, _s_part + '.py')
    exec(_s_loader(_s_part, _s_path).get_code(_s_part), globals())
del _s_os, _s_here, _s_part, _s_path, _s_loader


