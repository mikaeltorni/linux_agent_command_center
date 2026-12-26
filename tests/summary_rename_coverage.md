# F1 — focused CLI summary rename
Public forms: focused F2 opens an inline editor; text/backspace; Enter commits.
Console-style editing: Ctrl/Alt+Left/Right word jumps, Shift+movement selection,
typing/Backspace/Delete paints over the selection, Ctrl+a/e/u/k/w line and word
operations (SummaryEditor.key + modifier-prefixed decode_key).
No raw command grammar or numeric operands; missing/extra operands inapplicable to key events.
| Operation | Success | Rejections | Owner |
| --- | --- | --- | --- |
| Rename | test_rename_persists_and_preserves_session | test_rejections_preserve_summary: blank, whitespace, unknown id | rename_summary |
| Inline keys | test_inline_editor_accepts_text | non-text keys ignored; only Enter saves | SummaryEditor.key |
| Rejection body | Public seed | Immediate public observation |
| --- | --- | --- |
| test_rejections_preserve_summary/assertRaises | record_session Original | get_session summary Original after each input |
Owner inventory: registry mutation uses locked_registry; title composition uses session_window_title; application uses apply_session_window_title; X11 key decoding stays in src/outline/display.rs; editor operation stays in src/outline/editor.rs.

Window-scoped passive F2 grabs and keyboard-release cleanup: test_x11_grabs_are_window_scoped_and_editor_releases uses mocked X11; no GUI during tests.

F2 integration command: `acc sessions rename SESSION_ID "SUMMARY"`.
Success and quoted summary: test_rename_parser_and_dispatch; missing target/summary and extra operand: test_rename_operand_shape; blank/unknown id domain rejection remains test_rejections_preserve_summary with seeded immediate public read. Parser shape rejections are stateless and precede effects. Help: test_rename_help_has_form_and_example.

F5 blank initial CLI draft: test_cli_editor_opens_blank; current Enter/rejection/registry preservation checks retained.

F6 terminal top/frame attachment: test_editor_stays_at_terminal_top_inside_frame verifies 32px titlebar offset and parent-relative placement, never a root-level dialog.

F7: test_inline_event_loop_saves_or_cancels_without_leaking_keys drives F2/type/Enter or Escape through ctypes event loop; real temporary registry reads verify save vs preservation, keyboard ungrab and banner cleanup. test_inline_caret_navigation_and_escape_action checks real-time caret and cancel selector.
