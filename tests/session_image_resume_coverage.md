# Saved image-session resume coverage

Runner (from this task checkout): `/home/mk/projects/agent_command_center/.venv/bin/python -m pytest -q tests/test_session_image_resume.py tests/test_agent_sessions.py tests/test_padded_pane_status.py`.

| Public interface | Input / boundary | Case and independent expectation |
| --- | --- | --- |
| build_restore_command | Screenshot launch with --image, --, model and config | test_image_launch_resumes_without_prompt_arguments: preserve executable/model/config; append --cd project resume exact-runtime; no image or prompt separator |
| build_restore_command | Short -i image flag, repeated attachments, providers codex/qwen/openrouter/nvidia/api | Same parametrized case: provider-managed model omitted, all prompt-only arguments absent |
| build_restore_command | Separator with a prompt beginning with a dash or an empty prompt | test_separator_marks_prompt_boundary: append resume identity, do not parse prompt as options |
| build_restore_command | Observed model missing from initial argv with separator | test_observed_model_is_inserted_before_prompt_separator: native model flag survives before resume; original registry metadata unchanged |
| build_restore_command | Bare launch and missing runtime id | Existing test_agent_sessions suite: retain picker/latest behavior and valid executable |
| build_restore_command | No project override | test_separator_marks_prompt_boundary: no --cd, retain resume identity |
| build_restore_command | Installed Codex parser for exact failing launch shape | test_resume_arguments_parse_in_installed_codex: --help is informational, exit 0, resume usage shown |

Argument rejection/state mutation: not applicable to this pure metadata-to-argv interface. Existing session reload/restore tests cover missing metadata/runtime validation and unchanged live panes. No new commands or operand validation are introduced. Each parametrized invocation uses new dictionaries; no live registry is read. The Codex parser check uses only --help and performs no conversation launch.
