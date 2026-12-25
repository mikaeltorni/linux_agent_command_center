# Kitty terminal display: badges, colors, and window numbers

What the labels, colors, logos, and outlines around a tracked terminal mean.

[Back to the README](../README.md)

## Terminal badges, colors, and selection

- Outlined agent terminals show positive Git counts before the top-right
  clock, for example `↑2 ↓3 · 5m ago`. Mint `↑2` counts unpublished commits from
  the session's recorded edited worktrees. When an earlier part of a task has
  already been published, the arrow still counts the remaining task commits.
  Inherited history and merge commits are excluded. Amber `↓3` counts commits
  the current checkout is missing from the main checkout's branch. Zero and
  unavailable counts are hidden.
- The snapshot publishes the current checkout as `worktree_path`, the session's
  edited checkouts as `review_worktrees`, and the two counts as
  `worktree_unpushed` and `worktree_behind` (integers or `null`). The installed
  `worktree_behind.py` module provides `compute_unpushed_commits(path)` for session
  review and `compute_behind_count(path)` for the checkout's lag. Both use local
  Git, and the tracker refreshes them in the background. Launch normally with
  `ca`, `cx`, or another ACC harness.
- For new sessions, the title generator returns a task category in the same
  request as the title. ACC keeps it with the original session even if another
  task in the project has the same title. The panel logo and Kitty idle clock
  share these colors via the status publisher's `category` and panel
  `category_color` fields.

  | Category | Color |
  | --- | --- |
  | 🟢 Feature | Green `#4ADE80` |
  | 🔴 Bugfix | Red `#F87171` |
  | 🔵 Documentation | Blue `#60A5FA` |
  | 🟠 Configuration, including new models | Amber `#FBBF24` |
  | 🩵 General question | Cyan `#22D3EE` |
  | 🟣 Refactoring | Violet `#C084FC` |
  | 🩷 Testing | Pink `#F472B6` |
  | 🟦 Prompt Engineering (`prompt`) | Teal `#2DD4BF` |
  | ⚪ Other | Silver `#CBD5E1` |

  Prompt Engineering applies when the AI’s entire task is to write, refine,
  or evaluate an AI prompt. For example, `ca "Rewrite the system prompt to cite sources"`
  fits this category. Building a prompt editor counts as Feature.

  Older labels, explicit `-t` titles and unavailable categories retain the
  neutral styling. Active, goal and reset clocks keep their lifecycle colors.
- Every outlined agent terminal also renders a faint harness logo centered
  behind its console text, using Kitty's per-window background image. The
  bundled icons cover Codex, Claude, Cline, Grok, Local/Qwen, OpenRouter,
  NVIDIA, OpenCode, Mistral Vibe, Antigravity and API harnesses, with
  `generic` for unknown kinds. The Claude mark is a symmetric
  burst of twelve equal rays, shared by the terminal logo and the window icon.
  The logo is tinted with the same
  `TASK_COLORS` task-category color as the panel logo, falling back to
  neutral `#E4E7ED` when a session has no category. Opacity defaults to
  `0.16`; set `ACC_KITTY_BACKGROUND_LOGO_OPACITY` to a
  value in `(0, 1]`, or set `ACC_KITTY_BACKGROUND_LOGO=0`
  (also `false`, `no`, or `off`) to disable the logos. The status publisher
  sends a cached logo when the window, harness, category or opacity changes.
  An F2 rename or `acc sessions rename` recolors its own terminal's logo as soon
  as the category is resolved, without waiting for the publisher.
  When you press **Super+T** from fullscreen or drag a window edge, Kitty
  fits the artwork to half the shorter side of the console without waiting
  for the next tracker update. In a single-window Kitty process, ACC shortens
  the default resize delay from 100 ms to 10 ms and preserves custom delays.
  The window title bar is outside the console. On Kitty 0.32 the centered
  layout applies to the Kitty process. ACC sets the logo image only on
  the matched window and leaves `kitty.conf` unchanged.
  Rerun `bash install.sh` after updating. Both installers copy the SVGs
  and fallback PNGs from `assets/afk-icons/` into
  `~/.local/share/acc-afk-icons/`. Vector rendering uses system Python
  with GdkPixbuf and librsvg. Without the SVG loader, ACC uses the smaller
  PNGs. Tinted PNGs are cached in
  `~/.local/state/codex-agent-tracker/kitty-background-logos/`.
- OpenCode v2 paints an opaque screen by default. For standalone launches
  through `oca "review the changes"`, `ocr`, `ocac` and restored sessions,
  ACC selects the transparent `acc-kitty` theme for the child process.
  Prompt boxes stay opaque. The theme is available under
  `~/.config/opencode/themes/acc-kitty.json` by default, respecting
  `XDG_CONFIG_HOME` and `OPENCODE_CONFIG_DIR`. ACC preserves an explicit
  theme in `cli.json` or `OPENCODE_CLI_CONFIG_CONTENT`, which can hide the
  logo. It also leaves settings alone if they cannot be read as JSON.
  Running OpenCode sessions keep their theme until you select `acc-kitty`
  with `/themes` or relaunch. Setting
  `ACC_KITTY_BACKGROUND_LOGO=0` disables the automatic
  theme selection. See `acc help oca` and `acc help env`.
- Every outlined agent terminal also shows a `5m ago` label at the
  **top-right** of its titlebar, in the same style the notes app uses for its
  row ages. It measures when the session's **worktree files last changed** —
  the newest modification time among the files `git status` reports as dirty,
  otherwise the `HEAD` commit time — so a terminal that is merely open or
  redrawing never looks fresher than the work in it. Sessions whose worktree
  cannot be read fall back to terminal activity, including new Codex quota
  notices in the pane. It is right-aligned but
  reserves the window controls' width, so it never sits under the
  minimize/maximize/close buttons; set `ACC_OUTLINE_BUTTON_ZONE_PX` when a
  theme's control cluster is wider or narrower than the default 132 px. Both
  instants ship with the instance data (`last_change_at` / `last_change_ago`
  and `last_activity_at` / `last_activity_ago` in
  `~/.local/state/codex-agent-tracker/agent_status_snapshot.json`), the probe
  is cached per worktree (`ACC_WORKTREE_CHANGE_TTL_SECONDS`, default 15 s) and
  runs `git --no-optional-locks` so it never disturbs your own git commands,
  and the X11 helper re-renders the label from that instant on its own poll.
  While Codex or Claude Code is queued to auto-continue at its usage reset,
  this same corner shows a yellow-green negative countdown such as `-4:01:42`
  instead of age. It works for note-less `cx1`, `cx2`, and `cca` sessions
  because ACC owns the pane state and publishes the reset instant; no Linux
  Keyboard Workflows note is needed.
- Every outlined agent terminal also carries a **workspace number badge** in
  its own small box at the **top-left**, just left of the identity marker. The
  terminals of one workspace are numbered row by row exactly as they sit on
  screen — `1 2 3` across the top row, `4 5 6` across the next — and each
  workspace starts again at `1`. Numbering follows the **monitor layout** the
  helper reads from X11 (Xinerama): one head is numbered out completely before
  the next, heads taken left-most first and then top to bottom, so a portrait
  monitor reads `1 2 3 4` straight down instead of interleaving with the
  screens beside it. The X11 outline helper recomputes the numbers from live
  geometry on its own poll (shared rule in `scripts/acc_window_grid.py`), so
  retiling a terminal, dragging it, or sending it to another workspace or
  monitor renumbers the badges immediately. The helper polls at the fastest
  monitor's refresh rate while a window moves, the focus or workspace changes,
  or you edit a title. After half a second without a change it drops to 30 polls
  per second to save CPU, so the first movement can show up to 33 ms late.
- **`Ctrl+Super+<number>` focuses the badge you press.** `Ctrl+Super+1`…`9`
  and `Ctrl+Super+0` select terminals 1–10 of the current workspace, and the
  `Shift` variants (`Shift+Ctrl+Super+1`…`0`) reach 11–20 — the keyboard side
  of the same per-workspace numbering, so the pressed number is always the
  window you see. The helper publishes its live numbering to
  `~/.local/state/codex-agent-tracker/outline_window_index.json`; the shortcut
  runs `acc-window-select <number>` (`scripts/acc_window_select.py`), which
  resolves that file and activates the window with `xdotool windowactivate
  --sync`. Run `acc-window-select --list` to print the current numbering.
  The agent status menu uses `acc-window-select --note-id <id>` to resolve an
  exact published agent across workspaces, activate it, and center the pointer
  without acknowledging its completion.
  The installer disables GNOME's conflicting "open a new window of dash app
  N" (`Ctrl+Super+<number>`) bindings and restores them on uninstall.
- **`Super+the key above Tab` (Super+§ on Nordic keyboards) focuses a finished, unviewed task.** The shared
  `acc-window-select --next-unviewed` command reads the taskbar's completion
  acknowledgements and the outline helper's window index. After activation, the
  pointer moves to the center of the selected window. Focusing marks that
  completion viewed through the taskbar; a small selector acknowledgement file
  prevents repeat selection before its refresh. You can type another prompt
  in the focused terminal. Tasks on the current workspace are selected by
  ascending published badge number, matching the existing monitor and position
  ordering. Once this workspace is clear, the next press activates the lowest
  unread badge on the next workspace with pending completions, wrapping after
  the last workspace. Empty workspaces are skipped. With no eligible task
  anywhere, nothing moves (exit status 1). The cycle also enters the queue
  when the desktop or overview has focus. Running agents and input-waiting
  agents are skipped.
- **`Ctrl+Super+<arrow>` moves the selection one terminal at a time.** From the
  focused agent terminal, `Left`/`Right` step along its row and `Up`/`Down` to
  the nearest terminal in the row above or below — on `5` of a `1 2 3` / `4 5 6`
  workspace, `Left` selects `4` and `Up` selects `2`. The step runs on the same
  published boxes and the same grid rule as the badges (`acc-window-select
  --move left|right|up|down`), so arrow movement always matches the numbers you
  see. A step off the edge of one monitor continues to the nearest terminal on
  the head in that direction, so the arrows follow the screens as they are
  physically arranged; a step with nothing that way changes nothing, and
  pressing an arrow while some
  other window is focused enters the grid at terminal `1`. `Ctrl+Super+<arrow>`
  was picked because it is free on this desktop: plain `Super+<arrow>` is mutter
  tiling plus the maximize row from `linux_monitor_window_hotkeys`, and
  `Shift+Super+<arrow>` is GNOME's move-to-monitor/workspace used by
  `linux_workspaces_setup`.
- **Ready (DONE) CLI windows** pulse green until selected: a bright two-pixel
  core with an outward falloff cycles from dim green (`#1b793b`) to vivid
  green (`#48ff80`) every 1.6 seconds. The entire gradient changes brightness
  in its pixels, giving the core more than twice the green-channel brightness
  at the peak; a small color blend alone can look like a steady line.
  The glow stays green throughout and
  returns to the normal DONE outline after acknowledgement. For managed DONE
  windows, Kitty's native border is suppressed so a second green line cannot
  remain beside the pulse. The green core remains visible throughout the cycle.
  The helper paints the gradient directly because the desktop compositor
  ignores opacity changes on these child borders. A completion on
  another workspace waits until its window is visible; restarting the tracker
  preserves confirmed unread completions and already selected ones.
  The glow requires a native completion event or a final footer after an
  observed run: “Worked for” in Codex, or Claude Code's finish line such as
  “✻ Cooked for 3m 56s · done 1:37 AM”. Session startup, restoring an idle transcript, and
  temporary quiet/redraw gaps cannot trigger it.
  Each completion gets one glow. Selecting the window changes it to a short
  green pulse just inside the teal focus outline, then clears it after eight
  seconds. Transient tracker redraws that omit the completion timestamp do
  not shorten an already-started pulse. A completion that arrives while the
  window is selected gets the same short pulse. Clicking away ends it early;
  returning does not replay it. An old completion restored later does not
  start a glow. Running, blocked, and attention states retain their existing
  colors, and the focused window retains its teal selection cue. This applies through the
  `agent-command-center` tracker without a new command or setting.
- The **focused** window has a teal, translucent outline from the separate
  `linux_window_selection_indicator` GNOME Shell extension. It follows focus
  on every normal application window, including ACC agent terminals. ACC also
  colors the focused in-progress terminal's own phase border teal to match;
  other terminal borders continue to show their phase or rate-limit colors.
- Fresh `ca`, `oa`, `na`, `cca`, `cla`, `ga`, `qa`, `oca`, `va`, `aa`, and `ag`
  launches accept repeatable `--image FILE` options and `-i`/`--image-clipboard` before the prompt.
  The clipboard option reads a PNG or JPEG image and saves it under
  `~/.local/state/codex-agent-tracker/clipboard-images/` with private file
  permissions, so queued launches keep the image after the clipboard changes.
  One `-i` attaches exactly one saved image from the clipboard; the prompt
  remains text even when it contains commas or multiple words. Codex-derived
  runtimes submit the prompt text before its image attachments and show image
  labels after the text on the same logical line, for example
  `/goal inspect this screenshot [Image #1]`. Terminal-width wrapping still
  applies; image labels no longer form a separate block ahead of `/goal`.
  These saved images remain there until you remove them. Codex-derived runtimes
  accept native image arguments. Antigravity attaches them in its interactive
  composer before sending the prompt. Vibe receives the paths as `@` mentions,
  which become native attachments with a vision-capable model (`-m5f`, `-m5n`, `-ml4`, `-53f`);
  ACC declares `supports_images` on the model overlay. The other harnesses receive
  the validated absolute paths with instructions to use their image or file
  reader. Missing paths or a clipboard without a PNG/JPEG image fail before any
  agent starts. Attached images are summarized as visible `🖼 N` markers in
  `prompt-history` (including `prompt-history --json`), status/taskbar session
  context, and AFK cards for every harness; native image blocks and launch
  appendices are numbered once, adjacent markers group as `🖼 1,2`, and bounded
  previews retain a trailing marker instead of clipping it away.
- `ca -<model>` and `cca -<model>` select an exact upstream model for that
  launch. Run `ca ls` or `cca ls` to print every supported flag and exact
  model ID. Bare `cca -opus`, `-sonnet`, and `-haiku` shorthands always target
  Opus 5.6, Sonnet 5.6, and Haiku 4.5 respectively. Fresh `cca` launches use
  medium effort. With no model flag, `CLAUDE_MODEL` takes precedence over
  Claude settings, then ACC falls back to Opus 5.6. Use `-opus-5.6` or
  `-sonnet-5.6` to select the version explicitly and `-h` for high effort.
