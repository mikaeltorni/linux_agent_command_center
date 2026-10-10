# Healthy reset countdown coverage

Original capability sentence: `the timer should start ticking, I havent done ca2 instances at all.`

The public observer for this Feature is `rate_limit_timer.terminal_banners_for_entries`, the banner source consumed by the ACC terminal display. There is no new CLI grammar, operand, dispatcher, or user-facing command, so command-shape, conversion, and resource-rejection cells do not apply. Live validation must use the existing registered `cx2` pane/account and must not invoke `ca2`.

| Operation / case | Concrete input | Expected public result | Runnable assertion |
| --- | --- | --- | --- |
| Healthy Codex instance 2 | Two account rows; selected account 1 has a distinct reset, pinned instance 2 has healthy 5h and weekly reset timestamps | `CX2 · 5h reset`, deadline from account 2's nearer reset, purple, `limited=False`; rendered timer changes at a later time | `tests/test_rate_limit_live_countdown.py::test_instance_two_healthy_banner_has_a_ticking_reset_countdown` |
| Healthy single-login harness boundary | Enabled Grok weekly window below 100% with a future reset | Existing `GK1` identity-only banner, deadline 0, purple, `limited=False` | `tests/test_rate_limit_live_countdown.py::test_healthy_single_login_harness_banner_remains_identity_only` |
| Missing reset timing | Healthy instance 2 window without `resets_at` | Static `CX2`, deadline 0, `limited=False` | `tests/test_rate_limit_live_countdown.py::test_healthy_banner_without_future_reset_remains_static` |
| Existing limited behavior | Exhausted-window and credit-block cases already covered in retained timer suite | Existing reset text, deadline, and limited state remain intact | `tests/test_rate_limit_timer.py::test_timer_appears_only_once_a_window_is_exhausted`, `::test_codex_instance_and_rate_limit_share_one_top_left_banner`, and credit-block tests |

Baseline runner: `python3 -m pytest tests/test_rate_limit_live_countdown.py -q`.

## Owner inventory

| Decision | Existing owner/source | Current owner after this Feature | Shared owner used by every affected path or difference |
| --- | --- | --- | --- |
| Read the poller's JSON and locate a supported CLI | `read_status` (status file parse/cache); `KIND_TO_CLI` in `timer_for_kind` | unchanged | All banner paths continue to consume the same poller document and CLI mapping. |
| Resolve the terminal's Codex login | `instance_entry` in `timer_for_kind` | unchanged | Every account-specific terminal still scopes its own row before reading windows. |
| Pick the next supported reset and calculate available percent | `select_window`, `percent_left`, `reset_passed` | unchanged | Both healthy countdowns and exhausted-window countdowns use this one selection path. |
| Decide whether the window blocks work | `credit_blocked` and `timer_for_kind` | `timer_for_kind` | `include_healthy` only controls whether a healthy selected reset is returned; it does not change `exhausted` or the limited flag. |
| Map status rows to per-terminal timers | `timers_for_entries` | `timers_for_entries` with default `include_healthy_codex=False` | Rate-limit consumers retain the blocked-only default; the terminal identity-banner dispatcher opts into healthy reset timing for Codex accounts, while healthy single-login harness labels stay identity-only. |
| Compose the terminal identity and countdown | `terminal_banners_for_entries` | `terminal_banners_for_entries` | It displays the chosen reset timer but keeps healthy purple styling and `limited=False`; blocked windows retain their gradient and limited signal. |

Expected-exception inventory: AST enumeration of `tests/test_rate_limit_timer.py` and `tests/test_rate_limit_live_countdown.py` found zero expected-exception blocks. These are pure display/status mapping checks; the Feature adds no mutable command or rejection behavior.
