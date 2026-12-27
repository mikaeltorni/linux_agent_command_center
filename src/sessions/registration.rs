//! Normalize launch metadata and process native OpenCode conversation reports.
use super::{change, edit, Row};
use crate::pytext::strip;
use serde_json::{json, Value};
use std::io;
use std::path::Path;

/// Trim native IDs before saving a launch, preserving absent fields on partial records.
/// Parameters: entry - launch row being registered.
/// Returns: None.
pub(super) fn normalize(entry: &mut Row) {
    eprintln!("entry=<redacted>");
    for key in ["runtime_session_id", "pre_launch_runtime_session_id"] {
        if let Some(Value::String(value)) = entry.get_mut(key) {
            *value = strip(value).to_owned();
        }
    }
    eprintln!("None");
}

/// Accept only identified launch hooks with a complete native OpenCode ID.
/// Parameters: id - bookmark ID; feature - launch key; runtime - reported conversation.
/// Returns: whether the hook has enough valid identifiers to attempt a conditional write.
fn valid_hook(id: &str, feature: &str, runtime: &str) -> bool {
    eprintln!("id={id} feature=<redacted> runtime=<redacted>");
    let result = !id.is_empty()
        && !feature.is_empty()
        && runtime.strip_prefix("ses_").is_some_and(|suffix| {
            !suffix.is_empty() && suffix.bytes().all(|byte| byte.is_ascii_alphanumeric())
        });
    eprintln!("{result}");
    result
}

/// Bind both conversation fields only if the launch still belongs to this process.
/// Parameters: root - state root; id - session; feature - launch key; runtime - reported conversation.
/// Returns: null after acceptance or rejection, or an I/O failure.
pub(super) fn hook(root: &Path, id: String, feature: String, runtime: String) -> io::Result<Value> {
    eprintln!(
        "root={} id={id} feature=<redacted> runtime=<redacted>",
        root.display()
    );
    if valid_hook(&id, &feature, &runtime) {
        let patch = edit::Patch {
            id,
            expected: Row::from_iter([("kind".into(), json!("opencode"))]),
            expected_env: Row::from_iter([("ACC_FEATURE_KEY".into(), feature.into())]),
            newest: None,
            set: Row::from_iter([
                ("runtime_session_id".into(), json!(runtime)),
                ("opencode_hook_session_id".into(), runtime.into()),
            ]),
        };
        change(root, |rows| edit::patch(rows, vec![patch]))?;
    }
    eprintln!("null");
    Ok(Value::Null)
}
