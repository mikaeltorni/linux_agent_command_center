# Agent Command Center — AGENTS.md

## Restarting the agent tracker after code changes

If you modify `scripts/codex-agent-tracker` (or any file it sources), restart the tracker so changes take effect:

```bash
systemctl --user restart agent-command-center-tmux.service
```

This is required for TTS announcements, session watching, queue management, and all other tracker features to pick up your edits.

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

## Codex, Claude Code, Cline, and Grok installation ownership

Global Codex/Claude/Cline/Grok CLI installation, the tracking-aware Codex wrapper,
generated programming-prompts marketplaces, and plugin installation belong to
the sibling `linux_codex_claude_code_setup` repository. Agent Command Center
owns `ca`/`cca`/`cla` and their resume/commit variants, tracker runtime behavior,
Local/Qwen integration, and optional runtime hooks; do not reintroduce global
agent CLI installers here.
