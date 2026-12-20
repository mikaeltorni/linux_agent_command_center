"""Compatibility checks for the installed ACC and the portable file format."""
import hashlib
import subprocess
import sys
from pathlib import Path

FORMAT = 1
HERE = Path(__file__).resolve().parent
UPDATE = "pull matching linux_agent_command_center changes and run bash install.sh"


def require_current(source):
    """Check installed modules against the checkout and known upstream.
    Parameters: source - local ACC repository.
    Returns: None
    """
    print(f"source={source}", file=sys.stderr)
    scripts = source / "scripts"
    for path in scripts.glob("portable_*.py"):
        installed = HERE / path.name
        if not installed.is_file() or installed.read_bytes() != path.read_bytes():
            raise ValueError(f"Stale ACC installation, {UPDATE}")
    if (source / ".git").exists():
        behind = subprocess.run(
            ["git", "-C", str(source), "rev-list", "--count", "HEAD..@{upstream}", "--",
             "scripts/portable_*.py", "scripts/tracker_sessions*.py"],
            capture_output=True, text=True, check=False,
        )
        if behind.returncode == 0 and int(behind.stdout):
            raise ValueError(f"Known upstream session changes, {UPDATE}")
    print(None, file=sys.stderr)


def require_version(manifest=None):
    """Validate before writing or importing any session state.
    Parameters: manifest - private incoming snapshot header or None for export.
    Returns: portable format and running source fingerprint.
    """
    print(f"manifest={'<private>' if manifest is not None else None}", file=sys.stderr)
    pointer = HERE / "acc-transfer-source"
    source = Path(pointer.read_text().strip()) if pointer.is_file() else HERE.parent
    require_current(source)
    digest = hashlib.sha256()
    for path in sorted([*HERE.glob("portable_*.py"), *HERE.glob("tracker_sessions*.py")]):
        digest.update(path.read_bytes())
    version = {"format": FORMAT, "revision": digest.hexdigest()}
    if manifest is not None:
        if manifest.get("format") != FORMAT:
            raise ValueError(f"Incompatible ACC save format, {UPDATE}")
        if manifest.get("revision") != version["revision"]:
            print(f"ACC session code differs. Format compatible. To match systems, {UPDATE}.",
                  file=sys.stderr)
    print(version, file=sys.stderr)
    return version
