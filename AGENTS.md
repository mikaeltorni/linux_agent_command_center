# Agent Command Center — AGENTS.md

## Restarting the agent tracker after code changes

If you modify `scripts/codex-agent-tracker` (or any file it sources), restart the tracker so changes take effect:

```bash
systemctl --user restart codex-agent-tracker-tmux.service
```

This is required for TTS announcements, session watching, queue management, and all other tracker features to pick up your edits.

## Always re-run the installer after changes

Whenever you modify wrapper generation, shell helper commands, or anything in
`lib/codex_agent_tracker.sh` / `scripts/install_standalone.sh`, you must re-run
the installer so the generated wrappers and config are regenerated on this
machine:

```bash
sudo bash install.sh
```

The installer requires sudo. If you cannot provide a password non-interactively,
ask the user to run it via `! sudo bash install.sh` in the session. Always do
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

## Reloading GNOME Shell

When a change needs GNOME Shell to reload (extensions, themes, shell-side
configuration), reload it in place — never log the user out or terminate the
session.

- X11 session: run
  `busctl --user call org.gnome.Shell /org/gnome/Shell org.gnome.Shell Eval s 'Meta.restart("Restarting…")'`
  (equivalent to pressing Alt+F2 → `r`). This restarts gnome-shell while
  preserving the user's open windows and applications.
- Wayland session: there is no in-place reload. Ask the user to log out and
  back in themselves. Do NOT initiate it.

Never use any of the following to force changes through, regardless of session
type:

- `gnome-session-quit` / `--logout` / `--force`
- `loginctl terminate-session …` / `loginctl kill-user …`
- `systemctl --user stop gnome-session*` or similar unit stops
- `pkill -HUP gnome-shell`, `killall gnome-shell`, or any signal that ends the
  shell process on Wayland

Losing the user's open work is a worse outcome than waiting for them to reload
manually.
