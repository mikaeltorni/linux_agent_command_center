# Away screen and daily agent time

The away-from-keyboard (AFK) dashboard and the calendar of agent working time.

[Back to the README](../README.md)

## AFK agent status display (prototype)

The `afk_indicator` installer component puts X11 monitors in standby after the
configured monitor standby delay. Keyboard or pointer activity wakes the
monitors. On GNOME X11, ACC checks the display layout after wake. If the same
monitors are connected but any of them stayed off or now mirrors another one, ACC
restores the pre-standby layout, including refresh rates and screen positions. A
waking monitor can drop its connection again, so ACC tries up to six times, at
least five seconds apart. It does not change the saved GNOME layout in
`~/.config/monitors.xml`.
On multi-monitor GNOME X11 desktops, `acc-afk-indicator --watch` also remembers
window positions before standby and refreshes them every minute while all
monitors remain connected. After wake it watches for display changes for 20
seconds, or up to 10 minutes while a monitor is still missing. Once the original
monitors and layout are stable again, it returns surviving windows that moved,
resized or changed maximized or fullscreen state to their saved placement.
Each terminal window is tracked separately, even when several run the same CLI.
Unchanged and newly opened windows stay put. The pending positions are kept in
`afk-window-recovery.json` in the tracker state directory, so a watcher restart
or a second standby does not lose them. They are discarded after recovery and
are not reused after a reboot.

The watcher also returns windows to their exact positions after a reboot. While
you work it saves the workspace, monitor, frame and maximized or fullscreen state
of ordinary application windows every minute in `afk-window-positions.json`. For
10 minutes after login, each window that reopens returns to its saved position
once it has stayed still for about 8 seconds; later moves are left alone. ACC
terminals are matched by session. Other windows are matched by application and
title, then by order after about 20 seconds, so several windows of one app whose
titles changed may swap places. Only a hash of each title is stored. ACC does not
reopen other applications itself; they must start at login or be opened within
those 10 minutes.

Positions are not saved while a known monitor is missing. If a monitor drops out
without ACC standby, windows that moved return when it reconnects. After 30
minutes of active use without it, the new layout becomes the saved one.

Window recovery uses system Python with `python3-gi` and `gir1.2-wnck-3.0`.
If these are missing, standby still works. Run
`sudo apt install python3-gi gir1.2-wnck-3.0` to enable recovery.

ACC also provides a dashboard with published agent statuses as color-coded cards.
Antigravity sessions appear in the working agents view while the native CLI
reports an active turn. A pending Antigravity tool approval appears in
**Awaiting answers**.
Each card shows its task category in ALL CAPS in its top-right corner, such as `BUGFIX`,
colored with the same category palette that tints the bottom taskbar logo
(green `feature`, red `bugfix`, blue `docs`, sky `performance`, and so on). Uncategorized
sessions show no badge.
Cards still follow workspace order within each group and can share a row
across workspaces. Sessions that need a reply flash in an **Awaiting answers** group
above the running sessions, with vertical space between the groups. Sessions
with a future auto-continue deadline sit below running sessions and show a
countdown such as `-4:12`. Sessions blocked by model capacity also appear below
running sessions with a red `! Model at capacity` notice, even without a retry
countdown. The elapsed clock holds at the time the session entered the wait
and resumes when work continues. The dashboard opens after **60 seconds of
desktop idle** when an agent is running, awaiting an answer, scheduled to resume,
or blocked by model capacity. Monitor standby has its own delay.
Opening the same dashboard manually with the status hotkey paints it in a
slightly green-shifted background shade, so the two triggers stay distinguishable.
The dashboard stays hidden while ACC has the monitors in standby.
Vibe sessions with a live activity spinner stay visible during quiet generation
and long tool calls. Claude Code sessions do too, including builds that draw the
spinner as `●`. The dashboard keeps all running, waiting and
scheduled cards visible together, with **Awaiting answers** at the top.
It adjusts the number of columns and card size to fit the space above the
activity grid. Scheduled sessions, including OpenCode retries, keep their
countdowns visible until the scheduled time.
While the automatic dashboard is visible, it checks for pointer movement
and keyboard input every 16 ms, independently of the one-second data refresh.
The first movement or ordinary keypress dismisses it. Playback and volume
keys keep controlling media without closing the dashboard. A dashboard opened with **Super+F** keeps keyboard focus on your current window and stays open through movement and typing. Press
**Super+F** again or click outside the dashboard to close it immediately.
On X11, display standby uses DPMS through `xset`, and media-key detection
uses `xinput` and `xmodmap`. The `xinput` and `x11-xserver-utils` packages
provide these tools. The installer reports missing packages.
Each compact card uses its whole background as a segmented workflow progress
bar, with the phase and progress details on the right. Muted phase colors and
a brighter lower edge distinguish completed phases, the current step, and
pending steps. The active step flashes every three seconds and shows `A1` for
the main agent or a worker ID such as `S1`. The card shows the same teal block per feature, with the same
small sections, as Kitty. An unavailable plan has a neutral background. Cards keep a uniform height without listing individual
workflow plan lines below their details. Cards show provider logos, the observed or selected
model, a color-coded reasoning effort beside it, and elapsed running time when
the run start is known. The five maintained harnesses (Claude Code, Codex,
Google Antigravity, Mistral Vibe, and OpenCode) draw their card logo in the
original brand color — the same colors as the window and taskbar icons — while
all other harnesses keep the neutral monochrome dashboard tint. A running
dashboard picks up replaced logo files on its next redraw. In-session Codex reasoning changes appear when the
tracker next reads the terminal footer. ACC uses the saved launch effort when
the footer does not expose a recognizable reasoning label. When multiple Codex
accounts are registered, their `CX1`, `CX2`, and other tags use the same colors
as the status bar. A running card shows remaining active work such as
`~4m left` once ACC has enough timing data. It shows `~est` while learning.
When available, a short active
goal or latest human prompt appears below the session details for running,
rate-limit queued, capacity-blocked, and unanswered-question cards; goal text is
purple and prompt text is gray, without a separate label. AFK cards replace
Codex image references — `image file:` paths (Codex goals), `<image …>…</image>`
tags (Codex/Vibe attachments), and `[Image #N]` placeholders (Codex prompts) —
and Vibe `@`-mentioned image files with numbered markers such as `🖼 1`;
adjacent images share a marker. Native Vibe attachments appear at the start of
the context as `🖼 1` or `🖼 1,2` for two images. The marker also appears for
an image-only prompt. The status-bar hover and workspace menu show session
context for running sessions. At the top, the heading shows a music-note
icon and the Spotify artist and track when its MPRIS player reports playback. If artist
metadata is unavailable, it shows the track alone. When playback is idle it
shows “No song playing” without the icon. The watcher polls playback in the
background every few seconds and re-queries immediately when a media key is
pressed, so the window opens on the current song. At the
bottom, a pinned twelve-week activity grid uses ACC’s shared daily commit, star and
token snapshot, the same source used by Linux Keyboard Workflows Notes. Weeks run
newest first. Each header shows total tokens and active agent time for that
week through the latest elapsed day, with a smaller centered `day.month`
date (no year) for the column's Sunday — the first day shown — directly below it. The muted violet time meter on the left and
the violet-blue token meter on the right are equally wide; both blend over their day cell with the same formula, each with its own tint, so they recede into the cell family. Each fills from the
bottom relative to the busiest visible week for its metric. A time total that
includes estimated days starts with `~`. Token
totals of one billion or more use two decimal places (for example, `1.50B`);
million totals below 100 million use one decimal (for example, `99.9M`),
while totals from 100 million to below one billion use whole millions (for
example, `999M`).
Daily cells show stars, commits, tokens, and active agent time by local date.
The top-left heading is the same trailing-24h summary line the Discord rich
presence overlay publishes: `N running | N commits | N tokens | N total
runtime | Model (effort) as favourite model`. The favourite model is ranked by
trailing-24h active runtime (per-model runtime first, then remaining
per-harness runtime, per-harness tokens, and recently worked sessions as
fallbacks) rather than open session count. A `RUNNING` session counts as soon
as ACC reports an active turn or run clock, even while the card says
**Awaiting plan** or **Estimating time**. An active workflow or a valid
time estimate also counts for a `RUNNING` session without active flags.
Active subagents working under a running session are included in the
`N running` total without separate wording.
`acc-afk-status` uses the same session list for cards and the running count.
It includes taskbar starts while the tracker catches up and respects a
newer finish. Scheduled retries keep their countdown cards and stay out
of the running count.

Below the model, a card shows the same change details as the taskbar tooltip:

| Detail | Color | Meaning |
| --- | --- | --- |
| `↑128` | Blue | Commits not pushed yet |
| `140 unreviewed commits` | Amber | Commits waiting for your code review |
| `+56707` | Green | Unreviewed added lines |
| `-56254` | Red | Unreviewed removed lines |

Details with nothing pending are left out. Narrow cards shorten the commit text
first, then drop it, and keep the line counts.

The heading aggregates the shared state
files (`daily_token_usage.json`, `daily_activity.json`,
`daily_agent_runtime.json`, `agent_status_snapshot.json`,
`model_status_bar.json`) that the
Discord overlay also reads. ACC supplies the running count. The token-counter
dependency supplies usage totals. The commit count can include work from the
previous date. When no activity data exists at all, the footer falls back to
the rolling **COMMITS (24H)** heading. The tracker refreshes
`daily_activity.json` in the background every five minutes.

Both displays use the shared collector and the same `commit_roots` list.
It includes visible ACC projects and local Git checkouts directly under
`~/projects`, excluding hidden projects and the separate notes sync checkout
unless explicitly registered. Discovery for commit counts does not register
projects or enable GitHub polling. The collector reads all local branches
and HEAD, including unpushed work, and counts each hash once by committer
time when the author or committer matches the configured Git email. It
does not fetch or count remote-only history.

ACC itself is the source of GitHub star activity: the monitor's
`acc-github-activity` program polls every registered project's origin stargazers through `gh` and records each
`starred`, `unstarred`, and `forked` event — including the username of who
removed a star — in
`$ACC_TRACKER_STATE_DIR/github_activity.json`. The snapshot nets star
changes per local day and user, so a user who stars and unstars on the same day
cancels out, while a different remover keeps both visible: `daily.stars` counts
gainers and `daily.minus_stars` counts removals, with `daily.star_actors`
naming the `added` and `removed` usernames per day. The AFK grid and
Linux Keyboard Workflows Notes calendars use a yellow `★N` for star gains and a
red `★N` for removals. In AFK, commits, tokens and agent time stay centered
in the day cell. Stars are centered vertically near the quarter point on
the left, with the red star first when both colors appear.
Linux Keyboard Workflows Notes reads the same ACC document for its activity log and
-REDSTAR notifications; the notes file's legacy `github_activity` is unioned
into ACC's source (deduped by event key), so removals that happened before
ACC's poller started — the GitHub API cannot report those retroactively —
stay visible as -REDSTAR.

The installer and login refresh update the installed AFK program when its
service is configured. To apply a checkout update manually, run
`bash install.sh --refresh-harnesses` and then
`systemctl --user restart acc-afk-indicator.service` if you use the AFK display.

## Daily agent time

Both calendars read `daily.runtime` from
`$ACC_TRACKER_STATE_DIR/daily_activity.json`. Each local date has
`seconds`, a display `label`, its `color`, and an `estimated` flag.
The calendars show the most recent twelve weeks where space allows. ACC
adds the time of concurrent agents and their active subagents together and splits runs at local
midnight. The duration ranges from soft orange to bright green at eight
agent-hours. Labels show seconds below a minute (`18s`), minutes and
seconds below an hour (`59:59`), and total hours and minutes from one
hour onward (`1h00m`, `1h23m`, `74h01m`). A gray label prefixed
with `~` includes estimated time.

The tracker records active time during live sessions. The console and AFK
elapsed clocks hold during an answer or rate-limit wait and resume for the
same turn when work starts again. The quota reset countdown still shows the
time until an available reset deadline.

For older dates and gaps in tracker coverage, ACC reads retained native
timing and subtracts waits when the records supply the evidence. Remaining
token-only days use the harness's median processed-token rate from up to 28
completed dates with both runtime and token totals. ACC uses a workspace
rate for a harness without its own samples and seeds the estimate at 2,000
processed tokens per second before any matching data exists. Estimates are
recomputed as the shared snapshot refreshes.

| Harness | Historical source |
| --- | --- |
| Codex and direct OpenAI API | Local Codex rollout lifecycle events and dated aborts. OpenAI's usage API provides bucketed requests and token totals. [Codex lifecycle](https://github.com/openai/codex/blob/main/codex-rs/docs/protocol_v1.md), [OpenAI usage API](https://platform.openai.com/docs/api-reference/usage/completions) |
| Local Qwen, OpenRouter, NVIDIA | ACC launches these with the Codex runtime and reads their separate local rollouts. Backend request timing describes individual generations. [LM Studio REST stats](https://lmstudio.ai/docs/developer/rest/endpoints), [OpenRouter generation metadata](https://openrouter.ai/docs/api/api-reference/generations/get-generation), [NVIDIA NIM latency](https://docs.nvidia.com/nim/benchmarking/llm/metrics) |
| Claude Code | Dated `turn_duration` records from local transcripts. Anthropic documents a separate active-time telemetry counter for sessions that export it. [Claude Code monitoring](https://code.claude.com/docs/en/monitoring-usage#active-time-counter) |
| Grok | Locally retained Build session turn and phase events, including explicit permission waits. [Grok Build](https://docs.x.ai/build/overview) |
| Mistral Vibe | Turn outcomes in saved session projections and input waits with journal timestamps. [Vibe session storage](https://github.com/mistralai/mistral-vibe/blob/main/vibe/plugins/builtins/vibe/skills/vibe/SKILL.md) |
| OpenCode | Completed assistant message spans from the local database. [OpenCode message schema](https://github.com/anomalyco/opencode/blob/v1.17.13/packages/opencode/src/session/message-v2.ts) |
| Cline | Dated assistant token counters. The retained interactive sessions lack reliable active-turn boundaries for this calculation. [Cline task history](https://docs.cline.bot/core-workflows/task-management), [Cline hooks](https://docs.cline.bot/customization/hooks) |

The scanner opens history read-only and caches timing from unchanged sources.
Incomplete histories can leave unrecorded work or waits. Days without
recorded durations or token counts have no duration label.

Directly below the heading, the Codex usage section shows each account on one
single-line row, with its 5h and weekly
windows side by side. Each available window shows its local reset time and a
live hours:minutes:seconds countdown; an elapsed reset is labeled “reset due”.
An account with any running Codex session also gets its estimated rate time on
the same row, right after the window's allowance, including when the session is
waiting on a background terminal.
The projection shows the time to depletion at the observed rate. If the
reported percentage pauses after an increase, the poller continues to measure
the elapsed time and moves the projection later as the observed rate slows.
Fresh readings with no measured consumption show `Observed rate · 0%/h · no
depletion`. `Observed rate · estimating` appears only until the poller has
measured a first rate for the window. After that the last measured rate stays
on screen for as long as a session runs, including across new turns, quota
resets, late polls and stale readings. A stale account that was never measured
shows `unavailable`. No rate is shown when no session runs on the account.
Idle accounts still show their allowance and reset countdown. A window with
0% remaining omits the rate detail. Weekly rate details appear for Pro
accounts only: [OpenAI's
pricing documentation](https://learn.chatgpt.com/docs/pricing#what-are-the-usage-limits-for-my-plan)
says Pro currently has no five-hour limit, while Plus and Standard Business do.
Unknown plans do not show a weekly forecast; their weekly usage and reset remain
visible. Enterprise/Edu flexible pricing has no fixed limits, but the account
plan label alone does not identify whether flexible pricing applies.

When Claude Code monitoring is enabled in the taskbar poller, `acc-afk-status`
and the automatic dashboard show a `CC` row after the Codex accounts. It shows
the remaining percentage, countdown and local reset time for the five-hour
and weekly limits, even with no Claude Code session running. While waiting
for fresh data, the row shows a refresh or retry message.
An exhausted account leaves idle Claude sessions off the dashboard. Claude’s
rate-limit options menu does not trigger **Awaiting answers** or an `INPUT`
label on the taskbar. Questions and permission requests still do. A session
shows a countdown when the limit blocks a running prompt or Claude schedules
an automatic retry.
While Claude Code is running, each window also shows its projected limit time
once two usage readings show an increase, and `Observed rate · estimating`
until then.
Antigravity’s
Claude/GPT quota stays in its own row.

When the sibling taskbar poller has a current Mistral Vibe reading, the AFK
display also shows a `Mistral Vibe` row styled like the Codex account rows:
the monthly window's remaining percentage, a live countdown and the local
reset time on one line, with the rate detail on the same line. While a Vibe session
is running, the poller estimates when the monthly allowance will run out and
the detail shows the projected limit (red when it falls before reset) or the
observed rate, the same as the Codex windows. Sign in with `va`, then run
`bash ../linux_taskbar_agentic_coding_cli_status_bar/install.sh --select vibe_monitor`
from the ACC checkout and restart the poller with
`systemctl --user restart agentic-cli-status.service`. The AFK display uses
the same status file as the taskbar. No browser cookie is required.

When the taskbar poller has a current, available Antigravity reading,
`acc-afk-status` and the automatic AFK dashboard show an `Antigravity` row.
Providers whose session is signed out, expired, stale, or otherwise
unavailable are hidden, matching the taskbar. With a current
reading it displays the five-hour and weekly windows for both Gemini and
Claude/GPT, including remaining percentage, countdown and local reset time.
The quota row also appears with no Antigravity session running. While a
session runs, each window with remaining allowance shows the poller's
projected limit or `Observed rate · estimating` on the same row.

Forecasts show the projected limit time and its hours-and-minutes difference
from reset. Red means the projection is before reset. Green means the current
rate would exhaust the allowance at or after reset. A large local clock
updates once per second at the right of the header. The window is
centered at 90% of the primary monitor size with 80% opacity on X11. It hides
when keyboard or mouse activity resumes and refreshes the displayed status while
visible. Linux Keyboard Workflows also reports keyboard and pointer input it captures
for menus, so interacting with Notes resets the delay even when GNOME does not
receive those events. The default
idle delay is 300 seconds. On X11 the prototype uses `xrandr` to place the
window on the primary monitor. It uses the GNOME Mutter idle monitor and Tk;
if Tk is missing, the installer reports the `python3-tk` package needed by the
system Python. Dashboard text uses Cairo and Pango for antialiased rendering;
if their runtime libraries are missing, the installer reports the required
packages. Other desktops and primary-monitor placement on Wayland have not
been verified. When cards exceed the available space, the display automatically
cycles through overlapping views of them while the activity grid stays fixed.

The Agent Usage panel uses minutes and seconds below one hour (`59:59`), hours
and minutes from one hour to under 36 hours (`35h59m`), and days and hours
from 36 hours onward (`1d13h`).
This applies to reset countdowns and projected offsets before or after reset.

The component is selected by default. The service runs
`acc-afk-indicator --watch` for the automatic dashboard and monitor standby.
Running `acc-afk-indicator` with no arguments prints the current status
snapshot to the terminal. ACC timeout commands manage monitor standby.

```bash
bash install.sh --select afk_indicator
bash install.sh --uninstall afk_indicator
at                    # show the monitor standby delay in seconds
at 10800              # put X11 displays in standby after three hours idle
acc at --clear        # restore the 300-second default
acc help at           # describe the short command
acc afk-time          # long form: show the delay in seconds
acc afk-time 60       # put X11 displays in standby after one minute idle
acc afk-time --clear  # restore the 300-second base delay
acc afk-time --muted           # show the idle delay used while muted
acc afk-time --muted 300       # use five minutes while muted
acc at --muted --clear        # make the muted profile inherit the base delay
acc help afk-time
acc help env          # includes registered environment commands
```

The optional muted delay follows the mute state of the default audio output,
as reported by `pactl`. An unset override or unavailable audio output uses
the base delay. If the desktop also has an idle-blanking timer, set that timer
later than the corresponding ACC delay so ACC can save the layout before
putting the displays in standby.

To change the automatic dashboard delay, use
`systemctl --user edit acc-afk-indicator.service` to set the service environment.
`ACC_AFK_SCREENSAVER_SECONDS` accepts a positive whole number of seconds and
defaults to 60.

```ini
[Service]
Environment=ACC_AFK_SCREENSAVER_SECONDS=20
```

Apply the dashboard override with
`systemctl --user restart acc-afk-indicator.service`.

The same component installs a custom hotkey for on-demand agent status.
Press **Super+F** (or your configured shortcut) to open the dashboard.
Press it again to hide it. The shortcut runs `acc-afk-status`.
A manually opened dashboard uses a slightly green-shifted background shade
(`#0c2422` instead of the automatic `#0a1421`), so a Super+F open is
distinguishable from the automatic idle appearance without looking unrelated.
While the display is awake, `acc-afk-indicator.service` keeps a dashboard
ready and refreshes its data about once a second, even when hidden.
Opening or closing it reuses the same window.

If the watcher is unavailable, `acc-afk-status` falls back to
`acc-afk-indicator --show`. This opens a standalone window that loads
on demand and stays open until you click away or select an agent.

The first frame uses the
display's dimensions for readable text, with the window centered on the
primary monitor when available. Click outside the window to dismiss it or
click an agent card to focus that agent's terminal. Hovering or clicking a day cell in
the bottom activity grid instantly opens a semi-transparent (50% opacity)
popup on the dashboard's monitor above the cell with that day's details: per-repository star and unstar
actors (`★ owner/repo +user`, `✖ owner/repo -user`), the day's totals, and a
per-harness breakdown of runtime, tokens and commits (commit counts are
attributed by each harness's runtime share and marked with `~`). The default
binding is the letter key physically closest to the left Super key that no
existing `<Super>` combo uses (`<Super>f` on a typical setup, scanned live
from `gsettings` at install time; `<Super>d` is reserved for the system
hide-all-windows hotkey and is never chosen). Configure it during setup with the
`ACC_AFK_STATUS_HOTKEY` environment variable (GTK form `<Super>t` or friendly
`super+t`); the resolved binding is stored as `afk_status_hotkey` in the
tracker settings and reused by later installs:

```bash
ACC_AFK_STATUS_HOTKEY='<Super>t' bash install.sh --select afk_indicator
bash install.sh --select afk_indicator   # scans and binds the closest free letter
acc-afk-status                           # toggle the prepared dashboard
acc-afk-indicator --show                 # open a standalone window
```

The `at` executable is an ACC shortcut and can shadow the system job-scheduling
command of the same name; invoke that command by its full path if needed. Other
setting shortcuts include `sp` (speech speed), `vol` (speech volume), `sil`
(announcement mute), and `gd` (automatic goal prefix). Each also works as an
`acc` subcommand and has detailed help with `acc help <name>`.

Standby settings are persistent and changes apply to the running indicator on
its next poll. The dashboard depends on ACC's tracker publishing its agent
snapshot and model-status document. The quota projections use
readings from the same account and carry the last measured rate forward while a
session runs. They disappear when the account's last session finishes.

## Maintainer regeneration of Spotify Unicode names

The Spotify metadata reader uses checked-in Unicode name tables. Normal ACC
installation and use do **not** run the generator, download Unicode data, or
require its maintainer binary. Regeneration is a separate maintainer operation
for reviewing changes to Python's named-escape behavior.

Use the interpreter whose `unicodedata.unidata_version` exactly matches the
requested table. The tested pairings and output paths are:

| Unicode version | Interpreter | Checked-in table |
| --- | --- | --- |
| 15.0.0 | Python 3.12.3 | `src/afk/unicode_names_data_15_0.rs` |
| 15.1.0 | Python 3.13.14 | `src/afk/unicode_names_data_15_1.rs` |
| 16.0.0 | Python 3.14.5 | `src/afk/unicode_names_data_16_0.rs` |

From a clean checkout, the following example uses only the matching Python
interpreter and files downloaded from unicode.org. It writes all generated
material to a temporary directory. Repeat it with each version/interpreter pair
above when reviewing all three tables.

```bash
work=$(mktemp -d /tmp/acc-unicode-regenerate.XXXXXXXX)
version=15.0.0
python=python3.12
mkdir -p "$work/sources"

curl --fail --location "https://www.unicode.org/Public/$version/ucd/NameAliases.txt" \
  --output "$work/sources/NameAliases-$version.txt"
curl --fail --location "https://www.unicode.org/Public/$version/ucd/NamedSequences.txt" \
  --output "$work/sources/NamedSequences-$version.txt"

VERSION="$version" "$python" - "$work/sources/canonical-$version.tsv" <<'PY'
import os
from pathlib import Path
import sys
import unicodedata

version = os.environ["VERSION"]
if unicodedata.unidata_version != version:
    raise ValueError(f"Python Unicode {unicodedata.unidata_version} != {version}")
with Path(sys.argv[1]).open("w", encoding="utf-8", newline="\n") as output:
    for codepoint in range(0x110000):
        name = unicodedata.name(chr(codepoint), None)
        if name is not None:
            output.write(f"{codepoint:X}\t{name}\n")
PY

CARGO_BUILD_JOBS=2 cargo build --release --locked \
  --bin acc-generate-afk-unicode-names
"$python" scripts/generate_afk_unicode_names.py \
  --version "$version" \
  --canonical "$work/sources/canonical-$version.tsv" \
  --aliases "$work/sources/NameAliases-$version.txt" \
  --sequences "$work/sources/NamedSequences-$version.txt" \
  --output "$work/generated.rs"
sha256sum "$work/generated.rs"
```

The generator rejects unexpected source hashes and checks the canonical file
against the matching interpreter's complete `unicodedata` catalog. Its output
records the public source hashes and the Python facade and native owner hashes.
Review the provenance and a normalized semantic diff before replacing the
corresponding checked-in table; the temporary output is not installed
automatically.
