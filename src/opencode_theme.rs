//! Lets Kitty backgrounds show through OpenCode's full-screen terminal surface.

use crate::{pyjson, state};
use serde::Deserialize;
use serde_json::{json, Map, Value};
use std::fs::{self, File};
use std::io::{self, ErrorKind, Write};
use std::path::PathBuf;

const NAME: &str = "acc-kitty";
/// Every color with the interface parts that use it.
const COLORS: [(&str, &[&str]); 16] = [
    (
        "#6cb6ff",
        &[
            "primary", "borderActive", "markdownLink", "markdownListItem", "markdownImage",
            "syntaxFunction",
        ],
    ),
    ("#be93fd", &["secondary", "diffHunkHeader", "syntaxKeyword"]),
    ("#ffba66", &["accent"]),
    ("#ff7272", &["error", "diffRemoved", "diffHighlightRemoved"]),
    ("#ffbf68", &["warning", "markdownBlockQuote", "markdownEmph", "syntaxNumber"]),
    (
        "#73df98",
        &[
            "success", "diffAdded", "diffHighlightAdded", "markdownCode", "syntaxString",
        ],
    ),
    (
        "#70caff",
        &[
            "info", "markdownLinkText", "markdownListEnumeration", "markdownImageText",
            "syntaxType", "syntaxOperator",
        ],
    ),
    (
        "#e4e7ed",
        &[
            "text", "markdownText", "markdownHeading", "markdownStrong",
            "markdownCodeBlock", "syntaxVariable", "syntaxPunctuation",
        ],
    ),
    (
        "#999ba1",
        &[
            "textMuted", "diffContext", "diffLineNumber", "syntaxComment",
            "markdownHorizontalRule",
        ],
    ),
    ("none", &["background"]),
    (
        "#191b20",
        &[
            "backgroundPanel", "backgroundMenu", "diffContextBg", "selectedListItemText",
        ],
    ),
    ("#272a30", &["backgroundElement"]),
    ("#484a52", &["border"]),
    ("#2a2b31", &["borderSubtle"]),
    ("#113424", &["diffAddedBg", "diffAddedLineNumberBg"]),
    ("#461d25", &["diffRemovedBg", "diffRemovedLineNumberBg"]),
];

/// The variables of an OpenCode child that decide its settings. Unset ones are empty.
#[derive(Deserialize)]
pub struct Environment {
    home: String,
    config_home: String,
    config_dir: String,
    overrides: String,
}

/// Select a transparent background for one OpenCode child.
///
/// Parameters: environment - variables of the child.
/// Returns: its new setting overrides, None when a theme is already chosen, or why a
/// file cannot be read or written.
pub fn overrides(environment: &Environment) -> io::Result<Option<String>> {
    let set = |value: &str| Some(PathBuf::from(value)).filter(|_| !value.is_empty());
    let directory = set(&environment.config_dir).unwrap_or_else(|| {
        let home = || set(&environment.home).unwrap_or_else(state::home_dir);
        set(&environment.config_home).unwrap_or_else(|| home().join(".config")).join("opencode")
    });
    let saved = match fs::read(directory.join("cli.json")) {
        Err(error) if error.kind() == ErrorKind::NotFound => json!({}),
        text => serde_json::from_slice(&text?)?,
    };
    let text = if environment.overrides.is_empty() { "{}" } else { &environment.overrides };
    let mut overrides: Value = serde_json::from_str(text)?;
    let is_open = |settings: &Value| settings.as_object().is_some_and(|map| !map.contains_key("theme"));
    if !is_open(&saved) || !is_open(&overrides) || !install(&directory.join("themes"))? {
        return Ok(None);
    }
    overrides["theme"] = json!({"name": NAME});
    Ok(Some(pyjson::dumps(&overrides, None, true)))
}

/// Write the theme unless a file with its name exists.
///
/// Parameters: folder - theme folder.
/// Returns: whether the file holds this theme, or a file error.
fn install(folder: &std::path::Path) -> io::Result<bool> {
    let parts = COLORS.iter().flat_map(|(color, parts)| parts.iter().map(move |part| (*part, *color)));
    let colors: Map<String, Value> = parts.map(|(part, color)| (part.into(), color.into())).collect();
    let theme = json!({"theme": colors});
    let path = folder.join(format!("{NAME}.json"));
    fs::create_dir_all(folder)?;
    match File::create_new(&path) {
        Ok(mut file) => file.write_all(pyjson::dumps(&theme, Some(2), true).as_bytes()).map(|()| true),
        Err(error) if error.kind() == ErrorKind::AlreadyExists => {
            Ok(serde_json::from_slice::<Value>(&fs::read(&path)?)? == theme)
        }
        Err(error) => Err(error),
    }
}
