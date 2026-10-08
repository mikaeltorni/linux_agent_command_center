# Native workflow instruction delivery

Run from the ACC task checkout:
`env -u ACC_CODEX_INSTANCE /home/mk/projects/agent_command_center/.venv/bin/python -m pytest tests/test_workflow_instruction_delivery.py tests/test_programming_prompts.py -k "not test_retired_generic_cleanup_survives_deleted_source"`.

| Public interface | Behavior | Executable case and independent expectation |
| --- | --- | --- |
| programming_prompts.apply_action(enable/rebuild) | Every harness receives selected workflow body and activation header | test_selected_workflow_is_native_and_survives_rebuild: workflow policy, explicit selection activation, startup requirement and saved selection survive rebuild |
| programming_prompts.apply_action(enable) | Registered Codex homes | Same case: account-2 and primary native AGENTS.md both carry workflow content |
| programming_prompts.skill_in_use | Missing account global instructions | test_missing_account_instructions_are_detected_and_repaired: returns False before enable, True after; restored account text contains workflow body |
| programming_prompts.annotate_prompt_with_selected_skills | User task remains intact | First case: task has no automatic skill preamble |

Temporary homes and settings isolate every case. The synthetic source body
specifies the startup behavior independently; the production snapshot builder
owns the explicit-activation header. Existing selector tests cover malformed
selectors and supported action shapes. These checks verify delivery, not LLM
obedience. Live rollout inspection found the header and full workflow policy
in all five new sessions; two had not saved their plans.

The excluded retired generic cleanup case fails identically on the unchanged
live branch: a copied Claude skill remains after its source is deleted. No
production instruction-delivery code changed in this verification revision.
