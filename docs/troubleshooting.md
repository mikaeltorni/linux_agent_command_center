# Troubleshoot Agent Command Center

Logs, service checks, and fixes for common problems.

[Back to the README](../README.md)

## Logs and service checks

- Runtime logs are stored under the repository-local `.log/` directory.
- Logs: `cat ~/projects/linux_agent_command_center/.log/events.log`
- Global plugins: `codex plugin list` and `claude plugin list`
- Voice logs: `cat ~/projects/linux_agent_command_center/.log/voice.log`
- Service status: `systemctl --user status agent-command-center-tmux.service`
- Restart monitor: `systemctl --user restart agent-command-center-tmux.service`
- If an AI title request is rate-limited, the agent starts with the neutral
  `Task` title, which also appears in its taskbar entry. The monitor adopts a
  successful title cached later for that same session and updates the session
  browser, terminal title, and taskbar together. It preserves custom titles,
  including concurrent F2 renames, and keeps the running conversation and
  workspace. Long descriptions use the same shortening on both surfaces.
- If `agent_status_publisher.log` repeatedly reports a Kitty border color
  error, refresh the `agent_tracker` component with
  `bash install.sh --select agent_tracker` and restart the monitor service.
- Terminal outlines pause while GNOME Shell restarts in place on X11 and resume
  about five seconds after its window list returns. Updates received meanwhile
  are applied afterwards. Without the pause, outline work slowed the restart.
- Attach monitor: `tmux attach -t agent_command_center`
- The monitor service should show `active (running)` and `tmux list-sessions`
  should include `agent_command_center`; the service runner recreates that tmux
  session if it disappears.
- If a terminal is already stuck printing `;...u` key fragments after a Local
  run, start a fresh shell or run `reset`; new `qwen` runs restore the terminal
  before returning.
