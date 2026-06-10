#!/usr/bin/env python3
"""Switch the single GPU-resident LM Studio coding model and persist it."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys


def log(level: str, message: str) -> None:
    """Write a leveled model-selector diagnostic to stderr."""
    print(f"[{level.upper()}] {message}", file=sys.stderr)


def load_profiles(path: Path) -> list[dict]:
    """Load model profiles from the catalog."""
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)["profiles"]


def selected_profile(profiles: list[dict], requested: str | None, state_file: Path) -> dict:
    """Resolve the persisted or default model profile."""
    selected = requested or ""
    if requested is None and state_file.is_file():
        selected = state_file.read_text(encoding="utf-8").strip()
    if requested is None and not selected:
        selected = next(profile["id"] for profile in profiles if profile.get("boot_preload"))
    for profile in profiles:
        if selected in (profile["id"], profile.get("command"), profile["model_key"]):
            return profile
    raise ValueError(f"Unknown LM Studio model profile: {selected}")


def run_lms(lms: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    """Run an LM Studio CLI command."""
    return subprocess.run(
        [str(lms), *args],
        check=check,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


def load_model(profile: dict, lms: Path) -> subprocess.CompletedProcess[str]:
    """Load one profile and return the CLI result."""
    args = [
        "load",
        "-c",
        str(profile["context_length"]),
        "--gpu",
        str(profile["gpu"]),
        "--parallel",
        str(profile["parallel"]),
        "--identifier",
        profile["model_key"],
    ]
    if profile.get("ttl"):
        args.extend(["--ttl", str(profile["ttl"])])
    args.extend([profile["model_key"], "-y"])
    return run_lms(lms, *args, check=False)


def switch_model(profile: dict, profiles: list[dict], lms: Path) -> None:
    """Unload catalog models and load the selected profile."""
    run_lms(lms, "server", "start", check=False)
    loaded = run_lms(lms, "ps", "--json", check=False)
    previous = None
    if loaded.returncode == 0:
        try:
            identifiers = {
                item.get("identifier") or item.get("modelKey")
                for item in json.loads(loaded.stdout)
            }
            previous = next(
                (candidate for candidate in profiles if candidate["model_key"] in identifiers),
                None,
            )
        except json.JSONDecodeError:
            pass

    for candidate in profiles:
        run_lms(lms, "unload", candidate["model_key"], check=False)

    result = load_model(profile, lms)
    if result.returncode:
        sys.stderr.write(result.stderr or result.stdout)
        if previous and previous["id"] != profile["id"]:
            log("warn", f"Restoring previous model: {previous['model_key']}")
            load_model(previous, lms)
        raise RuntimeError(f"Failed to load LM Studio model: {profile['model_key']}")


def main() -> int:
    """Run the command-line entry point."""
    parser = argparse.ArgumentParser()
    parser.add_argument("profile", nargs="?", help="profile id or command")
    parser.add_argument("--restore", action="store_true", help="restore the persisted profile")
    parser.add_argument("--catalog", type=Path)
    parser.add_argument("--state-file", type=Path)
    args = parser.parse_args()

    home = Path.home()
    catalog = args.catalog or home / ".config/agent-command-center/configs/lmstudio/model-profiles.json"
    state_file = args.state_file or home / ".config/lm-studio/selected-model"
    lms = Path(os.environ.get("LMS_CLI", home / ".lmstudio/bin/lms"))
    profiles = load_profiles(catalog)
    if args.restore and args.profile:
        parser.error("--restore cannot be combined with a profile")
    if not args.restore and not args.profile:
        parser.error("a profile or --restore is required")
    profile = selected_profile(profiles, None if args.restore else args.profile, state_file)

    switch_model(profile, profiles, lms)
    state_file.parent.mkdir(parents=True, exist_ok=True)
    state_file.write_text(profile["id"] + "\n", encoding="utf-8")
    print(profile["model_key"])
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError) as exc:
        log("error", f"lmstudio-model: {exc}")
        raise SystemExit(1)
