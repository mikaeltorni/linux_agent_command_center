# Composed selector coverage

Runner: from the project root, `ACC_CODEX_INSTANCE=1 python3 -m pytest -q tests/test_chained_selectors.py tests/test_agent_models.py tests/test_acc_help.py`.
The autouse project fixtures isolate tracker state and prevent audio; the tracker fixture loads fresh dispatcher globals per case. No real agents, GUI or network are launched.

To verify installed modules with the same public checks: `ACC_SELECTOR_SCRIPT="$HOME/.local/bin/codex-agent-tracker" ACC_CODEX_INSTANCE=1 python3 -m pytest -q tests/test_chained_selectors.py`.
To repeat mutable checks in one process: `ACC_CODEX_INSTANCE=1 python3 -m pytest -q --keep-duplicates tests/test_chained_selectors.py tests/test_chained_selectors.py`.

The broader existing integration suite has a baseline failure in `test_cmd_launch_opencode_uses_native_skill_command` (its skill annotation expectation fails on the pre-change live branch too); the selector suite does not skip any selector checks.

| Public path | Success / boundary / rejection | Executable assertion |
| --- | --- | --- |
| Existing catalog launch/resume/commit commands | bare and single-dash h/m selectors; joined prompt | `test_combined_selectors`: exact id, effort and independently expected prompt |
| Parser shared shape | unknown operation, missing --model operand, unknown dashed selector | `test_parser_rejections`: exit 2; parsing has no state mutation |
| Shared effort selection | combined + explicit conflicting efforts, in both orders | `test_parser_rejections`: exit 2 |
| Prompt boundary | after first prompt token or --; unknown bare token | `test_selector_boundaries`: literal prompt preserved |
| Option operand boundary | --model solh, -nn before selector | `test_selector_boundaries`: literal explicit model and parsed selector |
| Compatibility | -sol -h, no-argument launch and root invocation | `test_selector_boundaries`: unchanged result; root accepts an absent command |
| Typed catalog | exact suffix precedence; Sol max, Grok 4.5 high, Composer no effort, unknown runtime/model fallbacks | `test_catalog_class_support`: independent effort tuples and clamping results |
| Every harness frontend | launch, resume, all-repo picker, commit; configured Local/Cline/OpenCode model aliases | `test_every_harness_parser`: exact model, tier, prompt and no-prompt form |
| Runtime and Local queue | native model/effort flags and persisted queue fields | `test_every_harness_runtime`: captured actual argv, nontrivial prompt, saved model/effort |
| Every command validation | missing model operand; unknown dashed selector; conflicting efforts in both orders | `test_every_harness_validation`: exit 2, no captured external calls |
| Numbered aliases | ca/cx/cr/cac accounts 1–9 | `test_numbered_selectors`: exact instance, persistence, model and medium tier |
| Native pickers | Claude cross-repo, Cline history, Grok interactive, OpenCode no-prompt resume | `test_native_pickers_forward_selectors`: selected id and native effort flags |
| Effective support | Sol ultra clamps max, Grok 4.5 xhigh clamps high, Composer drops effort | `test_runtime_support_limits`: independently expected captured argv |
| Future models | add only ModelSpec, including aliases and exact runtime ids | `test_future_model_needs_only_catalog_entry`: parser, rendered help, captured argv and support tuple |
| Future efforts | add only ReasoningEffort | `test_future_effort_needs_only_effort_definition`: composed/standalone flags, transfer normalization and help description |
| Collision | exact solh model spelling vs sol+h | `test_model_spelling_wins_suffix_collision`: exact dashed selection wins, bare model spelling stays prompt text |
| Existing commit/queue behavior | qac retains low default; busy qr carries selected model and medium effort | `test_retained_defaults_and_busy_queue`: exact default and captured queue kwargs |
| Transfer catalogs | new configured Local/Cline/OpenCode catalogs replace their formerly absent rows | `test_transfer_model_options_use_shared_provider_catalogs` in `test_worktree_transfer.py`: resolved configured ids and selected labels; absence expectation last valid in a405b8f |

Model operands are strings, so numeric conversion and domain ranges are inapplicable. REMAINDER prompts accept extra words; they are not extra-operand errors. No application state query is exposed by argument parsing; rejected parsing has no external effects.

Generated provider defaults: `tests/test_provider_model_defaults.py::test_generated_provider_model_default` exercises Local, tracked/plain OpenRouter and tracked/plain NVIDIA launchers with fresh temporary homes and a captured native argv, both with and without an explicit override and with a foreign installer CODEX_HOME. The captured native environment must use the provider-specific home. The native CLI receives a config model fallback and exactly one explicit `-m` when requested. No native agent, LM Studio or user service is started. Run with `python3 -m pytest -q tests/test_provider_model_defaults.py`.

Native parser smoke check (offline): `~/.local/share/linux_codex_claude_code_setup/npm/bin/codex -c 'model="fixture-default"' -m fixture-selected completion bash` succeeds; the former duplicate `-m` form exits 2. Broader tracker/transfer suites should run in separate pytest processes: an existing transfer fixture leaves ACC_CODEX_INSTANCE set to 2.
