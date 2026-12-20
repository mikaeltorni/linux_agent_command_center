"""acc_afk_indicator.py — CLI entrypoint of the AFK indicator.
"""
import argparse
import os
from pathlib import Path




def main():
    """Dispatch the indicator's watch, manual dashboard, or terminal status mode.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    parser = argparse.ArgumentParser(description="Show ACC agent status")
    parser.add_argument(
        "--watch", action="store_true",
        help=f"show the agent status dashboard after {DEFAULT_SCREENSAVER_SECONDS} seconds of idle by default "
             "and apply the configured X11 monitor standby delay",
    )
    parser.add_argument("--show", action="store_true", help="open the status window now and keep it until clicked away")
    args = parser.parse_args()
    if args.show:
        watch(manual=True)
        print(None)
        return
    if args.watch:
        watch()
        print(None)
        return
    state = Path(os.environ.get("CODEX_AGENT_TRACKER_STATE_DIR", Path.home() / ".local/state/codex-agent-tracker"))
    snapshot = read_snapshot(state / "agent_status_snapshot.json")
    result = format_status(snapshot)
    print(result)
    print(None)
