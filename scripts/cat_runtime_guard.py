"""codex-agent-tracker — runtime source guards and re-exec on runtime change.
"""
import os
import sys
from pathlib import Path




def loaded_runtime_source_paths(
    *,
    script_path: Path | None = None,
    modules: object | None = None,
) -> tuple[Path, ...]:
    """Return loaded ACC source files whose replacement requires a re-exec.

    Only modules beside the dispatcher are included. Standard-library and
    third-party updates are outside ACC's installer transaction and must not
    make a running monitor restart unexpectedly.
    """
    script = (script_path or Path(__file__)).resolve()
    base = script.parent
    paths = {script}
    loaded = modules if modules is not None else tuple(sys.modules.values())
    for module in loaded:
        raw_path = getattr(module, "__file__", None)
        if not raw_path:
            continue
        try:
            path = Path(raw_path).resolve()
        except (OSError, RuntimeError, TypeError, ValueError):
            continue
        if path.parent == base:
            paths.add(path)
    return tuple(sorted(paths, key=str))


def runtime_source_signature(paths: tuple[Path, ...]) -> tuple[tuple[object, ...], ...]:
    """Return a cheap identity snapshot for installed runtime source files."""
    rows: list[tuple[object, ...]] = []
    for path in paths:
        try:
            stat = path.stat()
        except OSError:
            rows.append((str(path), "missing"))
            continue
        rows.append(
            (
                str(path),
                stat.st_dev,
                stat.st_ino,
                stat.st_size,
                stat.st_mtime_ns,
            )
        )
    return tuple(rows)


class RuntimeSourceGuard:
    """Debounce installed-source changes before replacing the monitor process."""

    def __init__(
        self,
        paths: tuple[Path, ...],
        *,
        stable_polls: int = RUNTIME_RELOAD_STABLE_POLLS,
    ) -> None:
        """Capture the loaded generation and configure the settle interval."""
        self.paths = tuple(paths)
        self.stable_polls = max(int(stable_polls), 1)
        self.baseline = runtime_source_signature(self.paths)
        self.candidate: tuple[tuple[object, ...], ...] | None = None
        self.candidate_polls = 0

    def reload_required(self) -> bool:
        """Return True after a changed generation is stable across polls."""
        current = runtime_source_signature(self.paths)
        if current == self.baseline:
            self.candidate = None
            self.candidate_polls = 0
            return False
        if current != self.candidate:
            self.candidate = current
            self.candidate_polls = 1
        else:
            self.candidate_polls += 1
        return self.candidate_polls >= self.stable_polls


class PromptLaunchCommand(list[str]):
    """Keep the clean user prompt alongside the runtime argv.

    The tracker adds skill annotations to the argv sent to an agent. A focused
    copy must reproduce the user's launch prompt instead, so this list-like
    command carries that prompt without changing the subprocess or launcher
    calling convention.
    """

    def __init__(self, command: list[str], *, copy_prompt: str) -> None:
        """Initialize argv and retain the original prompt for copy actions.

        Args:
            command: Runtime arguments including executable and annotated prompt.
            copy_prompt: Original prompt before selected-skill annotations.
        """
        super().__init__(command)
        self.copy_prompt = str(copy_prompt or "")


def reexec_monitor_if_runtime_changed(
    guard: RuntimeSourceGuard,
    *,
    argv: list[str] | None = None,
    executable: str | None = None,
    script_path: Path | None = None,
    output=None,
    before_exec=None,
) -> bool:
    """Re-exec this tracker after an installer replaces loaded source files.

    ``os.execv`` keeps the same tmux pane and process identity while importing
    one coherent on-disk generation. The True return exists for test doubles;
    a real successful exec never returns.

    Parameters: guard - loaded source generation; argv - replacement arguments; executable - Python interpreter; script_path - installed dispatcher; output - preserved monitor console, when stdout is redirected; before_exec - optional cleanup, because exec keeps child processes.
    Returns: whether a replacement was requested, only returning True for test doubles.
    """
    print(f"guard={guard} argv={argv} executable={executable} script_path={script_path} output={output}")
    if not guard.reload_required():
        print(False)
        return False
    python = executable or sys.executable
    script = str((script_path or Path(__file__)).resolve())
    command = [python, script, *(argv if argv is not None else sys.argv[1:])]
    append_log(
        "monitor runtime sources changed and settled; re-executing installed tracker"
    )
    if before_exec is not None:
        before_exec()
    if output is not None:
        output.flush()
        os.dup2(output.fileno(), 1)
    os.execv(python, command)
    print(True)
    return True
