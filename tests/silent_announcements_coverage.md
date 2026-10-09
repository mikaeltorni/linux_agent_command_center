# Silent announcement repair coverage

Capability queue and exact sentences: authoritative plan `/home/mk/projects/agent_command_center/tmp/workflow/b6b7bc1196fa4f00996246541c6143bc.md`. Current row: silent-announcements. Bell rendering remains deferred.

Observed original evidence: live `.log/events.log` at 2026-10-09T11:09:06 records speech context and queued `codex:3` rate-limit announcement. The launch at 11:10:46 selected CX1 for this project. Original playback was reported by the user; logs establish queueing, not whether a particular audio clip played. Existing live standalone and ACC silent files both read 0 during inspection, so the reproduction deliberately seeds conflicting values in isolated state.

| Operation | Rejection class | Rejected public input | Validation owner | Expected rejection | Test and immediate public observations |
| --- | --- | --- | --- | --- | --- |
| Start/finish/clarify/literal warning | Muted playback | Parsed announce start/finish, clarify and voice for CX1/CX2/CX3 | Shared engine subprocess environment, then engine silent gate | Delegated engine sees mute; no enabled playback | test_public_speech_commands_share_mute_state: muted is True and state path matches ACC; unmute observed by same loaded process |
| Detached launch/follow-up/finish/rate limit | Muted playback | Announce helpers and rate-limit voice with/without PID | Shared async delegation environment | Engine sees mute regardless of terminal context | test_detached_speech_shares_mute_with_and_without_terminal: one call, muted True; correct shared path and terminal identity; private terminal token absent |
| Custom TTS directory | None: accepted configuration | ATTS_STATE_DIR override | Shared engine settings | Explicit engine path retained | test_explicit_engine_state_override_is_preserved: muted True, custom root and ACC tracker path |
| Silent action dispatch | Shape/unknown | silent quiet; silent on extra | Existing argparse choices/operand shape | Exit 2 without delegation | retained tests/test_acc_silent.py:test_silent_rejects_unknown_and_extra_actions_without_delegating; first assertions: exit 2, diagnostic, absent recorder |

No new commands, operands, numeric conversions or domain limits are introduced. The existing silent command checks cover toggle/on/off/status and all harness homes. No new read is introduced in this repair. Tests intercept subprocesses; no audio, GUI, user state, or network effects. Existing rate-limit watch suite verifies the real rate-limit caller and deduplication; these regressions verify its previously untested delegation boundary.

Runner: env -u ACC_CODEX_INSTANCE /home/mk/projects/agent_command_center/.venv/bin/python -m pytest -q tests/test_silent_announcements.py tests/test_acc_silent.py tests/test_rate_limit_announcements.py tests/test_agent_tracker_runtime.py
