"""Verify selected workflow is delivered through native instructions."""

import json

import pytest

import programming_prompts as pp


@pytest.fixture
def workflow_home(tmp_path):
    """Create isolated homes and an independently specified workflow source.

    Parameters: tmp_path - isolated fixture directory.
    Returns: temporary home, source environment and workflow body.
    """
    print(f"tmp_path={tmp_path}")
    home = tmp_path / "home"
    root = tmp_path / "prompts"
    source = root / "programming_prompt_rewritten_with_evals/prompts/programming-skills/workflow/SKILL.md"
    source.parent.mkdir(parents=True)
    body = "# Workflow\nCreate the assigned session plan before detailed investigation.\n"
    source.write_text("---\nname: workflow\ndescription: v1.0.0 — ordered workflow\n---\n" + body)
    registry = home / ".local/state/codex-agent-tracker/codex-instances.json"
    registry.parent.mkdir(parents=True)
    registry.write_text(json.dumps({"instances": [{"id": 2, "home": str(home / ".codex-account-2")}]}))
    result = home, {"PROGRAMMING_PROMPTS_DIR": str(root)}, body
    print(result)
    return result


@pytest.mark.parametrize("harness", pp.HARNESS_NAMES)
def test_selected_workflow_is_native_and_survives_rebuild(workflow_home, harness):
    """Keep explicit activation and workflow content in every native document.

    Parameters: workflow_home - isolated homes and source; harness - native target.
    Returns: None.
    """
    print(f"workflow_home={workflow_home} harness={harness}")
    home, env, body = workflow_home
    kwargs = {"home": home, "settings_path": home / "settings.json", "environ": env}
    pp.apply_action("enable", version="v2", skill_selectors=["workflow"], selectors=[harness], **kwargs)
    assert pp.skill_in_use("v2:workflow", harnesses=[harness], **kwargs) == (True, (harness,))
    paths = pp.HARNESS_BY_NAME[harness].instruction_paths(home)
    assert paths
    if harness == "ca":
        assert home / ".codex-account-2/AGENTS.md" in paths
    before = {}
    for path in paths:
        text = path.read_text()
        assert "Selection explicitly invokes workflow when included." in text
        assert "## Policy: v2:workflow" in text
        assert body.strip() in text
        before[path] = text
    pp.apply_action("rebuild", selectors=[harness], **kwargs)
    for path in paths:
        assert path.read_text() == before[path]
    assert pp.skill_in_use("v2:workflow", harnesses=[harness], **kwargs) == (True, (harness,))
    prompt = "/goal repair the startup display"
    assert pp.annotate_prompt_with_selected_skills(prompt, harness, **kwargs) == prompt
    print(None)


def test_missing_account_instructions_are_detected_and_repaired(workflow_home):
    """Detect missing global delivery even while a saved selection stays enabled.

    Parameters: workflow_home - isolated account registry and workflow source.
    Returns: None.
    """
    print(f"workflow_home={workflow_home}")
    home, env, body = workflow_home
    kwargs = {"home": home, "settings_path": home / "settings.json", "environ": env}
    pp.apply_action("enable", version="v2", skill_selectors=["workflow"], selectors=["ca"], **kwargs)
    path = home / ".codex-account-2/AGENTS.md"
    path.unlink()
    assert pp.skill_in_use("v2:workflow", harnesses=["ca"], **kwargs) == (False, ())
    pp.apply_action("enable", version="v2", skill_selectors=["workflow"], selectors=["ca"], **kwargs)
    assert pp.skill_in_use("v2:workflow", harnesses=["ca"], **kwargs) == (True, ("ca",))
    assert body.strip() in path.read_text()
    print(None)
