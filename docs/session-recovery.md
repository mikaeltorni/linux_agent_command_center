# Recover and place agent sessions after a restart

Restore tmux panes after a reboot or a closed window, and see how windows are placed.

[Back to the README](../README.md)

- [Optional background pane recovery](#optional-background-pane-recovery)
- [Keep window order, workspaces, and announcements](#keep-window-order-workspaces-and-announcements)
- [Move console sessions between computers](#move-console-sessions-between-computers)

## Optional background pane recovery

`acc sessions restore` restores missing detached tmux panes for eligible saved
conversations. It never opens terminal windows. This applies to every harness,
including Antigravity. Notes handles In Progress windows independently.

Set `ACC_SESSIONS_RESTORE_ON_BOOT` in
`~/.config/codex-agent-tracker/env`. The default `0` disables bulk recovery.
Use `1` for all harnesses or a comma-separated list of harness names to
limit recovery. For example, to recover only Codex and Vibe panes at login, set

```sh
export ACC_SESSIONS_RESTORE_ON_BOOT=codex,vibe
```

The login service waits for the harness refresh, which preserves this setting
and atomically replaces `agent-command-center` and `codex-agent-tracker`
so both commands remain executable during the refresh.
An unknown name or a legacy `harness:SESSION_ID` pin disables the entire
selection. Replace any old pin with `0` to keep bulk recovery off. To open a
saved session yourself, find its full ACC ID with `acc sessions list --plain`
and run `acc sessions attach SESSION_ID`. Login recovery skips missing or
conflicting native conversation IDs.

Both login paths start recreated Codex panes on the account underlined in
the taskbar. Ctrl-click a CX tile or run `acc ca instance priority N` to choose
that account. ACC preserves each exact conversation and its native goal when
it switches accounts. A missing or conflicting conversation prevents an
automatic account switch and skips that startup restore. With the priority
cleared (`acc ca instance priority clear`), login uses each session's saved
account.

ACC checks the model-and-reasoning status line every two seconds in tracked
Codex, Local/Qwen, OpenRouter, NVIDIA, and API panes. This poll runs independently
of dashboard refreshes. Changes from native effort hotkeys or the model picker
are saved per session, including changes made between prompts. ACC reapplies
the saved setting after reboot when Notes, **Super+S**,
`acc sessions attach SESSION_ID`, or opt-in `acc sessions restore` reopens
the session. If the exact conversation in the saved account has
a newer native settings checkpoint, ACC applies that effort instead. For
continuous sampling, keep `model-with-reasoning` in the Codex TUI status line.

When either login path restores a missing non-Codex pane, ACC can continue a
turn recorded before the reboot. It requires the exact saved conversation ID
and that session's workflow checkpoint. Local, OpenRouter, NVIDIA, and API
can also recover an uncaptured conversation ID when exactly one native
rollout matches the recorded launch. Sessions without a unique identity stay
available for manual recovery. For these providers, ACC also checks the latest
native turn before sending a continuation. A completed turn or a cancellation
outside shutdown keeps the session idle even if ACC missed the end event.
An eligible interrupted turn gets a short continuation prompt in the saved
conversation and keeps its existing workflow plan. An abort recorded during
shutdown remains eligible after reboot. When the live shutdown marker is
missing, ACC checks the previous boot's system journal. The recovery window
starts when logind initiates shutdown and ends when the system journal stops
after `shutdown.target`, or at `shutdown.target` if no later stop is recorded.
Shutdown evidence applies to the recorded interruption time. If the same workflow
is interrupted again after a replay, ACC checks the new end independently.
For Local, OpenRouter, NVIDIA, API, Grok, and OpenCode, ACC can also use the
matching native turn's abort time if it missed the end event. Grok's native
shutdown event can confirm the interruption on its own. ACC saves the
effective `GROK_HOME` at launch and checks the same store after reboot.
Grok turns with a recorded completion, a manual cancellation, or an
outstanding permission prompt stay idle. ACC reopens Vibe interactively with the recorded conversation ID. It
replaces saved session selectors and removes the original positional prompt,
`-p` or `--prompt` value, or `--prompt-file` option. It also removes the original
`--worktree` request so Vibe can reopen the checkout saved with that conversation.
ACC verifies the transcript directory reported by Vibe and uses its saved
storage location when reopening at login. Managed launches preserve
`VIBE_SESSION_LOGGING__SAVE_DIR` across tmux. If a bookmark has no reported path,
ACC checks the saved override or the default directory under `VIBE_HOME`.
A relative `VIBE_HOME` is resolved from the saved launch project.
Vibe gets the first chance to resume an open turn. When Vibe confirms that it
resumed the saved turn, ACC marks it active under the existing workflow so its
completion can be tracked. If the recovery receipt arrives after the startup
hook, the tracker picks it up on a subsequent scan and binds the live wrapper
to the same conversation and turn.
If the same turn resumes after a confirmed system shutdown, ACC clears its
old interruption so the original workflow can show the turn as active again.
If ACC missed the live finish, the exact completed turn in Vibe's saved
journal can close the workflow during login or native reopen.
Vibe finish hooks use the native turn ID when available so a delayed finish
can only close its own turn.
If Vibe ends the same turn during login reopen because there is no work left
to replay or the app server retired the turn on restart, ACC waits briefly for
an empty composer in the new detached pane and submits a continuation there.
Blank rows in Vibe's multiline composer count as empty.
ACC can also continue work after a saved retryable provider failure. For a
truncated stream, a connection failure without an HTTP response, or an
interruption without a recognized restart reason, ACC can confirm shutdown
using Vibe's saved end time and the system journal. Turns stopped by a token
or price limit stay idle.
Vibe's ACC hook confirms the native conversation ID before recording the
continuation and letting the prompt reach the model. A refused resume leaves the
workflow checkpoint as it was. Completed work and canceled Vibe turns reopen
without an added prompt. ACC checks OpenCode's saved messages before continuing
the latest turn. A completed reply or an unanswered question or plan confirmation
keeps the session idle. A recorded abort requires evidence of system shutdown.
ACC saves OpenCode's effective `XDG_DATA_HOME` at launch and uses the same
database to find, verify and recover the conversation.
Interactive OpenCode continuations open in mini mode so the saved session
receives the prompt on OpenCode 1.x.
ACC saves Cline's storage environment, including `CLINE_DIR` and
`CLINE_DATA_DIR`, so history lookup and reopening use the launch settings.
For local Cline sessions, ACC checks the exact conversation in the saved
session index or manifest, including sessions outside the recent history list.
The resume command keeps Cline's original `--config`, `--data-dir`, and
`--cwd` options so the lookup and resume use the same local store. Remote
backends use Cline's history command. ACC also preserves the exact conversation
selected by `clr`, including for older bookmarks with the ID in their saved
launch command. At login, when no matching pane is already live, the newest
explicit bookmark takes precedence if several point to the same conversation
in the same project.
Cline 3 discards positional prompts when resuming by ID. ACC waits up to ten
seconds for an empty chat composer in the newly restored, detached pane before
sending the continuation. If the composer stays unavailable or a client
attaches first, the session stays open for manual input.
ACC records the effective Claude Code configuration directory at launch.
At login, it uses that directory to verify and reopen the saved conversation,
including launches with a custom `CLAUDE_CONFIG_DIR`. A saved successful
final reply keeps the session idle even if Claude did not save its turn-duration
record. An unanswered question or a pending plan approval also keeps it idle. Automatic continuation reuses the saved Claude
conversation ID even when the original launch used `--fork-session`.
The `ccra` picker saves the exact selected conversation for login recovery.
When several Claude bookmarks in a project refer to that conversation, the
newest explicit resume takes precedence if no matching pane is already live.
For Claude Code, Grok, and OpenCode, ACC records the continuation when the
native prompt hook reports that the CLI received it.
Ordinary manual attachment reopens the session without the login continuation.

## Keep window order, workspaces, and announcements

Finished tasks keep their unread state across reboot. Once a session's CLI
window reopens, its flashing outline and bottom-bar completion indicator
resume with the same finish. Focusing that terminal acknowledges the completion,
and acknowledged completions stay cleared after a reboot.

The tracker samples attached terminals every five seconds and waits ten
seconds after opening a session for launch placement to settle before saving.
Leave a moved terminal open for a polling interval before closing it. Display
observation and placement require the GNOME session bus and an X11 window
accessible through `xdotool` or ACC’s current-boot published terminal geometry;
older-boot geometry is ignored. Unavailable probes preserve the last saved
preference and never prevent attaching the agent.

Phrase-owned In Progress windows use Phrase
Automation's equivalent placement path, and the
two paths are drift-guarded by
`tests/test_workspace_placement_parity.py`. Projects without a workspace tag
use workspace **6** by default, editable with `acc dws N` (workspace numbers 1–10).
Linux Keyboard Workflows shows inherited assignments as `W6 (default)`. `acc dws`
shows the effective choice; `ACC_DEFAULT_WORKSPACE=N` overrides it for a process.
Settings live in `~/.config/agent-command-center/projects.json`, or the path
selected by `ACC_PROJECTS_FILE`. Explicit project assignments take priority.

Use `acc ws N` from a registered repository (or any subdirectory/linked
worktree) to assign it to workspace N. `acc ws` reports its effective assignment;
`acc ws --clear` returns it to the default. Unknown repositories are rejected; register them with `acc projects add [path]` first.
`acc projects` / `acc projects list` prints the catalog as JSON. `acc projects
add [path]` registers the current repository by default, with optional
`--name "Project Name"`, `--label TAG`, and `--color R,G,B`. Repeated registration
keeps the existing id and metadata. Subdirectories and linked worktrees resolve
to the primary checkout. The existing 50-project limit applies.

ACC owns the shared catalog independently of Linux Keyboard Workflows. Existing
Phrase project ids, colors, ordering, and extra fields are adopted on the first
project edit, and its menus keep managing the same metadata. Listing and ACC
registration never rewrite the notes document. The catalog records its original
notes path so unrelated exported notes documents keep their own project metadata.

Terminal assignments and Linux Keyboard Workflows's existing workspace menu share
ACC metadata; reading or assigning from ACC does not rewrite notes. If such a session later gains
its first linked worktree, the title monitor places its attached terminal using
that project's assignment. Later title updates leave manual window moves alone.

Placement always applies the workspace first (`xdotool
set_desktop_for_window`), then the monitor, then the tile — the same order
Linux Keyboard Workflows uses. Monitor and tile moves go through the active
`monitor-window-hotkeys@local` GNOME Shell extension over `gdbus`. A launch
that opens a new terminal is identified by that terminal's process id; a launch
that attaches in place — a Phrase-branded notes window, or an ACC provider
window of the same kind — is identified by the launching window's own
`WINDOWID`. Both paths use the project's assigned workspace, monitor, and tile.
Once a new terminal is on its destination desktop, ACC asks
`automatic-window-tiling@local` to apply the Super+T application grid on that
window's workspace and monitor without changing the active workspace or focus.
New terminals with an inherited assignment use the configured default workspace
and are gridded there. The detached placement runner does this for `ca1` and
the other provider commands; in-place attaches use the same assignment.
Use `acc help ws` for the routing rules and assignment examples. Updating an
assignment with `acc ws N` affects future launches without moving existing
windows.
A command-line launch from a generic Kitty still opens a new
`kitty-acc-agent-<kind>` window even when the project has Phrase notes env
vars, so every provider — Grok, Codex, Claude, Mistral Vibe, and the rest —
keeps its own taskbar icon. Vibe windows use the mistral mark that the ACC
taskbar already shows for vibe CLI sessions. If that Kitty process
exits before its window maps — for example when GLX cannot create a context —
ACC tries the next installed emulator, starting with GNOME Terminal, and
closes the console you typed in only after a replacement stays up. When every
emulator fails, the original console stays open and the tmux session remains
available from Super+S. The installer supplies both
command-line dependencies and routing soft-fails without disrupting the agent
launch if the extension is unavailable.

Linux Keyboard Workflows's live monitor can also record a model selected after launch
from any ACC runtime status row (Codex, Claude, OpenRouter, NVIDIA, Local/Qwen,
Cline, Grok, or OpenCode). ACC stores that observed id in the registry and
reuses the runtime's native model flag when recreating the tmux session. Codex
display labels from the status row (for example, `GPT-6.1-Sol`) are resolved to
their catalog model IDs (`gpt-6.1-sol`) before storage and on restore of older
session records.

Numbered `qwen1..qwen10` and `codex1..codex10` wrappers are retired.

`ca` and `cr` launches announce as Codex Agent while using the Codex runtime.
`ga`, `gr`, `gra`, and `gac` use Grok's distinct `g` prefix. `ga` seeds the
interactive TUI with a positional prompt, `gr`/`gra` use `--continue`, and the
automated commit command `gac` uses headless `--single` mode. `ga`, `gr`, and
`gra` auto-prefix `/goal` by default (suppress with `-ng/--no-goal` or the
`goal-default` setting); all four still accept `-g/--goal` to force the prefix.
`qa`/`qr` launches keep Local/Qwen queue behavior.
Queued Local runs restore terminal modes after Codex exits, then show a
`qwen follow-up>` prompt in the invoking terminal. Entering text resumes the
latest Local session through `qr`; empty input exits. Follow-up-launched `qr`
turns are marked as the same prompt chain, so the wrapper regains control and
shows the next `qwen follow-up>` prompt after each completed Local turn. The
prompt waits indefinitely for user input (no timeout), allowing arbitrarily long prompts to be entered. Direct follow-up turns also watch the selected
session log for a new `task_complete` event, so the prompt chain continues even
if the external monitor is restarted or unavailable.

Running `qr` without a prompt opens Qwen's full `resume --all` picker in the
current terminal. After a session is selected, the wrapper detects the new
Qwen shell snapshot, interrupts the Codex TUI, and returns to the normal
`qwen follow-up>` prompt for that selected thread. If no selection is detected
within `QWEN_CODEX_PICKER_HANDOFF_TIMEOUT`, Qwen remains in control.

Agent window statuses are sampled independently of process scanning, log watching,
and announcements, with a 200 ms target polling interval. After a login or
monitor restart, the first status tick runs before scanning and the optional
collectors start, so the taskbar refreshes first; a blocked first tick holds them
back for at most 15 seconds. Slow external probes can extend a tick. A tick
slower than 100 ms is followed by a rest as long as the tick took, up to one
second, so status polling stays near half a CPU core at most. Saved sessions are
checked against one live tmux inventory;
closed bookmarks do not add individual tmux probes. Draft status appears on its
own console once the live composer contains one non-whitespace character;
untouched placeholders and whitespace-only input do not count. The account
rate-limit poller cannot hide a typed draft, while active in-flight work and
other blocked or queued-reset states keep their existing phase. Both compact
and full Codex status footers, including standalone warning hints, are excluded
from draft text even when a blank line separates them from the composer. Draft
status is per console, so typing in one terminal does not change sibling windows
in the same workspace.

## Move console sessions between computers

Install ACC on both computers with `bash install.sh --select agent_tracker`.
Connect and mount a USB stick. The enabled `acc-usb-backup.service` checks
every five seconds and makes an encrypted backup on each newly seen USB
volume, including volumes present when the service starts. Wait for the
finished `ACC-….acc` file before ejecting. Backups accumulate until you remove
them. Inspect failures with `journalctl --user -u acc-usb-backup.service`.

1. On the source, run `acc save` for an immediate extra snapshot. Both commands
   require exactly one mounted USB volume. See `acc help save`, `acc help load`
   or `acc help env`.
2. Keep the recovery code separately. Read it privately on the source with
   `cat ~/.local/state/codex-agent-tracker/transfer.key`. Losing it prevents
   recovery. Console histories can contain sensitive text and tool output.
3. On the destination, prepare the same projects and provider accounts.
   Initialize OpenCode first if the save includes its database records.
   Run `acc load`. Choose a number from the newest-first UTC list. A single
   save is selected automatically. Enter the source recovery code when asked.
   Only import saves you trust.
4. Reopen imported sessions from the normal session browser. ACC keeps existing
   files and session IDs, so loading a later save does not replace local work.
   Each import keeps the encrypted file as `incoming.acc` and the previous
   `registry.json` in a private timestamped directory under
   `~/.local/state/codex-agent-tracker/backups/transfers/`. The tracker state
   directory follows `ACC_TRACKER_STATE_DIR`.

The export includes ACC console metadata, workflow files and matching native
history in standard provider locations. It excludes project checkouts, sign-in
files, Notes documents and running processes. Entries lacking a captured
runtime ID or native history may have only metadata. Pause active writes for a
consistent snapshot. Both computers need enough temporary space for the archive.

ACC checks the installed transfer modules against the local checkout and
checks known upstream session changes without fetching. Compatible code
differences produce a warning. A stale installation or incompatible format
stops transfer. Update the older checkout with `git pull --ff-only` when
appropriate and rerun the installer before retrying.
