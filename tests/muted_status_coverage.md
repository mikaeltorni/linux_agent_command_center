# Muted bell status coverage

Queue: authoritative ACC workflow ledger, feature muted-taskbar-bell. No new commands, operands, flags or environment variables; help contract remains unchanged.

| Operation | Rejection class | Rejected public input | Validation owner | Expected rejection | Test and immediate public observations |
| --- | --- | --- | --- | --- | --- |
| Publish model status | Muted/unmuted and missing/empty state | No command rejection: valid file settings/read | mute-state reader; engine precedence | bool reflecting canonical shared state | test_status_publishes_mute_and_live_changes: published and reread bool, empty provider list/count and subsequent changed flag |
| Publish model status | Environment precedence | ATTS_SILENT=0 overrides ACC_SILENT=1; empty canonical falls through | mute-state reader | exact engine semantics | test_status_uses_engine_override_precedence: public bool |
| Publish model status | Custom path and legacy fallback | Custom silent=0 shadows legacy=1 | mute-state reader | explicit path wins | test_status_honors_custom_tts_state_and_legacy_fallback: public bool after each populated fixture |
| Render bell | Missing/false mute | Legacy payload without bool; unmuted bool | readPayload and _syncMuteIndicator | no visible muted icon | taskbar tests/muted_bell.rs: false/true/false sequence preserves provider actor and first-position mute icon; refresh calls before open-menu return and after clear |

There are no retained expected-exception blocks in tests/test_acc_model_status_bar.py. Earlier silent command rejection tests use a stateless fake recorder and have no mutated settings to observe through this payload. No new executable expectations are introduced for future features.
