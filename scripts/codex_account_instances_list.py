"""scripts/codex_account_instances.py — list slice.
"""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any, Callable, Iterator, Literal

try:
    from acc_logging_utils import get_logger, log_call
except ModuleNotFoundError:  # Imported as part of the ``scripts`` package.
    from scripts.acc_logging_utils import get_logger, log_call




@log_call(logger)
def list_instances() -> list[dict[str, Any]]:
    """Return every registered Codex account instance, seeding if needed.

    Returns:
        Registry rows sorted by id, each annotated with login status.
    """
    registry = load_registry()
    current = selected_instance_id(registry)
    rows = sorted(registry["instances"], key=lambda row: int(row.get("id") or 0))
    public_rows = []
    for row in rows:
        public = _row_public(row)
        public["selected"] = int(row.get("id") or 0) == current
        public_rows.append(public)
    return public_rows


def format_instance_list(rows: list[dict[str, Any]]) -> str:
    """Render a human-readable table of Codex account instances.

    Args:
        rows: Output of :func:`list_instances`.

    Returns:
        Multi-line text listing id, selected marker, label, login, and home.
    """
    if not rows:
        return "No Codex instances registered."
    lines = ["ID  SEL LABEL     LOGIN              HOME"]
    for row in rows:
        label = str(row.get("label") or ("primary" if row.get("builtin") else "-"))
        account = str(row.get("account") or ("logged in" if row.get("logged_in") else "not logged in"))
        marker = "*" if row.get("selected") else " "
        lines.append(
            f"{int(row['id']):<3} {marker:<3} {label:<9} {account:<17} {row.get('home', '')}"
        )
    return "\n".join(lines)


def _next_instance_id(rows: list[dict[str, Any]]) -> int:
    """Return the lowest unused id greater than the primary."""
    used = {int(row["id"]) for row in rows if str(row.get("id", "")).isdigit()}
    candidate = PRIMARY_ID + 1
    while candidate in used:
        candidate += 1
    return candidate


def _seed_instance_home(destination: Path, source: Path) -> None:
    """Copy non-secret config and user skills into ``destination``.

    Args:
        destination: New isolated Codex home.
        source: Existing primary ``~/.codex`` directory.
    """
    destination.mkdir(parents=True, exist_ok=True)
    if not source.is_dir():
        logger.info("primary Codex home absent; skipping seed source=%s", source)
        return
    for name in _SEED_FILES:
        src = source / name
        if src.is_file():
            shutil.copy2(src, destination / name)
            logger.info("seeded Codex instance file name=%s dest=%s", name, destination)
    _seed_instance_skills(destination / "skills", source / "skills")


def _seed_instance_skills(destination: Path, source: Path) -> None:
    """Seed user-installed native skills without replacing account overrides.

    Codex owns the hidden ``.system`` catalog independently in every
    ``CODEX_HOME``. Visible skill symlinks are recreated with their original
    targets, while standalone skill directories are copied with their assets.

    Args:
        destination: Native skill directory in the new account home.
        source: Native skill directory in the primary account home.
    """
    if not source.is_dir():
        return
    destination.mkdir(parents=True, exist_ok=True)
    for skill in sorted(source.iterdir(), key=lambda path: path.name):
        if skill.name.startswith("."):
            continue
        target = destination / skill.name
        if target.exists() or target.is_symlink():
            logger.info("preserved existing Codex instance skill path=%s", target)
            continue
        if skill.is_symlink():
            try:
                resolved = skill.resolve(strict=True)
            except OSError as exc:
                logger.warning("skipped unreadable Codex skill path=%s error=%s", skill, exc)
                continue
            if not resolved.joinpath("SKILL.md").is_file():
                logger.warning("skipped invalid Codex skill path=%s", skill)
                continue
            target.symlink_to(resolved, target_is_directory=True)
        elif skill.is_dir() and skill.joinpath("SKILL.md").is_file():
            shutil.copytree(skill, target, symlinks=True)
        else:
            logger.warning("skipped invalid Codex skill path=%s", skill)
            continue
        logger.info("seeded Codex instance skill name=%s dest=%s", skill.name, destination)
