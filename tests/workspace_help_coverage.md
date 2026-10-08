# Workspace and project terminal help

Run from the ACC task checkout:
`/home/mk/projects/agent_command_center/.venv/bin/python -m pytest -q tests/test_workspace_help.py tests/test_acc_help.py tests/test_workspace_controls.py -k 'not test_shell_overridable_env_vars_are_all_documented'`.

| Public interface | Required guidance and observation | Saved check |
| --- | --- | --- |
| acc help dws | optional workspace operand, 1–10 range, set/query examples, default and environment priority; metadata bytes unchanged | test_workspace_help_topics[dws] |
| acc help ws | workspace operand, current registered repo, add prerequisite, assignment and clear examples; metadata unchanged | test_workspace_help_topics[ws] |
| acc help projects | list/add operations, current-path default, RGB/name/label options, JSON output and examples; metadata unchanged | test_workspace_help_topics[projects] |
| acc help | every new operation example and environment control; no settings created | test_full_help_covers_workspace_commands |

Existing help/model/flag/topic and workspace behavior checks remain cumulative.
The existing environment completeness check reports the previously undocumented
ACC_HARNESS_REFRESH_ONLY; it is excluded from this focused runner.

Baseline: four saved public checks failed for missing operand/options/examples before implementation. After implementation the cumulative runner passed 40 checks with one unrelated baseline check deselected; the final focused rerun passed all four checks. Changed functions and tests passed the docstring, parameter-entry and normal-return trace review. AGENTS.md maintenance guidance was read back and checked directly as static content.
