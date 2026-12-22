"""Kitty remote-control argv, geometry probes and stateful background logo sync.

Focused sibling module of ``kitty_background_logo.py``; it syncs faint logos to
already resolved per-session Kitty windows and tracks applied fingerprints.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from kitty_outline import KittyOutlineTarget

def build_set_background_image_argv(
    kitty: str,
    *,
    listen_on: str,
    window_id: str,
    image_path: Path,
    layout: str = DEFAULT_LOGO_LAYOUT,
    logo_fraction: float = DEFAULT_LOGO_FRACTION,
) -> list[str]:
    """Build the Kitty remote-control argv for one window background image.

    Parameters: kitty - Kitty executable path; listen_on - per-instance remote address;
        window_id - Kitty internal window id; image_path - PNG file to display;
        layout - Kitty layout or fit; logo_fraction - shorter side share for fit.
    Returns: complete argv list.
    """
    print(
        f"kitty={kitty} listen_on={listen_on} window_id={window_id} "
        f"image_path={image_path} layout={layout} logo_fraction={logo_fraction}"
    )
    address = str(listen_on or "").strip()
    window = str(window_id or "").strip()
    layout_name = str(layout or "").strip()
    if not address or not window or not layout_name:
        raise ValueError("listen_on, window_id and layout are required")
    result = [kitty, "@", "--to", address]
    match = ["--match", f"id:{window}"]
    if layout_name in {"centered", "fit"}:
        # Kitty 0.32 supports centered backgrounds in its renderer but omits
        # that choice from the set-background-image command line.
        kitten = Path(__file__).resolve().with_name("kitty_background_logo_kitten.py")
        result.extend(["kitten", *match, str(kitten), str(Path(image_path).absolute())])
        if layout_name == "fit":
            _, _, fraction = _validate_render_options(DEFAULT_LOGO_OPACITY, FIT_LOGO_SIZE, logo_fraction)
            result.append(str(fraction))
    else:
        result.extend(["set-background-image", f"--layout={layout_name}", *match, str(image_path)])
    print(result)
    return result


def read_platform_window_size(
    platform_window_id: int,
    *,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    which: Callable[[str], str | None] | None = None,
) -> tuple[int, int] | None:
    """Read one X11 window's pixel dimensions with xdotool.

    Parameters: platform_window_id - X11 window id; run - injectable subprocess runner;
        which - injectable executable lookup.
    Returns: positive (width, height) or None when unavailable.
    """
    print(f"platform_window_id={platform_window_id} run={run} which={which}")
    try:
        window_id = int(platform_window_id)
    except (TypeError, ValueError):
        print(None)
        return None
    if window_id <= 0:
        print(None)
        return None
    executable_lookup = which or shutil.which
    xdotool = executable_lookup("xdotool")
    if not xdotool:
        print(None)
        return None
    try:
        completed = run(
            [xdotool, "getwindowgeometry", "--shell", str(window_id)],
            check=False,
            capture_output=True,
            text=True,
            timeout=2,
        )
    except (OSError, subprocess.TimeoutExpired):
        print(None)
        return None
    if getattr(completed, "returncode", 1) != 0:
        print(None)
        return None
    fields: dict[str, str] = {}
    for line in (getattr(completed, "stdout", "") or "").splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            fields[key.strip()] = value.strip()
    try:
        width = int(fields.get("WIDTH", "0"))
        height = int(fields.get("HEIGHT", "0"))
    except ValueError:
        print(None)
        return None
    result = (width, height) if width > 0 and height > 0 else None
    print(result)
    return result


def background_logo_enabled(env: Mapping[str, str]) -> bool:
    """Return whether faint Kitty background logos are enabled.

    Parameters: env - effective tracker or child environment.
    Returns: True unless the environment disables the feature.
    """
    print("env=<redacted environment>", file=sys.stderr)
    raw = env.get(BACKGROUND_LOGO_ENABLE_ENV, "1").strip().lower()
    result = raw not in {"0", "false", "no", "off"}
    print(result, file=sys.stderr)
    return result


def _configured_opacity(opacity: float | None) -> float:
    """Resolve the effective faint logo opacity from argument or environment.

    Parameters: opacity - optional explicit opacity override.
    Returns: validated opacity in (0, 1].
    """
    print(f"opacity={opacity}")
    value: object = opacity
    if value is None:
        raw = os.environ.get(BACKGROUND_LOGO_OPACITY_ENV, "").strip()
        if raw:
            try:
                value = float(raw)
            except ValueError:
                value = None
    if value is None:
        value = DEFAULT_LOGO_OPACITY
    validated, _, _ = _validate_render_options(
        value, DEFAULT_CANVAS_SIZE, DEFAULT_LOGO_FRACTION
    )
    result = validated
    print(result)
    return result


@dataclass(frozen=True)
class BackgroundLogoStyle:
    """Desired harness logo style for one published status entry.

    Parameters: kind - harness kind name selecting the bundled icon;
        category - task category label selecting the tint from TASK_COLORS.
    Returns: immutable desired-state value for the background logo syncer.
    """

    kind: str = "generic"
    category: str = ""


class KittyBackgroundLogoSync:
    """Stateful per-window faint background logo sync for the monitor poll.

    Parameters: run - injectable subprocess runner; which - executable lookup;
        icon_dir - bundled icon directory override; cache_dir - generated PNG cache;
        window_size - optional injectable window-size probe; opacity - explicit
        opacity override; logo_fraction - glyph share of the shorter canvas side;
        layout - Kitty background layout; logger - optional logger facade.
    Returns: a syncer retaining applied fingerprints across polls.
    """

    def __init__(
        self,
        *,
        run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
        which: Callable[[str], str | None] | None = None,
        icon_dir: Path | None = None,
        cache_dir: Path | None = None,
        window_size: Callable[[int], tuple[int, int] | None] | None = None,
        opacity: float | None = None,
        logo_fraction: float = DEFAULT_LOGO_FRACTION,
        layout: str = DEFAULT_LOGO_LAYOUT,
        logger: Any = None,
    ) -> None:
        """Store injected collaborators and initial empty applied state.

        Parameters: self - new syncer; run, which, icon_dir, cache_dir, window_size,
            opacity, logo_fraction, layout, logger - see class docstring.
        Returns: None.
        """
        print(
            f"self={object.__repr__(self)} run={run} which={which} "
            f"icon_dir={icon_dir} cache_dir={cache_dir} window_size={window_size} "
            f"opacity={opacity} logo_fraction={logo_fraction} layout={layout} "
            f"logger={logger}"
        )
        _validate_render_options(DEFAULT_LOGO_OPACITY, DEFAULT_CANVAS_SIZE, logo_fraction)
        if opacity is not None:
            _validate_render_options(opacity, DEFAULT_CANVAS_SIZE, logo_fraction)
        self._run = run
        self._which = which or shutil.which
        self._icon_dir = Path(icon_dir) if icon_dir is not None else None
        self._cache_dir = Path(cache_dir) if cache_dir is not None else None
        self._window_size = window_size
        self._opacity = opacity
        self._logo_fraction = float(logo_fraction)
        self._layout = str(layout or DEFAULT_LOGO_LAYOUT)
        self._logger = logger
        self._applied: dict[str, str] = {}
        # Geometry is shared only within a single publication.
        self._geometry_cache: dict[int, tuple[int, int]] = {}
        print(None)

    @property
    def applied(self) -> dict[str, str]:
        """Return the last successfully applied note-to-fingerprint map.

        Parameters: self - the background logo syncer.
        Returns: copy of applied fingerprints keyed by outline note id.
        """
        print(f"self={object.__repr__(self)}")
        result = dict(self._applied)
        print(result)
        return result

    def _log(self, level: str, source: str, **params: Any) -> None:
        """Forward one safe diagnostic event to the injected logger facade.

        Parameters: self - the background logo syncer; level - info/warn/error;
            source - event label; params - safe structured metadata.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} level={level} source={source} params={params}")
        sink = getattr(self._logger, level, None)
        if callable(sink):
            try:
                sink(source, **params)
            except Exception:
                pass
        print(None)

    def _group_targets(
        self, targets: Sequence[KittyOutlineTarget] | None
    ) -> dict[str, list[KittyOutlineTarget]]:
        """Group usable real-socket Kitty targets by outline note id.

        Parameters: self - the background logo syncer; targets - resolved targets.
        Returns: mapping from note id to usable target list.
        """
        print(f"self={object.__repr__(self)} targets={object.__repr__(targets)}")
        groups: dict[str, list[KittyOutlineTarget]] = {}
        for target in targets or ():
            note_id = str(getattr(target, "note_id", "") or "").strip()
            listen_on = str(getattr(target, "listen_on", "") or "").strip()
            window_id = str(getattr(target, "window_id", "") or "").strip()
            if not note_id or not listen_on or not window_id:
                continue
            if listen_on == DEFAULT_KITTY_LISTEN_ON:
                continue
            groups.setdefault(note_id, []).append(target)
        print({key: len(value) for key, value in groups.items()})
        return groups

    def _desired_fingerprint(
        self,
        kind: str,
        color_hex: str,
        opacity: float,
        note_targets: Sequence[KittyOutlineTarget],
    ) -> str:
        """Build the applied-state fingerprint for a style and its targets.

        Parameters: self - the background logo syncer; kind - resolved harness kind;
            color_hex - resolved logo tint hex; opacity - effective opacity;
            note_targets - targets for one note.
        Returns: stable fingerprint string.
        """
        print(
            f"self={object.__repr__(self)} kind={kind} color_hex={color_hex} "
            f"opacity={opacity} note_targets={object.__repr__(note_targets)}"
        )
        target_keys = sorted(
            f"{str(target.listen_on).strip()}::"
            f"{str(target.window_id).strip()}::"
            f"{int(target.platform_window_id or 0)}:{self._canvas_size(target.platform_window_id)}"
            for target in note_targets
        )
        result = (
            f"{kind}|color={color_hex}|opacity={opacity:.4f}|"
            f"fraction={self._logo_fraction:.4f}|layout={self._layout}|"
            + "|".join(target_keys)
        )
        print(result)
        return result

    def _canvas_size(self, platform_window_id: int) -> tuple[int, int]:
        """Use a reusable master for local fitting or probe a fixed layout's canvas.

        Parameters: self - the background logo syncer; platform_window_id - X11 id or zero.
        Returns: positive canvas (width, height) in pixels.
        """
        print(
            f"self={object.__repr__(self)} platform_window_id={platform_window_id}"
        )
        if self._layout == "fit":
            print(FIT_LOGO_SIZE)
            return FIT_LOGO_SIZE
        key = int(platform_window_id or 0)
        if key in self._geometry_cache:
            cached = self._geometry_cache[key]
            print(cached)
            return cached
        size: object = None
        if key > 0:
            if self._window_size is not None:
                try:
                    size = self._window_size(key)
                except Exception as error:
                    self._log(
                        "warn",
                        "kitty_background_logo.py:window_size_failed",
                        window_id=key,
                        error=str(error),
                    )
            else:
                size = read_platform_window_size(key, run=self._run, which=self._which)
        checked: tuple[int, int] | None = None
        if isinstance(size, (tuple, list)) and len(size) == 2:
            width, height = size
            if (
                not isinstance(width, bool)
                and not isinstance(height, bool)
                and isinstance(width, int)
                and isinstance(height, int)
                and width > 0
                and height > 0
            ):
                checked = (width, height)
        result = checked if checked is not None else DEFAULT_CANVAS_SIZE
        self._geometry_cache[key] = result
        print(result)
        return result

    def _apply_target(
        self,
        kitty: str,
        note_id: str,
        kind: str,
        color_hex: str,
        opacity: float,
        target: KittyOutlineTarget,
    ) -> bool:
        """Render and apply the tinted logo to one Kitty window target.

        Parameters: self - the background logo syncer; kitty - Kitty executable;
            note_id - outline identity; kind - resolved harness kind;
            color_hex - resolved logo tint hex; opacity - effective opacity;
            target - one resolved Kitty target.
        Returns: True when the remote-control call succeeded.
        """
        print(
            f"self={object.__repr__(self)} kitty={kitty} note_id={note_id} "
            f"kind={kind} color_hex={color_hex} opacity={opacity} "
            f"target={object.__repr__(target)}"
        )
        window_id = str(getattr(target, "window_id", "") or "").strip()
        try:
            canvas_size = self._canvas_size(int(getattr(target, "platform_window_id", 0) or 0))
            image_path = ensure_tinted_logo_png(
                kind,
                icon_dir=self._icon_dir,
                cache_dir=self._cache_dir,
                color_hex=color_hex,
                opacity=opacity,
                canvas_size=canvas_size,
                logo_fraction=1.0 if self._layout == "fit" else self._logo_fraction,
            )
            argv = build_set_background_image_argv(
                kitty,
                listen_on=str(target.listen_on).strip(),
                window_id=window_id,
                image_path=image_path,
                layout=self._layout,
                logo_fraction=self._logo_fraction,
            )
            completed = self._run(
                argv, check=False, capture_output=True, text=True, timeout=2
            )
        except (OSError, ValueError, subprocess.TimeoutExpired) as error:
            self._log(
                "warn",
                "kitty_background_logo.py:apply_failed",
                note_id=note_id,
                window_id=window_id,
                error=str(error),
            )
            print(False)
            return False
        succeeded = getattr(completed, "returncode", 1) == 0
        if not succeeded:
            self._log(
                "warn",
                "kitty_background_logo.py:apply_failed",
                note_id=note_id,
                window_id=window_id,
                returncode=getattr(completed, "returncode", None),
                stderr=(getattr(completed, "stderr", "") or "")[:160],
            )
        print(succeeded)
        return succeeded

    def sync(
        self,
        *,
        styles: Mapping[str, BackgroundLogoStyle] | None,
        targets: Sequence[KittyOutlineTarget] | None,
    ) -> dict[str, str]:
        """Apply or refresh category-tinted harness logos for the given sessions.

        Parameters: self - the background logo syncer; styles - outline note id to
            desired harness kind and task category; targets - resolved Kitty
            targets for live sessions.
        Returns: fingerprints of logos successfully applied for live sessions.
        """
        print(
            f"self={object.__repr__(self)} styles={styles} "
            f"targets={object.__repr__(targets)}"
        )
        active_ids = {str(key).strip() for key in (styles or {}) if str(key).strip()}
        retained = {
            key: value for key, value in self._applied.items() if key in active_ids
        }
        if not background_logo_enabled(os.environ):
            self._applied = {}
            self._log("info", "kitty_background_logo.py:disabled")
            print({})
            return {}
        opacity = _configured_opacity(self._opacity)
        kitty = self._which("kitty")
        if not kitty:
            self._applied = retained
            self._log("warn", "kitty_background_logo.py:kitty_missing")
            print(retained)
            return dict(retained)
        self._geometry_cache.clear()
        groups = self._group_targets(targets)
        next_applied = dict(retained)
        for raw_id, style in (styles or {}).items():
            note_id = str(raw_id or "").strip()
            if not note_id:
                continue
            note_targets = groups.get(note_id) or []
            if not note_targets:
                next_applied.pop(note_id, None)
                continue
            kind = resolve_logo_kind(getattr(style, "kind", ""))
            color_hex = logo_color_for_category(getattr(style, "category", ""))
            desired = self._desired_fingerprint(kind, color_hex, opacity, note_targets)
            if next_applied.get(note_id) == desired:
                continue
            applied_all = True
            for target in note_targets:
                if not self._apply_target(
                    kitty, note_id, kind, color_hex, opacity, target
                ):
                    applied_all = False
            if applied_all:
                next_applied[note_id] = desired
        self._applied = next_applied
        print(next_applied)
        return dict(next_applied)
