"""A stand-in for the `pa` command that records its calls."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

PROGRAM = """#!{python}
import json, sys
from pathlib import Path
folder = Path(__file__).parent
with (folder / "calls").open("a") as calls:
    calls.write(json.dumps(sys.argv[1:]) + "\\n")
reply = json.loads((folder / "reply").read_text())
sys.stdout.write(reply["stdout"])
sys.stderr.write(reply["stderr"])
sys.exit(reply["code"])
"""


class FakePhraseAutomation:
    """The installed stand-in and what it was asked."""

    def __init__(self, folder: Path) -> None:
        """Install the program.

        Parameters: self - new object; folder - empty folder for the program.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} folder={folder}")
        self.folder = folder
        program = folder / "pa"
        program.write_text(PROGRAM.format(python=sys.executable), encoding="utf-8")
        program.chmod(0o755)
        self.reply()
        print(None)

    def reply(self, stdout: str = "", code: int = 0, stderr: str = "") -> None:
        """Choose what the program answers.

        Parameters: self - stand-in; stdout, stderr - printed text; code - exit status.
        Returns: None.
        """
        print(f"self={self.folder} stdout={stdout!r} code={code} stderr={stderr!r}")
        reply = {"stdout": stdout, "stderr": stderr, "code": code}
        (self.folder / "reply").write_text(json.dumps(reply), encoding="utf-8")
        print(None)

    @property
    def calls(self) -> list[list[str]]:
        """Read the recorded calls.

        Parameters: self - stand-in.
        Returns: the arguments of every call.
        """
        print(f"self={self.folder}")
        path = self.folder / "calls"
        lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
        result = [json.loads(line) for line in lines]
        print(result)
        return result


@pytest.fixture
def fake_pa(tmp_path_factory, monkeypatch) -> FakePhraseAutomation:
    """Put the stand-in first on PATH.

    Parameters: tmp_path_factory - folder source; monkeypatch - environment patcher.
    Returns: the stand-in.
    """
    print(f"tmp_path_factory={tmp_path_factory} monkeypatch={monkeypatch}")
    folder = tmp_path_factory.mktemp("pa")
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")
    result = FakePhraseAutomation(folder)
    print(object.__repr__(result))
    return result
