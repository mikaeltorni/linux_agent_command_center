# Composed selector coverage

Runner: from the project root, `env -u ACC_CODEX_INSTANCE python3 -m pytest -q tests/test_chained_selectors.py tests/test_agent_models.py tests/test_acc_help.py`.
The autouse project fixtures isolate tracker state and prevent audio; the tracker fixture loads fresh dispatcher globals per case. No real agents, GUI or network are launched.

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

Model operands are strings, so numeric conversion and domain ranges are inapplicable. REMAINDER prompts accept extra words; they are not extra-operand errors. No application state query is exposed by argument parsing; rejected parsing has no external effects.
