//! Shared code for the native Agent Command Center tools.
//!
//! Diagnostics go to stderr. They report sizes and outcomes, never prompts,
//! credentials or other request content.

pub mod afk;
pub mod codex_accounts;
pub mod codex_failover;
pub mod stale_pane;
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
mod model_catalog;
pub mod note_link;
pub mod logo;
pub mod nvidia_proxy;
pub mod opencode_free;
mod opencode_launch;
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
pub mod python_api;
pub mod quota;
pub mod recovery;
pub mod run_record;
pub mod runtime_history;
pub mod session_goal;
pub mod session_start;
pub mod sessions;
pub mod skills;
pub mod state;
pub mod task_category;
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
pub mod workflow;
pub mod worktree;
