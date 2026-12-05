#!/usr/bin/env python3
"""Resolve the GNOME hotkey that opens the AFK agent status window.

The AFK status window (``acc-afk-indicator --show``) gets a custom GNOME
keybinding. The default is the letter key physically closest to the left
Super key that no existing ``<Super>`` combo uses, scanned live from
``gsettings``; letters the system reserves for its own Super combos (the
hide-all-windows ``<Super>d``) are never chosen. Setup can override the
binding with the ``ACC_AFK_STATUS_HOTKEY`` environment variable (GTK form
``<Super>f`` or friendly ``super+f``); the resolved binding is persisted as
``afk_status_hotkey`` in the tracker settings so re-installs keep the user's
choice.

Usage:
    acc_afk_hotkey.py scan                # print each used Super+letter, one per line
    acc_afk_hotkey.py default             # print the scanned default binding
    acc_afk_hotkey.py resolve             # print the binding to register (env, persisted, scan)
    acc_afk_hotkey.py persist <binding>   # store the binding in tracker settings
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path

MEDIA_KEYS_SCHEMA = "org.gnome.settings-daemon.plugins.media-keys"
CUSTOM_KEYBINDINGS_KEY = "custom-keybindings"
SETTINGS_KEY = "afk_status_hotkey"
ENV_OVERRIDE = "ACC_AFK_STATUS_HOTKEY"
# This feature's own slot: its current binding must not count as "in use"
# when scanning for a free key, or the default would drift on every reinstall.
OWN_SLOT = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/acc-afk-status/"

# Approximate QWERTY key centers in key units: x across the main block, y by
# row (number row 0, QWERTY row 1, home row 2, bottom letter row 3, modifier
# row 4). The left Super key sits at (2.125, 4) between left Ctrl and Alt.
LETTER_POSITIONS = {
    "q": (0.0, 1.0), "w": (1.0, 1.0), "e": (2.0, 1.0), "r": (3.0, 1.0),
    "t": (4.0, 1.0), "y": (5.0, 1.0), "u": (6.0, 1.0), "i": (7.0, 1.0),
    "o": (8.0, 1.0), "p": (9.0, 1.0),
    "a": (0.25, 2.0), "s": (1.25, 2.0), "d": (2.25, 2.0), "f": (3.25, 2.0),
    "g": (4.25, 2.0), "h": (5.25, 2.0), "j": (6.25, 2.0), "k": (7.25, 2.0),
    "l": (8.25, 2.0),
    "z": (1.5, 3.0), "x": (2.5, 3.0), "c": (3.5, 3.0), "v": (4.5, 3.0),
    "b": (5.5, 3.0), "n": (6.5, 3.0), "m": (7.5, 3.0),
}
LEFT_SUPER_POSITION = (2.125, 4.0)

# Letters the system reserves for its own Super combos even when gsettings
# shows no binding for them: the hide-all-windows action (show desktop) owns
# <Super>d on this setup, so the AFK status hotkey must never take it.
RESERVED_SUPER_LETTERS = frozenset({"d"})

FRIENDLY_MODIFIERS = {
    "super": "Super", "super_l": "Super", "super_r": "Super", "meta": "Super",
    "ctrl": "Control", "control": "Control",
    "shift": "Shift",
    "alt": "Alt", "altgr": "Alt", "mod1": "Alt",
}


def gsettings_text(args, run=subprocess.run):
    """Run gsettings and return its stdout, tolerating failures.

    Parameters: args - gsettings argument list; run - subprocess runner.
    Returns: command stdout text, or an empty string when the call fails.
    """
    print(f"args={args} run={run}")
    try:
        completed = run(["gsettings", *args], check=False, capture_output=True, text=True, timeout=10)
        result = completed.stdout if completed.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        result = ""
    print(result)
    return result


def extract_quoted(text):
    """Pull every single-quoted value out of gsettings output.

    Parameters: text - raw gsettings output.
    Returns: list of quoted values in output order.
    """
    print(f"text={text}")
    result = re.findall(r"'([^']*)'", text)
    print(result)
    return result


def split_binding(binding):
    """Split an accelerator into its modifier set and final key name.

    Parameters: binding - GTK accelerator such as '<Ctrl><Super>1'.
    Returns: (modifiers, key) tuple, e.g. ({'Ctrl', 'Super'}, '1').
    """
    print(f"binding={binding}")
    match = re.fullmatch(r"((?:<[^<>]+>)*)([^<>]*)", binding.strip())
    if match:
        result = (frozenset(re.findall(r"<([^<>]+)>", match.group(1))), match.group(2))
    else:
        result = (frozenset(), binding.strip())
    print(result)
    return result


def super_letter_of(binding):
    """Read the letter of a binding that uses Super with a single letter key.

    Parameters: binding - GTK accelerator.
    Returns: the lowercase letter when Super is a modifier and the key is one letter, else None.
    """
    print(f"binding={binding}")
    modifiers, key = split_binding(binding)
    result = key.lower() if "Super" in modifiers and len(key) == 1 and key.isalpha() else None
    print(result)
    return result


def collect_bindings(run=subprocess.run):
    """Collect every registered accelerator, including custom keybinding slots.

    Parameters: run - subprocess runner.
    Returns: set of nonempty accelerator strings.
    """
    print(f"run={run}")
    bindings = {value for value in extract_quoted(gsettings_text(["list-recursively"], run)) if value}
    slots = extract_quoted(gsettings_text(["get", MEDIA_KEYS_SCHEMA, CUSTOM_KEYBINDINGS_KEY], run))
    for slot in slots:
        if not slot.startswith("/") or slot == OWN_SLOT:
            continue
        schema = f"{MEDIA_KEYS_SCHEMA}.custom-keybinding:{slot}"
        bindings.update(value for value in extract_quoted(gsettings_text(["get", schema, "binding"], run)) if value)
    print(bindings)
    return bindings


def used_super_letters(bindings):
    """Collect every letter that appears in any Super combo.

    Parameters: bindings - accelerator strings.
    Returns: set of lowercase letters used with the Super modifier.
    """
    print(f"bindings={bindings}")
    result = {letter for letter in (super_letter_of(binding) for binding in bindings) if letter is not None}
    print(result)
    return result


def reserved_super_letter_of(binding):
    """Read the letter of a plain Super combo on a system-reserved key.

    Parameters: binding - GTK accelerator.
    Returns: the lowercase letter when it is a plain Super+letter on a reserved key, else None.
    """
    print(f"binding={binding}")
    modifiers, key = split_binding(binding)
    letter = key.lower() if modifiers == frozenset({"Super"}) and len(key) == 1 and key.isalpha() else None
    result = letter if letter is not None and letter in RESERVED_SUPER_LETTERS else None
    print(result)
    return result


def letter_distance(letter, positions=LETTER_POSITIONS, origin=LEFT_SUPER_POSITION):
    """Measure the physical distance from the left Super key to a letter key.

    Parameters: letter - lowercase letter; positions - letter coordinate table; origin - left Super position.
    Returns: euclidean distance in key units.
    """
    print(f"letter={letter} positions={positions} origin={origin}")
    x, y = positions[letter]
    result = math.hypot(x - origin[0], y - origin[1])
    print(result)
    return result


def closest_free_super_letter(used, positions=LETTER_POSITIONS, reserved=RESERVED_SUPER_LETTERS):
    """Pick the unused, unreserved letter physically closest to the left Super key.

    Parameters: used - lowercase letters already bound with Super; positions - coordinate table; reserved - letters the system owns.
    Returns: the closest free lowercase letter.
    """
    print(f"used={used} positions={positions} reserved={reserved}")
    free = [letter for letter in positions if letter not in used and letter not in reserved]
    if not free:
        raise ValueError("every letter key is already bound or reserved with Super")
    result = min(free, key=lambda letter: (letter_distance(letter, positions), letter))
    print(result)
    return result


def default_binding(used):
    """Build the scanned default <Super><letter> binding.

    Parameters: used - letters already bound with Super.
    Returns: GTK accelerator string.
    """
    print(f"used={used}")
    result = f"<Super>{closest_free_super_letter(used)}"
    print(result)
    return result


def normalize_binding(value):
    """Convert a friendly 'super+shift+s' spec to GTK '<Super><Shift>s' form.

    Parameters: value - raw binding text.
    Returns: normalized GTK accelerator.
    """
    print(f"value={value}")
    text = value.strip()
    if "<" in text:
        result = text
    else:
        parts = [part.strip() for part in text.split("+") if part.strip()]
        modifiers = []
        key = ""
        for part in parts:
            modifier = FRIENDLY_MODIFIERS.get(part.lower())
            if modifier is not None:
                modifiers.append(modifier)
            else:
                key = part
        result = "".join(f"<{modifier}>" for modifier in modifiers) + key
    print(result)
    return result


def require_valid_binding(value):
    """Accept only a well-formed hotkey binding.

    Parameters: value - candidate binding text.
    Returns: the normalized GTK accelerator.
    """
    print(f"value={value}")
    binding = normalize_binding(value)
    if not re.fullmatch(r"(?:<[A-Za-z0-9_]+>)*[^<>\s]+", binding):
        raise ValueError(f"invalid hotkey binding: {value!r}")
    print(binding)
    return binding


def default_settings_path():
    """Locate the tracker settings file.

    Parameters: none.
    Returns: Path to settings.json under the tracker state directory.
    """
    print("parameters=none")
    state = Path(os.environ.get("CODEX_AGENT_TRACKER_STATE_DIR", Path.home() / ".local/state/codex-agent-tracker"))
    result = state / "settings.json"
    print(result)
    return result


def read_persisted_binding(settings_path):
    """Read the persisted AFK status hotkey, if any.

    Parameters: settings_path - tracker settings.json path.
    Returns: persisted binding string, or None when absent or unreadable.
    """
    print(f"settings_path={settings_path}")
    result = None
    try:
        document = json.loads(settings_path.read_text(encoding="utf-8"))
        value = document.get(SETTINGS_KEY) if isinstance(document, dict) else None
        if isinstance(value, str) and value.strip():
            result = value.strip()
    except (OSError, ValueError):
        result = None
    print(result)
    return result


def resolve_binding(env_value, persisted, used):
    """Resolve the hotkey in priority order: env override, persisted, scanned default.

    Parameters: env_value - ACC_AFK_STATUS_HOTKEY value ('' when unset); persisted - persisted binding or None; used - letters already bound with Super.
    Returns: the binding to register.
    """
    print(f"env_value={env_value} persisted={persisted} used={used}")
    env_text = (env_value or "").strip()
    if env_text and env_text.lower() not in ("auto", "default", "scan"):
        result = require_valid_binding(env_text)
        if reserved_super_letter_of(result) is not None:
            raise ValueError(f"binding {result} uses a Super letter reserved for the system hide-all-windows hotkey")
        print(result)
        return result
    if persisted:
        try:
            candidate = require_valid_binding(persisted)
        except ValueError:
            candidate = None
        if candidate is not None and reserved_super_letter_of(candidate) is None:
            result = candidate
            print(result)
            return result
    result = default_binding(used)
    print(result)
    return result


def persist_binding(settings_path, binding):
    """Store the resolved hotkey in tracker settings, preserving other keys.

    Parameters: settings_path - tracker settings.json path; binding - resolved binding.
    Returns: the persisted binding.
    """
    print(f"settings_path={settings_path} binding={binding}")
    value = require_valid_binding(binding)
    try:
        document = json.loads(settings_path.read_text(encoding="utf-8"))
        if not isinstance(document, dict):
            document = {}
    except (OSError, ValueError):
        document = {}
    document[SETTINGS_KEY] = value
    settings_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = settings_path.with_name(settings_path.name + ".tmp")
    temporary.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(settings_path)
    print(value)
    return value


def parse_command(argv):
    """Parse the CLI into a selector and its parsed arguments.

    Parameters: argv - raw argument list, or None for sys.argv[1:].
    Returns: (selector, parsed arguments) tuple.
    """
    print(f"argv={argv}")
    parser = argparse.ArgumentParser(prog="acc_afk_hotkey.py", description="Resolve the AFK status hotkey.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("scan", help="print each Super+letter currently in use, one per line")
    sub.add_parser("default", help="print the scanned default binding")
    sub.add_parser("resolve", help="print the binding to register (env, then persisted, then scan)")
    persist = sub.add_parser("persist", help="store the binding in tracker settings")
    persist.add_argument("binding", help="GTK or friendly binding, e.g. '<Super>f' or 'super+f'")
    args = parser.parse_args(argv)
    result = (args.command, args)
    print(result)
    return result


def main(argv: Sequence[str] | None = None, run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run) -> int:
    """Run one hotkey-resolution subcommand.

    Parameters: argv - CLI arguments (defaults to sys.argv[1:]); run - subprocess runner.
    Returns: process exit status.
    """
    print(f"argv={argv} run={run}")
    selector, args = parse_command(list(argv) if argv is not None else None)
    if selector == "scan":
        for letter in sorted(used_super_letters(collect_bindings(run))):
            print(letter)
        result = 0
    elif selector == "default":
        print(default_binding(used_super_letters(collect_bindings(run))))
        result = 0
    elif selector == "resolve":
        settings = default_settings_path()
        binding = resolve_binding(os.environ.get(ENV_OVERRIDE, ""), read_persisted_binding(settings), used_super_letters(collect_bindings(run)))
        print(binding)
        result = 0
    elif selector == "persist":
        print(persist_binding(default_settings_path(), args.binding))
        result = 0
    else:
        result = 2
    print(result)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
