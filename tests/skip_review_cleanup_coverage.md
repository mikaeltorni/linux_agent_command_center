# Misplaced skip-review shortcut cleanup coverage

Runner: `python3 -m pytest -q tests/test_acc_skip_review_cleanup.py tests/test_acc_hotkeys.py tests/test_acc_unviewed_tasks.py` from the project root.

| Surface | Case | Saved assertion and expected result |
| --- | --- | --- |
| Legacy shortcut migration | Existing `skip-review` slot | `test_install_removes_legacy_ctrl_enter_review_shortcut` seeds the old `<Control>Return` binding and generated entrypoints, runs the real hotkey installer with fake GSettings, and checks the legacy slot and artifacts are removed while other shortcuts remain. |
| Retained selector behavior | Number, arrow, and unread-cycle bindings | `tests/test_acc_hotkeys.py` continues to check the supported ACC selector bindings and install/uninstall behavior. |
| Retained unread task behavior | Queue ordering and acknowledgement | `tests/test_acc_unviewed_tasks.py` continues to check the existing focus-to-view taskbar queue. |

All filesystem and GSettings changes use a temporary directory and fake `gsettings`; no live task state is read or modified by these checks.
