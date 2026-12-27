"""Bind model flags that depend on the live provider catalogs."""
import sys
from agent_model_catalog import HARNESS_SELECTORS, VIBE_MODELS, effort_specs


def _add_antigravity_model_flags(parser):
    """Attach the configured Antigravity effort choices.
    Parameters: parser - Antigravity launcher.
    Returns: None.
    """
    print(f"parser={parser}", file=sys.stderr)
    parser.add_argument("--model")
    parser.add_argument("--effort", dest="reasoning_effort",
                           choices=HARNESS_SELECTORS["antigravity"].efforts)
    for effort in effort_specs():
        if effort.name in HARNESS_SELECTORS["antigravity"].efforts:
            parser.add_argument(f"-{effort.suffix}", f"--{effort.name}",
                                   dest="reasoning_effort", action="store_const", const=effort.name)
    print(None, file=sys.stderr)


def _add_vibe_model_flags(parser):
    """Attach the installed Vibe models and their supported thinking tiers.
    Parameters: parser - Vibe launcher.
    Returns: None.
    """
    print(f"parser={parser}", file=sys.stderr)
    vibe_models = parser.add_mutually_exclusive_group()
    vibe_models.add_argument("--model", default="", help="Vibe model alias (VIBE_ACTIVE_MODEL)")
    for flag, label, alias, _, levels, _vision in VIBE_MODELS:
        vibe_models.add_argument(flag, dest="model", action="store_const", const=alias,
                                 help=f"{label} ({alias}), thinking: {', '.join(levels)}")
    vibe_efforts = parser.add_mutually_exclusive_group()
    for effort in effort_specs():
        if any(effort.name in levels for *_, levels, _vision in VIBE_MODELS):
            vibe_efforts.add_argument(*effort.flags, dest="reasoning_effort", action="store_const",
                                      const=effort.name, help=f"use {effort.name} thinking with a supported Vibe model")
    print(None, file=sys.stderr)
