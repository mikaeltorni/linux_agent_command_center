# Workflow launch indicator coverage

Run from the ACC task checkout:
`env -u ACC_CODEX_INSTANCE /home/mk/projects/agent_command_center/.venv/bin/python -m pytest tests/test_workflow_launch_indicator.py tests/test_workflow_progress.py tests/test_kitty_outline_commands.py tests/test_kitty_outline_draft_indicator.py tests/test_kitty_outline_workflow.py tests/test_workflow_bootstrap_indicator.py tests/test_agent_status_publisher.py tests/test_standalone_install.py -k "not test_dispatcher_is_installed_for_every_selection"`.

| Public interface | Success, boundary or rejection | Executable case and expected result |
| --- | --- | --- |
| OutlineFrameHost.set_workflow_project | Missing, empty, malformed or unreadable private plan at startup | test_initial_frame_shows_awaiting_plan: visible caption and one charcoal strip, no tasks or invented counts; source stays untouched |
| OutlineFrameHost.place | Startup indicator painting | test_initial_indicator_is_painted: progress strip and Awaiting plan text paint through the existing banner host using mocked X11 |
| OutlineFrameHost.set_workflow_project | No workflow source supplied | test_clearing_workflow_source_hides_indicator: no spec after clearing, no plan creation |
| OutlineFrameHost.place | Agent writes plan after startup, then completes | test_agent_plan_replaces_initial_indicator: actual phase and measured microstep count replace placeholder; completed plan shows Complete |
| OutlineFrameHost.place | Previously valid plan removed | test_agent_plan_replaces_initial_indicator: Awaiting plan returns with no stale completion or estimate |
| OutlineFrameHost.set_workflow_project | Two sessions in one project | test_changing_session_source_resets_indicator: previous session's progress does not leak into the new session |
| Existing reader, publisher and installer | Retained phase rendering, protocol forwarding, runtime copy list | Accumulated suites listed in runner |

No new CLI commands or operand parsing. All sources are isolated temporary paths;
X11 painting is mocked and checks open no windows. Application reads never create
or edit plans. The indicator distinguishes instruction delivery from agent plan use.

The excluded dispatcher installer fixture fails unchanged on the live branch
with `ISC_COMPONENT_LIB_DIR: unbound variable`; this repair does not change the
installer. The remaining accumulated run executed 383 passing checks.
