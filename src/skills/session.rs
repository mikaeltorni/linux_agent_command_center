//! Which data directory and saved names belong to a registered session.

use super::Scope;
use crate::pyjson;
use serde::Deserialize;
use serde_json::json;
use sha2::{Digest, Sha256};
use std::collections::HashMap;
use std::path::{Component, Path, PathBuf};

/// Agents that write transcripts in the format of Codex.
const CODEX_KINDS: [&str; 5] = ["codex", "qwen", "openrouter", "nvidia", "api"];

/// Registry facts of one session.
#[derive(Debug, Default, Deserialize)]
#[serde(default)]
pub struct Entry {
    /// Agent kind.
    kind: String,
    /// Native session ID.
    runtime: String,
    /// Data directories set at launch, by variable name.
    env: HashMap<String, String>,
    /// Workflow panel that belongs to this session alone.
    workflow: Option<String>,
}

impl Entry {
    /// Find where the agent keeps its data and where its names are saved.
    ///
    /// Parameters: root - directory of the saved names.
    /// Returns: the scope, or None when the session cannot be observed.
    pub fn scope(&self, root: &Path) -> Option<Scope> {
        let valid = |letter: char| letter.is_alphanumeric() || "-_".contains(letter);
        if self.runtime.is_empty() || !self.runtime.chars().all(valid) {
            return None;
        }
        let home = self.home()?;
        let identity = json!([self.kind, home, self.runtime]);
        Some(Scope {
            root: root.to_path_buf(),
            key: stem(&pyjson::dumps(&identity, None, true)),
            provider: self.kind.clone(),
            home,
            runtime: self.runtime.clone(),
            workflow: self.workflow.as_ref().map(|path| format!("workflow-{}", stem(path))),
        })
    }

    /// Choose the data directory of the agent.
    ///
    /// Parameters: none.
    /// Returns: the directory, or None for an agent without readable transcripts.
    fn home(&self) -> Option<String> {
        let (variable, default) = match self.kind.as_str() {
            "claude" => ("CLAUDE_CONFIG_DIR", ".claude"),
            "cline" => ("CLINE_HOME", ".cline"),
            "grok" => ("GROK_HOME", ".grok"),
            "opencode" => ("XDG_DATA_HOME", ".local/share"),
            kind if CODEX_KINDS.contains(&kind) => ("CODEX_HOME", ".codex"),
            _ => return None,
        };
        let launched = |name: &str| self.env.get(name).filter(|value| !value.is_empty()).cloned();
        let chosen = launched(variable)
            .or_else(|| launched("CODEX_HOME").filter(|_| self.kind == "grok"))
            .or_else(|| std::env::var(variable).ok().filter(|value| self.kind == "claude" && !value.is_empty()))
            .unwrap_or_else(|| format!("~/{default}"));
        Some(expand(&chosen))
    }
}

/// Replace a leading `~` and drop needless separators.
///
/// Parameters: path - directory as configured.
/// Returns: the directory as saved names identify it.
fn expand(path: &str) -> String {
    let user = std::env::var("HOME").unwrap_or_default();
    let full = match path.strip_prefix('~') {
        Some(rest) if rest.is_empty() || rest.starts_with('/') => format!("{user}{rest}"),
        _ => path.to_owned(),
    };
    let clean: PathBuf = Path::new(&full).components().filter(|part| *part != Component::CurDir).collect();
    clean.to_string_lossy().into_owned()
}

/// Turn an identity into a safe file stem.
///
/// Parameters: identity - complete session or workflow identity.
/// Returns: its hexadecimal digest.
fn stem(identity: &str) -> String {
    Sha256::digest(identity.as_bytes()).iter().map(|byte| format!("{byte:02x}")).collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Build a session.
    ///
    /// Parameters: kind - agent kind; runtime - native ID; env - launch directories.
    /// Returns: the session.
    fn entry(kind: &str, runtime: &str, env: &[(&str, &str)]) -> Entry {
        let env = env.iter().map(|(name, value)| (name.to_string(), value.to_string())).collect();
        Entry { kind: kind.into(), runtime: runtime.into(), env, workflow: None }
    }

    /// The launch directory wins, and Grok falls back to the Codex one.
    #[test]
    fn chooses_the_launch_directory() {
        for (kind, env, home) in [
            ("codex", ("CODEX_HOME", "/a//b/./c/"), "/a/b/c"),
            ("claude", ("CLAUDE_CONFIG_DIR", "/c"), "/c"),
            ("grok", ("CODEX_HOME", "/g"), "/g"),
        ] {
            assert_eq!(entry(kind, "x-1", &[env]).scope(Path::new("/s")).unwrap().home, home, "{kind}");
        }
        let default = entry("cline", "x", &[("CODEX_HOME", "/g")]).home().unwrap();
        assert!(default.ends_with("/.cline"), "{default}");
    }

    /// Saved files keep the names that earlier versions gave them.
    #[test]
    fn keeps_the_file_names() {
        // sha256 of ["codex", "/h", "abc"]
        let expected = "0c2f00d728ef1459390461097ac3a5bb136bab0cafebdd3cda9faa06d3a50d49";
        assert_eq!(entry("codex", "abc", &[("CODEX_HOME", "/h")]).scope(Path::new("/s")).unwrap().key, expected);
    }

    /// Unknown agents and unsafe IDs have no saved names.
    #[test]
    fn refuses_unknown_sessions() {
        for (kind, runtime) in [("shell", "x"), ("codex", ""), ("codex", "../x")] {
            assert!(entry(kind, runtime, &[]).scope(Path::new("/s")).is_none(), "{kind} {runtime}");
        }
    }
}
