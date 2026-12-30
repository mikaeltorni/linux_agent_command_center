# Agent Command Center architecture

How the tracker, launchers, and installer fit together.

[Back to the README](../README.md)

- [Tracker and launcher architecture](#tracker-and-launcher-architecture)
- [Technology stack](#technology-stack)
- [Project structure](#project-structure)

## Overview

```mermaid
flowchart TD
    User[User commands and terminal frontends] --> CLI[scripts/codex-agent-tracker]
    CLI --> Launch[Shared launch and session operations]
    Launch --> Provider[Installed agent provider CLIs]
    Provider --> Logs[Provider session logs]
    CLI <--> State[ACC state and queue files]
    Logs --> Watcher[Tracker and session readers]
    State --> Watcher
    Watcher --> Monitor[tmux monitor and status publishers]
    Watcher --> Review[Session review and workflow views]

    Install[Standalone or setup-chain installer] --> Shared[lib/codex_agent_tracker.sh]
    Shared --> Modules[Installed Python and Rust helpers]
    Shared --> Units[Shell helpers and user services]
    Modules --> CLI
    Units --> Watcher
    Skills[Programming prompt skill source] --> PromptDeploy[Programming prompt deployment]
    PromptDeploy --> Provider
```

The CLI coordinates launches and state. Provider tools keep their own session
logs, which the tracker reads to update monitor and review views. Installation
uses the shared shell boundary to deploy runtime modules and user services.

## Tracker and launcher architecture

`scripts/codex-agent-tracker` is the main CLI. It records live agent state in `~/.local/state/codex-agent-tracker/state.json`, watches Codex session logs, updates queue state, and renders the tmux monitor.

`scripts/programming_prompts.py` and its `programming_prompts_*.py` siblings own
prompt instruction lookup and native skill deployment. Installation retires the
legacy `agent_command_center_activation.py` module. Agent launches do not modify
project `AGENTS.md` files or plugin caches.

`lib/codex_agent_tracker.sh` is the shared installation boundary. The standalone installer calls `configure_codex_agent_tracker()` from this file, which keeps service generation and shell-helper creation single-sourced. Both installation paths deploy the Python modules through `lib/install_tracker_modules.sh`; add a new importable script to its list once. Split scripts load their `<name>_*.py` siblings through `scripts/sibling_loader.py`.

Kitty prompt-title generation lives in the sibling [`linux_kitty_terminal_description`](https://github.com/mikaeltorni/linux_kitty_terminal_description) repository. ACC installs and uses it when available, checks `OPENROUTER_API_KEY` dynamically from this repository's private `.env` (or `OPENROUTER_API_KEY` / `OPENROUTER_ENV_FILE` / `~/.config/linux-kitty-terminal-description/openrouter.env`) on every attempt, and skips calling the helper or API when no key is configured. Without `OPENROUTER_API_KEY`, categorization is disabled (keeping the taskbar logo default white) and sessions/windows are named with the agent kind (such as `(codex)` or `(claude)`). When `OPENROUTER_API_KEY` is configured, ACC uses the neutral title `Task` while a summary is pending or if summarization fails. Adding `OPENROUTER_API_KEY` to `.env` later enables naming and categorization on the next attempt without restarting. The title monitor promotes a session-scoped summary while preserving a manually chosen title. The original prompt remains available for copying. Successful initialization titles are cached for the runtime session and reused by finish TTS; session scoping prevents concurrent agents in the same project from crossing their announcements.

Launchers start the agent while automatic titles resolve in the background.
The terminal shows `Task` while a summary is pending.
A supplied title such as `ca -luna -l "fix upload retries" -t "Upload retries"`
is available immediately. The title helper retries an upstream HTTP 429 once
after one second. Missing credentials, billing errors, malformed replies, and
a repeated throttle leave the neutral title in place.

Local/Qwen starts as soon as the queue reserves an available slot. Set
`ACC_QWEN_HANDOFF_DELAY` to add a handoff delay in seconds.
It defaults to zero. See `acc help env` for the runtime settings.

Fresh terminal launches retain their linked Linux Keyboard Workflows In Progress note
when its CLI prints diagnostics before its final JSON reply. A failed process
or invalid final reply leaves the launch usable without retrying note creation.
Use `acc sessions list --plain` to inspect registered sessions; the rename
command below replaces an existing session's description without restarting it.

Terminal titles read `AI description - worktree`. The repository name is not a
separate segment: worktree directories are already named `<repo>-wt-<task>`,
and a main-checkout session shows the literal `no worktree`. When that session
has established two or more distinct linked Git worktrees (typically by
editing across sibling repositories), the Kitty title appends `·N` beside the
worktree identity — for example `·2`. A session with fewer than two linked
worktrees has no mark. The GNOME agent status taskbar does not show this mark.

To rename the AI summary, focus a tracked CLI window on the X11 desktop and
press **F2**. The inline editor opens with the current summary and the caret
at the end. Press **Shift+F2** to start with an empty draft. Edit the draft
with the same hotkeys as a console line: Left/Right, Home/End, **Ctrl+Left**,
**Ctrl+Right** (or **Alt+b**/**Alt+f**) to jump over a word, **Ctrl+a**/**Ctrl+e**
for the start/end, **Ctrl+u**/**Ctrl+k** to kill to the start/end, **Ctrl+w**
to delete the previous word, plus Backspace and Delete. Hold **Shift** with any
movement key to select text — **Ctrl+Shift+Left**/**Ctrl+Shift+Right** select
whole words, **Ctrl+Shift+Home**/**End** (or **Ctrl+Shift+a**/**e**) select to
the start/end — then type or press Backspace/Delete to paint over
the selection. **Enter** saves the replacement; **Esc** cancels and
keeps the original summary. An empty draft also leaves the summary unchanged.
Editing keys are captured by the editor while it is open. The saved summary
updates the window title and the linked Linux Keyboard Workflows In Progress entry,
preserving the task text and worktree identity. In Notes, **F2** edits the AI
summary only for a selected In Progress task with a registered ACC session.

While the inline editor is open, the banner shows the changeable task
categories with their hotkeys directly below the rename line —
**Alt+1 feature**, **Alt+2 bugfix**, **Alt+3 docs**, **Alt+4 query**,
**Alt+5 config**, **Alt+6 refactor**, **Alt+7 test**, **Alt+8 prompt**,
**Alt+9 other** (pressing the same Alt+number again clears the pick), plus
**performance** as a bare tenth entry — only Alt+1..Alt+9 exist, so the tenth
category has no hotkey and is picked via `--category`, a title word, or the
AI — plus a
note that when none is selected the AI picks the category automatically from
the new title and this session's prompt history. After **Enter** saves, the
chosen category flashes for a moment at the window's top-left corner, e.g.
`Category: bugfix (Alt+2)` or `Category: feature (AI picked from the new
title and session context)`.

From the GNOME ACC taskbar, hover a registered agent's instance tile and
press **F2**. The title becomes an editable field in the same hover card,
with the current title selected. Below the field the reconfiguring component
lists the same categories with their **Alt+1..Alt+9** hotkeys on the first
nine and **performance** as a bare tenth entry, plus a hint
that the AI picks one from the new title and the session context when none is
selected. Type the new title, optionally press an Alt+number, then **Enter**
to save, or **Esc** to cancel. The chosen category — manual or AI — flashes
briefly at the top-left of the hover card.

Hold **Super** over the tile to show the full first and latest user prompts
from console history above the normal details. A one-prompt session shows its
prompt once. The preview preserves the user’s line breaks and inline image
labels such as `[Image #1]`. Both the preview and console history omit native
attachment wrappers and paths, ACC image-reading instructions, workflow setup,
and provider-generated context. A smaller grey line like `... 1 ...` shows how
many prompts are skipped. Adjacent prompts are separated by `...`. Scroll over
the tile to read long prompts, and release **Super** to return to the ordinary
hover card.

The same console keys can act on the hovered registered agent even when
another window has focus. This works with or without **Super** held. **F2**
renames and **Shift+F2** starts an empty title. With Linux Keyboard Workflows running,
the other instance-scoped keys open their usual review, copy, transfer,
history, account, directory, and note actions. **F7** opens the desktop-wide
STOPPED Codex batch picker.

Clicking the top-right activity-age/Git-status box (when the session has unpushed,
unreviewed commits) and pressing **F3** both use the exact linked worktrees that the
selected session recorded editing. A session can have worktrees in several repositories.
With the managed workflow enabled, the agent adds an `## Edited worktrees`
section to its assigned workflow file after its first project edit and records
each edited checkout's absolute Git root as a Markdown bullet. Paths can be plain
text or enclosed in backticks. A feature name can follow the path after `|`, as in
``- `/path/to/worktree` | app/export``; ACC publishes it in `review_worktree_features`
and the review window shows it with the worktree. Use the linked checkout's root, such as
`/home/me/projects/.worktrees/app/app_fix-menu`. ACC skips primary checkouts
and missing paths. A read-only follow-up or a list with no valid linked roots
keeps the previous editing turn visible.

ACC lists the newest valid turn first in `review_worktrees`. As background Git
checks finish, ACC appends earlier worktrees from the same session that still
have unpublished commits. Each checkout appears once. The first path sets the
current checkout and terminal title even if the CLI stays in its launch directory.
The ↑ badge counts unique unpublished commits across those paths. Completing
another step or merging locally does not clear it.

Subagents keep their own plans in `<workflow file without .md>.agents/*.md`.
ACC adds their numbered code and documentation rows to the parent's progress display and
includes their `## Edited worktrees` in the review list. A subagent's rows replace
the parent's rows with the same Feature key, even if the parent used another phase. Background task notices and subagent
messages continue the current plan. When a new user request archives the parent
plan, finished subagent plans are archived with it. Unfinished files stay in
place so their workers can keep writing. The progress display includes only
worker files updated since the current plan began. Automatic continuations
keep the same start time.

For Antigravity sessions whose workflow plan omits
`## Edited worktrees`, ACC falls back to linked Git worktrees targeted by
`edit_file` or `write_file` in that session's transcript (still excluding
read-only activity and primary checkouts). Other older sessions without
recorded edits, and changes made directly in a shared primary checkout, have no
automatic session review.
The outgoing badge excludes unpublished history inherited when the task branch
was created.

The same operation is available from the shared CLI:

```bash
acc sessions rename [--category CATEGORY] SESSION_ID "New summary"
acc help sessions
```

`SESSION_ID` is the stable ACC session id; quote multi-word summaries. Blank
summaries and unknown ids are rejected. Summaries are limited to 180 characters.
`--category` accepts one of `feature`, `bugfix`, `docs`, `query`, `config`,
`refactor`, `test`, `prompt`, `other`, `performance` (the F2 editors map the
first nine to Alt+1..Alt+9).
Without `--category`, a category word named in the new title wins (so
"largest bugfix ever" is a bugfix); otherwise a custom prompt classifies the
new title together with the session's recent prompts through the
`kitty-terminal-description generate-json` helper (a local keyword fallback
covers offline runs). On success the command prints `category=` and
`category_source=` (`manual`, `title`, `ai` or `fallback`) on stdout so the
taskbar popup and the console banner can flash the choice, pushes the new
title and category into the taskbar payload immediately (the periodic
publisher would otherwise pick it up on its next tick), and stores the
category beside the session's feature label for the status bar.

`agent-command-center sessions worktrees` prints every repository identity
together with its linked worktree name and path for the focused Kitty window's
session. Linux Keyboard Workflows's `§tw` (`§` then `T` then `W`, so it does not
prefix-clash with `§tn`) shows that same focused-session list in the Phrase §
overlay. `--all` lists every recorded session.

The worktree segment of a live title prefers a pane already rooted in a linked
worktree, then validated structured tool activity from that provider's session
log. This lets an agent launched from a main checkout show the linked worktree
where its tools actually operate, including a worktree in a routed sibling
repository, without treating pasted paths or tool output as worktree evidence.
For Vibe (`child-*` projection sessions) and Claude (`<session_id>/subagents/*.jsonl`),
linked worktree discovery also follows child subagent transcripts so multi-repo
work delegated to subagents is published with the parent session.
Sessions launched directly inside a linked worktree, including context-transfer
receivers, retain that assignment when their pane later returns to the main
checkout for deployment.

Kitty launches initialize titles without `--title`, which would freeze the
desktop title at launch. The live rescan updates the tab, terminal, and native
OS window title through a silent Kitty helper, including windows already open
with an older fixed title; no terminal restart is required.

`linux_lmstudio_local_agents` owns the LM Studio AppImage, model registry,
downloads, boot script, and serving service. ACC retains an optional delegated
`lm_studio` component for standalone fallback and exposes
`qwen3_8_27b_model` as a separate opt-in component. The Qwen model component is
off by default, so default installs do not download model weights.

`configs/lmstudio/defaults.sh` is the source of truth for Agent Command Center
defaults, including Local/Qwen homes, Codex status-line entries, TTS URLs, LM
Studio model settings.

`lib/qwen_codex.sh` owns only the Qwen/Local Codex wrapper installation, model
catalog generation, and Qwen config regeneration. Global Codex/Claude/Cline CLIs and
Programming-skill source installation remains outside ACC; `acc pp` owns the
explicit native skill lifecycle for ACC harness homes and discovers the current
source checkout contents at runtime.
The generated base `qwen` wrapper embeds the shared terminal reset helpers and
restores terminal modes before returning to the shell, including Codex/Kitty
keyboard protocol cleanup, so queued QA completions do not leave the console in
an encoded-key state.

Model-catalog generation uses `configs/lmstudio/defaults.py` from this repository. Installer-checkout defaults are kept only as a compatibility fallback for older layouts.

## Technology stack

- Bash for setup, systemd user-service generation, and wrapper entrypoints.
- Python 3.12+ remains required for tracker state, prompt selection, model catalogs, notifications, protected agent integrations, and the Tk/canvas AFK dashboard. Live AFK smooth-text rendering still uses Python ctypes with Cairo and Pango.
- Rust owns the agent run wrapper, Vibe and Antigravity hooks, Local queue and quota workers, NVIDIA proxy, commit-msg hook, Claude session-start hook and CLI settings edits. Native tracker/window/AFK helpers include window icons, AFK snapshots and readers, card/daily formatting, media and Spotify Unicode decoding, and the maintainer Unicode-table generator.
- Remaining Python integrations call the matching `libacc_tools.so` through `acc_native.py`; the installer builds this library and the native helpers before replacing runtime modules.
- tmux for the live monitor and Local queue worker.
- systemd user services for persistent startup.
- LM Studio CLI integration for Local model service startup and throughput stats.

## Project structure

```text
linux_agent_command_center/
├── configs/
│   └── lmstudio/                  # LM Studio defaults, boot assets, and service docs
├── lib/
│   ├── codex_agent_tracker.sh      # Shared setup helper used by standalone and installation_scripts
│   ├── codex_main_runtime.sh       # Reuses the local fork main binary for NVIDIA
│   ├── pxpipe_proxy.sh              # Optional Claude token-saving proxy component
│   ├── qwen_terminal.sh            # Codex provider terminal restoration helpers
│   └── qwen_codex.sh               # Qwen/Codex wrapper installation and model catalog helpers
├── scripts/
│   ├── codex-agent-tracker         # Main tracker CLI
│   ├── agent-command-center        # Thin command wrapper for codex-agent-tracker
│   ├── programming_prompts.py    # per-harness native prompt lifecycle
│   ├── agent_model_catalog.py      # Codex and Claude model flags
│   ├── acc_help.py                 # `acc help` complete parameter reference
│   ├── install_standalone.sh       # Standalone installer entrypoint
│   └── generate_model_catalog.py
├── src/                            # Rust library and one small program per file in src/bin/
├── tests/
│   └── test_*.py
├── utilities/
│   └── nuke_codex.sh       # Complete Codex removal utility
├── AGENTS.md
└── README.md
```
