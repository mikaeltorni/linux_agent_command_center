"""Focused sibling module of kitty_outline.py (kitty_outline_build).
"""
from __future__ import annotations
import sys




def build_outline_spec(
    note_id: str,
    color: OutlineColor | None,
    *,
    preserve_spacing: bool = False,
) -> OutlineSpec:
    """Build an edge-only outline apply/clear description.

    Args:
        note_id: Stable in-progress note id.
        color: Color to apply, or ``None`` to clear the outline.
        preserve_spacing: Clear only Kitty's native border color, retaining the
            margin used by the helper's primary edge frame.

    Returns:
        An :class:`OutlineSpec` that never requests geometry changes.
    """
    normalized = (note_id or "").strip()
    if color is None:
        action = "hide" if preserve_spacing else "clear"
        return OutlineSpec(
            note_id=normalized,
            color=None,
            action=action,
            opacity=OUTLINE_OPACITY,
            edge_only=True,
            changes_geometry=False,
            margin=OUTLINE_MARGIN if preserve_spacing else 0,
        )
    return OutlineSpec(
        note_id=normalized,
        color=color,
        action="apply",
        opacity=color.opacity,
        edge_only=True,
        changes_geometry=False,
        margin=OUTLINE_MARGIN,
    )


def _match_clause(
    note_id: str,
    *,
    window_id: str | None = None,
) -> str:
    """Return the kitty ``--match`` expression for one note-linked window.

    Prefers ``id:`` when the outer Kitty window id is known (tmux-client
    path). Falls back to env match for tests / direct-env launches.
    """
    wid = (window_id or "").strip()
    if wid:
        return f"id:{wid}"
    return f"env:{PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID_ENV}={note_id}"


def _kitty_base(kitty: str, listen_on: str | None) -> list[str]:
    """Return the ``kitty @ [--to ADDR]`` prefix for remote control."""
    base = [kitty, "@"]
    address = (listen_on or "").strip()
    if address:
        base.extend(["--to", address])
    return base


def build_outline_commands(
    spec: OutlineSpec,
    *,
    kitty: str = "kitty",
    listen_on: str | None = DEFAULT_KITTY_LISTEN_ON,
    window_id: str | None = None,
) -> list[OutlineCommand]:
    """Build kitty remote-control commands for one outline apply/clear/hide.

    Thin wrapper delegating to _build_outline_commands_impl.
    Parameters: spec, kitty, listen_on, window_id.
    Returns: the _build_outline_commands_impl result.
    """
    print(f"spec={spec}, kitty={kitty}, listen_on={listen_on}, window_id={window_id}", file=sys.stderr)
    _result = _build_outline_commands_impl(spec, kitty=kitty, listen_on=listen_on, window_id=window_id)
    print(_result, file=sys.stderr)
    return _result

def _build_outline_commands_impl(
    spec: OutlineSpec,
    *,
    kitty: str = "kitty",
    listen_on: str | None = DEFAULT_KITTY_LISTEN_ON,
    window_id: str | None = None,
) -> list[OutlineCommand]:
    """Build kitty remote-control commands for one outline apply/clear/hide.

    Commands only set border colors and a tiny internal margin. They never
    include resize/move verbs.

    Args:
        spec: Outline apply/clear description from :func:`build_outline_spec`.
        kitty: Path or name of the kitty binary.
        listen_on: Optional ``--to`` listen address; empty skips ``--to``.
        window_id: Optional kitty window id for ``--match id:…``.

    Returns:
        Ordered :class:`OutlineCommand` list ready for an injectable runner.
    """
    note_id = (spec.note_id or "").strip()
    if not note_id:
        return []
    base = _kitty_base(kitty, listen_on)
    match = _match_clause(note_id, window_id=window_id)
    commands: list[OutlineCommand] = []
    if spec.action in {"clear", "hide"} or spec.color is None:
        if spec.action != "hide":
            commands.append(
                OutlineCommand(
                    argv=[
                        *base,
                        "set-spacing",
                        "--match",
                        match,
                        "margin=0",
                    ],
                    action="clear_margin",
                    changes_geometry=False,
                )
            )
        commands.append(
            OutlineCommand(
                argv=[
                    *base,
                    "set-colors",
                    # Border colors only stick when --configured is set; without
                    # it kitty accepts the args (rc=0) but get-colors stays default.
                    "--configured",
                    "--match",
                    match,
                    # Kitty accepts none only for the active border. Its
                    # inactive and bell borders require actual colors.
                    "active_border_color=none",
                ],
                action="clear_colors",
                changes_geometry=False,
            )
        )
        return _assert_no_geometry(commands)

    css = spec.color.css_hex
    commands.append(
        OutlineCommand(
            argv=[
                *base,
                "set-colors",
                # Border colors only stick when --configured is set; without it
                # kitty accepts the args (rc=0) but get-colors stays default.
                "--configured",
                "--match",
                match,
                f"active_border_color={css}",
                f"inactive_border_color={css}",
                f"bell_border_color={css}",
            ],
            action="apply_colors",
            changes_geometry=False,
        )
    )
    commands.append(
        OutlineCommand(
            argv=[
                *base,
                "set-spacing",
                "--match",
                match,
                f"margin={int(spec.margin)}",
            ],
            action="apply_margin",
            changes_geometry=False,
        )
    )
    return _assert_no_geometry(commands)
