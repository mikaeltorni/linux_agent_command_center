# F1 — focused CLI summary rename
Public forms: focused F2 opens an inline editor; text/backspace; Enter commits.
No raw command grammar or numeric operands; missing/extra operands inapplicable to key events.
| Operation | Success | Rejections | Owner |
| --- | --- | --- | --- |
| Rename | test_rename_persists_and_preserves_session | test_rejections_preserve_summary: blank, whitespace, unknown id | rename_summary |
| Inline keys | test_inline_editor_accepts_text | non-text keys ignored; only Enter saves | SummaryEditor.key |
| Rejection body | Public seed | Immediate public observation |
| --- | --- | --- |
| test_rejections_preserve_summary/assertRaises | record_session Original | get_session summary Original after each input |
Owner inventory: registry mutation uses locked_registry; title composition uses session_window_title; application uses apply_session_window_title; X11 key decoding stays in summary_inline_x11; editor operation stays in SummaryEditor.

Window-scoped passive F2 grabs and keyboard-release cleanup: test_x11_grabs_are_window_scoped_and_editor_releases uses mocked X11; no GUI during tests.
