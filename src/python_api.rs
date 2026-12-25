//! Lets the remaining Python programs call this library inside their process.
//!
//! A request and its reply are JSON texts. Reply: `{"result": ..., "events": [[LEVEL, MESSAGE], ...]}`,
//! or `{"error": TEXT}`. One resolver lives as long as the process.

use crate::worktree::{self, Resolver, Session};
use serde::Deserialize;
use serde_json::{Value, json};
use std::ffi::{CStr, CString, c_char};
use std::panic::{AssertUnwindSafe, catch_unwind};
use std::path::PathBuf;
use std::sync::{LazyLock, Mutex, PoisonError};

static RESOLVER: LazyLock<Mutex<Resolver>> = LazyLock::new(Mutex::default);

/// One request from Python.
#[derive(Deserialize)]
#[serde(tag = "op", rename_all = "snake_case")]
enum Request {
    LatestWorktree(Session),
    LinkedWorktrees(Session),
    SessionFiles(Session),
    AntigravityEdits(Session),
    VibeRecords { files: Vec<PathBuf>, tail_only: bool },
    WorktreeRoot { path: String },
}

/// Answer one request.
///
/// Parameters: request - decoded request.
/// Returns: the reply object.
fn answer(request: Request) -> Value {
    if let Request::WorktreeRoot { path } = &request {
        return json!({"result": worktree::root(path), "events": []});
    }
    let mut resolver = RESOLVER.lock().unwrap_or_else(PoisonError::into_inner);
    let result = match request {
        Request::LatestWorktree(session) => json!(resolver.latest(&session)),
        Request::LinkedWorktrees(session) => json!(resolver.all(&session)),
        Request::SessionFiles(session) => json!(resolver.files(&session)),
        Request::AntigravityEdits(session) => json!(resolver.antigravity_edits(&session)),
        Request::VibeRecords { files, tail_only } => Value::Array(resolver.vibe_records(&files, tail_only)),
        Request::WorktreeRoot { .. } => Value::Null,
    };
    json!({"result": result, "events": std::mem::take(&mut resolver.events)})
}

/// Answer a JSON request.
///
/// Parameters: request - NUL-terminated JSON text.
/// Returns: a NUL-terminated JSON reply, which the caller gives back to `acc_free`.
///
/// # Safety
/// `request` must point to a NUL-terminated string that stays valid during the call.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn acc_call(request: *const c_char) -> *mut c_char {
    let bytes = unsafe { CStr::from_ptr(request) }.to_bytes();
    let reply = catch_unwind(AssertUnwindSafe(|| match serde_json::from_slice(bytes) {
        Ok(request) => answer(request),
        Err(error) => json!({"error": error.to_string()}),
    }))
    .unwrap_or_else(|_| json!({"error": "the native library failed"}));
    // JSON text escapes NUL, so the conversion cannot fail.
    CString::new(reply.to_string()).unwrap_or_default().into_raw()
}

/// Release a reply of `acc_call`.
///
/// Parameters: reply - pointer returned by `acc_call`, or null.
/// Returns: None.
///
/// # Safety
/// `reply` must come from `acc_call` and be released once.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn acc_free(reply: *mut c_char) {
    if !reply.is_null() {
        drop(unsafe { CString::from_raw(reply) });
    }
}
