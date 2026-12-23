# Develop and test Agent Command Center

Checks, logging rules, and test tools for contributors.

[Back to the README](../README.md)

- [Function documentation](#function-documentation)
- [Release checks](#release-checks)
- [Logging and debugging](#logging-and-debugging)
- [TTS development overlay](#tts-development-overlay)
- [Desktop placement and workflow checks](#desktop-placement-and-workflow-checks)

## Function documentation

Every Python function, including test helpers, must have a concise docstring
that states its responsibility. Every shell function must have a concise
responsibility comment immediately above its definition. The test suite
enforces both requirements in `tests/test_function_documentation.py`.

## Release checks

Run the locked test environment with `uv run --locked --extra test pytest -q`.
The AFK dashboard tests need the Cairo and Pango runtime libraries. Without
`python3-tk`, they use the stand-in in `tests/stubs/tkinter`, and tests that
open a real window are skipped.

Run `python3 -m pytest -q -s tests/test_harness_startup.py` to time launch
through the shared dispatcher into a dummy runtime. The check uses isolated
tmux sessions and a simulated slow title helper. It exercises all nine
launcher families with zero model calls. The Codex case selects GPT-6 Luna
and low reasoning.

```bash
python3 tests/check_standalone_support.py
bash tests/check_mt_stack_install.sh /path/to/mt_stack /path/to/programming_prompts
```

The second check uses the real installers with a temporary home and fixture
providers. It exercises workstation preview, installation, reconfiguration,
and installed CLI help and session listing.

The native workstation check ran on Ubuntu 24.04.5 with GNOME on X11. It
verified Node.js 22 provisioning, the tracker service and monitor tmux session,
and version commands for Codex, Claude Code, Cline, Grok, opencode, and Vibe.
It exercised package installation without provider credentials. The local
Codex fork builds from source by default. Allow time and memory for Cargo,
or consult Linux CLI Setup for the prebuilt npm option.

## Logging and debugging

- Tracker lifecycle and diagnostic events go through `append_log()` and are
  written to `.log/events.log` with timestamps.
- TTS generation and playback diagnostics go through `append_voice_log()` and
  are written to `.log/voice.log`.
- Python setup tools use their leveled `log()` or `_log()` helper for
  diagnostics; normal command output remains on stdout and warnings/errors go
  to stderr.
- Shell installation code uses the shared `log`, `msg`, `timed_start`, and
  `timed_end` helpers instead of ad hoc debug output.
- Log messages should identify the operation and include relevant identifiers,
  status codes, paths, or exception text. Do not log credentials, tokens, or
  complete environment payloads.

## TTS development overlay

Run tests:

```bash
python3 -m pytest -q
python3 tests/test_activation_module.py
python3 tests/test_standalone_install.py
bash -n scripts/install_standalone.sh lib/codex_agent_tracker.sh scripts/agent-command-center
```

The Grok goal-clock regression and retained timer checks can be run with
`.venv/bin/python -m pytest -q tests/test_grok_goal_clock.py tests/test_active_task_clock.py tests/test_agent_status_publisher.py tests/test_padded_pane_status.py tests/test_agent_run_start.py tests/test_acc_model_status_bar.py`.
The cases and expected observations are recorded in
[Grok goal-clock coverage](../tests/grok_goal_clock_coverage.md).

The compact-pane regression checks cover Grok subagent waits, taskbar counts,
running timers, completed output, and historical markers:

```bash
env -u ACC_CODEX_INSTANCE .venv/bin/python -m pytest -q tests/test_padded_pane_status.py
```

Saved image-session resumes, the native argument-parser reproducer, and related
session behavior are checked with:

```bash
.venv/bin/python -m pytest -q tests/test_session_image_resume.py tests/test_agent_sessions.py tests/test_padded_pane_status.py
```

Grok launches through `ga`, `gr`, `gra`, `gac`, or bare `grok` retain ACC's
registered run token through the generated wrapper. Native `UserPromptSubmit`
and parent `Stop` hooks forward to `agent-command-center turn-start` and
`turn-complete`, producing one start/finish pair per turn, including follow-up
prompts. A one-use wrapper ownership marker is consumed before native Grok
runs, so nested agents stay suppressed and cannot complete their parent.
Informational commands remain silent. Existing Grok processes keep their
inherited environment until the conversation is resumed under the updated
wrapper; updating the installer does not change that live environment.

Run the isolated generated-wrapper regression with:

```bash
env -u ACC_CODEX_INSTANCE .venv/bin/python -m pytest -q tests/test_grok_wrapper_lifecycle.py
```

It executes the real generated launcher and public tracker hook commands with
an isolated native CLI stand-in and captured TTS calls. Cases and retained
checks are recorded in [Grok wrapper lifecycle coverage](../tests/grok_wrapper_lifecycle_coverage.md).
After changes to the wrapper, rerun the installer to regenerate it and restart
`agent-command-center-tmux.service`.

The pytest session hook mutes tracker announcements and disconnects tests
from the invoking desktop. It clears inherited window IDs, Kitty control
settings and display connections so a simulated launch cannot move the
terminal you are typing in. Normal ACC launches still follow project
workspace and monitor assignments.

Run the placement isolation checks from the project root with

```bash
.venv/bin/python -m pytest -q tests/test_test_environment.py tests/test_agent_sessions_create_wrap.py
```

Tests that start their own Xvfb server can set `DISPLAY` in a fixture.
For GUI checks that need an existing window manager, set the pytest-only
`ACC_TEST_X11_DISPLAY` to a disposable X11 display for that command.
For example, if a private GNOME test session runs on Xvfb display `:199`,
use `ACC_TEST_X11_DISPLAY=:199 .venv/bin/python -m pytest -q tests/test_help_overlay_window.py`.
Never point this variable at your working desktop.

After editing `scripts/codex-agent-tracker` or imported runtime modules, update the installed copy and restart the user tracker service:

```bash
cp scripts/codex-agent-tracker "$HOME/.local/bin/codex-agent-tracker"
cp scripts/agent_command_center_activation.py "$HOME/.local/bin/agent_command_center_activation.py"
chmod +x "$HOME/.local/bin/codex-agent-tracker"
systemctl --user restart agent-command-center-tmux.service
```

Verify:

```bash
grep 'agent_command_center_activation' "$HOME/.local/bin/codex-agent-tracker"
ps aux | grep codex-agent-tracker | grep -v grep
```

## Desktop placement and workflow checks

Automatic project workspace/monitor placement from terminal commands runs in the
background: it moves and tiles the terminal without activating its workspace.
Monitor/tiling requires the current MonitorWindowHotkeys extension, whose
`PerformWindowAction` API targets the terminal XID directly. An unavailable API
logs a placement failure without falling back to a workspace-changing activation.

`acc pp status --skill worktree --check -ca` verifies current instruction blocks
and native skill files in every registered Codex account. A saved enabled
selection alone does not pass: missing files, broken links, and stale copies
require reapplication with `acc pp enable --skill v2:worktree`.
