# Grok wrapper lifecycle coverage

Run from the repository root with:
`env -u ACC_CODEX_INSTANCE /home/mk/projects/agent_command_center/.venv/bin/python -m pytest -q tests/test_grok_wrapper_lifecycle.py tests/test_grok_integration.py tests/test_agent_tracker_runtime.py`

| Behavior / validation owner | Executable case and independent expectation |
| --- | --- |
| ACC tmux child / direct child | `test_acc_grok_hooks_keep_registered_token_and_speak_each_turn[session/direct]`: generated wrapper preserves its registered parent token, keeps hooks unsuppressed, removes one-use ownership marker. |
| Parent completion and repeat turn | Same case: two prompt/end sequences produce exactly start, finish, start, finish with Grok voice, project, completion text and terminal pid. |
| Stale completion rejection / state preservation | Same case: stale turn id leaves the public tracker state active immediately afterward, before the matching end hook. |
| Duplicate completion | Same case: repeated end hook adds no speech. |
| Nested wrapper child | Same case: child inherits no ownership marker, gets a different token and suppression flags; cannot speak for parent. |
| Mismatched marker / nested without marker | `test_grok_wrapper_preserves_other_lifecycle_boundaries[mismatched/nested]`: suppressed, no wrapper registration. |
| Informational command | `[version]`: suppressed, no wrapper registration. |
| Standalone fallback | `[standalone]`: no suppression; one start registration and one exit registration. |
| CLI parsing | No new user command or operands; existing tracker-runtime tests retain argument parser coverage. |
| Codex behavior | Existing tracker-runtime checks cover Codex end-hook-only finish, wrapper-exit silence, token rearming and duplicate handling. |

The native CLI is a saved stand-in that invokes the real public tracker hook
commands, including parsing and persisted state, with TTS captured at its async
boundary. All homes, state and logs are temporary. No network, tmux or GUI
launch, synthesis or audio playback is required. Each parametrized case gets
fresh fixtures; run the new file twice in one pytest invocation to check isolation.

Observed verification: the new wrapper cases fail on the original implementation
(registered token mismatch in both launch paths), then all six pass after the
repair. The accumulated run including duplicate collection of the new file,
function documentation, standalone installer, Grok integration/session capture,
goal clocks and tracker runtime checks passes 293 cases with three exclusions.
The same three failures were independently reproduced on the unchanged live
checkout: two retired prompt-injection expectations and an installer fixture
missing `ISC_COMPONENT_LIB_DIR`. They are unrelated to this repair.
