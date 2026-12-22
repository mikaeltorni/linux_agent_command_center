"""kitty_outline_helper.py — CLI entrypoint of the edge-outline helper.
"""
from __future__ import annotations




def main(argv: list[str] | None = None) -> int:
    """Entry point for the ACC outline helper script."""
    del argv
    return OutlineHelperApp().run()
