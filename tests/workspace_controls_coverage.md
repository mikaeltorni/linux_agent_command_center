# Workspace controls coverage

Runner (ACC task checkout): `/home/mk/projects/agent_command_center/.venv/bin/python -m pytest -q tests/test_workspace_controls.py tests/test_acc_workspace_placement.py tests/test_workspace_placement_parity.py tests/test_acc_help.py tests/test_standalone_install.py tests/test_acc_model_status_bar.py -k "not test_shell_overridable_env_vars_are_all_documented"`.
All files/homes are temporary; commands run through scripts/agent-command-center.

| Command / rule | Concrete case and independent expectation | Saved assertion |
| --- | --- | --- |
| dws no operand | fresh settings reports 6; set 4 then fresh process reports 4 | test_default_workspace_cli |
| dws bounds | 1 and 10 accepted; 0, -1, 11, 12 rejected; query after each remains 4 | test_default_workspace_rejections |
| dws shape / conversion | extra operand and nonnumeric operand reject; query remains 4 | test_default_workspace_rejections |
| dispatcher | unknown command rejects without changing saved 4; bare ACC remains help | test_default_workspace_rejections, existing test_acc_help.py |
| environment priority | ACC_DEFAULT_WORKSPACE=7 overrides saved 4; missing override returns 4 | test_default_workspace_environment |
| assignment priority | existing project W2 stays W2; unassigned project uses default W4 and W4 monitor/tile | test_default_placement |
| storage | unknown JSON fields survive updates; broken JSON rejects without overwriting | test_default_storage_preserves_metadata |
| no GUI | placement resolution only; no window mutation or launches | test_default_placement |

The inventory below covers all delivered capabilities.

Baseline limitations: `test_acc_help.py::test_shell_overridable_env_vars_are_all_documented` fails on the unchanged live tree for undocumented `ACC_HARNESS_REFRESH_ONLY`. The function-documentation suite also reports the existing `scripts/agent_task_estimation.py:__init__` docstring omission. Neither belongs to workspace controls. The remaining selected checks pass.

## Visible default (row 2)
Fresh ACC settings now report 6 (replaces unassigned at 9fcaeb3); explicit W2 remains W2. ACC resolver tests assert fallback W6. Phrase checks in tests/test_acc_projects.py assert inherited W6 (default), explicit W4 labels, shared dws changes appearing on next render, inherited launch env and W6 monitor/tile.

## Repository assignment (row 3)

| Path / rejection | Concrete input and independent observation | Case |
| --- | --- | --- |
| current repository | ws 3 => assigned 3 in fresh ws query and resolver; original notes bytes unchanged | test_repo_workspace_cli |
| nested path | ws 4 from repo/src => same project W4 | test_repo_workspace_cli |
| linked worktree | ws 5 from arbitrary registered worktree => canonical repository W5 | test_repo_workspace_cli |
| clear | ws --clear => effective default 6, without reviving legacy W2 | test_repo_workspace_cli |
| shape / conversion / domain | bad, extra, 0, -1, 11, 12 reject; public ws query immediately still W3 | test_repo_workspace_rejections |
| lookup | unregistered Git repo and nonrepo reject; original known project's ws immediately still W3 | test_repo_workspace_rejections |
| metadata priority | ACC override wins over legacy workspace; retains monitor/tile of effective W3 | test_repo_workspace_cli |
| no operand | ws is a query; missing numeric operand therefore inapplicable | test_repo_workspace_cli |

## Shared project catalog (row 4)

| Operation / rule | Case and independently expected result | Saved assertion |
| --- | --- | --- |
| projects list, bare projects | existing ids/order/colors/unknown fields retained, no settings or notes writes | test_project_registration |
| projects add [path] | default current Git repo registers with stable id; repeat add retains id; linked/subdirectory path resolves same root | test_project_registration |
| options | quoted multi-word --name and --label, --color 1,2,255 retained | test_project_registration |
| independent operation | register with no Phrase file then ws 7 and resolve W7 without notes files | test_projects_without_phrase |
| parser | add extra operand, missing flag value, malformed RGB token, missing/extra RGB components rejected; projects list immediately unchanged | test_project_registration_rejections |
| domain / lookup | color channel -1/256, blank name, nonexistent/nonrepo path rejected; list immediately unchanged | test_project_registration_rejections |
| capacity | 50 existing projects; 51st distinct repo rejected; list identical | test_project_capacity |
| concurrent add | two separate public CLI processes add different repos; both entries retained | test_concurrent_registration |
| stale interface snapshot | unrelated metadata change preserved; conflicting same-field edit rejected without replacing newer value | test_project_metadata_merge |
| metadata validation | corrupt registry projects rejected without writes | test_project_registration_rejections |

Status-bar integration: test_catalog_status_maps_update_without_notes asserts W3/WEB then W4/NEW from the shared catalog, with cache invalidation and no Phrase file. Existing test_acc_model_status_bar.py covers notes-based lookup and caching.

Earlier dws/ws rejection cases now seed the registered catalog and immediately assert both the effective workspace and the complete public projects listing after every rejection. Trace tests assert provider credentials are absent from stdout/stderr and existing debug records. Mutable registration/merge/cache checks were repeated in the same process with fresh fixtures.
