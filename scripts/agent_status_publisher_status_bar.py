"""agent_status_publisher.py — publishing the model status bar payload.
"""
from __future__ import annotations

import sys
from typing import Any

import acc_native


def _completion_agents(state: dict[str, Any], *, retired: bool = False) -> dict:
    """Project only the agent fields the native completion tracker consumes.
    Parameters: state - locked tracker data, retired - include pending hooks for closed agents.
    Returns: lifecycle observations without commands, prompts or environments.
    """
    print(f"state=<tracker> retired={retired}", file=sys.stderr)
    fields = ("active_started_at", "active_completed_at", "kind", "active_turn",
              "goal_completion_deferred", "goal_completion_checked_at", "codex_instance",
              "rate_limited_turn_at", "rate_limited_turn_deadline", "voice",
              "session_completion_pending_hook")
    tables = ("agents", "retired_end_hook_agents") if retired else ("agents",)
    result = {table: {token: {key: agent[key] for key in fields if key in agent}
                      for token, agent in state.get(table, {}).items()} for table in tables}
    print("result=<lifecycle>", file=sys.stderr)
    return result


def awaiting_finish_hooks(
    state: dict[str, Any], snapshot: dict[str, Any]
) -> dict[str, str]:
    """Identify voiced completions that may still receive a native end hook.

    Parameters: state - tracker lifecycle state; snapshot - observed phases and completion evidence.
    Returns: run tokens and turn start timestamps, most recent completion first.
    """
    print(f"state={object.__repr__(state)} snapshot={object.__repr__(snapshot)}", file=sys.stderr)
    result = dict(acc_native.call(None, "completion", action="hooks",
                                  state=_completion_agents(state, retired=True),
                                  entries=snapshot.get("entries", [])))
    print("result=<pending hooks>", file=sys.stderr)
    return result
