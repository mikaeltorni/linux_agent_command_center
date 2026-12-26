//! Shared code for the native Agent Command Center tools.
//!
//! Diagnostics go to stderr. They report sizes and outcomes, never prompts,
//! credentials or other request content.

pub mod afk_hotkey;
pub mod antigravity_hook;
pub mod atomic_file;
pub mod clock;
pub mod commit_message;
pub mod github_activity;
pub mod goal_clock;
pub mod installer_config;
pub mod limited_windows;
pub mod lifecycle;
pub mod nvidia_proxy;
pub mod opencode_free;
pub mod opencode_session;
pub mod opencode_theme;
pub mod pane;
pub mod process;
pub mod prompt_history;
pub mod pyjson;
pub mod python_api;
pub mod quota;
pub mod runtime_history;
pub mod session_start;
pub mod pytext;
pub mod skills;
pub mod state;
pub mod vibe_admin;
pub mod vibe_hook;
pub mod window_select;
pub mod window_snapshot;
pub mod workflow;
pub mod tracker;
pub mod task_category;
pub mod task_time;
pub mod token_usage;
pub mod worktree;
