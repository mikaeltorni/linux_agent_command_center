# Session handoff and prompt history

Continue a session in another agent or account, and browse the prompts you sent.

[Back to the README](../README.md)

## Continue a session in another agent

Wrapped launches handed off from Linux Keyboard Workflows persist its in-progress
note id and notes-file identity in the ACC session registry. Recreated tmux
sessions therefore retain the same interface link across tracker restarts and
reboots. Fresh wrapped Claude launches also receive a provider-native
`--session-id` before the process starts; this keeps concurrent same-project
conversations bound to their own registry rows instead of racing for Claude's
newest transcript during later reopens.

An existing wrapped session can be continued in a new agent without stopping
the source. Run `agent-command-center sessions browse` in a terminal, highlight
the source with Up/Down, and press `t`; or pass its stable registry id/tmux name
directly with `agent-command-center transfer --source-session ID`. ACC derives
the active worktree from the selected pane and keeps the old tmux session alive
while it launches the receiving context. The receiver gets a persisted,
target-specific authorization and is instructed to call
`agent-command-center sessions close-transfer-source` after takeover. That
command accepts no session argument, refuses to close the caller, and removes
only the source named by the receiver's own registry metadata.

The browser's `t` action opens the same receiver picker used by
`agent-command-center transfer-menu --source-session ID`. Up/Down select the
agent, ordinary typing adds optional transfer instructions, Left/Right edit
that text, and Enter confirms. Choosing Codex opens an Up/Down stage for the
registered `CX1`, `CX2`, … accounts (including login/label status). Providers
with a shared ACC model catalog then open an Up/Down model stage; the current
configured model is highlighted when it matches a catalog row. A final
Up/Down reasoning stage shows only the effort levels supported by that
provider/model pair and highlights the provider default; models such as Grok
Composer that expose no reasoning control skip it. Escape walks back one
stage. Provider, model, and effort rows come from ACC's shared catalogs, so
supported choices do not drift between entry points. The direct `transfer`
command accepts the equivalent `--codex-instance N`, `--model MODEL`, and
`--effort LEVEL` overrides.

Linux Keyboard Workflows's global **F6** key calls
`agent-command-center transfer-window --title TITLE`. Pass the exact title
published by a registered session, or use `transfer-window --session-id ID`
to select a registered session directly. The blue desktop overlay uses the same
palette as the Codex account picker and lists available destinations
from other harnesses using the current usage-poller snapshot. For example, a
Codex window can offer Mistral Vibe and Google Antigravity. A Vibe or
Antigravity window can offer separate CX1 and CX2 rows for the corresponding
Codex logins. Use this menu when you want to open the receiver immediately.

The optional instructions field at the top has focus when the menu opens.
Type a handoff or leave it blank. Use **↑ / ↓** to highlight a destination
while editing. Press **Enter** or **keypad Enter** to confirm the highlighted
row. The menu closes before the receiver starts. **Esc** cancels. Clicking
away keeps the menu open with your draft and selection intact.

Use the dropdowns or the same shortcuts as Notes inside the menu.

| Keys | Action |
| --- | --- |
| `Ctrl+V` | Paste text into the instructions, replacing any selection. |
| `Ctrl+A`, `Shift+Home` / `Shift+End`, `Shift+←` / `Shift+→`, `Ctrl+Shift+←` / `Ctrl+Shift+→` | Select all, to either end, by character, or by word. |
| `Ctrl+C` / `Ctrl+X` | Copy or cut the selected text. |
| `Ctrl+Shift+V` | Attach the PNG or JPEG image on the clipboard. Repeat for more images. |
| `Alt+K` / `Alt+L` | Select the previous or next model for the highlighted destination. |
| `Alt+,` / `Alt+.` | Lower or raise reasoning effort by one supported level, stopping at either end. |
| `Alt+M` / `Alt+E` | Cycle forward through models or effort levels. |

Switching CX accounts keeps your choices. Changing models keeps a compatible
effort or selects the new model's default. Models without adjustable reasoning
show **Not applicable**. These choices apply only to this transfer.

Attached images appear as thumbnails under the instructions; click one to
remove it. The receiver gets them the same way as `--image` files. If the
clipboard has no usable image, the menu says why and stays open. Clicking a
destination or dropdown leaves the text shortcuts working.

To check these keys with real input, run
`DISPLAY=:N /usr/bin/python3 tests/check_transfer_input.py` on a disposable X
display such as Xvfb. It needs `xdotool` and `xclip`, and replaces that
display's clipboard.

For example, press **F6**, type the next step, highlight CX2, choose GPT-6.1
Sol and Max, then press **Enter** to open the receiver's console.

## Quota windows and prompt history

Each measured usage window shows
the percentage remaining on a red-to-green scale, with red at 0%, yellow at
50%, and green at 100%. The menu accepts one activation at a time. After a
transfer, close the receiver console before transferring again from the same
source. Linked Linux Keyboard Workflows notes follow the receiver's harness,
model, effort, CX account, and worktree when the optional Notes bridge is available.

`agent-command-center transfer-stopped` opens a CX destination picker and then
starts transfers together for each live Codex session pinned to a secondary
account (`CX2`–`CX9`) whose published phase is `STOPPED`. It uses the same
Up/Down, Enter, and Esc controls as the individual transfer picker; Esc cancels.
When the global hotkey finds no eligible windows, ACC shows a desktop notice.
The batch uses the same
transcript and worktree transfer path as an individual transfer, checking all
phases again immediately before launching. Sessions already tagged as
transferred and sessions on the selected destination are skipped. If an existing
session on the destination shows a usage-limit wait, the batch refuses to start.
The source remains available until its receiver closes it through the normal
transfer workflow. The picker confirms each receiving
tmux session exists, then brings the last receiver terminal into view on its
project workspace, or on the source window's workspace when the project has no
saved assignment. Other receivers remain available through Super+S. A launch
that produces no receiver, no attached terminal, or a Codex usage-limit wait is
reported as a failure. A failed receiver stays available for diagnosis; the
source keeps its ACC note link and can be transferred again.
When a receiver closes its old source, that handoff does not announce the old
agent's task as newly finished.

Linux Keyboard Workflows's global **F5**, then **Enter**, copies the focused registered
ACC session's **F6 handoff prompt**, including the current transcript-file path,
worktree instructions, and selected skills, for pasting into Cursor. It uses the
same transfer builder, not the original launch text or a shell command. Clipboard
export omits the receiver's source-closing instruction; no terminal is opened,
closed, or relaunched, and no note is marked transferred. A notification confirms
the clipboard write. The bridge is `agent-command-center copy-window --title TITLE` or
`agent-command-center copy-window --session-id ID`. The shared CLI also supports `agent-command-center transfer --source-session ID --copy`.

Run `agent-command-center prompt-history` from a wrapped ACC console to open a
wide, scrollable popup with each user turn and its last completed agent reply.

Use `agent-command-center prompt-history --session-id ID` to select a registry
session explicitly, or `agent-command-center prompt-history --title "WINDOW TITLE"`
to select a console by its published title. Title lookup checks live tmux titles
before reconstructing them from session metadata, so the focused F8 shortcut can
still resolve a console whose displayed worktree label is older than its transcript.
When multiple live consoles share a title, use the session ID. Add `--json` to
any of these forms for the title, chronological prompts, and discussion turns
instead of the popup.

The popup shows attached images as thumbnails below their prompt; click one to
open it in the default image viewer. Existing sessions work too, as long as the
image is still in the transcript or its file still exists. Otherwise only the
`[Image #1]` marker remains. `--json` lists image files per prompt in
`prompt_images` and per user turn in `images`. The files are private copies in
`~/.local/state/codex-agent-tracker/prompt-images/`.

F8 and `prompt-history --json` show the launch prompt once. Codex image
references, Claude Code goal confirmations, and replayed Vibe messages do
not add extra entries. Sending the same text again creates a separate turn.
Claude Code background task notifications, local command output (such as `/usage`),
and interrupt markers are left out, so the last prompt is always one the user sent.

ACC commands save their compiled modules in `__pycache__` next to the installed
scripts, so the hover preview and Kitty guide start faster after the first run.
Python recompiles a module when its source file changes.

Codex objectives recorded as user goal updates appear as `/goal` prompts in
chronological order. When Codex omits the launch objective from its transcript,
ACC can still show the original prompt saved in the session registry. Hold
Super over the session's bottom-bar tile to preview the first and latest prompts.

A transferred session inherits the prompts and replies of its source, including
earlier transfers in the chain. The generated handoff prompt is never shown in
the Super preview, F8, or `prompt-history`. The conversation history has a separate
`Transferred from <agent> session` row instead, and any extra instructions
given with the transfer appear after it as a normal user message. ACC saves the
source's history location on the receiver, so inherited prompts remain after the
source session is closed. Receivers whose source was closed before this was
added show `Session transferred` and only their own prompts.

The popup takes at most three quarters (75%) of the screen: it uses 75% of the
focused window’s width and height and is centered over it, leaving about 12.5%
on each edge, and when no active window is available it uses 75% of the primary
monitor’s work area. A window geometry hint hard-caps it at 75% of the active
monitor’s work area, so even a window frame larger than the screen — or a manual
resize — can never push the popup past 3/4 of the screen. Taller
content scrolls inside the popup behind an always-visible vertical scrollbar on
its right edge, like a web page. Linux Keyboard Workflows’s F8 history overlay uses
the same focused-window centering and adjusts its page length to fit.
Codex-family turns show the model and reasoning effort recorded for that prompt;
these values follow model or effort changes made during the session. JSON `turns`
include the per-turn `model` and `effort` fields when the transcript records them.
An “Agent finished in …” line between them repeats the model and effort recorded
for the completed reply, and shows the sum of completed Codex work intervals
recorded by native turn lifecycle events, excluding idle time, plus the number
of agent messages. When those intervals are unavailable
(including for other providers), it shows the count alone. JSON turns carry
recorded UTC timestamps for dated prompts, finish lines, and replies; the
focused Linux Keyboard Workflows overlay displays them in local time.
The popup keeps live counters for logical transcript lines above and below
the visible region; each counter reaches zero at its end of the history.
`--session-id ID` selects a registered session explicitly, and `--title TITLE`
selects the exact published Kitty title. Focused-title lookup first compares the
published task description, then checks only matching sessions' worktree titles;
the changing `·N` worktree-count suffix does not prevent a match. Add `--json` to
print the title,
prompt array, and ordered `user`/`agent` turns for desktop overlays without
opening a dialog. Codex-based, Claude, Grok, Cline, and OpenCode
transcript readers include follow-up prompts when the provider has written them;
the original launch prompt remains available while a transcript is pending.
Sessions never borrow prompts from a
different runtime id. Press **Esc** or the **Close** button to dismiss the popup.
Within the popup, **Ctrl+Up** and **Ctrl+Down** jump directly to the previous or
next message; unmodified arrow keys continue moving line by line.

Every receiving session is stored with ACC's reserved `context-transfer`
session tag and appears as `[#context-transfer]` in the session browser. Once
the receiver tmux is live, the old source also gains ACC's reserved `trasfered`
tag and appears as `[#trasfered]` until it is closed. These markers are generated
from transfer authorization metadata and are not user-supplied project or note
tags. When the source is linked to a Phrase
Automation note, ACC carries that exact linkage into the receiver and invokes
Linux Keyboard Workflows's internal transfer marker; the note's reserved
`context-transfer` provenance tag is not exposed through its user tag menu.
