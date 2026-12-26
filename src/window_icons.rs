//! Provider window classes, SVG assets and freedesktop entries for ACC terminals.
//! Provider window classes, SVG assets and freedesktop entries for ACC terminals.

pub mod api;

use crate::atomic_file;
use crate::state::home_dir;
use serde::Serialize;
use std::collections::BTreeMap;
use std::fs;
use std::io;
use std::path::{Path, PathBuf};

const WM_CLASS_PREFIX: &str = "kitty-acc-agent-";
const PHRASE_WINDOW_CLASS_PREFIX: &str = "kitty-agent-";
const ICON_BACKGROUND: &str = "#1b1d22";

/// One provider's display name, brand color and SVG mark.
#[derive(Clone, Copy, Serialize)]
pub struct ProviderIcon {
    pub name: &'static str,
    pub color: &'static str,
    pub mark: &'static str,
}

const OPENAI_MARK: &str = r##"<g fill="currentColor">
    <path d="M32 5.5a12.5 12.5 0 0 1 12.5 12.5v10.5a7.5 7.5 0 0 1-15 0V18a2.5 2.5 0 0 0-5 0v10.5a12.5 12.5 0 0 0 25 0V18A17.5 17.5 0 0 0 32 .5v5Z"/>
    <path d="M32 5.5a12.5 12.5 0 0 1 12.5 12.5v10.5a7.5 7.5 0 0 1-15 0V18a2.5 2.5 0 0 0-5 0v10.5a12.5 12.5 0 0 0 25 0V18A17.5 17.5 0 0 0 32 .5v5Z" transform="rotate(60 32 32)"/>
    <path d="M32 5.5a12.5 12.5 0 0 1 12.5 12.5v10.5a7.5 7.5 0 0 1-15 0V18a2.5 2.5 0 0 0-5 0v10.5a12.5 12.5 0 0 0 25 0V18A17.5 17.5 0 0 0 32 .5v5Z" transform="rotate(120 32 32)"/>
    <path d="M32 5.5a12.5 12.5 0 0 1 12.5 12.5v10.5a7.5 7.5 0 0 1-15 0V18a2.5 2.5 0 0 0-5 0v10.5a12.5 12.5 0 0 0 25 0V18A17.5 17.5 0 0 0 32 .5v5Z" transform="rotate(180 32 32)"/>
    <path d="M32 5.5a12.5 12.5 0 0 1 12.5 12.5v10.5a7.5 7.5 0 0 1-15 0V18a2.5 2.5 0 0 0-5 0v10.5a12.5 12.5 0 0 0 25 0V18A17.5 17.5 0 0 0 32 .5v5Z" transform="rotate(240 32 32)"/>
    <path d="M32 5.5a12.5 12.5 0 0 1 12.5 12.5v10.5a7.5 7.5 0 0 1-15 0V18a2.5 2.5 0 0 0-5 0v10.5a12.5 12.5 0 0 0 25 0V18A17.5 17.5 0 0 0 32 .5v5Z" transform="rotate(300 32 32)"/>
  </g>"##;

const MISTRAL_MARK: &str = r##"<g transform="scale(0.349727)">
    <rect x="33" y="33" width="24" height="23" fill="#FFAF01"/>
    <rect x="33" y="56" width="47" height="24" fill="#FF8204"/>
    <rect x="33" y="80" width="118" height="23" fill="#FA500F"/>
    <rect x="127" y="103" width="24" height="24" fill="#E10500"/>
    <rect x="80" y="103" width="24" height="24" fill="#E10500"/>
    <rect x="33" y="103" width="24" height="24" fill="#E10500"/>
    <rect x="104" y="127" width="70" height="23" fill="#C4001D"/>
    <rect x="10" y="127" width="70" height="23" fill="#C4001D"/>
    <rect x="104" y="56" width="47" height="24" fill="#FF8204"/>
    <rect x="127" y="33" width="24" height="23" fill="#FFAF01"/>
  </g>"##;

const ANTIGRAVITY_MARK: &str = r##"<defs>
    <clipPath id="ag-arch">
      <path d="M 32 4 C 41.5 4, 45.5 17, 50.2 34 C 53.8 46.5, 57.5 53, 59.4 55.8 C 60.6 57.6, 59.5 60, 57.2 60 C 53.6 60, 49.4 56.2, 45.2 49.2 C 41.4 42.8, 37.6 34.5, 32 34.5 C 26.4 34.5, 22.6 42.8, 18.8 49.2 C 14.6 56.2, 10.4 60, 6.8 60 C 4.5 60, 3.4 57.6, 4.6 55.8 C 6.5 53, 10.2 46.5, 13.8 34 C 18.5 17, 22.5 4, 32 4 Z"/>
    </clipPath>
    <radialGradient id="ag-green" cx="24%" cy="28%" r="36%">
      <stop offset="0%" stop-color="#34A853"/>
      <stop offset="55%" stop-color="#5BB956" stop-opacity="0.72"/>
      <stop offset="100%" stop-color="#34A853" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="ag-yellow" cx="44%" cy="9%" r="32%">
      <stop offset="0%" stop-color="#FBBC05"/>
      <stop offset="52%" stop-color="#F6B623" stop-opacity="0.78"/>
      <stop offset="100%" stop-color="#FBBC05" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="ag-red" cx="69%" cy="22%" r="34%">
      <stop offset="0%" stop-color="#EA4335"/>
      <stop offset="55%" stop-color="#E84E3B" stop-opacity="0.78"/>
      <stop offset="100%" stop-color="#EA4335" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="ag-blue-core" cx="50%" cy="54%" r="34%">
      <stop offset="0%" stop-color="#4285F4" stop-opacity="0.95"/>
      <stop offset="65%" stop-color="#4285F4" stop-opacity="0.55"/>
      <stop offset="100%" stop-color="#4285F4" stop-opacity="0"/>
    </radialGradient>
  </defs>
  <g clip-path="url(#ag-arch)">
    <rect width="64" height="64" fill="#4285F4"/>
    <rect width="64" height="64" fill="url(#ag-green)"/>
    <rect width="64" height="64" fill="url(#ag-yellow)"/>
    <rect width="64" height="64" fill="url(#ag-red)"/>
    <rect width="64" height="64" fill="url(#ag-blue-core)"/>
  </g>"##;

const CLAUDE_MARK: &str = r##"<g fill="currentColor" transform="scale(.64)"><path d="M46.38 36.48L44.80 6.50Q46.10 2.00 50.00 2.00Q53.90 2.00 55.20 6.50L53.62 36.48L67.25 9.73Q70.62 6.48 74.00 8.43Q77.38 10.38 76.25 14.93L59.90 40.10L85.07 23.75Q89.62 22.62 91.57 26.00Q93.52 29.38 90.27 32.75L63.52 46.38L93.50 44.80Q98.00 46.10 98.00 50.00Q98.00 53.90 93.50 55.20L63.52 53.62L90.27 67.25Q93.52 70.62 91.57 74.00Q89.62 77.38 85.07 76.25L59.90 59.90L76.25 85.07Q77.38 89.62 74.00 91.57Q70.62 93.52 67.25 90.27L53.62 63.52L55.20 93.50Q53.90 98.00 50.00 98.00Q46.10 98.00 44.80 93.50L46.38 63.52L32.75 90.27Q29.38 93.52 26.00 91.57Q22.62 89.62 23.75 85.07L40.10 59.90L14.93 76.25Q10.38 77.38 8.43 74.00Q6.48 70.62 9.73 67.25L36.48 53.62L6.50 55.20Q2.00 53.90 2.00 50.00Q2.00 46.10 6.50 44.80L36.48 46.38L9.73 32.75Q6.48 29.38 8.43 26.00Q10.38 22.62 14.93 23.75L40.10 40.10L23.75 14.93Q22.62 10.38 26.00 8.43Q29.38 6.48 32.75 9.73Z"/></g>"##;

const PROVIDERS: &[(&str, ProviderIcon)] = &[
    (
        "antigravity",
        ProviderIcon {
            name: "Google Antigravity",
            color: "#8ab4f8",
            mark: ANTIGRAVITY_MARK,
        },
    ),
    (
        "codex",
        ProviderIcon {
            name: "Codex",
            color: "#10a37f",
            mark: OPENAI_MARK,
        },
    ),
    (
        "api",
        ProviderIcon {
            name: "API Agent",
            color: "#4fa6ff",
            mark: r##"<g fill="none" stroke="currentColor" stroke-width="5" stroke-linecap="round"><path d="M12 20h40M12 32h40M12 44h40"/><circle cx="20" cy="20" r="4" fill="currentColor"/><circle cx="42" cy="32" r="4" fill="currentColor"/><circle cx="28" cy="44" r="4" fill="currentColor"/></g>"##,
        },
    ),
    (
        "claude",
        ProviderIcon {
            name: "Claude Code",
            color: "#d97757",
            mark: CLAUDE_MARK,
        },
    ),
    (
        "cline",
        ProviderIcon {
            name: "Cline",
            color: "#9d7cd8",
            mark: r##"<g fill="none" stroke="currentColor" stroke-width="6.5" stroke-linecap="round" stroke-linejoin="round"><path d="M23 18 9 32l14 14M41 18l14 14-14 14M36 15l-8 34"/></g>"##,
        },
    ),
    (
        "grok",
        ProviderIcon {
            name: "Grok",
            color: "#e6e6e6",
            mark: r##"<g fill="none" stroke="currentColor" stroke-width="7" stroke-linecap="round"><path d="M16 16c10 0 18 8 32 32M48 16c-10 0-18 8-32 32"/></g>"##,
        },
    ),
    (
        "nvidia",
        ProviderIcon {
            name: "NVIDIA Codex",
            color: "#76b900",
            mark: r##"<g fill="none" stroke="currentColor" stroke-width="6" stroke-linecap="round" stroke-linejoin="round"><path d="M24 20a20 20 0 0 1 0 24c-9 0-16-5-16-12s7-12 16-12Z"/><path d="M24 14c14-4 30 3 32 18-10 12-26 15-38 8"/></g>"##,
        },
    ),
    (
        "opencode",
        ProviderIcon {
            name: "OpenCode",
            color: "#f2c94c",
            mark: r##"<g fill="none" stroke="currentColor" stroke-width="6" stroke-linecap="round" stroke-linejoin="round"><path d="M24 15 8 32l16 17M40 15l16 17-16 17"/><circle cx="32" cy="32" r="5" fill="currentColor" stroke="none"/></g>"##,
        },
    ),
    (
        "openrouter",
        ProviderIcon {
            name: "OpenRouter",
            color: "#8b9dff",
            mark: r##"<g fill="none" stroke="currentColor" stroke-width="6" stroke-linecap="round" stroke-linejoin="round"><path d="M6 20h12l10 12h10M6 44h12l10-12h10"/></g><path d="m40 20 18 12-18 12Z" fill="currentColor"/>"##,
        },
    ),
    (
        "qwen",
        ProviderIcon {
            name: "Qwen",
            color: "#615ced",
            mark: r##"<path d="m32 4 22 18-22 38-22-38Z" fill="currentColor" opacity=".35"/><g fill="none" stroke="currentColor" stroke-width="5" stroke-linejoin="round" stroke-linecap="round"><path d="m32 4 22 18-22 38-22-38ZM10 22h44M32 4 22 22l10 38M32 4l10 18-10 38"/></g>"##,
        },
    ),
    (
        "vibe",
        ProviderIcon {
            name: "Mistral Vibe",
            color: "#fa500f",
            mark: MISTRAL_MARK,
        },
    ),
];

/// Return every provider asset by its normalized session kind.
/// Parameters: none.
/// Returns: the native provider catalog.
pub fn providers() -> BTreeMap<&'static str, ProviderIcon> {
    eprintln!("window_icons::providers parameters=none");
    let result: BTreeMap<&'static str, ProviderIcon> = PROVIDERS.iter().copied().collect();
    eprintln!("window_icons::providers count={}", result.len());
    result
}

/// Find one provider after normalizing its session kind.
/// Parameters: kind - raw session kind.
/// Returns: the provider key and its asset, or None when unsupported.
fn provider(kind: &str) -> Option<(&'static str, ProviderIcon)> {
    eprintln!("window_icons::provider kind={kind:?}");
    let normalized = kind.trim().to_lowercase();
    let result = PROVIDERS
        .iter()
        .copied()
        .find(|(key, _)| *key == normalized);
    eprintln!("window_icons::provider found={}", result.is_some());
    result
}

/// Return the number of supported provider assets.
/// Parameters: none.
/// Returns: the provider count.
pub fn provider_count() -> usize {
    eprintln!("window_icons::provider_count parameters=none");
    let result = PROVIDERS.len();
    eprintln!("window_icons::provider_count result={result}");
    result
}

/// Return the ACC-owned Kitty class for a supported session kind.
/// Parameters: kind - raw session kind.
/// Returns: the branded class, or None for an unknown kind.
pub fn window_class_for_kind(kind: &str) -> Option<String> {
    eprintln!("window_icons::window_class_for_kind kind={kind:?}");
    let result = provider(kind).map(|(key, _)| format!("{WM_CLASS_PREFIX}{key}"));
    eprintln!("window_icons::window_class_for_kind result={result:?}");
    result
}

/// Return whether an existing window carries this provider's ACC or Phrase class.
/// Parameters: kind - session kind; wm_class - existing window class.
/// Returns: true only for the matching branded class.
pub fn window_can_attach_in_place(kind: &str, wm_class: Option<&str>) -> bool {
    eprintln!("window_icons::window_can_attach_in_place kind={kind:?} wm_class={wm_class:?}");
    let class = wm_class.unwrap_or_default().trim();
    let normalized = kind.trim().to_lowercase();
    let phrase_launcher = match normalized.as_str() {
        "antigravity" => Some("aa"),
        "api" | "openrouter" => Some("oa"),
        "claude" => Some("cca"),
        "cline" => Some("cla"),
        "codex" => Some("ca"),
        "grok" => Some("ga"),
        "nvidia" => Some("na"),
        "opencode" => Some("oca"),
        "qwen" => Some("qa"),
        _ => None,
    };
    let result = window_class_for_kind(&normalized).as_deref() == Some(class) && !class.is_empty()
        || phrase_launcher
            .is_some_and(|launcher| class == format!("{PHRASE_WINDOW_CLASS_PREFIX}{launcher}"));
    eprintln!("window_icons::window_can_attach_in_place result={result}");
    result
}

/// Return the active freedesktop data home.
/// Parameters: override - optional explicit data home.
/// Returns: the override, XDG_DATA_HOME, or ~/.local/share.
fn data_home(override_path: Option<&Path>) -> PathBuf {
    eprintln!("window_icons::data_home override={override_path:?}");
    let result = override_path.map(Path::to_path_buf).unwrap_or_else(|| {
        std::env::var_os("XDG_DATA_HOME")
            .filter(|value| !value.is_empty())
            .map(PathBuf::from)
            .unwrap_or_else(|| home_dir().join(".local/share"))
    });
    eprintln!("window_icons::data_home result={}", result.display());
    result
}

/// Return the generated icon directory.
/// Parameters: data_home - optional data-home override.
/// Returns: the ACC agent-icons directory.
pub fn icon_directory(data_home: Option<&Path>) -> PathBuf {
    eprintln!("window_icons::icon_directory data_home={data_home:?}");
    let result = self::data_home(data_home).join("agent-command-center/agent-icons");
    eprintln!("window_icons::icon_directory result={}", result.display());
    result
}

/// Return the freedesktop application-entry directory.
/// Parameters: data_home - optional data-home override.
/// Returns: the applications directory.
pub fn applications_directory(data_home: Option<&Path>) -> PathBuf {
    eprintln!("window_icons::applications_directory data_home={data_home:?}");
    let result = self::data_home(data_home).join("applications");
    eprintln!(
        "window_icons::applications_directory result={}",
        result.display()
    );
    result
}

/// Render one provider's complete SVG document.
/// Parameters: kind - normalized or raw provider key.
/// Returns: SVG text, or None for an unknown provider.
pub fn build_provider_icon_svg(kind: &str) -> Option<String> {
    eprintln!("window_icons::build_provider_icon_svg kind={kind:?}");
    let (key, spec) = provider(kind)?;
    let mark = spec.mark.replace("currentColor", spec.color);
    let result = format!(
        "<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 64 64\" width=\"64\" height=\"64\" role=\"img\">\n  <title>{} ACC terminal</title>\n  <rect x=\"2\" y=\"2\" width=\"60\" height=\"60\" rx=\"14\" fill=\"{ICON_BACKGROUND}\"/>\n  <g transform=\"translate(8 8) scale(.75)\">{mark}</g>\n</svg>\n",
        spec.name,
    );
    eprintln!(
        "window_icons::build_provider_icon_svg kind={key} bytes={}",
        result.len()
    );
    Some(result)
}

/// Render the hidden desktop entry binding a provider to its icon.
/// Parameters: kind - provider key; icon_path - installed SVG path.
/// Returns: desktop-entry text, or None for an unknown provider.
pub fn build_desktop_entry(kind: &str, icon_path: &Path) -> Option<String> {
    eprintln!(
        "window_icons::build_desktop_entry kind={kind:?} icon_path={}",
        icon_path.display()
    );
    let (key, spec) = provider(kind)?;
    let class = window_class_for_kind(key)?;
    let result = format!(
        "[Desktop Entry]\nType=Application\nName={} (ACC)\nComment=Agent Command Center terminal session\nExec=kitty\nTerminal=false\nNoDisplay=true\nIcon={}\nStartupWMClass={class}\n",
        spec.name,
        icon_path.display(),
    );
    eprintln!(
        "window_icons::build_desktop_entry kind={key} bytes={}",
        result.len()
    );
    Some(result)
}

/// Write a small configuration file only when its contents changed.
/// Parameters: path - destination; content - exact new text.
/// Returns: true when the file changed, or the first filesystem error.
fn write_if_changed(path: &Path, content: &str) -> io::Result<bool> {
    eprintln!(
        "window_icons::write_if_changed path={} bytes={}",
        path.display(),
        content.len()
    );
    if fs::read_to_string(path).is_ok_and(|existing| existing == content) {
        eprintln!("window_icons::write_if_changed result=false");
        return Ok(false);
    }
    atomic_file::write(path, content, 0o644)?;
    eprintln!("window_icons::write_if_changed result=true");
    Ok(true)
}

/// Install one provider's icon and desktop entry without blocking a session on failure.
/// Parameters: kind - provider key; data_home - optional data-home override.
/// Returns: the installed class, or None for an unknown provider or filesystem failure.
pub fn ensure_provider_window_icon(kind: &str, data_home: Option<&Path>) -> Option<String> {
    eprintln!("window_icons::ensure_provider_window_icon kind={kind:?} data_home={data_home:?}");
    let (key, _) = provider(kind)?;
    let class = window_class_for_kind(key)?;
    let icon_path = icon_directory(data_home).join(format!("{key}.svg"));
    let entry_path =
        applications_directory(data_home).join(format!("agent-command-center-{key}.desktop"));
    let icon = build_provider_icon_svg(key).expect("provider resolved above");
    let entry = build_desktop_entry(key, &icon_path).expect("provider resolved above");
    let result = write_if_changed(&icon_path, &icon)
        .and_then(|_| write_if_changed(&entry_path, &entry).map(|_| ()));
    if let Err(error) = result {
        eprintln!("window_icons::ensure_provider_window_icon kind={key} error={error}");
        eprintln!("window_icons::ensure_provider_window_icon result=None");
        return None;
    }
    eprintln!("window_icons::ensure_provider_window_icon result={class}");
    Some(class)
}

/// Install every provider icon and desktop entry.
/// Parameters: data_home - optional data-home override.
/// Returns: the number of providers installed successfully.
pub fn install_all_provider_window_icons(data_home: Option<&Path>) -> usize {
    eprintln!("window_icons::install_all_provider_window_icons data_home={data_home:?}");
    let result = PROVIDERS
        .iter()
        .filter(|(kind, _)| ensure_provider_window_icon(kind, data_home).is_some())
        .count();
    eprintln!("window_icons::install_all_provider_window_icons result={result}");
    result
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Verify normalized, distinct classes and provider-scoped attach decisions.
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn classes_are_normalized_distinct_and_provider_scoped() {
        eprintln!("parameters=none");
        let classes: BTreeMap<_, _> = PROVIDERS
            .iter()
            .map(|(kind, _)| {
                (
                    *kind,
                    window_class_for_kind(kind).expect("supported provider"),
                )
            })
            .collect();
        assert_eq!(classes.len(), PROVIDERS.len());
        assert_eq!(
            window_class_for_kind(" CODEX ").as_deref(),
            Some("kitty-acc-agent-codex")
        );
        assert_eq!(window_class_for_kind("unknown"), None);
        assert!(window_can_attach_in_place("grok", Some("kitty-agent-ga")));
        assert!(window_can_attach_in_place(
            "grok",
            Some("kitty-acc-agent-grok")
        ));
        assert!(!window_can_attach_in_place(
            "codex",
            Some("kitty-acc-agent-grok")
        ));
        assert!(!window_can_attach_in_place("grok", Some("kitty")));
        eprintln!("None");
    }
}
