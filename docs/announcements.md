# Spoken announcements: finish, rate limit, speed, and volume

Optional text-to-speech (TTS) announcements and how to mute or tune them.

[Back to the README](../README.md)

- [Restore speech](#restore-speech)
- [Rate-limit announcements](#rate-limit-announcements)
- [Finish announcements](#finish-announcements)
- [Silent mode](#silent-mode)
- [TTS speed](#tts-speed)
- [TTS volume](#tts-volume)

## Restore speech

If all agents go quiet, run `acc silent status`. If it prints `on`, run
`acc silent off` to unmute them.

If the command gives no answer or the terminal reports a missing speech
hook with exit code 127, run these commands from the ACC checkout.

```bash
bash install.sh --select tts_announcements
bash install.sh --detect | grep tts_announcements
acc silent status
```

Look for `installed` and check the mute setting again. If just one type of
announcement is missing, check `~/.config/agent-tts/announcements.env`
for disabled start, finish or attention announcements.

If only OpenCode is silent after an update, start a fresh `oca` session
to load the updated plugin. You can leave existing sessions open.

## Rate-limit announcements

`agent-command-center monitor` automatically queues one spoken announcement
per harness instance (the CX account for Codex) when its first auto-continue countdown,
account quota block, or explicit rate-limit/HTTP 429 error is detected.
`agent-command-center watch-sessions-once` performs the same check during one
scan. All tracked harness families share this path, including providers that
report a throttle without publishing an account countdown.

The message names the harness instance and known reset time, for example:
“Codex instance 2 rate limited. Reset in 4 hours and 15 minutes at thirteen
thirty-seven.” The tracker log records the same local reset time in 24-hour
digital form, such as `13:37`; speech uses natural clock wording, including
“oh” for single-digit minutes and “midnight” or “noon” when appropriate.
Other harnesses use names such as “Claude instance 1” and “OpenRouter instance
1”. Reset timing is included only when known, rounded up to whole minutes.
Rate-limit speech omits project and workspace announcements. Speech uses the
session's configured
voice and the existing `agent-tts` engine and mute settings, and is queued
asynchronously so it cannot hold up tracking. Other announcement types retain
their configured workspace behavior.

All sessions on one harness instance share a persistent announcement record:
opening another terminal, countdown ticks and tracker restarts do not repeat
the same announcement. Each CX account remains independent. A fresh timed
block after the saved reset can announce even if an earlier terminal has closed.
Otherwise, recovery rearms the instance only when all its observed sessions
are running or done, every previously blocked session is present, captures
are available and the account quota is unblocked. A healthy sibling, missing
pane, unsent draft or interruption cannot rearm an instance on its own. Missing or stale status
snapshots preserve the deduplication state; existing session records migrate
without replaying their announcements. Quiet account probes,
drafts, ordinary task prose, capacity notices and unrelated server failures
do not trigger rate-limit speech. The public command regressions and their
runner are documented in
[tests/rate_limit_announcements_coverage.md](../tests/rate_limit_announcements_coverage.md).

## Finish announcements

ACC delegates speech to `agent-tts`. On X11, start, finish, and input-request
announcements use the agent terminal's current workspace, numbered from 1.
For tmux agents, the engine resolves the terminal attached to that agent's
session instead of trusting a stale inherited `WINDOWID` or desktop focus.
Tracker-generated announcements pass the tracked process's terminal context
so the monitor's own workspace cannot be substituted. Moving a terminal is
reflected in later announcements. A session that has just opened names the
workspace its window is being moved to, even if the window has not arrived yet.
Detached or unresolvable terminals and
sessions attached on multiple workspaces announce "on an unknown workspace".

The public orchestration commands are
`agent-command-center announce --event <event> --voice <voice> --project-name <name>`
(where `<event>` is `start` or `finish`) and
`agent-command-center clarify --voice <voice> --project-name <name>`.
`ATTS_ANNOUNCE_WORKSPACE=0` disables the workspace suffix.

A tracked turn has one start and one finish claim. For Codex-family sessions,
a prompt hook or a matching native rollout can claim the start. A native
completion gives the Stop hook up to 10 seconds, then the tracker can
announce the finish for that account even while other agents are running.
Late and duplicate hooks share those claims. The account home and
conversation isolate direct hook announcements in the same project.
Independent turns can use identical wording and still play in sequence.

`agent-command-center turn-complete` and `agent-command-center announce --event finish`
use the same completion handler for a tracked turn. A direct announcement
matches the inherited run token and, when recorded, the launch feature key.
The `finish` command retires a wrapper when its process exits. The OpenCode
plugin forwards submitted prompt text and the native turn ID so the tracker
can associate workflow progress and speech with that turn. It also records the
exact OpenCode conversation for reopening from the ACC session picker, even
when that conversation predates the current wrapper. It reports unsuccessful
completions when execution fails or is interrupted (or on OpenCode v1 idle
after a matching assistant error), while staying quiet on shutdown reloads.
OpenCode form prompts, questions and permission requests use the same
project-based clarification speech as other tracked harnesses. While an
OpenCode request remains unanswered, ACC shows `ATTN` with the
awaiting-user-answer reason in `acc model-status --json` and the session
displays. The native plugin uses the internal `turn-input waiting|answered
--token TOKEN --turn-id ID --request-id ID` command to update that state.
OpenCode subagents and quiet probes are excluded. Vibe uses its native agent
hooks.

An agent CLI that another agent runs, such as `vibe -p` or `claude -p` started
from a Claude session, stays silent. Its starts, finishes, questions and title
changes do not affect the outer session, which keeps its own announcements,
status and top-right timer. This also holds for a `vibe -p` run left in the
background.
This also applies when the inner CLI runs detached, for example through `setsid`.

When the last running agent completes, ACC plays one announcement, such as
“All agents finished with Project widget done with testing.” The tracker uses
the last agent's completion message, cached feature title, or usual fallback
wording. If the status publisher sees a tracked completion first, it gives the
end hook up to 10 seconds to deliver the announcement, then uses the same
wording itself. A late hook for that turn does not replay the message.

If a rate limit stops the last running agent, ACC includes the reason in the
same announcement, for example, “All agents finished. Codex instance 2 rate
limited. Reset in 2 minutes.” When other agents are still running, the limit
keeps its own announcement.

When a provider reports that the selected model is at capacity, ACC keeps
the session pending and holds the “All agents finished” announcement until
the capacity wait clears and no work remains. Similarly, when ACC restarts a
live Codex pane onto another account to continue an active goal or interrupted
turn, it holds the “All agents finished” announcement for up to 15 seconds
while the restarted session resumes its turn, and releases the hold
immediately if the new process stops, is interrupted, or hits a rate limit.

When the running count reaches zero without a known completion or rate-limit
reason, ACC says “All agents finished.” A new tracked turn or an in-flight
terminal indicator can arm the next announcement. A pending answer can hold
the cycle open for the turn that was already running. A parked question, idle
startup, terminal redraw, or completed goal stays quiet. A hook-confirmed
in-flight turn stays active through transient completed footers until a turn
end, stop, interrupt, or rate-limit wait. After a reboot, a saved OpenCode or
Antigravity busy status from the previous boot cannot trigger a finish
announcement. If either provider reports new work before ACC receives a
start notification, ACC waits for that work to end before announcing that
all agents finished.

While the tracker records a turn start, the status display can update and
completion speech waits for the
saved turn state. A live Vibe spinner or an already tracked question can keep
that count above zero while the tracker reconnects to the resumed turn. The
standalone `agent-tts` engine coalesces repeated global playback requests and
honors silent mode.

## Silent mode

`acc silent` mutes every TTS announcement across ACC harnesses and per-turn
hooks. The same setting applies to Codex account shortcuts `cx1`–`cx9`; they do
not keep separate mute flags. Start, follow-up, finish, clarification, rate-limit,
and warning speech all receive this shared setting, including detached
announcements from the tracker monitor. Switching state speaks its own confirmation line
— "silent mode enabled / unmuted" — that always plays, even while muted, so the
toggle is audible. The confirmation omits the terminal workspace suffix.

```bash
acc silent on      # mute all announcements
acc silent off     # restore announcements
acc silent toggle  # flip the current state (default action)
acc silent status  # print "on" or "off"
agent-command-center silent status  # same, through the dispatcher directly
codex-agents-silent toggle           # same, via the shell helper
```

These commands delegate to the `agent-tts` engine, which owns the toggle. The
state uses ACC's shared state directory, `~/.local/state/codex-agent-tracker`
by default, and is stored in its `silent` file. Every speech call receives the
same directory as the mute command, so a standalone `agent-tts` setting cannot
accidentally override ACC mute. The directory follows
`ACC_TRACKER_STATE_DIR`; `ATTS_STATE_DIR` can override the engine state
directory. The `ATTS_SILENT` environment variable (legacy `ACC_SILENT` still
honored) overrides the persisted flag for a single invocation
(`ATTS_SILENT=1 …` mutes, `ATTS_SILENT=0 …` forces sound). While muted, voice
clips are still synthesized and cached — only playback is skipped — so the first
announcement after unmuting has no extra latency.

The optional agent taskbar status always shows a bell at its far left, even
when no agent windows are open. Click it to mute or unmute announcements across
all instances, using the same shared setting as `acc silent toggle` (or
`acc silent on` / `acc silent off`). A slashed bell means muted; a regular bell
means announcements are enabled. It updates during normal status polling,
including while its menu is open. The per-invocation environment overrides above
still apply. `acc model-status --json` exposes the effective setting as
`announcements_muted`.

## TTS speed

`agent-command-center speed` reads or updates the shared Kokoro speech-speed
multiplier. The default is `1.5`; setting a value persists across daemon and
per-turn hooks.

```bash
agent-command-center speed          # print the current speed
agent-command-center speed 1.25     # set speech speed to 1.25x
acc speed 1.25                      # same, via the shell helper
codex-agents-speed                  # print the current speed
```

These commands delegate to the `agent-tts` engine; the state persists to
`~/.local/state/agent-tts/tts-speed`. `ATTS_SPEED` (legacy
`ACC_TTS_SPEED`) overrides it for a single invocation.

## TTS volume

`agent-command-center volume` reads or updates the shared Kokoro playback volume
percentage. The default is `1000%`; ACC converts the percentage to ffmpeg dB gain
for the generated voice clip.

```bash
agent-command-center volume         # print the current volume
agent-command-center volume 1000    # set voice volume to 1000%
agent-command-center volume 1000%   # same
acc volume 1000                     # same, via the shell helper
codex-agents-volume                 # print the current volume
```

These commands delegate to the `agent-tts` engine; the state persists to
`~/.local/state/agent-tts/tts-volume`.

To force a fixed volume for the running tmux service, set `ATTS_VOLUME_PERCENT`
(legacy `ACC_TTS_VOLUME_PERCENT` still honored) before rerunning
the installer and restart the tracker service; otherwise source the generated
`.config/codex-agent-tracker/env` file in new shells and use `acc volume` to
persist a per-user override.
