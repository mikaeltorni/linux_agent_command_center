# Terminal stability checks

Run from the task checkout using the existing environment:

```sh
/home/mk/projects/agent_command_center/.venv/bin/python -m pytest -q tests/test_standalone_install.py tests/test_nvidia_codex_lib.py
```

| Interface / case | Expected public observation | Saved check |
| --- | --- | --- |
| Login `refresh_harnesses_from_source` with installed providers | Native NVIDIA setup is never called; config refresh occurs; dispatcher and tracker refresh run; temporary mode variables are removed | `test_login_refresh_skips_native_provider_builds` |
| Explicit `refresh_installed_agent_wrappers` | Installed NVIDIA runtime still takes its normal setup path | `test_login_refresh_skips_native_provider_builds` |
| Login refresh with providers absent | No provider installer or refresh is called; disabled sessions remain disabled | `test_login_refresh_skips_native_provider_builds` |

These shell entrypoints accept no operands; numeric conversion and domain
validation do not apply. The installed runtime checks use the real user service
and fresh status snapshots; fixture checks stub all service and provider effects.

Preserved failure evidence: kernel journal boot `4303a7c711354e49bb44b312835b8c7c`
records OOM kills of `tmux: server` at 2026-10-07 18:26:56 and 19:19:41 EEST.
The second kill reports 49,841,352 kB resident anonymous memory. The login
refresh service on the next boot waited for a native NVIDIA Codex compilation
before allowing ACC's monitor to start.
