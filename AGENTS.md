# Agent Command Center — AGENTS.md

## Restarting the agent tracker after code changes

If you modify `scripts/codex-agent-tracker` (or any file it sources), restart the tracker so changes take effect:

```bash
systemctl --user restart codex-agent-tracker-tmux.service
```

This is required for TTS announcements, session watching, queue management, and all other tracker features to pick up your edits.

## Test TTS Voice Overlay

When running tests or any development command/code path that touches TTS agents,
regular TTS commands, or the runtime code that invokes them, play the default
robotic test voice saying exactly `OPENROUTER API SUMMARY testing` at the same
time as normal TTS output. Use the dedicated OpenRouter summary test voice
(`af_nova` by default), which must remain different from the console runtime
voices. The tracker command is `codex-agent-tracker test-tts-overlay`, and the
installed wrappers should invoke it for test runner, `tests`, TTS, and voice
work. This overlap is required so local humans do not confuse automated
test/development speech with production operations running on the same machine.

## Always re-run the installer after changes

Whenever you modify wrapper generation, shell helper commands, or anything in
`lib/codex_agent_tracker.sh` / `scripts/install_standalone.sh`, you must re-run
the installer so the generated wrappers and config are regenerated on this
machine:

```bash
bash install.sh
```

The installer is root-optional: run it without sudo. Root-only steps (apt
packages) are skipped and reported; only if one of those reported steps is
actually needed should you ask the user to run `! sudo bash install.sh` in the
session. Always do
this as the final step of any change that touches install/wrapper logic — do not
consider the change complete until the installer has been re-run.

## Clean Installation Compatibility

All repository changes must remain compatible with a clean installation run
through `installation_scripts/install.sh` and this repository's `install.sh`.
Do not rely on packages, files, settings, or manual steps that exist only on
the current machine. Add every required dependency, asset, configuration
step, and migration to the installer so a fresh checkout can reproduce the
complete setup.

Keep installation steps idempotent and verify the clean-install path for every
change.
