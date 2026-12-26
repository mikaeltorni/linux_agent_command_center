"""Read workflow panels from the native outline helper without a display."""
from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from unittest.mock import MagicMock

PROGRAM = Path(__file__).resolve().parent.parent / "target/release/acc-outline-helper"


class PanelText:
    """Text of one panel."""

    def __init__(self, answer: dict[str, str]) -> None:
        """Keep the printed panel.

        Parameters: self - panel; answer - JSON of the helper.
        Returns: None.
        """
        print("self=<panel>")
        self.answer = answer
        print(None)

    def text(self, details: bool = True, overdue: bool = True) -> str:
        """Read the panel.

        Parameters: self - panel; details - include the lists below the title;
            overdue - keep the late update notice.
        Returns: the text.
        """
        print(f"details={details}")
        result = self.answer["text" if details else "title"]
        if not overdue:
            # The program reads the real clock, so a plan written at a test's fixed time looks old.
            result = re.sub(r" \S Plan update overdue", "", result)
        print(result)
        return result


class PanelHost:
    """Terminal whose panel is read again on every refresh."""

    def __init__(self) -> None:
        """Start without a plan.

        Parameters: self - terminal.
        Returns: None.
        """
        print("self=<terminal>")
        self.project = ""
        self.workflow = MagicMock(spec=None)
        print(None)

    def set_workflow_project(self, project: str) -> None:
        """Choose the plan and read it.

        Parameters: self - terminal; project - plan file or project folder.
        Returns: None.
        """
        print(f"project={project}")
        self.project = project
        self._refresh_workflow()
        print(None)

    def _refresh_workflow(self) -> None:
        """Read the plan again.

        Parameters: self - terminal.
        Returns: None.
        """
        print(f"project={self.project}")
        if not self.project:
            self.workflow.spec = None
            return print(None)
        # Descriptions of features come from an external program, which tests must not call.
        environment = {**os.environ, "ACC_USE_EXTERNAL_KITTY_DESCRIPTION": "0"}
        run = subprocess.run([PROGRAM, "--panel", self.project], capture_output=True, text=True, env=environment, check=True)
        self.workflow.spec = PanelText(json.loads(run.stdout))
        print(None)


def _host_with_mock_display() -> tuple[PanelHost, MagicMock]:
    """Build a terminal without a display.

    Parameters: none.
    Returns: the terminal and an unused display.
    """
    print("parameters=none")
    result = (PanelHost(), MagicMock())
    print(result)
    return result
