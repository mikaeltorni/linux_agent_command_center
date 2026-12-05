"""Tests for ACC's shell variables describing the current project path."""

from __future__ import annotations

import json
import os
import shlex
import subprocess
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parents[1]
HELPER = ROOT_DIR / "lib" / "acc_project_env.sh"


def _run_helper(cwd: Path, body: str) -> list[str]:
    """Source the helper in Bash and return its machine-readable output."""
    environment = os.environ.copy()
    for name in tuple(environment):
        if name.startswith("ACC_") and (name.endswith("_DIR") or name in {
            "ACC_PROJECT_NAME",
            "ACC_PROJECT_VARIABLE",
        }):
            environment.pop(name, None)
    script = f"""
set -euo pipefail
source {shlex.quote(str(HELPER))}
{body}
"""
    result = subprocess.run(
        ["bash", "-c", script],
        cwd=cwd,
        env=environment,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.splitlines()


def test_exports_git_checkout_root_and_acc_project_shorthand(tmp_path: Path):
    """A nested directory resolves to its checkout root and safe ACC variable."""
    project = tmp_path / "installation_scripts"
    nested = project / "docs" / "nested"
    nested.mkdir(parents=True)
    subprocess.run(["git", "init", "--quiet", str(project)], check=True)

    output = _run_helper(
        nested,
        'acc_update_project_env\nprintf \'%s\\n\' "$ACC_PROJECT_DIR" "$ACC_PROJECT_NAME" "$ACC_PROJECT_VARIABLE" "$ACC_INSTALLATION_SCRIPTS_DIR"',
    )

    assert output == [
        str(project.resolve()),
        "installation_scripts",
        "ACC_INSTALLATION_SCRIPTS_DIR",
        str(project.resolve()),
    ]


def test_exports_configured_directory_shortcut_for_current_project(tmp_path: Path):
    """A configured project path exposes its existing shortcut as ``kwad``."""
    project = tmp_path / "webar-demo"
    nested = project / "src"
    nested.mkdir(parents=True)
    config = tmp_path / "shortcuts.json"
    config.write_text(
        json.dumps(
            {
                "bindings": [
                    {
                        "sequence": "projects",
                        "action": "change_directory",
                        "path": str(tmp_path),
                    },
                    {
                        "sequence": "kwad",
                        "action": "change_directory",
                        "path": str(project),
                    },
                ]
            }
        ),
        encoding="utf-8",
    )

    output = _run_helper(
        nested,
        f'''\
export ACC_PROJECT_SHORTCUTS_FILE={shlex.quote(str(config))}
acc_update_project_env
printf '%s\\n' "$ACC_PROJECT_SHORTCUT"
''',
    )

    assert output == ["kwad"]


def test_leaves_project_shortcut_empty_without_a_matching_binding(tmp_path: Path):
    """An unconfigured directory does not invent a misleading shortcut."""
    config = tmp_path / "shortcuts.json"
    config.write_text(json.dumps({"bindings": []}), encoding="utf-8")

    output = _run_helper(
        tmp_path,
        f'''\
export ACC_PROJECT_SHORTCUTS_FILE={shlex.quote(str(config))}
acc_update_project_env
printf '<%s>\\n' "$ACC_PROJECT_SHORTCUT"
''',
    )

    assert output == ["<>"]


def test_keeps_visited_project_shorthand_when_shell_moves_projects(tmp_path: Path):
    """Project-specific variables remain usable after changing directories."""
    first = tmp_path / "first-project"
    second = tmp_path / "second.project"
    first.mkdir()
    second.mkdir()

    output = _run_helper(
        first,
        f'''\
acc_update_project_env
cd -- {shlex.quote(str(second))}
acc_update_project_env
printf '%s\\n' "$ACC_FIRST_PROJECT_DIR" "$ACC_SECOND_PROJECT_DIR" "$ACC_PROJECT_DIR"
''',
    )

    assert output == [str(first), str(second), str(second)]


def test_prompt_hook_refreshes_and_deduplicates_project_updates(tmp_path: Path):
    """The generated Bash hook refreshes once without replacing existing prompts."""
    output = _run_helper(
        tmp_path,
        '''\
PROMPT_COMMAND="existing_prompt"
acc_install_project_env_prompt_hook
acc_install_project_env_prompt_hook
printf '%s\\n' "$PROMPT_COMMAND"
''',
    )

    assert output == ["acc_update_project_env;existing_prompt"]


def test_prefers_linux_keyboard_workflows_shortcuts(tmp_path: Path):
    """Use the current shortcut registry and fall back for existing installations.
    Parameters: tmp_path - isolated home and checkout parent.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    projects = tmp_path / "projects"
    current = projects / "linux_keyboard_workflows"
    legacy = projects / "phrase_automation"
    for directory, sequence in ((current, "cpa"), (legacy, "old")):
        directory.mkdir(parents=True)
        (directory / "default.json").write_text(json.dumps({"bindings": [{
            "sequence": sequence, "action": "change_directory", "path": str(directory),
        }]}))
    script = f"""
export HOME={shlex.quote(str(tmp_path))}
unset ACC_PROJECT_SHORTCUTS_FILE
acc_update_project_env
printf '%s\\n' "$ACC_PROJECT_SHORTCUT"
"""
    assert _run_helper(current, script) == ["cpa"]
    (current / "default.json").unlink()
    assert _run_helper(legacy, script) == ["old"]
    print(None)
