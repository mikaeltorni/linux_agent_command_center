"""Verify framework support ships with an isolated owner checkout."""
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
support = root / '.installer-support'
assert (support / 'bootstrap.sh').is_file(), 'Missing bundled framework bootstrap'
manifest = json.loads((support / 'manifest.json').read_text())
assert manifest['license'] == 'MIT'
assert 'if cm_single_submenu "$repo"; then rc=0; else rc=$?; fi' in (support / 'component_runtime.sh').read_text(), 'Missing strict-Bash menu cancellation handling'
assert 'Permission is hereby granted' in (support / 'LICENSE.md').read_text()
import hashlib
for name, expected in manifest['files'].items():
    assert hashlib.sha256((support / name).read_bytes()).hexdigest() == expected, name
assert {'component_runtime.sh', 'component_menu.sh', 'installation_config.py', 'hotkey_capture.py'} <= set(manifest['files'])
installer_sources = [root / 'install.sh', root / 'scripts/install_standalone.sh']
assert any('.installer-support/bootstrap.sh' in path.read_text() for path in installer_sources if path.is_file()), 'Installer does not use the packaged framework'
# LUKS owner policy permits static checks only outside a disposable VM.
if root.name.startswith('linux_luks_configuration') or (root / 'lib/luks_configuration.sh').is_file():
    assert '_isc_validate_ids()' in (support / 'component_runtime.sh').read_text(), 'Missing shared pre-effect lifecycle validation'
    print('PASS: LUKS static support closure and bootstrap; installer was not invoked')
else:
    with tempfile.TemporaryDirectory(prefix='standalone-owner-') as directory:
        temporary = Path(directory)
        checkout = temporary / 'owner'
        checkout.mkdir()
        tracked = subprocess.check_output(['git', '-C', str(root), 'ls-files'], text=True).splitlines()
        for relative in tracked:
            source = root / relative
            if not source.is_file() or source.is_symlink():
                continue
            target = checkout / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
        shutil.copytree(support, checkout / '.installer-support', dirs_exist_ok=True)
        tools = temporary / 'tools'
        tools.mkdir()
        marker = temporary / 'forbidden-call'
        for name in ('curl', 'wget', 'git', 'sudo', 'gsettings', 'dconf', 'systemctl', 'gnome-extensions', 'apt', 'apt-get'):
            file = tools / name
            lookup = '[ "$*" != "config --global --get core.hooksPath" ] || exit 1\n' if name == 'git' else ''
            file.write_text('#!/bin/sh\n' + lookup + 'printf "%s\\n" "$0 $*" >> "$FORBIDDEN_MARKER"\nexit 97\n')
            file.chmod(0o755)
        getent = tools / 'getent'
        getent.write_text('#!/bin/sh\nprintf "%s:x:%s:%s::%s:/bin/bash\\n" "$USER" "$(id -u)" "$(id -g)" "$HOME"\n')
        getent.chmod(0o755)
        home = temporary / 'home'
        home.mkdir()
        env = dict(HOME=str(home), USER=os.environ.get('USER', 'mk'), LOGNAME=os.environ.get('USER', 'mk'), PATH=str(tools)+':/usr/bin:/bin', XDG_CONFIG_HOME=str(temporary/'config'), XDG_CACHE_HOME=str(temporary/'cache'), XDG_STATE_HOME=str(temporary/'state'), FORBIDDEN_MARKER=str(marker), TERM='xterm', LANG='C.UTF-8')
        queries = (['--help'], ['--list-components'], ['--help', 'unexpected'], ['--list-components', 'unexpected'])
        if (checkout / 'scripts/install_standalone.sh').is_file():
            queries += (
                ['--config', 'release-test', '--help'],
                ['--list-select-configure-components'],
                ['--list-component-config-values'],
                ['--select', 'unknown-component'],
                ['--reconfigure=agent_tracker,agent_tracker'],
                ['--select=agent_tracker,,codex_wrapper'],
                ['--default', '--all'],
            )
        for arguments in queries:
            # Task Workspaces is atomic; its component protocol is a later cycle.
            if arguments == ['--list-components'] and (root / 'src/chrome.rs').is_file():
                continue
            result = subprocess.run(['bash', str(checkout/'install.sh'), *arguments], cwd=checkout, env=env, capture_output=True, text=True, timeout=30)
            expected_status = 2 if arguments[-1] in {
                'unexpected', 'unknown-component', '--reconfigure=agent_tracker,agent_tracker',
                '--select=agent_tracker,,codex_wrapper', '--all',
            } else 0
            assert result.returncode == expected_status, (arguments, result.returncode, result.stdout, result.stderr)
            assert not marker.exists(), marker.read_text() if marker.exists() else ''
        assert not (home / 'projects').exists(), 'Discovery created sibling checkouts'
        if (checkout / 'scripts/install_standalone.sh').is_file():
            command = shlex.join(['bash', str(checkout / 'install.sh')])
            cancelled = subprocess.run(
                ['script', '-qec', command, '/dev/null'], cwd=checkout, env=env,
                input='q\n', capture_output=True, text=True, timeout=30,
            )
            assert cancelled.returncode == 0, cancelled.stdout[-2000:] + cancelled.stderr
            assert 'Selection cancelled' in cancelled.stdout, cancelled.stdout[-2000:]
            assert not marker.exists(), marker.read_text() if marker.exists() else ''
            assert not (home / '.local/bin/agent-command-center').exists(), 'Discovery or rejection installed ACC'
    print('PASS: packaged licensed framework; isolated help/discovery uses no network, credentials or desktop mutations')

# Focused checks: the vendored loader pins ISC_FUNCTIONS_REF to the full commit
# SHA (via ISC_FUNCTIONS_PINNED_REF) and sha256-verifies every downloaded file
# against manifest.json before sourcing (fail closed). Entry-file content may
# live in sibling support modules, so substring assertions search across all of
# .installer-support, equally strict.
PIN = '33d7d1306ec15a46ac11523c540008efc132af08'
support_files = [path for path in sorted(support.rglob('*')) if path.is_file() and '__pycache__' not in path.parts]
loader_source = (support / 'component_loader.sh').read_text()
runtime_source = (support / 'component_runtime.sh').read_text()
assert f'ISC_FUNCTIONS_PINNED_REF="{PIN}"' in loader_source, 'component_loader.sh must pin ISC_FUNCTIONS_PINNED_REF to the commit SHA'
assert 'ISC_FUNCTIONS_REF="${ISC_FUNCTIONS_REF:-$ISC_FUNCTIONS_PINNED_REF}"' in loader_source, 'component_loader.sh must default ISC_FUNCTIONS_REF to the pinned commit SHA'
assert any(PIN in path.read_text(errors='replace') for path in support_files), 'pinned ref not found in any .installer-support file'
assert '_isc_verify_file_sha256' in loader_source, 'loader must verify downloads against manifest.json'
assert any('_isc_download_verified' in path.read_text(errors='replace') for path in support_files), 'support modules must download+verify the menu engine before sourcing'
assert 'linux_installation_scripts_functions/${ref}/component_menu.sh' in runtime_source, 'runtime must build the menu download URL from the selected ref'
assert 'ref="${ISC_FUNCTIONS_REF:-$ISC_FUNCTIONS_PINNED_REF}"' in runtime_source, 'runtime must default the menu ref to the pinned commit SHA'
assert any(f'ISC_FUNCTIONS_PINNED_REF:-{PIN}' in path.read_text(errors='replace') for path in support.glob('component_runtime*.sh')), 'pinned ref not found in runtime support modules'
assert any('_isc_verify_file_sha256 "$manifest"' in path.read_text(errors='replace') and 'component_menu.sh' in path.read_text(errors='replace') for path in support_files), 'runtime must sha256-verify the downloaded menu before sourcing'
probe = r'''
set -u
SUPPORT="$1"
PIN="$2"
source "$SUPPORT/component_loader.sh"
rc=0
[[ "${ISC_FUNCTIONS_PINNED_REF:-}" == "$PIN" ]] || rc=1
[[ "${ISC_FUNCTIONS_REF:-}" == "$PIN" ]] || rc=1
MANIFEST="$SUPPORT/manifest.json"
_isc_verify_file_sha256 "$MANIFEST" "$SUPPORT/component_menu.sh" component_menu.sh >/dev/null 2>&1 || rc=1
if _isc_verify_file_sha256 "$MANIFEST" "$SUPPORT/component_menu.sh" component_runtime.sh >/dev/null 2>&1; then rc=1; fi
TMP="$(mktemp -d)"
cp "$SUPPORT/component_menu.sh" "$TMP/tampered.sh"
printf '# tampered\n' >> "$TMP/tampered.sh"
if _isc_verify_file_sha256 "$MANIFEST" "$TMP/tampered.sh" component_menu.sh >/dev/null 2>&1; then rc=1; fi
printf '{"files": {}}' > "$TMP/no-pin.json"
if _isc_verify_file_sha256 "$TMP/no-pin.json" "$SUPPORT/component_menu.sh" component_menu.sh >/dev/null 2>&1; then rc=1; fi
if _isc_verify_file_sha256 "$TMP/missing.json" "$SUPPORT/component_menu.sh" component_menu.sh >/dev/null 2>&1; then rc=1; fi
resolved="$(_isc_resolve_verify_manifest "$TMP/cache" 2>/dev/null)" || rc=1
[[ "$resolved" == "$MANIFEST" ]] || rc=1
rm -rf "$TMP"
printf 'rc=%s\n' "$rc"
exit "$rc"
'''
probe_env = {key: value for key, value in os.environ.items() if key != 'ISC_FUNCTIONS_REF'}
probe_result = subprocess.run(['bash', '-c', probe, 'probe', str(support), PIN], capture_output=True, text=True, env=probe_env)
assert probe_result.returncode == 0, (probe_result.returncode, probe_result.stdout, probe_result.stderr)
print('PASS: loader pins the framework commit SHA and sha256-verifies against manifest.json fail-closed')
