# Agent terminal closures on 7 October 2026

Both closures were kernel out-of-memory kills of the shared tmux server.
All times below are EEST (UTC+3). Original journal records remain intact.

| Time | Victim | Anonymous resident memory at kill |
| --- | --- | --- |
| 18:26:56 | `tmux: server`, PID 2317 | 22,688,888 kB (21.6 GiB) |
| 19:19:41 | `tmux: server`, PID 1337114 | 49,841,352 kB (47.5 GiB) |

The journal's boot ID is `4303a7c711354e49bb44b312835b8c7c`. Recheck the
original evidence with:

```sh
journalctl -b 4303a7c711354e49bb44b312835b8c7c -k --no-pager \
  | rg 'oom-kill:|Out of memory: Killed process|oom_reaper:'
```

At the second event, tmux clients reported `server exited unexpectedly` and
the ACC runner reported no server on `/tmp/tmux-1000/default`. These are
consequences of the kernel kill. The unit named in the victim's cgroup records
which service originally created the shared server; it does not establish
that the service deliberately closed the agent terminals.

## What consumes the memory

The global tmux history limit was `2147483647`. ACC's agent-session creator
also installs that value. Both agent panes and background application panes
inherit an effectively unlimited in-memory buffer. The desktop tmux defaults
come from the sibling `linux_configuration_setup` repository.

On the next login, `phrase_automation:app` held approximately 2 GB of history
within several minutes. After the ACC monitor started, its repeated diagnostic
parameter/return prints also accumulated rapidly. During investigation, that
monitor buffer exceeded 12 GB; the app buffer exceeded 6 GB. Individual agent
pane buffers were only a few megabytes. This repeated growth reproduces the
memory accumulation without deliberately exhausting RAM again. The historic
OOM records prove the server kills; no per-pane historical memory snapshot
survived to attribute each byte at the exact kill times.

The underlying combination is high-volume background diagnostic output and
unbounded tmux history. Native builds and many concurrent agents increase
overall system memory pressure, but the kernel selected tmux in both events.

## Separate overlay startup failure

After login at 21:53, `agent-command-center-tmux.service` waited for
`acc-harness-refresh.service`. Its refresh path called NVIDIA's native runtime
installer, which compiled Codex before allowing the monitor to start. The
refresh finished at 22:03:25 with a recorded 29.1 GB peak memory usage.

`scripts/install_standalone.sh --refresh-harnesses` now selects NVIDIA's
configuration/launcher refresh directly. Explicit installation still follows
the normal native-runtime update path. The dispatcher and installed wrappers
are refreshed, and disabled providers remain disabled.

Immediate overlay recovery used:

```sh
systemctl --user start --job-mode=ignore-dependencies --no-block \
  agent-command-center-tmux.service
```

The committed repair was merged and applied through:

```sh
bash install.sh --refresh-harnesses
systemctl --user restart agent-command-center-tmux.service
```

The user service is active, the monitor starts the outline helper, and status
snapshots update. The regression failed before the change and passed afterward;
the installer and NVIDIA library suites executed 72 passing tests.

## Current memory mitigation and its limits

Only the running ACC monitor and Phrase Automation app panes were replaced
with panes created under a 2,000-line limit. Original agent sessions and their
conversation history were retained. Last-2,000-line diagnostic samples were
saved under the task worktree's `tmp/`; Phrase Automation's normal application
log remains in its live checkout's `.log/` directory.

Tmux's `history-limit` option affects new panes; setting it and respawning an
existing pane does not replace its allocated history grid. The replacement
panes were verified using `#{history_limit}`, `#{history_size}` and
`#{history_bytes}`. Repeated observations show buffers of only a few megabytes.
Replacing very large panes can stall tmux while it reflows/frees their history;
avoid swapping a large old pane into a differently sized window.

## Permanent scrollback preservation

The shared framework now owns `tmux_background_output.py`, installed as
`~/.local/bin/tmux-background-output`. ACC monitor startup/reload and Phrase
Automation app startup/reload use it. Only those background windows have a
2,000-line grid. The global and agent conversation limits remain 2,147,483,647.

A tmux output pipe writes complete compressed chunks to private disk archives.
The recorder saves existing history before reloading, and archives are never
automatically deleted. When an old grid is larger than the limit, it creates a
small bounded pane before removing the archived old pane. Normal subsequent
reloads preserve the pane ID. No shared tmux server restart is needed.

Archive locations:

- ACC: `~/.local/state/codex-agent-tracker/scrollback/monitor/`
- Phrase: `/home/mk/projects/phrase_automation/.log/scrollback/app/`

Use `gzip -cd <directory>/*.gz | less -R` for complete retained diagnostics.
The earlier emergency mitigation retained only its last-2,000-line samples;
this recorder cannot recover rows already discarded or lost in the OOM kills.
Archives consume disk space instead of accumulating all output in RAM.

Private-server regression checks preserved every numbered output line and ANSI
bytes, verified the 2,000-line grid, retained an unrelated agent pane and global
history, preserved old history before migration, and rejected multi-pane
replacement without changing those panes. Shared framework checks, 74 ACC checks,
and 11 Phrase checks passed.

Live deployment used `bash install.sh --refresh-harnesses` and
`systemctl --user restart agent-command-center-tmux.service`. Phrase's autostart
installer copied the recorder. Its supervisor process alone was re-executed via
`systemctl --user kill --kill-whom=main --signal=SIGKILL phrase-automation-tmux.service`
(the existing `Restart=always` restarted it without its session-killing stop
trap); its app pane was then reloaded through the recorder from the live checkout.
Both services were active and archive files grew afterward. All 16 agent panes
and both maintenance shells retained their pane IDs, process IDs and history
limits. The tmux server's RSS was about 506 MiB at that observation, down from
the earlier multi-gigabyte diagnostic buffers. This confirms the live memory
bounds and recording; it is not a deliberate reproduction of an OOM kill.
