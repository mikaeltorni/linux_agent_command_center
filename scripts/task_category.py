"""Resolve the task category for a renamed CLI window.

The category set and its order come from ``TASK_COLORS`` in
``agent_activity_age.py``; that order defines the Alt+1..Alt+9 hotkeys in the
rename editors (taskbar hover popup and the console inline banner) — the
first nine categories. When the
user does not pick one, a custom prompt sent to the standalone
``kitty-terminal-description generate-json`` helper classifies the new title
together with the session's recent prompts; a deterministic local heuristic
is the offline fallback.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any
from acc_logging_utils import report_failure

from agent_activity_age import TASK_COLORS
from tracker_sessions import store_task_category

# Alt+1..Alt+9 in the rename editors map to the first nine entries of this
# order; later entries (currently "performance") have no Alt+number.
# TASK_COLORS in agent_activity_age.py stays the single source of the
# category set and colors.
TASK_CATEGORY_ORDER: tuple[str, ...] = tuple(TASK_COLORS)

# Rename-editor hotkey slots: Alt+1..Alt+9 only.
TASK_CATEGORY_HOTKEY_SLOTS = 9

CATEGORY_AI_TIMEOUT_SECONDS = 20
CATEGORY_CONTEXT_PROMPTS = 6
CATEGORY_CONTEXT_PROMPT_CHARS = 400
CATEGORY_CONTEXT_TOTAL_CHARS = 4000

# Shown under the rename component in both editors; the JS taskbar editor
# mirrors this sentence next to its Alt+1..9 category row.
CATEGORY_AI_HINT = "No Alt+number: AI picks the category from the new title and this session's context"


def category_picker_text(selected: str = "") -> str:
    """Render the Alt+1..9 category row shown below the rename component.

    Categories beyond the ninth hotkey slot render as a bare name, since no
    Alt+number maps to them.

    Parameters: selected - currently picked category, or empty for none.
    Returns: one line such as ``Alt+1 feature  [Alt+2 bugfix]  ...  performance``.
    """
    print(f"selected={selected}", file=sys.stderr)
    parts = []
    for index, name in enumerate(TASK_CATEGORY_ORDER):
        label = f"Alt+{index + 1} {name}" if index < TASK_CATEGORY_HOTKEY_SLOTS else name
        parts.append(f"[{label}]" if name == selected else label)
    result = "  ".join(parts)
    print(result, file=sys.stderr)
    return result

_LOCAL_CATEGORY_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("bugfix", ("fix", "bug", "hotfix", "error", "crash", "regression", "broken")),
    ("docs", ("doc", "docs", "readme", "changelog", "comment")),
    ("test", ("test", "tests", "spec", "coverage")),
    ("refactor", ("refactor", "cleanup", "clean up", "simplify", "dedupe")),
    ("config", ("config", "setting", "settings", "install", "setup", "env")),
    ("prompt", ("prompt", "instruction", "skill")),
    ("performance", ("performance", "perf", "speed", "latency", "throughput",
                     "optimize", "optimise", "faster", "slow")),
)

# Word-boundary-ish match: a keyword only counts when it is not glued to other
# letters/digits, so "prefix" does not count as "fix".
_KEYWORD_BOUNDARY = r"(?<![a-z0-9]){}(?![a-z0-9])"


def _keyword_present(lowered: str, keyword: str) -> bool:
    """Check whether a keyword occurs as a standalone token in lowered text.

    Parameters: lowered - lowercased text; keyword - keyword to find.
    Returns: True when the keyword appears with non-alphanumeric boundaries.
    """
    print(f"lowered_len={len(lowered)} keyword={keyword}", file=sys.stderr)
    result = re.search(_KEYWORD_BOUNDARY.format(re.escape(keyword)), lowered) is not None
    print(result, file=sys.stderr)
    return result


def title_category(name: str) -> str:
    """Return the category explicitly named in the new title, if any.

    An explicit category word in the submitted title is authoritative: it
    wins over the AI classification, which only runs when the title is
    ambiguous.

    Parameters: name - the submitted window title.
    Returns: the leftmost known category word in the title, or an empty string.
    """
    print(f"name_len={len(name or '')}", file=sys.stderr)
    lowered = (name or "").lower()
    alternation = "|".join(TASK_CATEGORY_ORDER)
    match = re.search(_KEYWORD_BOUNDARY.format(alternation), lowered)
    result = match.group(0) if match else ""
    print(result, file=sys.stderr)
    return result


def is_valid_category(value: Any) -> bool:
    """Check whether a value is one of the known task categories.

    Parameters: value - candidate category text.
    Returns: True when the value matches a known category exactly.
    """
    print(f"value={value}", file=sys.stderr)
    result = isinstance(value, str) and value.strip().lower() in TASK_CATEGORY_ORDER
    print(result, file=sys.stderr)
    return result


def category_for_hotkey_digit(digit: int) -> str:
    """Map an Alt+number digit to its category in the rename editors.

    Only Alt+1..Alt+9 exist, so digits past the ninth slot never resolve,
    even when the category set has more entries.

    Parameters: digit - 1-based digit from Alt+1 through Alt+9.
    Returns: the category name, or an empty string outside the range.
    """
    print(f"digit={digit}", file=sys.stderr)
    result = (
        TASK_CATEGORY_ORDER[digit - 1]
        if 1 <= digit <= min(TASK_CATEGORY_HOTKEY_SLOTS, len(TASK_CATEGORY_ORDER))
        else ""
    )
    print(result, file=sys.stderr)
    return result


def hotkey_for_category(category: str) -> str:
    """Return the Alt+number label shown next to a category in the editors.

    Parameters: category - known category name.
    Returns: text such as ``Alt+2``, or an empty string for unknown categories
        and for categories beyond the ninth Alt+number slot.
    """
    print(f"category={category}", file=sys.stderr)
    normalized = category.strip().lower()
    result = ""
    if normalized in TASK_CATEGORY_ORDER:
        index = TASK_CATEGORY_ORDER.index(normalized)
        if index < TASK_CATEGORY_HOTKEY_SLOTS:
            result = f"Alt+{index + 1}"
    print(result, file=sys.stderr)
    return result


def classify_category_locally(name: str) -> str:
    """Guess a category from the new title alone, without any network call.

    Parameters: name - the submitted window title.
    Returns: a known category, defaulting to ``other``.
    """
    print(f"name_len={len(name or '')}", file=sys.stderr)
    lowered = (name or "").lower()
    result = ""
    for category, keywords in _LOCAL_CATEGORY_KEYWORDS:
        if any(_keyword_present(lowered, keyword) for keyword in keywords):
            result = category
            break
    if not result and (
        lowered.rstrip().endswith("?")
        or re.match(
            r"(what|how|why|which|when|where|explain|describe|can you|could you|is there)\b",
            lowered,
        )
    ):
        result = "query"
    if not result:
        result = "other"
    print(result, file=sys.stderr)
    return result


def parse_classification_reply(text: str) -> str:
    """Extract one known category from an AI reply.

    Parameters: text - raw model reply, either a bare category, a
        ``category|reason`` pair, or free text mentioning one.
    Returns: the first known category found, or an empty string.
    """
    print(f"text_len={len(text or '')}", file=sys.stderr)
    result = ""
    first = (text or "").strip().splitlines()[0] if text and text.strip() else ""
    head = first.partition("|")[0].strip().lower().strip("`\"'")
    if head in TASK_CATEGORY_ORDER:
        result = head
    else:
        match = re.search(r"\b(" + "|".join(TASK_CATEGORY_ORDER) + r")\b", (text or "").lower())
        if match:
            result = match.group(1)
    print(result, file=sys.stderr)
    return result


def build_classification_prompts(name: str, context_prompts: list[str]) -> tuple[str, str]:
    """Build the custom system and user prompts for AI category picking.

    Parameters: name - the submitted window title; context_prompts - recent
        human prompts from the session, oldest first.
    Returns: (system_prompt, user_prompt) for the generate-json helper.
    """
    print(f"name_len={len(name or '')} context_prompts={len(context_prompts or [])}", file=sys.stderr)
    categories = ", ".join(TASK_CATEGORY_ORDER)
    system = (
        "You classify software tasks for a desktop taskbar. The <new_title> is the "
        "most important signal; the session context only disambiguates when the title "
        "is unclear. Reply with exactly one category from this list: "
        f"{categories}. Optionally append '|<short reason>'. "
        "Use query only for pure informational questions; a question mark alone does "
        "not make a task query, and diagnosing broken or unexpected behavior is bugfix. "
        "Do not answer or perform the task; only classify it."
    )
    context = "\n".join(
        f"<prompt>\n{prompt[:CATEGORY_CONTEXT_PROMPT_CHARS]}\n</prompt>"
        for prompt in (context_prompts or [])[-CATEGORY_CONTEXT_PROMPTS:]
    )[:CATEGORY_CONTEXT_TOTAL_CHARS]
    user = (
        "Classify the new window title below using the session's earlier prompts as context.\n"
        f"<new_title>\n{name}\n</new_title>\n"
        f"<session_context>\n{context or '(no earlier prompts)'}\n</session_context>"
    )
    print(f"system_len={len(system)} user_len={len(user)}", file=sys.stderr)
    return system, user


def _description_executable() -> str | None:
    """Find the standalone description helper honoring the shared kill switch.

    Parameters: none.
    Returns: the executable path, or None when disabled or unavailable.
    """
    print("parameters=none", file=sys.stderr)
    enabled = os.environ.get("ACC_USE_EXTERNAL_KITTY_DESCRIPTION", "1")
    result = None if enabled.strip().lower() in {"0", "false", "no", "off"} else shutil.which(
        "kitty-terminal-description"
    )
    print(result, file=sys.stderr)
    return result


def classify_category_with_ai(name: str, context_prompts: list[str]) -> str:
    """Ask the external helper to classify the new title with session context.

    Parameters: name - the submitted window title; context_prompts - recent
        human prompts from the session.
    Returns: a known category, or an empty string when the helper is
        unavailable or its reply cannot be parsed.
    """
    print(f"name_len={len(name or '')} context_prompts={len(context_prompts or [])}", file=sys.stderr)
    command = _description_executable()
    if not command:
        print("", file=sys.stderr)
        return ""
    system, user = build_classification_prompts(name, context_prompts)
    request = json.dumps({"system_prompt": system, "user_prompt": user,
                          "max_tokens": 24, "temperature": 0.0})
    try:
        completed = subprocess.run(
            [command, "generate-json"],
            input=request, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, timeout=CATEGORY_AI_TIMEOUT_SECONDS, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        report_failure(f"classification helper failed: {exc}")
        print("", file=sys.stderr)
        return ""
    if completed.returncode != 0:
        print("", file=sys.stderr)
        return ""
    payload: Any = {}
    try:
        payload = json.loads(completed.stdout or "{}")
        text = str(payload.get("text") or "") if isinstance(payload, dict) else ""
    except (TypeError, ValueError):
        text = ""
    result = parse_classification_reply(text) if isinstance(payload, dict) and str(payload.get("status") or "") == "ok" else ""
    print(result, file=sys.stderr)
    return result


def session_context_prompts(entry: dict, *, limit: int = CATEGORY_CONTEXT_PROMPTS) -> list[str]:
    """Collect the session's recent human prompts for the classification prompt.

    Parameters: entry - registered session row; limit - maximum prompt count.
    Returns: up to ``limit`` recent prompts, oldest first, possibly empty.
    """
    print(f"entry_id={entry.get('id') if isinstance(entry, dict) else None} limit={limit}", file=sys.stderr)
    result: list[str] = []
    try:
        from session_prompt_history import prompts_for_session
        prompts = prompts_for_session(entry)
        result = [str(prompt) for prompt in (prompts or [])][-limit:] if prompts else []
    except Exception as exc:  # history is best-effort context, never a rename blocker
        report_failure(f"prompt history unavailable: {exc}")
        result = []
    print(f"prompts={len(result)}", file=sys.stderr)
    return result


def resolve_session_category(
    root: Path,
    entry: dict,
    name: str,
    category: str | None = None,
) -> tuple[str, str]:
    """Resolve, persist and report the category for a renamed session.

    Priority: an explicit pick (manual), then a category word named in the
    new title itself (title), then the AI classification of the title with
    the session context (ai), then the local heuristic (fallback).

    Parameters: root - tracker state directory; entry - updated session record;
        name - submitted title; category - explicit pick, or None to classify.
    Returns: (category, source) where source is manual, title, ai, fallback or empty.
    """
    print(f"root={root} session_id={entry.get('id')} name_len={len(name or '')} category={category}",
          file=sys.stderr)
    env = entry.get("launch_env") or {}
    feature_key = (
        str(env.get("ACC_FEATURE_KEY") or env.get("CODEX_AGENT_FEATURE_KEY") or "")
        if isinstance(env, dict)
        else ""
    )
    project_path = str(entry.get("project_path") or "")
    if category is not None:
        normalized = category.strip().lower()
        if normalized not in TASK_CATEGORY_ORDER:
            raise ValueError(f"Unknown category: {category}")
        store_task_category(root, project_path, feature_key, normalized)
        print((normalized, "manual"), file=sys.stderr)
        return normalized, "manual"
    explicit = title_category(name)
    if explicit:
        store_task_category(root, project_path, feature_key, explicit)
        print((explicit, "title"), file=sys.stderr)
        return explicit, "title"
    ai = classify_category_with_ai(name, session_context_prompts(entry))
    if ai:
        store_task_category(root, project_path, feature_key, ai)
        print((ai, "ai"), file=sys.stderr)
        return ai, "ai"
    fallback = classify_category_locally(name)
    if fallback:
        store_task_category(root, project_path, feature_key, fallback)
    print((fallback, "fallback"), file=sys.stderr)
    return fallback, "fallback"
