# Trailing title override coverage

## Shared prompt parsing and title behavior

| Input path | Public input | Expected behavior | Saved assertion |
| --- | --- | --- | --- |
| Supplied title | `ca repair the test -t "user picked title"` | Strip `-t` and its multiword value from the launched prompt, use that text as the terminal/session title, and do not invoke AI title summarization. This revision preserves the supplied casing. | `tests/test_agent_tracker_runtime.py::test_codex_title_override_uses_trailing_multiword_title_without_summarizing` |
| Empty title | `ca repair the test -t` | Treat the override as empty, strip the marker from the launched prompt, and retain the generated-summary path. | `tests/test_agent_tracker_runtime.py::test_empty_trailing_title_override_keeps_summary_generation` |
| No title option | `ca fix tests` | Retain the existing generated-summary behavior. | `tests/test_agent_tracker_runtime.py::test_ca_sets_terminal_title_from_prompt_summary` |

## Validation classes

| Operation | Input class | Applicability and observation |
| --- | --- | --- |
| Shared trailing `-t` parser | Missing value after `-t` | Accepted as an empty override because the request says only nonempty content replaces the summary; checked by `test_empty_trailing_title_override_keeps_summary_generation`. |
| Shared trailing `-t` parser | Extra title words | Accepted as part of the title value; the multiword test checks the resulting title and that those words are absent from the agent prompt. |
| Shared trailing `-t` parser | Numeric conversion / domain validation | Not applicable; the title is text and has no numeric conversion or domain rule. |
| Agent launch | Empty prompt, unknown command, fixed-argument count | Unchanged by this title extraction; no new rejection path is introduced. Existing parser and launch checks remain in the accumulated runtime suite. |
| Agent launch | Rejection without mutation | Not applicable to the title parser: this change introduces no rejection or mutable domain operation. |

## Runner

Run the current title checks with `uv run --no-sync pytest -q tests/test_agent_tracker_runtime.py -k title` and the parser/dispatcher checks with `uv run --no-sync pytest -q tests/test_openrouter_dispatch.py tests/test_nvidia_dispatch.py tests/test_chained_selectors.py`. Both commands use the configured `tests/` directory and isolated state from `tests/conftest.py`. The broader `uv run --no-sync pytest -q tests/test_agent_tracker_runtime.py` run produced 183 passes and two skill-injection failures; both failures reproduced against the base script.
