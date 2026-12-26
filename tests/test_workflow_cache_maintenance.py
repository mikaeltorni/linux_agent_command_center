"""Public cache compatibility and reset regressions for workflow stage readers."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import agent_workflow_status as workflow
import workflow_stage_segments as stages


@pytest.fixture
def progress():
    """Build one measured plan with code actions for two independent features.

    Parameters: none.
    Returns: hashable workflow progress with independent expected stage counts.
    """
    print("parameters=none")
    result = workflow.WorkflowProgress(
        tasks=(("Investigate", "complete"), ("Write code", "in_progress")),
        microsteps=(
            workflow.WorkflowMicrostep(
                step=1, phase="Investigate", action="Inspect", status="complete",
                evidence="log", feature="-", stage="-",
            ),
            workflow.WorkflowMicrostep(
                step=2, phase="Write code", action="Test one", status="complete",
                evidence="passed", feature="a/one", stage="3.1",
            ),
            workflow.WorkflowMicrostep(
                step=3, phase="Write code", action="Implement one", status="in_progress",
                evidence="editing", feature="a/one", stage="3.2",
            ),
            workflow.WorkflowMicrostep(
                step=4, phase="Write code", action="Test two", status="pending",
                evidence="waiting", feature="b/two", stage="3.1",
            ),
        ),
    )
    print(result)
    return result


@pytest.mark.parametrize(("stage", "expected"), [
    ("3.0", True),
    ("3.12", True),
    ("3.1 Inspect", False),
    ("draft", False),
    ("", False),
])
def test_is_code_stage_result_compatibility(stage, expected):
    """Preserve stage results and one ordinary outer-cache hit per fresh entry.

    Parameters: stage - public Stage cell; expected - independently required Boolean.
    Returns: None.
    """
    print(f"stage={stage} expected={expected}")
    public = workflow.is_code_stage
    public.cache_clear()
    first = public(stage)
    second = public(stage)
    assert first is expected
    assert second is expected
    info = public.cache_info()
    assert (info.hits, info.misses, info.currsize) == (1, 1, 1)
    print(None)


def test_is_code_stage_cache_clear_recomputes(monkeypatch):
    """Require public cache clearing to reset counters and recompute the stage.

    Parameters: monkeypatch - isolated replacement for the module's regex owner.
    Returns: None.
    """
    print(f"monkeypatch={type(monkeypatch).__name__}")
    public = workflow.is_code_stage
    public.cache_clear()
    counted_re = SimpleNamespace(
        fullmatch=Mock(wraps=workflow.re.fullmatch), ASCII=workflow.re.ASCII,
    )
    monkeypatch.setattr(workflow, "re", counted_re)
    assert public("3.12") is True
    after_first = counted_re.fullmatch.call_count
    assert public("3.12") is True
    assert counted_re.fullmatch.call_count == after_first
    info = public.cache_info()
    assert (info.hits, info.misses, info.currsize) == (1, 1, 1)
    public.cache_clear()
    info = public.cache_info()
    assert (info.hits, info.misses, info.currsize) == (0, 0, 0)
    assert public("3.12") is True
    assert counted_re.fullmatch.call_count == after_first + 1
    assert public("3.12") is True
    assert counted_re.fullmatch.call_count == after_first + 1
    info = public.cache_info()
    assert (info.hits, info.misses, info.currsize) == (1, 1, 1)
    print(None)


def test_workflow_progress_blocks_result_compatibility(progress):
    """Preserve independent stage projections and ordinary cached-hit behavior.

    Parameters: progress - measured two-feature workflow fixture.
    Returns: None.
    """
    print(f"progress=<{len(progress.microsteps)} actions>")
    public = stages.workflow_progress_blocks
    public.cache_clear()
    first = public(progress)
    second = public(progress)
    expected = [
        ("Investigate", "", "complete", 1, 1),
        ("Write code", "a/one", "in_progress", 1, 2),
        ("Write code", "b/two", "pending", 0, 1),
    ]
    first_rows = [(block.phase, block.feature, block.status, block.completed, block.total)
                  for block in first]
    second_rows = [(block.phase, block.feature, block.status, block.completed, block.total)
                   for block in second]
    assert first_rows == expected
    assert second_rows == expected
    info = public.cache_info()
    assert (info.hits, info.misses, info.currsize) == (1, 1, 1)
    print(None)


def test_workflow_progress_blocks_cache_clear_recomputes(progress, monkeypatch):
    """Require public cache clearing to recompute progressed stage blocks.

    Parameters: progress - measured two-feature workflow fixture;
        monkeypatch - isolated counter around the real stage-segment entrypoint.
    Returns: None.
    """
    print(f"progress=<{len(progress.microsteps)} actions> monkeypatch={type(monkeypatch).__name__}")
    public = stages.workflow_progress_blocks
    public.cache_clear()
    segment_call = Mock(wraps=stages.workflow_stage_segments)
    monkeypatch.setattr(stages, "workflow_stage_segments", segment_call)
    first = public(progress)
    after_first = segment_call.call_count
    second = public(progress)
    assert first == second
    assert segment_call.call_count == after_first
    info = public.cache_info()
    assert (info.hits, info.misses, info.currsize) == (1, 1, 1)
    public.cache_clear()
    info = public.cache_info()
    assert (info.hits, info.misses, info.currsize) == (0, 0, 0)
    third = public(progress)
    assert third == first
    assert segment_call.call_count == after_first + 1
    fourth = public(progress)
    assert fourth == first
    assert segment_call.call_count == after_first + 1
    info = public.cache_info()
    assert (info.hits, info.misses, info.currsize) == (1, 1, 1)
    print(None)
