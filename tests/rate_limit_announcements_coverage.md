# Rate-limit speech checks

Prior instance-dedupe repair: authoritative ledger at `/home/mk/projects/agent_command_center/tmp/workflow/59127ea55ea64be1b129fff29b73e60a.md`, row 1: “make sure that you only say it once per harness instance for sure”. Checkpoint: repair verified; 36 announcement checks and 302 cumulative checks passed; announcement suite repeated twice in one process (36 passing each). Baseline had 16 failures plus the later saved missing-sibling regression, all fixed.

| Instance-dedupe observation | Saved public watch case / expected result |
| --- | --- |
| All nine harnesses, concurrent sessions, new names and persisted reload | test_one_announcement_for_all_sessions_of_harness_instance: exactly one queued speech throughout |
| Mixed healthy/limited siblings, either order, recovery | test_healthy_sibling_does_not_rearm_blocked_instance: one until both recover, two after a later limit |
| Disappearing blocked sibling | test_missing_blocked_sibling_cannot_rearm_instance: healthy remaining sibling cannot clear an unobserved blocker |
| Unconfirmed recovery | test_unconfirmed_recovery_does_not_rearm: missing capture, draft or interruption does not allow repeat |
| Upgrade from session keys | test_upgrade_preserves_legacy_session_announcements: CX2/Grok remain silent, CX3 announces independently |
| Account-wide block despite session changes | test_account_quota_keeps_episode_during_other_session_recovery: one speech |

Runner (fresh pytest fixtures per case):
`env -u ACC_CODEX_INSTANCE /home/mk/projects/agent_command_center/.venv/bin/python -m pytest -q tests/test_rate_limit_announcements.py tests/test_rate_limit_timer.py tests/test_stale_pane_monitor.py tests/test_startup_init.py tests/test_agent_status_publisher.py tests/test_running_instance_detection.py`

| Public observation | Saved case / independently expected result |
| --- | --- |
| First auto-continue countdown | test_countdown_announces_once_across_ticks_and_saved_state: Codex instance 2; 2 minutes; original voice/home/PID; no workspace |
| Repeated countdown, persisted state, recovery | Same case: one speech after ticks/reload, two after recovery and next limit |
| Other harnesses / missing reset | test_other_harness_429_announces_without_inventing_a_reset: named identity for eight harnesses; one speech, no reset claim |
| CX isolation / expired reset | test_account_limits_use_the_affected_cx_only: CX2 silent, CX1 announces 1 minute, expired limit silent |
| Non-limit states | test_non_rate_limit_states_do_not_speak: prose/draft, 503, capacity and interruption silent |
| Separate CX episodes | test_independent_accounts_keep_separate_episodes: each account speaks once, returning to CX1 remains suppressed |
| Quiet launches / account probes | test_probe_and_suppressed_session_do_not_announce: no speech |
| Missing tracked process | test_missing_process_uses_registered_voice_without_workspace: registered home/voice, no workspace suffix, no borrowed monitor PID |
| Missing TTS, stale snapshot | test_unavailable_audio_and_stale_snapshot_preserve_episode: unavailable engine retries; stale snapshot never rearms |

No new command or operand parser is introduced. Existing `watch-sessions-once` dispatch validation remains unchanged. Audio and external desktop effects are mocked. Snapshot freshness and episode state are tested through the public watch command, using real publisher classification and a temporary snapshot.

The older `tests/test_rate_phase.py` prose case expects DONE instead of the newer startup INIT contract. It fails unchanged on live master (1 failed, 10 passed); it is outside this speech change. Its other ten checks remain part of focused validation.

Broader runtime/installer validation executed 539 passing checks and reproduced three unrelated failures unchanged on live master: the two retired skill-preamble expectations in test_agent_tracker_runtime.py and the standalone installer fixture missing ISC_COMPONENT_LIB_DIR. Actual deployment uses the shared installer environment; no installer implementation was changed.

Current wording queue: authoritative plan row 1, “it should say like codex instance x ratelimited, reset in x.” Workspace suppression remains row 2 and is deferred. No command grammar, public read, or rejection owner changes; retained non-limit and freshness checks remain unchanged.

Saved public watch checks require “Codex instance 2 rate limited. Reset in 2 minutes.” and each other named harness instance without project text. `test_reset_duration_wording` covers 1 second rounded to 1 minute, 1 hour and 1 minute, and 1 day and 2 hours and 3 minutes. Missing reset remains omitted.

Wording baseline: 16 failing old-text assertions, 23 passing. After formatting change the documented cumulative runner passes 305 checks (39 announcement checks); state/detection and workspace delegation unchanged.

Workspace queue row 2: “Remove the workspace announcement”. Saved public watch test `test_rate_speech_disables_engine_workspace_only_for_that_call` captures actual Popen arguments/environment for all nine harnesses with and without tracked processes. Requires the engine's existing ATTS_ANNOUNCE_WORKSPACE=0 control, no explicit workspace, one call over repeated ticks, retained mute state, unchanged parent configuration and workspace enabled for ordinary detached speech. Existing public countdown and missing-process checks also require this per-call selection. No new command/operand/rejection owner or public read; prior rejection bodies remain unchanged.

The new fixture initially assumed ATTS_STATE_DIR was always materialized; current tracker correctly forwards CODEX_AGENT_TRACKER_STATE_DIR and preserves explicit engine overrides. Corrected the assertion to that existing contract, with shared-mute tests retained.

Corrected saved checks replayed against the previous committed tracker in an isolated tmp snapshot: 20 intended failures, 37 passing. Current cumulative runner (above plus test_silent_announcements.py and test_acc_silent.py): 362 passing. Announcement suite repeated twice in one process: 57 passing each. Installed engine with_workspace_suffix leaves the message unchanged for workspace 3 and unresolved workspace when the per-call control is 0; no audio played.
