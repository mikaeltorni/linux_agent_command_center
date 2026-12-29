# ACC environment variables

The complete variable reference. Most people need only the short table in the [README](../README.md#configuration).

[Back to the README](../README.md)

- [Variables owned by ACC](#variables-owned-by-acc)
- [Common environment overrides](#common-environment-overrides)
- [Installer variables](#installer-variables)
- [Agent and voice variables](#agent-and-voice-variables)
- [Current project variables](#current-project-variables)

## Variables owned by ACC

All environment variables owned by this repository use the `ACC_` prefix.
They were renamed from the legacy `AGENT_COMMAND_CENTER_*` and `CODEX_AGENT_*`
names to `ACC_*` (for example `AGENT_COMMAND_CENTER_SESSIONS` → `ACC_SESSIONS`,
`CODEX_AGENT_TRACKER_STATE_DIR` → `ACC_TRACKER_STATE_DIR`). Before the installer
writes `~/.config/codex-agent-tracker/env` (sourced from `~/.bashrc`), it prints
a notice when a variable already exists in the current environment, `~/.bashrc`,
`~/.profile`, `~/.zshrc`, `/etc/environment`, the systemd user environment, or
the existing env file (see `acc_env_notices` in `lib/codex_agent_tracker.sh` and
the `ACC_SESSIONS*` notices in `lib/agent_sessions.sh`).

The table below lists the owned variables; the most common shell overrides are
also summarized under [Configuration](#common-environment-overrides).

| Variable | Meaning | Default | Where read/written |
| --- | --- | --- | --- |
| `ACC_DIR` | ACC checkout the installed wrappers/services run from | installer `SCRIPT_DIR` | `scripts/install_standalone.sh`, `lib/codex_agent_tracker.sh` |
| `ACC_COMMAND` | command-center binary name | `agent-command-center` | `lib/codex_agent_tracker.sh` |
| `ACC_SERVICE_NAME` | ACC systemd user unit | `agent-command-center-tmux.service` | `lib/codex_agent_tracker.sh`; written to tracker `env` file |
| `ACC_STATE_DIR` | ACC state directory | `ACC_TRACKER_STATE_DIR` | `lib/codex_agent_tracker.sh`; written to tracker `env` file |
| `ACC_TMUX_SESSION` / `ACC_TRACKER_TMUX_SESSION` | ACC tmux session / tracker tmux session | `agent_command_center` / `codex_agents` | `lib/codex_agent_tracker.sh`; written to tracker `env` file |
| `ACC_TRACKER_COMMAND` / `ACC_TRACKER_SERVICE_NAME` | tracker binary / user unit name | `codex-agent-tracker` / `codex-agent-tracker-tmux.service` | `lib/codex_agent_tracker.sh`; written to tracker `env` file |
| `ACC_TRACKER_STATE_DIR` | tracker state root (sessions, workflow, history) | `~/.local/state/codex-agent-tracker` | `scripts/codex-agent-tracker`, `lib/*`, `scripts/*.py`; written to tracker `env` file |
| `ACC_PYTHON_UNICODE_VERSION` | Python Unicode data selected for standalone native session TSV arrays/objects | No fallback: `15.0.0`, `15.1.0`, or `16.0.0` when required; Python native delegation sets `unicodedata.unidata_version` | `src/tracker/sessions.rs`, `src/pytext.rs`; `scripts/cat_mgmt_cmds.py` writes the running value for native children |
| `ACC_TRACKER_STATUS_COMMAND` / `ACC_TRACKER_MONITOR_COMMAND` / `ACC_TRACKER_RESTART_COMMAND` | shell commands baked into the tracker env file | `codex-agents-status` / `tmux attach …` / `systemctl --user restart …` | written to tracker `env` file in `lib/codex_agent_tracker.sh` |
| `ACC_HARNESS_REFRESH_SERVICE_NAME` | boot unit that rebuilds harnesses | `acc-harness-refresh.service` | `lib/codex_agent_tracker.sh`, `lib/agent_sessions.sh` |
| `ACC_QWEN_PARALLELISM` | concurrent Local/Qwen turns | `1` | `lib/codex_agent_tracker.sh`; written to tracker `env` file |
| `ACC_QWEN_HANDOFF_DELAY` | delay before Qwen handoff | — | `lib/qwen_codex.sh` |
| `ACC_SESSIONS` / `ACC_SESSIONS_RESTORE_ON_BOOT` | session wrap on/off; restore at boot | `1` / `0` | `lib/agent_sessions.sh`, `lib/codex_agent_tracker.sh`; written to tracker `env` file |
| `ACC_SESSION_RUN` / `ACC_RAW_LAUNCH` / `ACC_SKIP_TRACKER` | launch-mode flags for wrappers | `0` | `lib/*_wrapper.sh`, `scripts/*.py` |
| `ACC_TTS_SPEED` / `ACC_TTS_VOLUME_PERCENT` | default Kokoro speed / volume (ATTS_* wins) | `1.5` / `1000` | `lib/codex_agent_tracker.sh`; written to tracker `env` file when overridden |
| `ACC_TTS_*` | other TTS knobs (voice etc.) | per engine | `lib/*`, `scripts/cat_tts.py` |
| `ACC_ANNOUNCE_DEDUP_SECONDS` / `ACC_ANNOUNCE_WORKSPACE` | announcement de-dup window / workspace announcements | — | `scripts/agent_status_publisher*.py` |
| `ACC_INSTALL_LMSTUDIO` / `ACC_INSTALL_TTS_ANNOUNCEMENTS` | installer component toggles | `0` | `installer/components.sh`, `scripts/install_standalone.sh` |
| `ACC_KITTY_BACKGROUND_LOGO` / `ACC_KITTY_BACKGROUND_LOGO_OPACITY` | Kitty console background logos | `1` / `0.16` | `scripts/kitty_background_logo*.py` |
| `ACC_USE_EXTERNAL_KITTY_DESCRIPTION` | use kitty-terminal-description for titles | `1` | `lib/*`, `scripts/*` |
| `ACC_LOG_DIR` / `ACC_MONITOR_COMMAND` / `ACC_TMUX_KEEPALIVE_SECONDS` / `ACC_PASTE_CONTINUE_TIMEOUT` | logging dir / monitor cmd / keepalive / paste timeout | per install / `10` / `0.08` | `lib/*`, `scripts/*` |
| `ACC_RUN_ID` / `ACC_FEATURE_KEY` / `ACC_LABEL` / `ACC_INSTANCE` / `ACC_DISPLAY` | per-launch tracker metadata passed through the launch env | per launch | `lib/*_wrapper.sh`, `scripts/cat_launch_meta.py`, `scripts/codex-agent-tracker` |
| `ACC_MODEL_NAME` / `ACC_MODEL_EXPLICIT` / `ACC_LMSTUDIO_MODEL` / `ACC_QWEN_CONSOLE_MODEL` / `ACC_REASONING_EFFORT` | model selection for tracked launches | per provider | `lib/codex_wrapper.sh`, `lib/qwen_codex.sh`, `lib/*_codex.sh`, `scripts/*.py` |
| `ACC_AGENT_PROJECT_NAME` / `ACC_PROJECT_PATH` | project name/path passed to the tracker | per launch | `lib/*_wrapper.sh`, `scripts/cat_launch_meta.py` (renamed from `CODEX_AGENT_PROJECT_NAME` to avoid colliding with the existing `ACC_PROJECT_NAME` checkout variable) |
| `ACC_QUEUE_ID` / `ACC_COMPLETION_MESSAGE` / `ACC_TERMINAL_DEVICE` / `ACC_WORKSPACE` | queue/completion/terminal metadata for tracked launches | per launch | `lib/*_wrapper.sh`, `scripts/*.py` |
| `ACC_PP_<HARNESS>` / `ACC_PP_V2_<HARNESS>` / `ACC_PP_CA` / `ACC_PP_DEFAULT_SKILLS` | per-harness prompt-action overrides / default skill set | see [Configuration](#common-environment-overrides) | `scripts/programming_prompts_*.py`, `lib/codex_agent_tracker.sh` |

For standalone `acc-tracker sessions list`, ordinary scalar rows need no Unicode
selection. A non-empty array/object requires `ACC_PYTHON_UNICODE_VERSION` to be
exactly `15.0.0`, `15.1.0`, or `16.0.0`; missing and unknown values fail with an
input error rather than choosing an older or newer table. The Python entrypoint
uses its running interpreter for Python formatting and sets this variable from
`unicodedata.unidata_version` whenever it delegates to a native child.

Cross-repository variables ACC reads or writes are named with their owning
repository's prefix, so this checkout never collides with the owner:

| Variable | Owner | Purpose |
| --- | --- | --- |
| `KBW_NOTES_FILE` / `KBW_IN_PROGRESS_NOTE_ID` / `KBW_STARTUP_RESTORE` / `KBW_PROJECT_DIR` / `KBW_NOTES_GIT_CONFIG` | `linux_keyboard_workflows` | phrase-automation notes linkage (notes file, in-progress note id, startup restore flag, project dir, notes-git config) passed to tracked launches |
| `LMLA_ADD_MODELS` / `LMLA_MAIN_MODEL` / `LMLA_USER_SERVICE_NAME` / `LMLA_BIN_DIR` / `LMLA_DOWNLOAD_MODELS` / `LMLA_ENABLE_LOCAL_SERVICE` / `LMLA_BOOT_CONTEXT` / `LMLA_BOOT_GPU` / `LMLA_BOOT_PARALLEL` / `LMLA_DAEMON_SETTLE_SECONDS` / `LMLA_SERVER_START_EXTRA` / `LMLA_CUDA_VISIBLE_DEVICES` / `LMLA_LLM_RUNTIME_ALIAS` | `linux_lmstudio_local_agents` | LM Studio local-agent serving knobs; `configs/lmstudio/defaults.sh` here mirrors the same names that repo defines |
| `ACC_LMSTUDIO_LOCAL_AGENTS_DIR` / `ACC_LMSTUDIO_LOCAL_AGENTS_REPO_URL` | this repo | location/clone URL of the `linux_lmstudio_local_agents` checkout ACC delegates the optional model component to |
| `ACC_CATALOG_LMSTUDIO_MODEL` | this repo | internal env pass from `lib/qwen_codex.sh` to `scripts/generate_model_catalog.py` (renamed from `LMSTUDIO_MODEL`; `ACC_LMSTUDIO_MODEL` is a separate per-launch var) |

Names that are deliberately **not** env vars and keep their spelling:
`LMSTUDIO_CODING_AGENT_*` / `LMSTUDIO_CONTEXT` / `LMSTUDIO_AUTOCOMPACT` are
Codex `config.toml` keys, `LMSTUDIO_AUTOCOMPLETE_*` are keys of
`linux_programming_setup`'s `configs/lmstudio/autocomplete.env` product file,
and `PHRASE_AUTOMATION_ROOT` is a path constant to the separate
`phrase_automation` repo.

## Common environment overrides

Common environment overrides:

| Variable | Default | Purpose |
| --- | --- | --- |
| `ACC_TMUX_SESSION` | `agent_command_center` | tmux session name |
| `ACC_TRACKER_TMUX_SESSION` | — | tmux session used by the tracker service (separate from the ACC session) |
| `ACC_TRACKER_STATE_DIR` | `~/.local/state/codex-agent-tracker` | tracker state root (workflow plans, scrollback, history DBs) |
| `ACC_STATE_DIR` / `ACC_SERVICE_NAME` | `~/.local/state/agent-command-center` / tracker service unit | ACC service state and unit name |
| `ACC_CLI_WINDOW_ENV_FILE` | tracker `env` file | per-window env file read for `ACC_CLI_WINDOW_*` markers |
| `ACC_QWEN_PARALLELISM` | `1` | concurrent Local/Qwen turns |
| `ACC_TTS_SPEED` | `1.5` | default Kokoro speech speed before `acc speed` persists a value |
| `ACC_TTS_VOLUME_PERCENT` | `1000` | default Kokoro voice volume before `acc volume` persists a value |
| `ACC_TRACKER_STATE_DIR` | `~/.local/state/codex-agent-tracker` | tracker state/log directory |
| `ACC_PROJECT_DIR` | current checkout root | current Git checkout (or current directory outside Git), refreshed before each Bash prompt |
| `ACC_PROJECT_NAME` | current checkout name | basename used to form the project-specific ACC variable |
| `ACC_<PROJECT>_DIR` | set after visiting a project | project-specific path shorthand, such as `ACC_INSTALLATION_SCRIPTS_DIR` |
| `ACC_PROJECT_SHORTCUT` | empty when unconfigured | current directory shortcut from the configured directory bindings, such as `kwad` |
| `ACC_PROJECT_SHORTCUTS_FILE` | `~/projects/linux_keyboard_workflows/default.json` | JSON directory bindings such as `cpa`. Falls back to the former automation registry if the new checkout is absent. |
| `ACC_CODEX_INSTANCE` | `1` | ChatGPT Codex account instance for `ca`/`cx`/`cr`/`cac` and bare `codex` (`ca2` or `cx2` sets this to 2; `1` is `~/.codex`) |
| `ACC_USE_EXTERNAL_KITTY_DESCRIPTION` | `1` | use `kitty-terminal-description` for prompt title summaries when installed |
| `ACC_KITTY_BACKGROUND_LOGO` | `1` | enable faint per-harness background logos in outlined Kitty agent consoles (`0`, `false`, `no`, or `off` disables) |
| `ACC_KITTY_BACKGROUND_LOGO_OPACITY` | `0.16` | faint logo opacity in `(0, 1]` for Kitty console backgrounds |
| `PROGRAMMING_PROMPTS_DIR` | `~/projects/programming_prompts` | source tree used by `acc pp`; skills are discovered below the configured family roots |
| `ACC_WORKFLOW_FILE` | per wrapped session | stable path to the current plan in tracker state, refreshed for idle prompts and updated in place for active follow-ups |
| `ACC_PP_DEFAULT_SKILLS` | `v2:commits,v2:worktree,v2:workflow,v2:docs,v2:testing` | evidence-backed V2 policies enabled after provider setup across ACC harnesses; manually selected skills remain intact |
| `ACC_PP_<HARNESS>` | unset | ORIGINAL per-harness prompt action override; use `CA`, `CCA`, `CLA`, `QA`, `OA`, `NA`, `OCA`, or `GA` |
| `ACC_PP_V2_<HARNESS>` | unset | V2 per-harness prompt action override using the same harness suffixes |
| `LMSTUDIO_CODING_AGENT_MODEL` | `qwen4-35b-a3b` | Local/Qwen coding model key used when the optional model component is selected |
| `LMLA_DOWNLOAD_MODELS` | `1` | allow downloads of selected catalog models when the optional model component runs (owned by `linux_lmstudio_local_agents`) |
| `LMLA_DAEMON_SETTLE_SECONDS` | `8` | wait after `lms daemon up` before loading models (owned by `linux_lmstudio_local_agents`) |
| `LMLA_LLM_RUNTIME_ALIAS` | CUDA llama.cpp runtime alias | optional LM Studio runtime selection (owned by `linux_lmstudio_local_agents`) |
| `QWEN_CODEX_AUTO_COMPACT_TOKEN_LIMIT` | `114688` | Local/Qwen token count that triggers automatic context compaction |
| `QWEN_CODEX_PICKER_HANDOFF_TIMEOUT` | `120` | seconds `qr` waits for a resume-picker selection before leaving Qwen in control |
| `CLAUDE_MODEL` | `~/.claude/settings.json` model | Exact Claude model forwarded as `--model` and persisted across tracked tmux launches |
| `CODEX_TTS_VOICE` | `af_aoede` | Codex launch metadata voice override (energetic female; distinct from every other harness voice) |
| `GROK_TTS_VOICE` | `af_kore` | Grok launch metadata voice override (energetic female; distinct from Local/Qwen `af_heart`) |
| `GROK_CODEX_MODEL` | `grok-4.6` (when unset) | Exact Grok model forwarded by `ga`, resume aliases, and bare `grok` when no model flag overrides it |
| `NVIDIA_CODEX_MODEL` | `deepseek-ai/deepseek-v4-pro` | NVIDIA Codex (`na`/`nvi`) model on the NVIDIA build API |
| `OPENROUTER_API_KEY` | — | Optional OpenRouter API key (read dynamically from this repo's private `.env` or environment on every naming attempt; when unset, no API calls are made, sessions use agent-kind names such as `(codex)`, and the taskbar logo stays default white) |
| `ACC_OPENROUTER_ENV_FILE` | `<primary checkout>/.env` | Private `.env` path checked dynamically on every window-naming attempt for optional `OPENROUTER_API_KEY` |
| `NVIDIA_API_KEY` | — | NVIDIA build API key (from this repo's `.env` or the environment) |
| `NVIDIA_CODEX_TTS_VOICE` | `af_sarah` | NVIDIA agent launch metadata voice override |
| `OPENCODE_CLI_CONFIG_CONTENT` | ACC-generated JSON; explicit content wins | OpenCode v2 CLI JSON overrides. An explicit theme takes precedence over acc-kitty. |
| `OPENCODE_CONFIG_DIR` | `$XDG_CONFIG_HOME/opencode` | OpenCode configuration directory override for themes (default XDG config directory/opencode) |
| `ACC_CODEX_WEEKLY_FLOOR_PERCENT` | off | override the saved weekly remaining percentage floor (0–100; 0 disables it, default off) |
| `ACC_CODEX_WEEKLY_FLOOR_INSTANCES` | `2,3` | comma-separated Codex account IDs covered by the weekly floor (default 2,3) |
| `ACC_AFK_SCREENSAVER_SECONDS` | `60` | idle delay for the automatic AFK status dashboard (default 60 seconds) |
| `ACC_GROK_WRAPPER_RUN_ID` | per launch | internal guard preventing a tracked Grok wrapper from re-entering the same run |
| `ACC_DEFAULT_WORKSPACE` | saved fallback | override the saved fallback workspace (1–10); explicit projects still win |
| `ACC_PROJECTS_FILE` | `~/.config/agent-command-center/projects.json` | shared project metadata path (default ~/.config/agent-command-center/projects.json) |
| `ACC_PROJECT_SHORTCUT_PATH` | internal cache | internal cache of the project path selected by the shortcut helper; do not set manually |
| `ACC_PROJECT_SHORTCUT_FILE_CACHE` | internal cache | internal cache of the shortcut file path used by the project helper; do not set manually |
| `ACC_PROJECT_SHORTCUT_SIGNATURE` | internal cache | internal shortcut-file change signature used to refresh cached project selection; do not set manually |
| `ACC_CLI_WINDOW_DONE` | tracker `env` file | comma-separated stable ids of CLI instances that have finished, sourced from the tracker env file |
| `QWEN_CODEX_LMSTUDIO_MODEL` | selected LM Studio model | default Local/Qwen LM Studio model override (honored by qa and qwen-local) |

## Installer variables

Set these in front of the install command, for example
`ACC_ENABLE_LINGER=off bash install.sh --select agent_tracker`.

| Variable | Default | What it does |
| --- | --- | --- |
| `ACC_ENABLE_LINGER` | `on` | Keeps your agent services running after you log out. `off` leaves the system setting alone. Other values are rejected. |
| `CODEX_CLAUDE_SETUP_DIR` | auto-detected | Folder of the agent CLI setup repository. |
| `WINDOW_SELECTION_INDICATOR_DIR` | auto-detected | Folder of the window outline repository. |
| `CODEX_TOKEN_COUNTER_DIR` | auto-detected | Folder of the Codex token counter repository. |
| `TTS_ANNOUNCEMENTS_DIR` | `~/projects/linux_codex_claude_code_tts_announcements` | Folder of the speech repository. |
| `LINUX_KITTY_TERMINAL_DESCRIPTION_DIR` | `~/projects/linux_kitty_terminal_description` | Folder of the Kitty titles repository. |
| `INSTALLER_UPDATE_REPOS` | `0` | `1` lets the installer update cloned sibling repositories and reruns provider setup even for a tracker-only update. |
| `MT_STACK_VERBOSE` | `0` | Set to `1` to print owner installer diagnostic traces to stderr. |
| `GRAPHIFY_PACKAGE` | pinned version | Exact graphify package to install. |
| `GRAPHIFY_UPGRADE` | `0` | `1` asks for a graphify upgrade. |
| `PXPIPE_NPM_PACKAGE` | pinned version | Exact pxpipe package to install. |
| `ACC_AFK_STATUS_HOTKEY` | persisted binding or live scan | override the AFK status shortcut at installation (for example <Super>y) |
| `ACC_HARNESS_REFRESH_ONLY` | internal; set by refresh | internal installer refresh flag; regenerates harnesses without rebuilding native runtimes |
| `ACC_SKIP_SERVICE_START` | internal; set by refresh | internal installer flag; 1 refreshes files without starting or restarting user services |

Each linked repository also has a `..._REPO_URL` variable for its download
address: `CODEX_CLAUDE_SETUP_REPO_URL`, `WINDOW_SELECTION_INDICATOR_REPO_URL`,
`TTS_ANNOUNCEMENTS_REPO_URL`, `KITTY_TERMINAL_DESCRIPTION_REPO_URL` and
`ACC_LMSTUDIO_LOCAL_AGENTS_REPO_URL`. Only addresses under
`https://github.com/mikaeltorni/` are accepted.

## Agent and voice variables

Export these before you start an agent.

| Variable | Default | What it does |
| --- | --- | --- |
| `CLAUDE_CONFIG_DIR` | `~/.claude` | Claude Code settings folder. |
| `VIBE_HOME` | `~/.vibe` | Mistral Vibe settings folder. |
| `VIBE_ACTIVE_MODEL` | Vibe's own setting | Vibe model alias. |
| `OPENCODE_VARIANT` | `high` | OpenCode reasoning level. The installer saves it in the ACC settings file. |
| `ACC_OPENCODE_FREE_AUTOCONTINUE` | on | `0` stops automatic resuming after an OpenCode free-tier limit. |
| `ACC_ANTIGRAVITY_QUOTA_AUTOCONTINUE` | on | `0` stops the quota retry countdown and automatic resuming after an Antigravity quota limit. |
| `OPENCODE_FREE_DAILY_REQUEST_CAP` | `200` | Daily request limit used for the OpenCode free-tier estimate. |
| `AGY_CLI_HIDE_ACCOUNT_INFO` | `1` | `0` shows your account details in Antigravity. |
| `ACC_RATE_LIMIT_WATCH_INTERVAL` | `30` | Seconds between refreshes of the rate-limit windows. |
| `OPENROUTER_CODEX_ENV_FILE` | ACC's `.env` | File that holds the OpenRouter key for `oa`. |
| `NVIDIA_CODEX_ENV_FILE` | ACC's `.env` | File that holds the NVIDIA key for `na`. |
| `OPENROUTER_TRANSFER_COMPACT_MODEL` | `qwen/qwen3.7-flash` | Model that shortens a session during a handoff. |
| `CLAUDE_TTS_VOICE` | `af_sky` | Claude Code voice. |
| `OPENCODE_TTS_VOICE` | `af_heart` | OpenCode voice. |
| `CLINE_TTS_VOICE` | `af_nova` | Cline voice. |
| `API_TTS_VOICE` | `CODEX__TTS_VOICE`, then `af_aoede` | API agent voice. |
| `CLAUDE_CLARIFY_VOICE` | `af_jessica` | Voice that tells you an agent is waiting for an answer. |
| `OPENROUTER_WARNING_VOICE` | `af_nova` | Voice for OpenRouter warnings. |
| `ATTS_SPEED` | saved agent-tts setting | TTS playback speed; wins over the saved setting and ACC_TTS_SPEED |
| `ATTS_VOLUME_PERCENT` | saved agent-tts setting | TTS playback volume percent; wins over the saved setting and the fallback |
| `CLAUDE_CODE_OAUTH_TOKEN_FILE` | `~/.config/claude-code/oauth-token` | private file containing an optional long-lived token for ACC Claude launches (default ~/.config/claude-code/oauth-token) |
| `ACC_CLAUDE_NO_SKILLS` | `cca -ns` sets `1` | set to 1 by cca -ns so Claude's SessionStart hook omits managed global policy reminders for that launch |
| `ACC_CLAUDE_FORCE_AGENTS_HOOK` | unset | set to 1 to force Claude's SessionStart hook to print the full project AGENTS.md even when no project CLAUDE.md exists (for older Claude Code releases without native AGENTS.md loading) |
| `CLINE_DIR` | `~/.cline` | native Cline configuration directory, saved for managed launches (default ~/.cline) |
| `CLINE_DATA_DIR` | Cline default | Cline data directory override, saved for session recovery |
| `CLINE_DB_DATA_DIR` | Cline default | Cline database directory override, saved for session recovery |
| `CLINE_SESSION_DATA_DIR` | Cline default | Cline transcript directory override, saved for session recovery |
| `CLINE_SANDBOX` | Cline default | Cline sandbox mode, saved for session recovery |
| `CLINE_SANDBOX_DATA_DIR` | Cline default | Cline sandbox data directory, saved for session recovery |
| `CLINE_SESSION_BACKEND_MODE` | Cline default | Cline history backend selector, saved for session recovery |
| `GROK_HOME` | `~/.grok` | native Grok configuration and conversation directory, saved for managed launches (default ~/.grok) |
| `XDG_DATA_HOME` | `~/.local/share` | base directory for OpenCode session storage, saved for managed launches (default ~/.local/share) |
| `VIBE_SESSION_LOGGING__SAVE_DIR` | Vibe default | native Vibe session directory, carried into managed panes; login restore uses the verified saved directory when available |
| `VIBE_ENABLE_UPDATE_CHECKS` | `false` in managed launches | set to false inside managed Vibe launches and resumes; run vibe update separately |
| `VIBE_ENABLED_SKILLS` | ACC sets an empty list for `va -ns` | Vibe skill allowlist; ACC sets an empty list for va -ns |
| `VIBE_DISABLED_SKILLS` | ACC sets a wildcard for `va -ns` | Vibe skill denylist; ACC sets a wildcard for va -ns |
| `ACC_VIBE_SESSION_ID` | per session | internal ACC registry id used by the Vibe session-start hook |
| `ACC_VIBE_ADMIN_WORKSPACE_ID` | `6b685734-9baf-462e-b0d0-4136b5dc5c63` | Mistral admin workspace id whose usage page feeds Vibe tokens into the daily token totals (default 6b685734-9baf-462e-b0d0-4136b5dc5c63) |
| `ACC_VIBE_ADMIN_USAGE` | enabled | set to 0 to disable the 5-minute admin.mistral.ai Vibe token refresh (default enabled, retries failures after 15 minutes) |
| `ATTS_NO_AUDIO` | test-only | generate TTS clips without playing them (used by tests) |
| `ATTS_LIFECYCLE_TRACKED` | per runtime | marks a runtime as lifecycle-tracked for announcements |

## Current project variables

ACC exposes the current project path directly in interactive shells. From a
project or one of its subdirectories, use `echo "$ACC_PROJECT_DIR"` to print
the checkout root or `cd "$ACC_PROJECT_DIR"` to return to it. ACC also keeps a
project-specific variable after you visit that project, so the installation
scripts checkout can be reused with `cd "$ACC_INSTALLATION_SCRIPTS_DIR"`.
Names are derived from the directory name, uppercased, and prefixed with
`ACC_`; for example, `webar-demo` becomes `ACC_WEBAR_DEMO_DIR`. These variables
are owned by ACC and do not replace Linux Keyboard Workflows's environment variables.
When the current directory matches a configured directory binding, use
`echo "$ACC_PROJECT_SHORTCUT"` to print its shortcut—for example, `kwad` for
`webar-demo`. ACC reads the existing directory-binding JSON when available and
leaves the variable empty when no binding matches.
