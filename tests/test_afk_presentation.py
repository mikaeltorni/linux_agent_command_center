"""Direct public checks for pure AFK presentation helpers."""

import acc_afk_cards as cards
import acc_afk_daily as daily


def test_category_badge_uses_valid_color_and_palette_fallback():
    """Resolve normalized category names and reject invalid published colors.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    assert cards.task_category_badge({"category": " Feature ", "category_color": "4ade80"}) == ("FEATURE", "#4ade80")
    assert cards.task_category_badge({"category": "config", "category_color": "bogus"}) == ("CONFIG", "#fbbf24")
    assert cards.task_category_badge({"category": "unknown"}) == ("", "")
    print(None)


def test_meter_blend_and_day_cell_hit_preserve_public_shapes():
    """Blend RGB channels with ties-to-even rounding and return the original hit box.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    assert daily.blend_meter_tint((100, 150, 200), (80, 100, 190)) == (94, 134, 197)
    first = (0, 0, 50, 50, "2026-01-01")
    second = [50, 50, 100, 100, "2026-01-02"]
    cells = [first, second, (0, 0, 1, 1), None]
    assert daily.day_cell_at(cells, 50, 50) is first
    assert daily.day_cell_at(cells, 75, 75) is second
    assert daily.day_cell_at(cells, 200, 200) is None
    assert daily.day_cell_at(None, 0, 0) is None
    print(None)


def test_antigravity_active_pools_follow_model_and_phase():
    """Classify active Antigravity models while ignoring other providers and inactive rows.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    rows = [
        ({"kind": "antigravity", "phase": "RUNNING", "model": "claude-test"}, None),
        ({"kind": "antigravity", "phase": "RUNNING", "model": "gemini-test"}, None),
        ({"kind": "antigravity", "phase": "RUNNING"}, None),
        ({"kind": "antigravity", "phase": "FINISHED", "model": "gpt-test"}, None),
        ({"kind": "codex", "phase": "RUNNING", "model": "gpt-test"}, None),
    ]
    assert cards.antigravity_active_pools(rows) == {"gemini", "claude_gpt"}
    print(None)
