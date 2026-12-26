//! JSON dispatch for the Python window-icon compatibility module.

use super::{
    applications_directory, build_desktop_entry, build_provider_icon_svg,
    ensure_provider_window_icon, icon_directory, install_all_provider_window_icons, providers,
    window_can_attach_in_place, window_class_for_kind,
};
use serde::Deserialize;
use serde_json::{json, Value};
use std::path::PathBuf;

/// One native request from the Python compatibility module.
#[derive(Debug, Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Operation {
    /// Return the complete provider catalog.
    Providers,
    /// Return one provider's ACC window class.
    Class { kind: String },
    /// Check an existing window class against a provider.
    Attach {
        kind: String,
        wm_class: Option<String>,
    },
    /// Resolve the generated icon directory.
    IconDirectory { data_home: Option<PathBuf> },
    /// Resolve the freedesktop application directory.
    ApplicationsDirectory { data_home: Option<PathBuf> },
    /// Render one provider SVG.
    Svg { kind: String },
    /// Render one desktop entry.
    Desktop { kind: String, icon_path: PathBuf },
    /// Install one provider's files.
    Ensure {
        kind: String,
        data_home: Option<PathBuf>,
    },
    /// Install every provider's files.
    InstallAll { data_home: Option<PathBuf> },
}

/// Answer one window-icon request.
/// Parameters: operation - decoded action and its arguments.
/// Returns: the standard native result-and-events reply.
pub fn answer(operation: Operation) -> Value {
    eprintln!("window_icons::api::answer operation={operation:?}");
    let result = match operation {
        Operation::Providers => json!(providers()),
        Operation::Class { kind } => json!(window_class_for_kind(&kind)),
        Operation::Attach { kind, wm_class } => {
            json!(window_can_attach_in_place(&kind, wm_class.as_deref()))
        }
        Operation::IconDirectory { data_home } => json!(icon_directory(data_home.as_deref())),
        Operation::ApplicationsDirectory { data_home } => {
            json!(applications_directory(data_home.as_deref()))
        }
        Operation::Svg { kind } => json!(build_provider_icon_svg(&kind)),
        Operation::Desktop { kind, icon_path } => {
            json!(build_desktop_entry(&kind, &icon_path))
        }
        Operation::Ensure { kind, data_home } => {
            json!(ensure_provider_window_icon(&kind, data_home.as_deref()))
        }
        Operation::InstallAll { data_home } => {
            json!(install_all_provider_window_icons(data_home.as_deref()))
        }
    };
    let reply = json!({"result": result, "events": []});
    eprintln!("window_icons::api::answer replied=true");
    reply
}
