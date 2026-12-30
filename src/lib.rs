//! Shared code for the native Agent Command Center tools.
//!
//! Diagnostics go to stderr. They report sizes and outcomes, never prompts,
//! credentials or other request content.

pub mod afk;
pub mod codex_accounts;
pub mod afk_hotkey;
pub mod antigravity_hook;
pub mod atomic_file;
pub mod cli_windows;
pub mod clock;
pub mod commit_message;
pub mod github_activity;
pub mod goal_clock;
pub mod installer_config;
pub mod lifecycle;
pub mod limited_windows;
pub mod note_link;
pub mod logo;
pub mod nvidia_proxy;
pub mod opencode_free;
mod opencode_launch;
mod provider_launch;
pub mod opencode_session;
pub mod outline;
pub mod opencode_theme;
pub mod pane;
pub mod placement;
pub mod process;
pub mod project;
pub mod prompt_history;
pub mod pyjson;
pub mod pytext;
pub mod quota;
pub mod recovery;
pub mod run_record;
pub mod session_goal;
pub mod session_start;
pub mod skills;
pub mod state;
pub mod task_time;
pub mod token_usage;
pub mod tracker;
mod tracker_commands;
mod tracker_help;
pub mod vibe_admin;
pub mod vibe_hook;
pub mod window_icons;
pub mod window_select;
pub mod window_snapshot;
pub mod worktree;

use std::sync::atomic::{AtomicBool, Ordering};

static MONITOR_TRACES: AtomicBool = AtomicBool::new(true);

/// Set routine native status tracing for the dashboard and its publisher threads.
/// Parameters: enabled - zero to suppress traces, nonzero to enable them.
/// Returns: previous setting as a C integer, for restoration after the monitor exits.
#[unsafe(no_mangle)]
pub extern "C" fn acc_set_monitor_traces(enabled: std::ffi::c_int) -> std::ffi::c_int {
    std::eprintln!("enabled={enabled}");
    let previous = MONITOR_TRACES.swap(enabled != 0, Ordering::Relaxed) as std::ffi::c_int;
    std::eprintln!("{previous}");
    previous
}

// Only opt in modules that use stderr exclusively for routine traces.
// Errors travel in the API reply. Keep other modules and child stderr untouched.
// Guard before formatting: a single workflow can visit thousands of steps.
macro_rules! eprintln {
    ($($arg:tt)*) => {
        if crate::MONITOR_TRACES.load(std::sync::atomic::Ordering::Relaxed) {
            std::eprintln!($($arg)*);
        }
    };
}

pub(crate) use eprintln as monitor_trace;

mod model_catalog;
pub mod codex_failover;
pub mod python_api;
pub mod runtime_history;
pub mod sessions;
pub mod stale_pane;
pub mod task_category;
mod status_entries;
mod status_metadata;
mod status_rows;
pub mod workflow;
