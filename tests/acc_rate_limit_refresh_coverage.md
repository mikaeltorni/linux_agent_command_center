# ACC rate-limit refresh coverage

## Feature

Original capability sentence: I tried to run it like two times now and it doesn't refresh instance two.

User scope: refresh every enabled harness published by the status poller and every registered Codex account through the shared ca/cx instance path. Final live verification must show the all-harness poller tick and probe launch for registered instance 2 (cx2's account); do not create or launch ca2 separately.

Allowed public forms: acc s and acc s -nn. Future README edits remain deferred until this Feature and its commit delivery finish.

## Gate A: command coverage

| Operation | Success and boundary assertions | Missing operand | Extra operand | Conversion and domain/resource cases | Actual owner or inapplicable reason |
| --- | --- | --- | --- | --- | --- |
| acc s | tests/test_acc_rate_limit_refresh.py:86-101, calls at 96-97 and assertions at 99-101; repeated acc s and acc s -nn refresh all harnesses and IDs 1, 2, 3. Instance routing reaches `_spawn_rate_limit_probe` at 159-213 and asserts `ACC_CODEX_INSTANCE=2` at 201 | Inapplicable: s has no required positional operands | tests/test_acc_rate_limit_refresh.py:231-245, asserts SystemExit 2 at 240-242 for s extra | Poller missing/nonzero: 105-120, expected 1 at 117 when missing; 123-138, expected 1 at 135 on poller error. Account 2 spawn failure: 141-156, expected 1 at 153 while continuing all IDs. Non-Git project: 216-228, expected 2 at 225 with no side effects. | Existing s parser owns shape and -nn; new status-poller operation owns full harness refresh; registered-instance operation owns ca/cx account probes; root guard remains the universal project requirement. |
| acc s -nn | tests/test_acc_rate_limit_refresh.py:96-101; third call at 96 verifies acc s -nn refreshes the same provider set | Inapplicable: s has no required positional operands | tests/test_acc_rate_limit_refresh.py:231-245, asserts SystemExit 2 at 240-242 for s -nn extra | Same shared poller/resource/account owners as acc s | Existing _add_note_flags parser owner and shared s operation. |
| acc help s | tests/test_acc_rate_limit_refresh.py:279-296, public help result at 289 and refresh-scope/`acc s -nn` assertions at 291-293 | N/A: informational topic | N/A: help accepts only an optional topic | No refresh operation is dispatched | Shared help renderer reads `MANAGEMENT_COMMANDS`, `MANAGEMENT_EXAMPLES`, and the live s parser. |
| acc with no selector | tests/test_acc_rate_limit_refresh.py:264-276, help result and Usage assertion at 272-273 | Not a rejecting form: root parser intentionally defaults to cmd_help | Not applicable: no selector was supplied | No operation is dispatched | Existing root parser sets cmd_help by default. |
| acc not-a-command | tests/test_acc_rate_limit_refresh.py:248-261, asserts SystemExit 2 at 256-258 | N/A: selector is unknown | N/A: command shape cannot be parsed | No operation is dispatched | Shared argparse dispatcher owns unknown selectors. |

No numeric operands are accepted, so numeric conversion and numeric-domain cases are inapplicable. The s command is stateful because it starts probe sessions and triggers one poll tick; it has no public query for probe-session state. Tests therefore assert the public exit code and mock only external process launches.

## Owner inventory before implementation

| Decision | Existing owner/source | Current owner | Shared owner called by every affected operation, or difference |
| --- | --- | --- | --- |
| Raw selector and optional -nn token parsing | scripts/codex-agent-tracker: _build_parser, parse_args | Shared parser | Keep parsing in argparse; no raw command inspection is added. |
| All enabled harness usage collection | Sibling linux_taskbar_agentic_coding_cli_status_bar/src/main.rs: --once calls poll_once across configured collectors | Poller owns source collection and account publication | New ACC helper invokes the existing installed agentic-cli-status --once interface; do not copy collector logic into ACC. |
| Codex account list and account-id validation | scripts/codex-agent-tracker: list_instances and current cmd_rate_limit_start loop | Existing s loop | Extract iteration and failure accounting into an operation helper; retain every registered valid id, including id 2. caN and cxN share the same Codex account id. |
| Individual probe launch and cleanup | scripts/codex-agent-tracker: _spawn_rate_limit_probe | Existing probe helper | Retain the isolated quiet tmux child; its ACC_CODEX_INSTANCE value pins the account. |
| Public command success/failure | scripts/codex-agent-tracker: cmd_rate_limit_start currently returns 0 after the loop even when a spawn returns false | Current dispatcher masks incomplete refresh | Dispatcher combines poller and account-probe operation results and returns nonzero if a required refresh operation fails. |
| Project root validity | scripts/codex-agent-tracker: require_git_project_root | Shared launch guard | Keep the current universal guard before side effects. |

## Gate B: expected-exception inventory

The baseline AST scan used every test file containing the actual scripts/codex-agent-tracker path. No expected-exception blocks exist in tests/test_rate_limit_start.py. The new parser rejection bodies above are stateless: argparse rejects before the poller or probe operation runs, and the command exposes no probe-state query. Existing retained tracker-module exception blocks are unrelated to s refresh; no new read-only command or value view is added by this Feature.

| File/test/exception line | Rejected input | Public seed | First following public assertion or concrete exemption |
| --- | --- | --- | --- |
| tests/test_agent_sessions.py:test_prune_sessions_aborts_when_no_keep_target:2226 | PruneNoCurrentSession | Existing test seeds its own session data before prune | Existing public list_sessions count assertion follows; pruning ownership is unrelated to acc s. |
| tests/test_agent_sessions.py:966,995,1031,1158,1336,3833,4108 | Wrapped launches or session-exec SystemExit paths | Each test supplies its own mocked launch arguments | These are successful exec/parser checks or session-exec shape checks; no acc s probes are created, and this Feature adds no probe-state query. |
| tests/test_agent_tracker_runtime.py:229,370,2423 | Claude child launch, Claude direct fallback, mutually exclusive goal flags | Each test uses isolated env/arguments | Different command owners; no account-probe state is affected and no query is added. |
| tests/test_chained_selectors.py:90,238 | Existing selector validation failures | Parser-only calls | Stateless parser rejections before command dispatch; no probe state exists. |
| tests/test_codex_account_instances.py:187,218,360,617 | Remove primary, unknown instance resolution, invalid metadata/ca9 | Tests use temporary account homes or parser-only calls | Account registry mutation/selection owners are outside s; no registry operation is changed. |
| tests/test_grok_integration.py:390 and tests/test_grok_wrapper_lifecycle.py:120 | Successful wrapped Grok launches | Each test seeds fake launch env/commands | Different harness launch owner; no probe state is affected. |
| tests/test_image_inputs.py:140,161 | Invalid image and missing image | Isolated file/argument inputs | Image parser/capture owner is unrelated; no probe state is affected. |
| tests/test_phrase_automation_commit_integration.py:727 | Unsupported no-note spelling in another parser check | Parser-only call | Existing command option test; s retains its own -nn parser option. |
| tests/test_acc_token_usage.py:365 | Invalid rate-window duration | Stateless conversion/value assertion | Token usage calculation is unrelated to status refresh. |
| tests/test_summary_command.py:48 | Rename operand shape | Parser-only call | Session summary command grammar is unrelated to s. |
| tests/test_task_time_estimation.py:63,73 | Invalid calibration samples | Test-owned in-memory calibration | Task-time estimator is unrelated to s. |
| tests/test_programming_prompts.py:268,352,636,660 | Invalid skill selections/source state | Isolated temporary homes and settings | Prompt installer owner is unrelated to s. |
| tests/test_acc_rate_limit_refresh.py:test_acc_s_rejects_extra_operands:240 and test_acc_rejects_an_unknown_command:256 | Extra operands and unknown selector | No mutable seed required | Parser rejects before side effects; no probe-state query exists. |

## Original failure evidence and baseline

No original acc s failure log was available. The tracker events.log was last modified 2026-06-05 and contains no rate-limit probe entries; the user report is the only contemporaneous failure evidence. On 2026-10-10 the running status document published Codex instance rows 1, 2, and 3, and the tracker service was active. Expanded baseline command: python3 -m pytest tests/test_acc_rate_limit_refresh.py tests/test_rate_limit_start.py tests/test_rate_limit_timer.py -q; exit 1, 6 failed and 35 passed. Five reproduce the missing all-harness poll call or false success when refresh work fails (including the instance-2 route check, which confirms its account pin before detecting the missing poll); the sixth confirms `acc help s` omits the refresh scope.
