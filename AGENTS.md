# Agent Command Center — AGENTS.md

## Restarting the agent tracker after code changes

If you modify `scripts/codex-agent-tracker` (or any file it sources), restart the tracker so changes take effect:

```bash
systemctl --user restart codex-agent-tracker-tmux.service
```

This is required for TTS announcements, session watching, queue management, and all other tracker features to pick up your edits.
