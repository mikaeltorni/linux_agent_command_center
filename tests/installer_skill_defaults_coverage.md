# ACC programming-skill default coverage

| Behavior | Saved assertion | Independent expected result |
| --- | --- | --- |
| Fresh installer environment with no override | `test_installer_baseline_includes_evaluation_verified_skills`, empty override case | All nine positively evaluated real V2 policies are selected. |
| Explicit installer override | `test_installer_baseline_includes_evaluation_verified_skills`, `v2:workflow` case | The caller's override remains unchanged. |
| Installer component fallback | `test_installer_baseline_includes_evaluation_verified_skills`, `installer/components.sh` assertion | The postflight fallback matches the standalone installer default. |
| Evaluation control policy | Same test's `logging-vague` assertion | The deliberately vague logging control is absent from production defaults. |
| Postflight selection command | `test_prompt_postflight_retires_generic_before_selecting_independent_skills` | ACC invokes the skill selector with the complete default list, then rebuilds instructions. |

Run the saved checks from the ACC repository root with:

```bash
python3 -m pytest -q tests/test_standalone_install.py::test_installer_baseline_includes_evaluation_verified_skills tests/test_standalone_install.py::test_prompt_postflight_retires_generic_before_selecting_independent_skills
```

`debug_logs` remains explicitly selectable but stays out of this baseline until its focused positive evaluation has a recorded result.
