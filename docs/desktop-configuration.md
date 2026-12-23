# GNOME workspaces, monitors, and shortcuts

Where agent windows open and which GNOME shortcuts ACC registers.

[Back to the README](../README.md)

## Per-project workspace, monitor, and tile routing

Every project tagged in Linux Keyboard Workflows's Projects menu carries a desktop
workspace, and a workspace can additionally be pinned to a monitor (Left Ctrl +
Left Alt + `1`–`6`) and a half-screen tile. ACC reads its shared project catalog
and Phrase's workspace placement settings for every tracked launch. An agent
started from the command line (`ca`, `cca`, `cla`, and the other harnesses), or
an ACC-owned window reopened from Super+S, uses the project's workspace,
monitor, and tile regardless of where the command was issued. For example,
launching an ACC task from workspace 2 routes its new terminal to ACC's assigned
workspace 5. When that workspace has no monitor override, new launches use
GNOME's primary monitor (monitor 2 on this desktop), rather than the screen
holding the focused window. For a fresh session, an explicit workspace monitor
takes priority over the primary display.
The primary monitor is detected from GNOME's logical display order; if the
session bus or display information is unavailable, ACC leaves the monitor
unchanged and still applies the workspace assignment. Existing windows keep
their workspace and monitor.

ACC remembers each attached agent terminal's actual monitor automatically,
including moves made by dragging the window or using monitor hotkeys. Reopen
that session with **Super+S**, Notes **Ctrl+Shift+R**, Notes **Enter**, or
`acc sessions attach SESSION_ID` and its
terminal returns to the remembered connected display. This preference wins
over the workspace monitor; the project's workspace and tile still apply.
Display identity is saved in `sessions/registry.json` under the tracker state
directory, so monitor renumbering and uniquely identifiable panels moving to
another connector retain the preference. A disconnected or unreadable display
uses the configured workspace monitor, then the primary display. No manual
save command is needed. Notes reopening uses the same saved display resolver,
so its final batch placement keeps the saved monitor instead of overriding it
with the workspace's default monitor. Display discovery also works when the
launcher runs inside a Python virtual environment without GNOME bindings.

If a Vibe context transfer closes before ACC records a Vibe conversation ID,
reopen its bookmark with **Super+S** or `acc sessions attach SESSION_ID`.
Choose **Retry transfer** to open the saved prompt in the original worktree.
Vibe may ask whether you trust that folder before it starts a conversation.
Once Vibe reports a conversation ID, subsequent opens resume that conversation.
Unstarted transfers require a manual retry after login.

After graphical login following a reboot, Linux Keyboard Workflows automatically
reopens saved sessions for unbenched **In Progress** tasks, including sessions
whose tmux panes disappeared. Recovery runs once per boot in the background
and starts eligible attaches concurrently. Each saved session gets at most one
window, and startup skips already attached windows. Automatic startup reopening
returns each session to its remembered monitor, including GNOME monitor 1. A
session whose remembered monitor is missing or unknown avoids monitor 1 and uses
the primary display or another connected monitor. If no alternative can be
verified, the window is not reopened automatically. ACC keeps the remembered
monitor while that display is absent or windows are still being restored after
standby. Manual reopening also uses the
remembered monitor. Historical and ambiguous bookmarks are not launched; a
note without an identifiable saved conversation remains available for explicit
recovery. When Notes reopens sessions through `acc sessions attach SESSION_ID`
at login, skipped restores report a nonzero exit status without opening an
error dialog. Each ACC attach reports its window IDs after mapping and placement.
Once the concurrent attaches finish and placement is confirmed, Notes applies
the Super+T grid in one background request across the restored windows'
workspaces and monitors. A terminal whose exact position the AFK watcher saved
stays out of that grid and returns to its own position instead. An X11 terminal for a session hidden in the ACC taskbar
starts minimized in Kitty and stays out of that grid. Each minimized console's
ACC border, badges, and workflow panel disappear with its window. Open its
workspace recovery menu in the taskbar and Ctrl-click its tile to show the
terminal and its overlays again.

## ACC-owned gsettings bindings

ACC registers GNOME custom keybindings under
`/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/` (added to
the `custom-keybindings` list) and adjusts two window-manager keys:

| Slot path | Binding | Command |
| --- | --- | --- |
| `…/custom-keybindings/acc-agent-sessions/` | `<Super>s` | `acc-agent-sessions` (session list, the Super+S entry point) |
| `…/custom-keybindings/acc-afk-status/` | `ACC_AFK_STATUS_HOTKEY` (e.g. `<Super>t`, friendly form accepted) | `acc-afk-status` (AFK status window) |

`org.gnome.desktop.wm.keybindings panel-main-menu` is cleared while
`kitty_command_help` runs (Kitty owns Ctrl+F1 for the ACC command reference) and
restored on uninstall; `switch-group` is temporarily taken for the
Super+Above_Tab (`Super+§`) next-unviewed-task accelerator and restored when
the selection extension is disabled. Ctrl+Super+1–0 / Shift+Ctrl+Super+1–0
focus ACC window badges 1–10 / 11–20 (disabling GNOME's own dock shortcuts for
those chords).
