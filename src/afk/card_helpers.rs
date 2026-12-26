//! Independent focus and provider-line decisions for AFK cards.

use crate::pytext;
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::BTreeMap;

/// One request from the Python card-helper adapter.
#[derive(Debug, Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Operation {
    /// Normalize a note identity before executable lookup.
    FocusNoteId { note_id: String },
    /// Build a window-focus argv for a normalized note identity.
    FocusArgv { note_id: String, selector: String },
    /// Select visible providers in their established display order.
    ProviderLines { visible: BTreeMap<String, bool> },
}

/// Answer one card-helper request.
/// Parameters: operation - decoded action and arguments.
/// Returns: a note identity, focus argv, or ordered visible provider keys.
pub fn answer(operation: Operation) -> Value {
    let action = match &operation {
        Operation::FocusNoteId { .. } => "focus_note_id",
        Operation::FocusArgv { .. } => "focus_argv",
        Operation::ProviderLines { .. } => "provider_lines",
    };
    eprintln!("afk::card_helpers::answer action={action}");
    let result = match operation {
        Operation::FocusNoteId { note_id } => json!(focus_note_id(&note_id)),
        Operation::FocusArgv { note_id, selector } => json!(focus_argv(&note_id, &selector)),
        Operation::ProviderLines { visible } => json!(provider_lines(&visible)),
    };
    let reply = json!({"result": result, "events": []});
    eprintln!("afk::card_helpers::answer replied=true");
    reply
}

/// Normalize a published note identity without performing executable lookup.
/// Parameters: note_id - published identity.
/// Returns: Python-stripped identity, or None when blank.
fn focus_note_id(note_id: &str) -> Option<String> {
    eprintln!("afk::card_helpers::focus_note_id note_id=<redacted>");
    let note_id = pytext::strip(note_id);
    let result = (!note_id.is_empty()).then(|| note_id.to_owned());
    eprintln!("afk::card_helpers::focus_note_id result={result:?}");
    result
}

/// Build the taskbar-style focus command for a normalized note identity.
/// Parameters: note_id - normalized identity; selector - resolved window-select executable.
/// Returns: executable, option, and identity.
fn focus_argv(note_id: &str, selector: &str) -> Vec<String> {
    eprintln!("afk::card_helpers::focus_argv note_id=<redacted> selector={selector:?}");
    let result = vec![selector.to_owned(), "--note-id".into(), note_id.to_owned()];
    eprintln!("afk::card_helpers::focus_argv result={result:?}");
    result
}

/// Select visible provider keys without transporting the original row objects.
/// Parameters: visible - presence decision keyed by provider.
/// Returns: visible keys in Claude, Vibe, Antigravity order.
fn provider_lines(visible: &BTreeMap<String, bool>) -> Vec<&'static str> {
    eprintln!(
        "afk::card_helpers::provider_lines providers={}",
        visible.len()
    );
    let result = ["claude_code", "vibe", "antigravity"]
        .into_iter()
        .filter(|provider| visible.get(*provider).copied().unwrap_or(false))
        .collect();
    eprintln!("afk::card_helpers::provider_lines result={result:?}");
    result
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Verify focus normalization and stable provider ordering/filtering.
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn preserves_card_helper_decisions() {
        eprintln!("parameters=none");
        assert_eq!(focus_note_id("  note-1  "), Some("note-1".into()));
        assert_eq!(focus_note_id("\u{1c}note\u{1c}"), Some("note".into()));
        assert_eq!(focus_note_id("  "), None);
        assert_eq!(
            focus_argv("note-1", "/usr/bin/acc-window-select"),
            vec![
                String::from("/usr/bin/acc-window-select"),
                String::from("--note-id"),
                String::from("note-1"),
            ]
        );
        let visible = BTreeMap::from([
            ("antigravity".into(), true),
            ("claude_code".into(), true),
            ("vibe".into(), false),
        ]);
        assert_eq!(provider_lines(&visible), vec!["claude_code", "antigravity"]);
        eprintln!("None");
    }
}
