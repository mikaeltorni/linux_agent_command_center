# Changelog

## Unreleased

- Codex accounts (`acc ca instance`, `caN`, `catN`) are handled by native code, and the login
  terminal is a native program, `acc-codex-login`. A failed account move puts
  the Codex home back, and errors about unknown accounts list the known ones.
- An update that cannot build the native library now stops with an error and leaves the installed version unchanged. Before, it kept an old library next to new scripts.
- Session records, project titles, note links and the check for work cut off by a restart now
  use the native library. Reading one session no longer rewrites the session file, and a
  window title takes 0.1 ms instead of 3.7 ms. A bare Git repository is titled "no worktree".
- Choosing the category of a renamed window is native. A failing description helper is
  now logged when it exits with an error, not only when it cannot run.
  A title such as "Show the latest sessions" no longer counts as naming the `test` category.
- Recognizing hooks of nested agent CLIs and choosing the OpenCode background theme are
  native. A hook that finds a damaged state file reports it and keeps the file. Damaged
  OpenCode settings are noted in the event log.
- The queue, `set-child-pid`, `cancel-shutdown`, `reset` and speech commands of
  `agent-command-center` run in a native program, `acc-tracker`. `cancel-shutdown` and
  `set-child-pid` no longer replace a damaged state file with an empty one; `reset` still does.
- `goal-default`, `afk-time`, `cx-weekly-floor` and `lmstudio-log` are native too, so an LM
  Studio log line no longer starts Python. A damaged settings file is reported and kept.
- Hiding and restoring rate-limited terminals is native. The watcher now also
  starts when its old process number belongs to another program after a restart.
- The Vibe console reader is a native program, `acc-vibe-usage`. It replaces
  `vibe_admin_usage.py`; `acc vibe-login` works as before.
- The history of a long Codex session opens faster: reading a transcript of 128 MB takes
  0.1 s instead of 0.7 s.
- A Claude notice with a broken time zone name no longer stops a status update, and an
  OpenCode message with an impossible time no longer stops its history.
- Terminal outlines use about a quarter of the CPU time when nothing moves: 12% of a core
  instead of 49% with 18 terminals. While a terminal moves, its outline follows about
  46 times a second instead of 9. A clock in a badge can change up to 0.25 seconds late.
- Working times come from a native reader. A first scan of all histories takes about 1 s instead of
  24 s, and each refresh about 0.2 s instead of 0.9 s. Saved times stay valid.
- The status monitor uses about half the CPU time per update and much less memory.
  It reads only the new lines of Claude transcripts, parses an unchanged plan
  once, and opens the task history once per update.
- Terminal outlines and badges use far less CPU time when a session has a long plan: one
  placement takes 0.5 ms instead of 25 ms for a plan of 39 KB. Estimates, summaries and
  skills in the badge can follow up to 2 seconds later; plan changes still show at once.
- The AFK indicator redraws its hidden dashboard every 5 seconds instead of every second.
  A visible dashboard still updates every second.
- Token rates and daily totals come from a native program, `acc-harness-rates`. A scan
  takes about 0.03 s of CPU time instead of 0.4 s.
- GitHub stars and forks are recorded by a native program, `acc-github-activity`,
  instead of a thread of the monitor.
- OpenCode's free-tier estimate and its automatic continuation run in a native
  program, `acc-opencode-free`, instead of two threads of the monitor.
- The worker that starts idle quota windows is a native program,
  `acc-rate-limit-worker`; `acc s --automatic` runs one check with it. A damaged
  account list is no longer replaced, and a lasting error is logged once.
- The Local queue worker is a native program, `acc-queue-worker`. It checks once
  instead of twice per round, rewrites the agent table only when something
  changed, and leaves a damaged table in place instead of replacing it.
- The Antigravity hook and status line are a native program, `acc-antigravity-hook`.
  Sessions opened before an upgrade keep working through the old script name.
- The Vibe hook is a native program that adds about 1 ms to each tool call
  instead of 67 ms. Prompts over 128 KiB no longer lose the turn, and
  a plan with many subagents is reminded once per revision.
- Each open agent now keeps a 2 MB native process waiting for it instead of a
  12 to 38 MB Python process. An interrupt sent to the terminal's process group
  no longer kills the agent after a quarter of a second.
- Removed four Python modules that nothing ran.
- The Claude session-start hook is a native program. Uninstalling it no longer
  removes your own hooks from the same settings entry.
- The installer edits CLI settings with a native tool. It now keeps symlinks and
  file permissions, backs up unreadable Claude settings before every edit, and
  recognises a `[features]` header that has a comment.
- The commit-msg hook is a native program that adds about 1 ms per commit and no
  longer prints the message in the terminal.
- The NVIDIA proxy is now a native program built during installation. It uses
  about a fifth of the memory and no longer writes prompts to the system log.
  The installer sets up Rust for the user when it is missing.
- Agent Command Center provides project-aware launch commands for coding-agent
  CLIs, a tmux monitor, and a session browser for resuming tracked work.
- The standalone installer validates selections before deploying packages and
  runtime files. Help, discovery, invalid requests, and menu cancellation
  bypass the install path.
- The Mt_stack workstation installer can select ACC on its own or before
  Phrase Automation. ACC reuses the installed focus outline or asks the window
  selection indicator installer to add it.
- ACC can reuse the CLI setup, selection indicator and Programming Prompts
  from the same checkout parent, including with earlier Mt_stack profiles.
- Documented the Node.js 22 and npm prerequisite for native Cline setup and
  verified the updated workstation path on Ubuntu 24.04 with GNOME.
- The GNOME monitor lookup can fall back to the system Python from a virtual
  environment even if the Python binaries resolve to the same executable.
- Added the stack disclaimer alongside the MIT license and documented the
  standalone and workstation installation paths.
