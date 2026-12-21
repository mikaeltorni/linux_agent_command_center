"""Public parser regressions for composed model and effort selectors."""

import importlib.util
import json
import sys
import io
import os
from contextlib import contextmanager
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest


@pytest.fixture
def tracker(monkeypatch):
    """Load a fresh dispatcher without launching a runtime.

    Parameters: monkeypatch - scoped module search path updates.
    Returns: an isolated dispatcher module.
    """
    print(f"monkeypatch={monkeypatch}", file=sys.stderr)
    source = Path(__file__).resolve().parents[1] / "scripts" / "codex-agent-tracker"
    path = Path(os.environ.get("ACC_SELECTOR_SCRIPT", str(source)))
    monkeypatch.syspath_prepend(str(path.parent))
    loader = SourceFileLoader("chained_selector_tracker", str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules[loader.name] = module
    loader.exec_module(module)
    print(module, file=sys.stderr)
    return module


@pytest.mark.parametrize("command,selector,model", [
    ("ca", "sol", "gpt-6.2-sol"), ("cx2", "sol", "gpt-6.2-sol"),
    ("cac", "sol", "gpt-6.2-sol"), ("oa", "sol", "gpt-6.2-sol"),
    ("na", "sol", "gpt-6.2-sol"), ("cca", "opus", "claude-opus-5-6"),
    ("ccc", "haiku", "claude-haiku-4-5-20251001"),
    ("ga", "grok", "grok-4.7"), ("gr", "grok46", "grok-4.6"),
    ("gra", "grok45", "grok-4.5"), ("gac", "grok", "grok-4.7"),
    ("aa", "opus55", "claude-opus-5-5-medium"), ("ag", "55", "claude-opus-5-5-medium"),
])
@pytest.mark.parametrize("suffix,effort", [("h", "high"), ("m", "medium")])
@pytest.mark.parametrize("prefix", ["", "-"])
def test_combined_selectors(tracker, command, selector, model, suffix, effort, prefix):
    """Resolve model and effort while preserving a multiword prompt.

    Parameters: tracker - dispatcher; command - frontend; selector - model alias;
        model - expected id; suffix - effort alias; effort - expected tier; prefix - spelling.
    Returns: None.
    """
    print(f"tracker={tracker} command={command} selector={selector} model={model} suffix={suffix} effort={effort} prefix={prefix}", file=sys.stderr)
    args = tracker.parse_args([command, prefix + selector + suffix, "fix", "the", "bug"])
    assert args.model == model
    assert args.reasoning_effort == effort
    assert args.prompt == ["fix", "the", "bug"]
    print(None, file=sys.stderr)


@pytest.mark.parametrize(
    "command",
    (
        "ca", "cx", "cr", "cra", "cac",
        "oa", "ora", "oac", "na", "nr", "nra", "nac",
    ),
)
def test_terra_high_alias_dispatches_model_and_effort(tracker, launch_spy, command):
    """Launch Terra at high reasoning from every Codex-compatible frontend.

    Parameters: tracker - dispatcher; launch_spy - captured runtime calls;
        command - Codex-compatible frontend to exercise.
    Returns: None.
    """
    print(f"tracker={tracker} launch_spy={launch_spy} command={command}", file=sys.stderr)
    args = tracker.parse_args([command, "-terrah", "probe", "the", "model"])

    assert args.model == "gpt-6.1-terra"
    assert args.reasoning_effort == "high"
    assert args.prompt == ["probe", "the", "model"]
    assert args.func(args) == 127
    calls, _state = launch_spy
    assert len(calls) == 1
    _kind, argv, _env = calls[0]
    assert argv[argv.index("-m") + 1] == "gpt-6.1-terra"
    assert 'model_reasoning_effort="high"' in argv
    assert any("probe the model" in token for token in argv)
    print(None, file=sys.stderr)


@pytest.mark.parametrize(
    "selector,expected_effort",
    (
        ("-terral", "low"),
        ("-terram", "medium"),
        ("-terrah", "high"),
        ("-terraxh", "xhigh"),
        ("-terramax", "max"),
        ("-terraultra", "max"),
    ),
)
def test_terra_effort_suffixes_resolve_to_supported_runtime_tiers(
    tracker, launch_spy, selector, expected_effort
):
    """Resolve Terra effort suffixes and clamp ultra to Terra's max tier.

    Parameters: tracker - dispatcher; launch_spy - captured runtime calls;
        selector - composed Terra and effort spelling; expected_effort - effective tier.
    Returns: None.
    """
    print(
        f"tracker={tracker} launch_spy={launch_spy} selector={selector} expected_effort={expected_effort}",
        file=sys.stderr,
    )
    args = tracker.parse_args(["ca", selector, "probe"])

    assert args.model == "gpt-6.1-terra"
    assert args.func(args) == 127
    calls, _state = launch_spy
    assert len(calls) == 1
    _kind, argv, _env = calls[0]
    assert f'model_reasoning_effort="{expected_effort}"' in argv
    print(None, file=sys.stderr)


def test_selector_boundaries(tracker):
    """Keep selectors in prompts and option values literal; retain separate flags.

    Parameters: tracker - isolated dispatcher.
    Returns: None.
    """
    print(f"tracker={tracker}", file=sys.stderr)
    assert tracker.parse_args(["ca", "explain", "solh", "-solm"]).prompt == ["explain", "solh", "-solm"]
    assert "solh" in tracker.parse_args(["ca", "--", "solh"]).prompt
    args = tracker.parse_args(["ca", "--model", "solh", "-h", "probe"])
    assert args.model == "solh"
    assert args.reasoning_effort == "high"
    args = tracker.parse_args(["ca", "-nn", "solm", "probe"])
    assert args.no_note and args.model == "gpt-6.2-sol" and args.reasoning_effort == "medium"
    args = tracker.parse_args(["ca", "-sol", "-h", "probe"])
    assert args.model == "gpt-6.2-sol" and args.reasoning_effort == "high"
    assert tracker.parse_args(["ca"]).prompt == []
    assert tracker.parse_args([]).command is None
    assert tracker.parse_args(["ca", "unknownh"]).prompt == ["unknownh"]
    print(None, file=sys.stderr)


@pytest.mark.parametrize("argv", [["unknown"], ["ca", "--model"],
    ["ca", "-unknownh"], ["ca", "-solh", "-m"], ["ca", "-m", "solh"]])
def test_parser_rejections(tracker, argv):
    """Reject malformed dispatch, missing values and conflicting effort selections.

    Parameters: tracker - isolated dispatcher; argv - invalid public arguments.
    Returns: None.
    """
    print(f"tracker={tracker} argv={argv}", file=sys.stderr)
    with pytest.raises(SystemExit) as error:
        tracker.parse_args(argv)
    assert error.value.code == 2
    print(None, file=sys.stderr)


def test_catalog_class_support(tracker):
    """Resolve class-owned effort support for aliases and exact model ids.

    Parameters: tracker - isolated dispatcher.
    Returns: None.
    """
    print(f"tracker={tracker}", file=sys.stderr)
    import agent_model_catalog as catalog
    assert catalog.REASONING_EFFORTS[3].flags == ("-xh", "-xhigh", "--xhigh")
    assert catalog.REASONING_EFFORTS[4].flags == ("-max", "--max")
    assert catalog.supported_efforts("codex", "sol") == ("low", "medium", "high", "xhigh", "max", "ultra")
    assert catalog.resolve_effort("codex", "sol", "ultra") == "ultra"
    assert catalog.resolve_effort("grok", "grok45", "xhigh") == "high"
    assert catalog.resolve_effort("grok", "comp", "high") == ""
    assert catalog.supported_efforts("codex", "custom-model") == ("low", "medium", "high", "xhigh")
    assert catalog.supported_efforts("missing", "custom-model") == ()
    assert catalog.resolve_model_effort_flag("codex", "solxh") == ("gpt-6.2-sol", "xhigh")
    assert catalog.resolve_model_effort_flag("codex", "solultra") == ("gpt-6.2-sol", "ultra")
    assert catalog.resolve_model_effort_flag("codex", "solinvalid") is None
    print(None, file=sys.stderr)


ALL_SELECTORS = [
    *[(command, "solh", "gpt-6.2-sol", "high") for command in ("ca", "cx", "cr", "cra", "cac", "oa", "ora", "oac", "na", "nr", "nra", "nac")],
    *[(command, "opush", "claude-opus-5-6", "high") for command in ("cca", "ccr", "ccra", "ccc")],
    *[(command, "grokm", "grok-4.7", "medium") for command in ("ga", "gr", "gra", "gac")],
    *[(command, "localh", "local-fixture", "high") for command in ("qa", "qr", "qra", "qac")],
    *[(command, "clineh", "provider/cline-fixture", "high") for command in ("cla", "clr", "clra", "clac")],
    *[(command, "opencodexh", "provider/opencode-fixture", "max") for command in ("oca", "ocr", "ocac")],
]


@pytest.fixture
def launch_spy(tracker, monkeypatch):
    """Capture runtime execution with isolated state and mocked external effects.

    Parameters: tracker - dispatcher; monkeypatch - pytest scoped patching.
    Returns: captured commands and fresh tracker state.
    """
    print(f"tracker={tracker} monkeypatch={monkeypatch}", file=sys.stderr)
    state = {"agents": {}, "qwen_queue": [], "settings": {"qwen_parallelism": 1}}
    calls = []

    @contextmanager
    def fake_state():
        """Provide this test's tracker state without filesystem or locks.

        Parameters: none.
        Returns: a context yielding the isolated state.
        """
        print("parameters=none", file=sys.stderr)
        yield state
        print(None, file=sys.stderr)

    monkeypatch.setenv("QWEN_CODEX_LMSTUDIO_MODEL", "local-fixture")
    monkeypatch.setenv("CLINE_MODEL", "provider/cline-fixture")
    monkeypatch.setenv("OPENCODE_MODEL", "provider/opencode-fixture")
    monkeypatch.setenv("OPENCODE_VARIANT", "high")
    monkeypatch.delenv("ACC_CODEX_INSTANCE", raising=False)
    monkeypatch.setattr(tracker, "locked_state", fake_state)
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "resolve_resume_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Repo")
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda *args: 1)
    monkeypatch.setattr(tracker, "agent_metadata_env", lambda *args: {})
    monkeypatch.setattr(tracker, "exec_agent_command", lambda kind, path, env, command: calls.append((kind, list(command), dict(env))))
    monkeypatch.setattr(tracker, "goal_default_enabled", lambda: False, raising=False)
    monkeypatch.setattr(tracker, "goal_default_enabled_for_kind", lambda *args: False, raising=False)
    monkeypatch.setattr(tracker, "should_prefix_goal", lambda *args: False)
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda *args: None)
    monkeypatch.setattr(tracker, "summarized_prompt_title", lambda *args, **kwargs: "Probe")
    monkeypatch.setattr(tracker, "annotate_agent_prompt", lambda kind, prompt, **kwargs: prompt)
    monkeypatch.setattr(tracker, "programming_prompt_launch_args", lambda *args, **kwargs: [])
    monkeypatch.setattr(tracker, "attach_phrase_automation_linkage", lambda *args, **kwargs: None)
    monkeypatch.setattr(tracker, "apply_commit_skill", lambda prompt: "/commit " + prompt)
    monkeypatch.setattr(tracker, "apply_claude_commit_skill", lambda prompt: "/commit " + prompt)
    monkeypatch.setattr(tracker, "latest_cline_session_id", lambda *args: "session-fixture")
    monkeypatch.setattr(tracker, "persisted_lmstudio_model", lambda: "local-fixture")
    for name in ("clean_stale_agents", "scan_live_agents", "process_pending_qwen_interrupts", "clean_stale_queue_items", "mark_running_queue_done"):
        monkeypatch.setattr(tracker, name, lambda *args: None)
    monkeypatch.setattr(tracker.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(tracker.sys, "stdin", io.StringIO(""))
    result = calls, state
    print(result, file=sys.stderr)
    return result


@pytest.mark.parametrize("command,selector,model,effort", ALL_SELECTORS)
def test_every_harness_parser(tracker, launch_spy, command, selector, model, effort):
    """Select supported models and efforts on every launch/resume/commit frontend.

    Parameters: tracker - dispatcher; launch_spy - isolated effects; command - frontend;
        selector - combined spelling; model - expected model; effort - expected effective tier.
    Returns: None.
    """
    print(f"tracker={tracker} launch_spy={launch_spy} command={command} selector={selector} model={model} effort={effort}", file=sys.stderr)
    args = tracker.parse_args([command, selector, "probe", "the", "selector"])
    assert args.model == model
    assert getattr(args, "opencode_variant", getattr(args, "reasoning_effort", None)) == effort
    assert args.prompt == ["probe", "the", "selector"]
    assert tracker.parse_args([command, selector]).prompt == []
    print(None, file=sys.stderr)


@pytest.mark.parametrize("command,selector,model,effort", [case for case in ALL_SELECTORS if case[0] not in {"ccra", "clra"}])
def test_every_harness_runtime(tracker, launch_spy, command, selector, model, effort):
    """Check composed selectors reach the real runtime builder and Local queue.

    Parameters: tracker - dispatcher; launch_spy - captured effects; command - frontend;
        selector - combined spelling; model - expected runtime id; effort - expected tier.
    Returns: None.
    """
    print(f"tracker={tracker} launch_spy={launch_spy} command={command} selector={selector} model={model} effort={effort}", file=sys.stderr)
    calls, state = launch_spy
    args = tracker.parse_args([command, selector, "probe", "the", "selector"])
    assert args.func(args) == 127
    assert len(calls) == 1
    kind, argv, env = calls[0]
    model_flag = "--model" if kind in {"claude", "cline", "opencode"} else "-m"
    if kind == "opencode":
        assert argv[1:3] == ["--standalone", "--auto"]
        assert "mini" not in argv
        assert "--model" not in argv
        assert "--variant" not in argv
        cfg = json.loads(env["OPENCODE_CONFIG_CONTENT"])
        assert cfg["model"] == f"{model}#{effort}"
        assert cfg["agents"]["build"] == {"model": f"{model}#{effort}"}
    else:
        assert argv[argv.index(model_flag) + 1] == model
        if kind in {"claude", "cline", "grok"}:
            flag = {"claude": "--effort", "cline": "--thinking", "grok": "--reasoning-effort"}[kind]
            assert argv[argv.index(flag) + 1] == effort
        else:
            assert f'model_reasoning_effort="{effort}"' in argv
    assert any("probe the selector" in token for token in argv)
    if command == "qa":
        assert state["qwen_queue"][0]["reasoning_effort"] == "high"
        assert state["qwen_queue"][0]["lmstudio_model"] == "local-fixture"
    print(None, file=sys.stderr)


@pytest.mark.parametrize("command,selector,model,effort", ALL_SELECTORS)
def test_every_harness_validation(tracker, launch_spy, command, selector, model, effort):
    """Reject missing model operands and contradictory effort selectors everywhere.

    Parameters: tracker - dispatcher; launch_spy - isolated effects; command - frontend;
        selector - combined spelling; model - expected id; effort - expected tier.
    Returns: None.
    """
    print(f"tracker={tracker} launch_spy={launch_spy} command={command} selector={selector} model={model} effort={effort}", file=sys.stderr)
    for tokens in (["--model"], [selector, "-l"], ["-l", selector], ["-not-a-modelh"]):
        with pytest.raises(SystemExit) as error:
            tracker.parse_args([command, *tokens])
        assert error.value.code == 2
        assert launch_spy[0] == []
    print(None, file=sys.stderr)


@pytest.mark.parametrize("family", ["ca", "cx", "cr", "cac"])
@pytest.mark.parametrize("instance", range(1, 10))
def test_numbered_selectors(tracker, family, instance):
    """Keep instance identity and persistence when composing numbered commands.

    Parameters: tracker - dispatcher; family - command family; instance - account number.
    Returns: None.
    """
    print(f"tracker={tracker} family={family} instance={instance}", file=sys.stderr)
    args = tracker.parse_args([f"{family}{instance}", "solm", "probe"])
    assert args.codex_account_instance == str(instance)
    assert args.persist_codex_account_instance == (family in {"ca", "cx"})
    assert args.model == "gpt-6.2-sol" and args.reasoning_effort == "medium"
    print(None, file=sys.stderr)


@pytest.mark.parametrize("command,selector,expected_model,expected_flag", [
    ("ccra", "opush", "claude-opus-5-6", "--effort"),
    ("clra", "clineh", "provider/cline-fixture", "--thinking"),
    ("gr", "grokm", "grok-4.7", "--reasoning-effort"),
    ("ocr", "opencodexh", "provider/opencode-fixture", "max"),
])
def test_native_pickers_forward_selectors(tracker, launch_spy, monkeypatch, command, selector, expected_model, expected_flag):
    """Forward selectors on interactive native and cross-project resume pickers.

    Parameters: tracker - dispatcher; launch_spy - captured effects; monkeypatch - scoped patches;
        command - picker frontend; selector - combined spelling; expected_model - runtime id;
        expected_flag - effort/variant native option or expected OpenCode variant.
    Returns: None.
    """
    print(f"tracker={tracker} launch_spy={launch_spy} monkeypatch={monkeypatch} command={command} selector={selector} expected_model={expected_model} expected_flag={expected_flag}", file=sys.stderr)
    monkeypatch.setattr(tracker.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(tracker, "claude_all_sessions", lambda: [{"session_id": "chosen", "cwd": "/repo", "label": "probe", "mtime": 0}])
    monkeypatch.setattr(tracker, "pick_from_menu", lambda *args: "chosen\t/repo")
    args = tracker.parse_args([command, selector])
    assert args.func(args) == 127
    assert len(launch_spy[0]) == 1
    argv = launch_spy[0][0][1]
    env = launch_spy[0][0][2]
    if command == "ocr":
        assert argv[1:3] == ["--standalone", "--auto"]
        cfg = json.loads(env["OPENCODE_CONFIG_CONTENT"])
        assert cfg["model"] == f"{expected_model}#{expected_flag}"
        assert cfg["agents"]["build"] == {"model": f"{expected_model}#{expected_flag}"}
    else:
        assert expected_model in argv
        assert expected_flag in argv
        assert argv[argv.index(expected_flag) + 1] == ("medium" if command == "gr" else "high")
    print(None, file=sys.stderr)


@pytest.mark.parametrize("selector,expected", [("61solultra", "max"), ("grok45xh", "high"), ("comph", None)])
def test_runtime_support_limits(tracker, launch_spy, selector, expected):
    """Clamp unavailable tiers and omit reasoning on models that do not support it.

    Parameters: tracker - dispatcher; launch_spy - captured effects; selector - composed selection;
        expected - expected effective tier or None for disabled reasoning.
    Returns: None.
    """
    print(f"tracker={tracker} launch_spy={launch_spy} selector={selector} expected={expected}", file=sys.stderr)
    args = tracker.parse_args(["ca" if selector.startswith("61sol") else "ga", selector, "probe"])
    assert args.func(args) == 127
    argv = launch_spy[0][0][1]
    if selector.startswith("61sol"):
        assert 'model_reasoning_effort="max"' in argv
    elif expected is None:
        assert "--reasoning-effort" not in argv
    else:
        assert argv[argv.index("--reasoning-effort") + 1] == expected
    print(None, file=sys.stderr)


@pytest.mark.parametrize("catalog_kind,command", [("codex", "ca"), ("claude", "cca"),
    ("grok", "ga"), ("qwen", "qa"), ("cline", "cla"), ("opencode", "oca")])
@pytest.mark.parametrize("spelling", ["futureh", "-future-modelh", "-provider/future-v2h"])
def test_future_model_needs_only_catalog_entry(tracker, launch_spy, monkeypatch, catalog_kind, command, spelling):
    """Add a model once and expose every spelling through parsing, help and launch.

    Parameters: tracker - dispatcher; launch_spy - captured effects; monkeypatch - scoped patching;
        catalog_kind - model catalog key; command - runtime frontend; spelling - selector form.
    Returns: None.
    """
    print(f"tracker={tracker} launch_spy={launch_spy} monkeypatch={monkeypatch} catalog_kind={catalog_kind} command={command} spelling={spelling}", file=sys.stderr)
    import agent_model_catalog as catalog
    from acc_help import render_reference
    spec = catalog.ModelSpec("future-model", "provider/future-v2", "Future Model", aliases=("future",), efforts=("high",))
    monkeypatch.setitem(catalog.MODEL_CATALOGS, catalog_kind, (*catalog.MODEL_CATALOGS[catalog_kind], spec))
    args = tracker.parse_args([command, spelling, "future", "probe"])
    assert args.model == "provider/future-v2"
    assert args.prompt == ["future", "probe"]
    assert args.func(args) == 127
    if catalog_kind == "opencode":
        cfg = json.loads(launch_spy[0][-1][2]["OPENCODE_CONFIG_CONTENT"])
        assert cfg["model"] == "provider/future-v2#high"
        assert cfg["agents"]["build"] == {"model": "provider/future-v2#high"}
    else:
        assert "provider/future-v2" in launch_spy[0][-1][1]
    reference = render_reference(tracker._build_parser(), tracker.AGENT_TYPES, topic=command)
    assert "future-model" in reference and "Future Model" in reference
    assert catalog.supported_efforts(catalog_kind, "future") == ("high",)
    print(None, file=sys.stderr)


def test_future_effort_needs_only_effort_definition(tracker, monkeypatch):
    """Derive future effort parsing, transfer aliases and help from one definition.

    Parameters: tracker - dispatcher; monkeypatch - scoped catalog updates.
    Returns: None.
    """
    print(f"tracker={tracker} monkeypatch={monkeypatch}", file=sys.stderr)
    import agent_model_catalog as catalog
    from acc_help import render_reference
    effort = catalog.ReasoningEffort("deep", "d", "future fixture depth")
    monkeypatch.setattr(catalog, "REASONING_EFFORTS", (*catalog.REASONING_EFFORTS, effort))
    args = tracker.parse_args(["ca", "sold", "probe"])
    assert args.model == "gpt-6.2-sol" and args.reasoning_effort == "deep"
    assert tracker.parse_args(["ca", "-d", "probe"]).reasoning_effort == "deep"
    assert tracker._normalize_transfer_effort("-d") == "deep"
    assert "future fixture depth" in render_reference(tracker._build_parser(), tracker.AGENT_TYPES, topic="ca")
    print(None, file=sys.stderr)


def test_model_spelling_wins_suffix_collision(tracker, monkeypatch):
    """Resolve an exact model alias before interpreting its last letters as effort.

    Parameters: tracker - dispatcher; monkeypatch - scoped catalog update.
    Returns: None.
    """
    print(f"tracker={tracker} monkeypatch={monkeypatch}", file=sys.stderr)
    import agent_model_catalog as catalog
    spec = catalog.ModelSpec("solh", "fixture/solar-h", "Solar H")
    monkeypatch.setitem(catalog.MODEL_CATALOGS, "codex", (*catalog.MODEL_CATALOGS["codex"], spec))
    args = tracker.parse_args(["ca", "-solh", "probe"])
    assert args.model == "fixture/solar-h" and args.reasoning_effort == "medium"
    assert tracker.parse_args(["ca", "solh", "probe"]).prompt == ["solh", "probe"]
    print(None, file=sys.stderr)


def test_retained_defaults_and_busy_queue(tracker, launch_spy, monkeypatch):
    """Preserve commit defaults and forward explicit selections through a busy queue.

    Parameters: tracker - dispatcher; launch_spy - isolated state; monkeypatch - scoped queue stub.
    Returns: None.
    """
    print(f"tracker={tracker} launch_spy={launch_spy} monkeypatch={monkeypatch}", file=sys.stderr)
    assert tracker.parse_args(["qac", "probe"]).reasoning_effort == "low"
    monkeypatch.setattr(tracker, "running_qwen_count", lambda state: 1)
    queued = []
    monkeypatch.setattr(tracker, "queue_qwen_turn", lambda prompt, **kwargs: queued.append((prompt, kwargs)) or 127)
    args = tracker.parse_args(["qr", "localm", "probe"])
    assert args.func(args) == 127
    assert queued[0][1]["model"] == "local-fixture"
    assert queued[0][1]["reasoning_effort"] == "medium"
    assert launch_spy[0] == []
    print(None, file=sys.stderr)


@pytest.mark.parametrize("command", ["ca", "cx2", "cr", "cac", "oa", "na"])
@pytest.mark.parametrize("selector,model,effort", [
    ("solxh", "gpt-6.2-sol", "xhigh"),
    ("astramax", "gpt-6.3-astra", "max"),
    ("61solxh", "gpt-6.1-sol", "xhigh"),
    ("6astrah", "gpt-6-astra", "high"),
])
def test_gpt62_and_legacy_composed_selectors(tracker, command, selector, model, effort):
    """Parse current and legacy model selectors with their reasoning tier.

    Parameters: tracker - dispatcher; command - frontend; selector - combined alias;
        model - expected model id; effort - expected reasoning tier.
    Returns: None.
    """
    print(f"tracker={tracker} command={command} selector={selector} model={model} effort={effort}", file=sys.stderr)
    args = tracker.parse_args([command, selector, "test", "prompt"])
    assert (args.model, args.reasoning_effort, args.prompt) == (model, effort, ["test", "prompt"]), selector
    print(None, file=sys.stderr)


@pytest.mark.parametrize("selector,model,effort", [
    ("solultra", "gpt-6.2-sol", "ultra"),
    ("astraxh", "gpt-6.3-astra", "xhigh"),
    ("61solxh", "gpt-6.1-sol", "xhigh"),
    ("61terrahigh", "gpt-6.1-terra", "high"),
])
def test_versioned_models_reach_runtime(tracker, launch_spy, selector, model, effort):
    """Forward model IDs and reasoning tiers from selectors to the runtime.

    Parameters: tracker - dispatcher; launch_spy - isolated launcher; selector - combined alias;
        model - expected runtime ID; effort - expected runtime reasoning level.
    Returns: None.
    """
    print(f"tracker={tracker} launch_spy={launch_spy} selector={selector} model={model} effort={effort}", file=sys.stderr)
    args = tracker.parse_args(["ca", selector, "probe"])
    assert args.func(args) == 127
    argv = launch_spy[0][0][1]
    assert argv[argv.index("-m") + 1] == model, selector
    assert f'model_reasoning_effort="{effort}"' in argv, selector
    print(None, file=sys.stderr)


@pytest.mark.parametrize("selector,model", [
    ("-sol", "gpt-6.2-sol"),
    ("-astra", "gpt-6.3-astra"),
    ("-gpt-6.3-astra", "gpt-6.3-astra"),
    ("-62astra", "gpt-6.2-astra"),
    ("-61sol", "gpt-6.1-sol"),
    ("-6astra", "gpt-6-astra"),
])
def test_versioned_dash_selectors_reach_codex(tracker, launch_spy, selector, model):
    """Forward each current and legacy dash selector to Codex.

    Parameters: tracker - dispatcher; launch_spy - isolated launcher; selector - model flag; model - expected model ID.
    Returns: None.
    """
    print(f"tracker={tracker} launch_spy={launch_spy} selector={selector} model={model}", file=sys.stderr)
    args = tracker.parse_args(["ca", selector, "probe"])
    assert args.func(args) == 127
    argv = launch_spy[0][0][1]
    assert argv[argv.index("-m") + 1] == model, selector
    print(None, file=sys.stderr)


@pytest.mark.parametrize("command,selectors", [
    ("ca", ["-pers"]),
    ("cx1", ["-astra", "-pers"]),
    ("cr", ["-pers"]),
    ("cra", ["-pers"]),
    ("cac", ["-pers"]),
])
def test_persistent_mode_reaches_codex(tracker, launch_spy, command, selectors):
    """Send Persistent and its model through the normal Codex frontend.

    Parameters: tracker - dispatcher; launch_spy - captured runtime calls;
        command - Codex frontend; selectors - model and mode options.
    Returns: None.
    """
    print(f"tracker={tracker} launch_spy={launch_spy} command={command} selectors={selectors}", file=sys.stderr)
    args = tracker.parse_args([command, *selectors, "probe", "the", "mode"])
    assert args.func(args) == 127
    _kind, argv, _env = launch_spy[0][0]
    assert argv[argv.index("-m") + 1] == "gpt-6.3-astra"
    assert [token for token in argv if token.startswith("model_reasoning_effort=")] == [
        'model_reasoning_effort="persistent"',
    ]
    assert any("probe the mode" in token for token in argv)
    print(None, file=sys.stderr)


def test_persistent_mode_rejects_conflicting_options(tracker, launch_spy, capsys):
    """Reject alternate providers, fixed efforts and incompatible models.

    Parameters: tracker - dispatcher; launch_spy - captured launches; capsys - captured output.
    Returns: None.
    """
    print(f"tracker={tracker} launch_spy={launch_spy} capsys={capsys}", file=sys.stderr)
    for argv in (["ca", "-pers", "-max", "probe"], ["oa", "-pers", "probe"]):
        with pytest.raises(SystemExit) as error:
            tracker.parse_args(argv)
        assert error.value.code == 2, argv
    args = tracker.parse_args(["ca", "-62astra", "-pers", "probe"])
    assert args.func(args) == 2
    assert "requires GPT-6.3 Astra" in capsys.readouterr().err
    assert launch_spy[0] == []
    print(None, file=sys.stderr)
