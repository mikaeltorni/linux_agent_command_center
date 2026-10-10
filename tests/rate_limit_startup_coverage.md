# Optional `acc s` boot startup coverage

Feature sentence: `lets do that the acc s command is ran at the boot, maybe make it option for the acc during the installation?`

Allowed behavior: add the optional installer component `rate_limit_startup`, disabled by default. Selecting it through the shared component dispatcher installs and enables an idempotent systemd user service that runs `acc s` after graphical login; uninstalling the component removes the unit. Do not alter agent-session restore behavior or the `acc s` command itself.

Planned commit: `feat: add optional ACC boot startup`.

| Operation | Success/boundary assertions | Missing operand | Extra operand | Conversion/domain/resource cases | Actual shared owner or inapplicable reason |
| --- | --- | --- | --- | --- | --- |
| `bash install.sh --list-components` | `test_component_listing_exposes_rate_limit_startup_as_opt_in`, lines 25-46: assert one row, label, `off` default, and that the standalone installer sources the helper before the manifest | Inapplicable: read-only listing has no operands | Inapplicable: this Feature adds no listing grammar | Inapplicable: no converted operands or resource domain | Shared `component_main` listing dispatcher renders the manifest; the new manifest row owns the choice and standalone installer owns helper loading |
| `component_main --select rate_limit_startup` and `component_main --uninstall rate_limit_startup` | `test_component_installs_and_removes_graphical_login_service`, lines 127-143 and 161-176: use the ACC manifest and isolated helper hooks; reject selection when `agent_tracker` is absent, check `--detect`, then select twice, inspect the unit and systemctl calls, uninstall, and check detection again | Inapplicable: each shared action receives component IDs; no component-specific operands are introduced | Inapplicable: shared `--select` accepts comma-separated IDs; trailing-argument behavior remains owned by the framework | Missing prerequisite: strict selection fails without `agent_tracker`, then public `--detect` reports `rate_limit_startup` absent at line 132 | Shared `component_main` parses and dispatches selectors; the manifest requires `agent_tracker`; `configure_rate_limit_startup` owns unit creation; `detect_rate_limit_startup` and `uninstall_rate_limit_startup` own state and removal |
| `component_main --detect` (existing public status query used for preservation) | `test_component_installs_and_removes_graphical_login_service`, lines 131-143: assert `rate_limit_startup` is absent after rejected prerequisite, installed after selection, and absent after uninstall | Inapplicable: zero-operand query | Inapplicable: no query grammar changes in this Feature | Inapplicable: query observes manifest detector state; no numeric conversion or resource mutation | Shared `component_main` dispatches the query; `detect_rate_limit_startup` owns the component state check |

## Owner inventory before implementation

| Decision/owner | Existing source | Owner for this feature | Relationship |
| --- | --- | --- | --- |
| Raw `--select` parsing | Sibling `linux_installation_scripts_functions/component_runtime.sh`, `component_main`, selector cases at lines 838-840 | Shared `component_main` | Reuse the existing component selector; add no raw command parsing. |
| Unit pattern and graphical target | `lib/agent_sessions.sh`, `configure_agent_sessions` writes a oneshot unit ordered after `graphical-session.target` | New `configure_rate_limit_startup` in `lib/rate_limit_startup.sh` | Follow the existing graphical-session unit pattern; invoke `acc s` with the tracker environment and enable without starting the probe during installation. |
| ACC command prerequisite | `installer/components.sh`, `agent_sessions` requires `agent_tracker`; the standalone runtime installs the `acc` front end with that component | `rate_limit_startup` manifest entry requires `agent_tracker` | Reuse the shared manifest dependency field so a selected service cannot lack its command. |
| Install action | No rate-limit startup installer owner exists | New `configure_rate_limit_startup` in `lib/rate_limit_startup.sh` | Write one user unit, reload the user manager, and enable it without starting the probe during installation. |
| Public dispatch | `scripts/install_standalone.sh` sources the component runtime and `installer/components.sh`; `component_main` dispatches manifest entries | Shared `component_main` plus new `rate_limit_startup` manifest row | The manifest exposes the optional action through existing selection UI and `--select`. |

## Pre-change baseline (verified in this continuation)

- `python3 -m pytest tests/test_rate_limit_startup.py -q`: exit 1 as expected; 2 failures because the manifest row and `lib/rate_limit_startup.sh` do not exist (observed 2026-10-10).
- `python3 -m pytest tests/test_rate_limit_start.py -q`: exit 0; 7 passed (observed 2026-10-10).
- `python3 -m pytest tests/test_standalone_install.py -q`: exit 1; 67 passed and one existing failure in `test_dispatcher_is_installed_for_every_selection` because its isolated shell leaves `ISC_COMPONENT_LIB_DIR` unset (observed 2026-10-10).
- `python3 -m pytest tests/test_standalone_install.py::test_agent_sessions_is_default_on_component tests/test_standalone_install.py::test_standalone_installer_delegates_lmstudio_serving tests/test_standalone_install.py::test_setup_dependency_installs_even_with_no_components_selected -q`: exit 0; 3 passed.
- Baseline AST scan of `tests/test_rate_limit_start.py`, `tests/test_rate_limit_startup.py`, `tests/test_standalone_install.py`, and `tests/conftest.py`: no Python expected-exception blocks were present at baseline.

In the current feature tests, the missing-prerequisite rejection is non-mutating and is followed by the public `--detect` query. The new component regression uses a temporary target home and records `systemctl` calls, so it does not enable a service in the active user session.

## Retained tracker exception audit

`tests/test_agent_sessions.py` was run only for three restore-on-boot regressions; its tracker module is unchanged by this installer feature. The complete file scan found these eight exception blocks:

| File/test/exception line | Expected exception/input | Successful public seed | First following assertion | Concrete exemption |
| --- | --- | --- | --- | --- |
| `test_exec_agent_command_wraps_covered_kinds`, 966 | `SystemExit(0)` after valid provider dispatch | N/A: valid intercepted launch | Lines 973-975 assert exit code, kind, and project path | Successful process exit; no persistent state mutation |
| `test_exec_agent_command_wraps_grok_in_tmux_with_worktree`, 995 | `SystemExit(0)` after valid Grok dispatch | N/A: valid intercepted launch | Lines 1002-1008 assert exit code, kind, path, and log | Successful process exit; no persistent state mutation |
| `test_raw_launch_routes_a_native_wrapper_through_tmux`, 1031 | `SystemExit(0)` after valid raw-launch routing | N/A: valid intercepted launch | Lines 1039-1048 assert exit code and captured launch fields | Successful process exit; no persistent state mutation |
| `test_raw_launch_executes_informational_probes_without_lifecycle`, 1158 | `SystemExit(0)` after a valid informational probe exec | N/A: valid intercepted command | Lines 1166-1173 check exit code, executable, argv, and environment | Successful process exit; no persistent state mutation |
| `test_transfer_receiver_wraps_when_source_session_marker_is_inherited`, 1336 | `SystemExit(0)` after valid transfer receiver dispatch | N/A: valid intercepted launch | Lines 1355-1363 check exit code, wrapped environment, and log | Successful process exit; no persistent state mutation |
| `test_prune_sessions_aborts_when_no_keep_target`, 2226 | `PruneNoCurrentSession` for a prune with no current tmux session | Existing test fixture calls `record_session` before rejection | Line 2228 checks `list_sessions()` still contains one session | Existing tracker test uses direct fixture state; its read proves preservation, and pruning is outside this installer feature |
| `test_session_exec_strips_double_dash_before_agent_command`, 3833 | `SystemExit(0)` after valid mocked command execution | N/A: valid intercepted command | Line 3835 checks the captured command | Successful process exit; no persistent state mutation |
| `test_native_launch_applies_history_defaults_without_changing_prompt`, 4108 | `SystemExit(0)` after valid mocked native launch | N/A: valid intercepted launch | Lines 4112-4124 check exit code, command, and environment | Successful process exit; no persistent state mutation |
