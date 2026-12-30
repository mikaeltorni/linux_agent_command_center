//! Startup text for Claude Code sessions: active global policies and AGENTS.md.
//!
//! Hook output lands in the system turn, so the rules stay plain text even when
//! a proxy compresses large user messages. A failure never stops the session.

use crate::state::expand_home;
use regex_lite::Regex;
use std::fs;
use std::path::{Path, PathBuf};

const GLOBAL_START: &str = "<!-- programming-prompts:global-instructions:start -->";
const GLOBAL_END: &str = "<!-- programming-prompts:global-instructions:end -->";

/// Shown when the workflow policy is selected.
const WORKFLOW_RULE: &str = concat!(
    r#"- Workflow (`v2:workflow`): selection is the invocation — {WORKFLOW_FILE} is a required deliverable "#,
    r#"on every turn, including read-only questions and brief answers. On turn 1, read {WORKFLOW_FILE}; if "#,
    r#"empty, write and read back the initial 3-row `## Tasks` table (`Order | Task | Status | Details` with "#,
    r#"`Investigate`, `Plan`, `Write code` and statuses "#,
    r#"`pending`/`in_progress`/`complete`/`skipped`) and 7-column `## Microsteps` table (`Step | Phase | "#,
    r#"Feature | Stage | Action | Status | Evidence`) with `Investigate` `in_progress` and `Plan` `pending` "#,
    r#"before project work or answering. Keep current `- A1 | <family> | <effort>` and S-number lines "#,
    r#"under `## Agent models` without release numbers. Use `unknown` for missing values. When V2 workflow is "#,
    r#"selected, consult its model table before spawning. In `Plan`, give independent features to "#,
    r#"subagents, one per repository or feature. Start each edited feature with a `3.0` worktree row. "#,
    r#"After testing, write and verify docs before committing. End each group with Resolver to merge and "#,
    r#"test the combined changes. Keep retries under the failed feature key. "#,
    r#"A subagent writes only the literal plan path its parent assigned, never {WORKFLOW_FILE}. "#,
    r#"Update and read back on each phase change and before the final reply (marking inapplicable phases "#,
    r#"`skipped`)."#,
);

/// Shown when the worktree policy is selected.
const WORKTREE_RULE: &str = concat!(
    r#"- Worktree (`v2:worktree`): after `Plan`, before any codebase edit, create one linked worktree per "#,
    r#"feature with `WT="$PARENT/.worktrees/$PROJECT/${PROJECT}_${TYPE}-${FEATURE}"` and "#,
    r#"`BRANCH="$TYPE/${PROJECT}_${FEATURE}"` (`git -C "$LIVE" worktree add -b "$BRANCH" "$WT"`). Edit and "#,
    r#"commit in `WT`, record ``- `WT` | repository/feature`` under `## Edited worktrees` in the workflow "#,
    r#"file, deliver to the live default branch via `git merge --no-ff "$BRANCH"`, and retain the "#,
    r#"worktree/branch."#,
);

/// Build everything the hook prints.
/// Parameters: get - environment lookup; cwd - fallback project directory.
/// Returns: the sections, or an empty text when there is nothing to say.
pub fn startup_text(get: impl Fn(&str) -> Option<String>, cwd: PathBuf) -> String {
    let value = |name: &str| get(name).map(|text| text.trim().to_string()).filter(|text| !text.is_empty());
    let enabled = |name: &str| value(name).is_some_and(|text| is_true(&text));
    let home = PathBuf::from(value("HOME").unwrap_or_default());
    let project = value("CLAUDE_PROJECT_DIR").map_or(cwd, |path| expand_home(&path, &home));
    let config = value("CLAUDE_CONFIG_DIR").map_or_else(|| home.join(".claude"), |path| expand_home(&path, &home));
    eprintln!("startup_text project={} config={}", project.display(), config.display());
    let mut sections = Vec::new();
    if !enabled("ACC_CLAUDE_NO_SKILLS") {
        sections.extend(policy_summary(&config, value("ACC_WORKFLOW_FILE").as_deref()));
    }
    sections.extend(project_section(&project, enabled("ACC_CLAUDE_FORCE_AGENTS_HOOK")));
    let text = sections.join("\n");
    eprintln!("startup_text bytes={}", text.len());
    text
}

/// Read a yes/no environment value.
/// Parameters: text - trimmed value.
/// Returns: true for 1, true, yes, y and on.
fn is_true(text: &str) -> bool {
    matches!(text.to_lowercase().as_str(), "1" | "true" | "yes" | "y" | "on")
}

/// Read a text file and report any problem other than a missing file.
/// Parameters: path - file to read.
/// Returns: the text, or None when it cannot be read.
fn read(path: &Path) -> Option<String> {
    match fs::read(path) {
        Ok(bytes) => Some(String::from_utf8_lossy(&bytes).into_owned()),
        Err(error) => {
            if error.kind() != std::io::ErrorKind::NotFound {
                eprintln!("Could not read {}: {error}", path.display());
            }
            None
        }
    }
}

/// List the policies in the managed block of the global instructions.
/// Parameters: text - global CLAUDE.md content.
/// Returns: policy keys in file order.
fn selected_policies(text: &str) -> Vec<&str> {
    let Some((_, rest)) = text.split_once(GLOBAL_START) else { return Vec::new() };
    let Some((block, _)) = rest.split_once(GLOBAL_END) else { return Vec::new() };
    let item = Regex::new(r"(?m)^-\s+`([^`]+)`\s*$").expect("constant pattern");
    item.captures_iter(block).filter_map(|found| found.get(1)).map(|key| key.as_str()).collect()
}

/// Summarise the active global policies.
/// Parameters: config - Claude config directory; workflow_file - this agent's plan file.
/// Returns: the section, or None when no policy is selected.
fn policy_summary(config: &Path, workflow_file: Option<&str>) -> Option<String> {
    let path = config.join("CLAUDE.md");
    let text = read(&path)?;
    let policies = selected_policies(&text);
    if policies.is_empty() {
        return None;
    }
    let (file, skills) = (path.display(), config.join("skills"));
    let skills = skills.display();
    let names = policies.iter().map(|key| format!("`{key}`")).collect::<Vec<_>>().join(", ");
    let mut section = format!(
        "# Global Claude policies active for this session\n\
         Authoritative global instructions: `{file}` (skills directory: `{skills}`).\n\
         Selected policies: {names}.\n\
         Follow every selected policy in full. Read the relevant section in `{file}` or \
         `{skills}/<skill>/SKILL.md` whenever exact syntax or rules matter.\n"
    );
    let selected = |name: &str| policies.iter().any(|key| key.strip_prefix("v2:").unwrap_or(key) == name);
    if selected("workflow") {
        let reference = format!("`{}`", workflow_file.unwrap_or("$ACC_WORKFLOW_FILE"));
        section += &(WORKFLOW_RULE.replace("{WORKFLOW_FILE}", &reference) + "\n");
    }
    if selected("worktree") {
        section += &(WORKTREE_RULE.to_string() + "\n");
    }
    Some(section)
}

/// Point to the project's AGENTS.md, or include it when Claude would miss it.
///
/// Claude reads AGENTS.md itself unless the project has a CLAUDE.md that does
/// not import it.
/// Parameters: project - project directory; force - always include the full text.
/// Returns: the section, or None without a readable AGENTS.md.
fn project_section(project: &Path, force: bool) -> Option<String> {
    let agents = project.join("AGENTS.md");
    if !agents.is_file() {
        return None;
    }
    let import = Regex::new(r"(?:^|\s)@(?:\./)?AGENTS\.md(?:\b|$)").expect("constant pattern");
    let own: Vec<PathBuf> =
        ["CLAUDE.md", ".claude/CLAUDE.md"].iter().map(|name| project.join(name)).filter(|path| path.is_file()).collect();
    let imported = || own.iter().filter_map(|path| read(path)).any(|text| import.is_match(&text));
    if force || (!own.is_empty() && !imported()) {
        return Some(format!("# AGENTS.md (shared with Codex — single source of truth)\n\n{}", read(&agents)?));
    }
    Some(format!(
        "Project instructions: `{}` (loaded natively by Claude Code; read it directly with Read if exact rules are needed).\n",
        agents.display()
    ))
}
