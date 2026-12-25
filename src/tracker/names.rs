//! Spoken names of agents and projects.

use super::{flag, text, Object, Tracker};
use crate::pytext;
use sha2::{Digest, Sha256};
use std::fs;
use std::time::{Duration, SystemTime};

/// Age at which a label shared by a whole project no longer counts.
const PROJECT_LABEL_TTL: Duration = Duration::from_secs(2 * 60 * 60);

/// Describe what an agent finished.
/// Parameters: tracker - files and log; agent - agent row.
/// Returns: the sentence to speak.
pub fn completion_text(tracker: &Tracker, agent: &Object) -> String {
    let path = if flag(agent, "project_path") { text(agent, "project_path") } else { text(agent, "cwd") };
    let project = text(agent, "project_name");
    let own = pytext::strip(text(agent, "completion_message"));
    if !own.is_empty() {
        return own.to_string();
    }
    let label = feature_label(tracker, path, text(agent, "feature_key"));
    if !label.is_empty() {
        let name = match (pytext::strip(project), pytext::strip(path)) {
            ("", "") => "this project".to_string(),
            ("", _) => project_name(path),
            (name, _) => name.to_string(),
        };
        return format!("Project {name} done with {label}");
    }
    let name = match agent_name(agent) {
        name if name.is_empty() => "Agent".to_string(),
        name if name == "codex" || name == "claude" => name,
        name => capitalize(&name),
    };
    if !path.is_empty() {
        format!("{name} finished on {}", folder_name(pytext::strip(path)))
    } else if !project.is_empty() {
        format!("Finished working on Project {project}")
    } else {
        format!("{name} ended")
    }
}

/// Name an agent for speech.
/// Parameters: agent - agent row.
/// Returns: the name, empty when the row has none.
fn agent_name(agent: &Object) -> String {
    let known = match text(agent, "kind") {
        "qwen" => "Local",
        "api" => "API",
        "openrouter" => "OpenRouter",
        "nvidia" => "NVIDIA",
        kind @ ("codex" | "claude" | "cline" | "grok") => kind,
        _ => "",
    };
    if !known.is_empty() {
        return known.into();
    }
    let display = pytext::strip(text(agent, "agent_display"));
    let name = if display.is_empty() { pytext::strip(text(agent, "label")) } else { display };
    match name {
        "Codex Agent" => "codex".into(),
        name if name.starts_with("Local") => "Local".into(),
        name => name.into(),
    }
}

/// Upper-case the first letter and lower-case the rest.
/// Parameters: name - text to change.
/// Returns: the changed text.
fn capitalize(name: &str) -> String {
    let mut letters = name.chars();
    letters.next().map_or_else(String::new, |first| first.to_uppercase().collect::<String>() + &letters.as_str().to_lowercase())
}

/// Read the last folder of a path after resolving its dots.
/// Parameters: path - project folder.
/// Returns: the folder name.
fn folder_name(path: &str) -> &str {
    let mut parts: Vec<&str> = Vec::new();
    for part in path.split('/').filter(|part| !matches!(*part, "" | ".")) {
        if part != ".." {
            parts.push(part);
        } else if parts.last().is_some_and(|last| *last != "..") {
            parts.pop();
        } else if !path.starts_with('/') {
            parts.push(part);
        }
    }
    parts.last().copied().unwrap_or(if path.starts_with('/') { "" } else { "." })
}

/// Turn a project folder into words.
/// Parameters: path - project folder.
/// Returns: the readable name.
fn project_name(path: &str) -> String {
    let name = path.split('/').rfind(|part| !matches!(*part, "" | ".")).unwrap_or(path);
    let words = name.split(['-', '_']).collect::<Vec<_>>();
    // A run of separators becomes one space; other spaces stay.
    let mut joined = String::new();
    for (index, word) in words.iter().enumerate() {
        if index > 0 && (!word.is_empty() || index == words.len() - 1) {
            joined.push(' ');
        }
        joined.push_str(word);
    }
    let joined = pytext::strip(&joined);
    let mut letters = joined.chars();
    letters.next().map_or_else(|| "Project".into(), |first| first.to_uppercase().collect::<String>() + letters.as_str())
}

/// Read the saved description of a session's work.
/// Parameters: tracker - files and log; project - project folder; session - session key, or empty for the project.
/// Returns: the description, empty when missing or out of date.
fn feature_label(tracker: &Tracker, project: &str, session: &str) -> String {
    let owner = pytext::strip(session);
    let identity = if owner.is_empty() { pytext::strip(project).to_string() } else { format!("{}\0{owner}", pytext::strip(project)) };
    let digest: String = Sha256::digest(identity.as_bytes()).iter().map(|byte| format!("{byte:02x}")).collect();
    let path = tracker.root.join("feature-label").join(digest + ".txt");
    let scoped = if session.is_empty() { "False" } else { "True" };
    let details = format!("project={project} session_scoped={scoped}");
    let Some(metadata) = fs::metadata(&path).ok().filter(fs::Metadata::is_file) else {
        tracker.log.add(&format!("feature label miss {details}"));
        return String::new();
    };
    let age = metadata.modified().ok().and_then(|time| SystemTime::now().duration_since(time).ok()).unwrap_or_default();
    if session.is_empty() && age > PROJECT_LABEL_TTL {
        tracker.log.add(&format!("feature label stale {details}"));
        return String::new();
    }
    match fs::read_to_string(&path) {
        Ok(label) => {
            tracker.log.add(&format!("feature label hit {details}"));
            pytext::strip(&label).to_string()
        }
        Err(error) => {
            tracker.log.add(&format!("feature label read failed project={project}: {error}"));
            String::new()
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Folder and project names match values printed by Python.
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn names_match_python() {
        for (path, folder, project) in [
            ("/a/my--big_repo/", "my--big_repo", "My big repo"),
            ("/a/b/..", "a", ".."),
            ("/", "", "/"),
            ("x/./y_", "y_", "Y"),
            ("__", "__", "Project"),
            (".", ".", "."),
        ] {
            assert_eq!((folder_name(path), project_name(path).as_str()), (folder, project), "{path}");
        }
        assert_eq!(capitalize("mistral Vibe"), "Mistral vibe");
    }
}
