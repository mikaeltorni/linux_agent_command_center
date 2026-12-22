"""Taskbar-driven quota failover and read-only console badges.

This module is a thin facade: the checks were split into sibling modules
tests/test_codex_failover_common.py (shared helpers/fixtures/constants) and
tests/test_codex_failover_<area>.py (tick, banner, routing, handoff).
pytest collects the tests from the sibling modules; __test__ = False below
keeps this facade from double-collecting the re-exported names while every
original name stays importable from here.
"""

import time
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock
import pytest
import codex_failover
import tracker_sessions as sessions
from kitty_outline_helper import BannerSpec, TerminalBannerHost
from rate_limit_timer import terminal_banners_for_entries

__test__ = False

from test_codex_failover_common import _codex_row, _running_inputs, _seed_target, state
from test_codex_failover_tick import (
    test_status_tick_fails_over_after_cx2_recovers_with_saved_cx1_self_target,
    test_status_tick_uses_the_bar_schedule_after_a_native_handoff,
    test_instance_blocked_reads_the_accounts_own_poller_window,
    test_cx3_status_tick_requires_live_source_and_opt_in,
    test_cx3_status_tick_checks_actual_tmux_account,
    test_auto_failover_retargets_only_blocked_live_sessions,
    test_tick_switches_only_running_cx2_turns,
    test_protected_5h_target_redirects_to_available_peer,
)
from test_codex_failover_banner import (
    test_terminal_banner_shows_the_failover_target_suffix,
    test_old_rotation_cannot_divert_a_blocked_taskbar_destination,
    test_terminal_banner_shows_forever_marker,
    test_parse_and_compose_codex_banner_forever_marker,
    test_banner_background_teal_and_forever_flag,
    test_banner_paints_purple_outline_only_in_forever_mode,
)
from test_codex_failover_routing import (
    test_auto_failover_uses_receiving_provider_tile,
    test_cli_failover_background_distinguishes_cross_provider_destinations,
    test_priority_routes_at_nearby_quota_resets,
    test_weekly_floor_routes_to_cx1_or_cx3,
    test_antigravity_quota_failover,
    test_provider_handoff_uses_weekly_quota_with_optional_five_hour_trigger,
    test_cx2_inherits_native_toolbar_route,
    test_tick_moves_only_pending_turn_to_earlier_reset,
    test_native_low_route,
    test_low_route_respects_cx1_schedule_on_exhaustion,
    test_workspace_limit_follows_cx1_tile_with_legacy_off,
)
from test_codex_failover_handoff import (
    test_scheduled_handoff_captures_the_existing_tmux_context,
    test_taskbar_update_cancels_stale_switch,
    test_taskbar_owns_destination_and_trigger,
    test_publisher_ignores_old_outline_clicks,
    test_protected_incoming_transfer,
)
