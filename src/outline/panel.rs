//! Writes the workflow panel: title, stages, open and finished work, and the colors of its bar.

use super::glow::Rgb;
use super::label::{BACKGROUND, estimate};
use super::stages::{self, DOCUMENTATION, Role, WRITE_CODE, distinct, numbered, roles, stage_number};
use crate::workflow::plan::{self, Step};
use crate::workflow::progress::Progress;
use std::collections::BTreeMap;
use std::f64::consts::TAU;

const AWAITING_PLAN: &str = "Investigate · Awaiting plan";
/// Entries shown of each list; the rest is counted.
const PREVIEW: usize = 3;
const WRAP: usize = 64;
const QUESTION_COLOR: Rgb = [92, 168, 255];
const IDLE_COLOR: Rgb = [48, 52, 64];
const WAITING_COLOR: Rgb = [255, 198, 79];
const PULSE_SECONDS: f64 = 3.0;

/// Short description of one code feature.
#[derive(Clone, Debug, PartialEq)]
pub struct Summary {
    /// Feature number in the panel.
    pub number: usize,
    pub feature: String,
    pub status: String,
    pub text: String,
}

/// Everything the panel shows.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Panel {
    pub progress: Progress,
    pub estimate: String,
    pub summaries: Vec<Summary>,
    /// Forecast text by feature key.
    pub forecasts: BTreeMap<String, String>,
    pub skills: Vec<String>,
}

impl Panel {
    /// Tell whether no plan is known yet.
    ///
    /// Parameters: self - panel.
    /// Returns: true without phase rows.
    pub fn awaits_plan(&self) -> bool {
        self.progress.tables.tasks.is_empty()
    }

    /// Write the panel.
    ///
    /// Parameters: self - panel; details - include the lists and skills.
    /// Returns: the text; its first line is the title.
    pub fn text(&self, details: bool) -> String {
        eprintln!("self=<panel> details={details}");
        let progress = &self.progress;
        let mut result = if self.awaits_plan() && progress.mode == "question" {
            if progress.state == "complete" { "Question answered" } else { "Question" }.to_string()
        } else if self.awaits_plan() {
            if progress.awaiting_update { AWAITING_PLAN } else { "Awaiting plan" }.to_string()
        } else {
            let title = title(progress);
            let mut caption = match estimate(&self.estimate) {
                Some(estimate) if !title.is_empty() => format!("{title} · {estimate}"),
                _ => title.clone(),
            };
            let mut width = 0;
            for entry in progress.active_models() {
                let label = format!("{} {} {}", entry.agent, entry.model, entry.effort);
                let length = label.chars().count();
                if width == 0 || width + 3 + length > WRAP {
                    caption.push('\n');
                    width = 0;
                } else {
                    caption.push_str(" · ");
                    width += 3;
                }
                caption.push_str(&label);
                width += length;
            }
            if details { self.lists(&title, caption) } else { caption }
        };
        if details && !self.skills.is_empty() {
            result += &format!("\n\n{}", wrap(&self.skills.join(", "), WRAP, "").join("\n"));
        }
        eprintln!("result=<private panel>");
        result
    }

    /// Add the skipped notes, current feature and lists below the title.
    ///
    /// Parameters: self - panel; title - title without a forecast; caption - with it.
    /// Returns: the text.
    fn lists(&self, title: &str, caption: String) -> String {
        let (active, todo, done) = self.work();
        let empty = active.is_none() && todo.is_empty() && done.is_empty();
        let mut lines = vec![if title == "Complete" && !empty { String::new() } else { caption }];
        lines.extend(skipped(&self.progress).iter().flat_map(|line| wrap(line, WRAP, "")));
        lines.extend(active);
        for (heading, list) in [("Todo:", todo), ("Completed:", done)] {
            if !list.is_empty() {
                lines.extend([String::new(), heading.into()]);
                lines.extend(list);
            }
        }
        lines.join("\n").trim_matches('\n').to_string()
    }

    /// Sort the known work.
    ///
    /// Parameters: self - panel.
    /// Returns: the current feature, previews of open work and of finished work.
    fn work(&self) -> (Option<String>, Vec<String>, Vec<String>) {
        let tables = &self.progress.tables;
        let steps: Vec<&Step> = tables.steps.iter().collect();
        let code = numbered(&steps, WRITE_CODE);
        let current = (stage_name(&self.progress) == WRITE_CODE).then(|| current(&code)).flatten();
        let position = |feature: &str| {
            let row = |step: &Step| step.phase == WRITE_CODE && step.stage == "3.2" && step.feature == feature;
            steps.iter().rposition(|step| row(step)).map_or(0, |at| at + 1)
        };
        let (mut active, mut todo, mut done) = (None, Vec::new(), Vec::new());
        for row in self.summaries.iter().filter(|row| !row.text.is_empty() && row.status != "skipped") {
            let line = format!("{} · {}", row.number, row.text);
            if row.status == "complete" {
                done.push((position(&row.feature), line, true));
            } else if current.is_some_and(|step| step.feature == row.feature) {
                let forecast = self.forecasts.get(&row.feature).and_then(|label| estimate(label));
                active = Some(line + &forecast.map(|label| format!(" · {label}")).unwrap_or_default());
            } else {
                todo.push(line);
            }
        }
        for (at, action, status, feature) in documentation(&self.progress) {
            match status {
                "complete" => done.push((at, action.to_string(), feature)),
                "pending" => todo.push(action.to_string()),
                _ => {}
            }
        }
        if todo.len() > PREVIEW {
            let hidden = todo.len() - PREVIEW;
            todo.truncate(PREVIEW);
            todo.push(format!("… {hidden} more pending"));
        }
        (active, todo, finished(done))
    }

    /// Locate the owner of each pulsing step using the painted bar spans.
    /// Parameters: self - panel; width - inner strip width in pixels.
    /// Returns: centers and agent IDs in display order.
    pub fn owners(&self, width: i32) -> Vec<(i32, String)> {
        eprintln!("self=<panel> width={width}");
        let blocks = stages::blocks(&self.progress);
        let mut result = Vec::new();
        for (left, right, block, status) in stages::spans(&blocks, width) {
            if status == "in_progress" {
                let rows: Vec<_> = self.progress.tables.steps.iter().filter(|row| {
                    row.phase == block.phase && (block.feature.is_empty() || block.feature == row.feature)
                }).collect();
                result.push(((left + right) / 2, plan::active_owner(&rows)));
            }
        }
        eprintln!("{result:?}");
        result
    }

    /// Color the pieces of the bar.
    ///
    /// Parameters: self - panel; width - bar width; now - Unix time.
    /// Returns: left edge, width and color of each piece.
    pub fn bar(&self, width: i32, now: f64) -> Vec<(i32, i32, Rgb)> {
        let pulse = (1.0 + (TAU * now.rem_euclid(PULSE_SECONDS) / PULSE_SECONDS).cos()) / 2.0;
        let question = self.progress.mode == "question";
        if self.awaits_plan() {
            let color = if question {
                QUESTION_COLOR
            } else if self.progress.awaiting_update {
                mix(BACKGROUND, WAITING_COLOR, 0.3 + 0.7 * pulse)
            } else {
                IDLE_COLOR
            };
            return if width > 0 { vec![(0, width, color)] } else { Vec::new() };
        }
        let blocks = stages::blocks(&self.progress);
        let color = |phase: &str, status: &str| {
            let base = match phase {
                "Investigate" => [151, 196, 111],
                "Plan" => [92, 168, 255],
                "Establish worktree" => [174, 129, 255],
                WRITE_CODE => [55, 211, 190],
                DOCUMENTATION => [238, 171, 87],
                _ => IDLE_COLOR,
            };
            match status {
                "complete" => base,
                "in_progress" if question => QUESTION_COLOR,
                "in_progress" => mix(base, [255; 3], 0.85 * pulse),
                _ => mix(BACKGROUND, base, 0.35),
            }
        };
        let spans = stages::spans(&blocks, width).into_iter();
        spans.map(|(left, right, block, status)| (left, right - left, color(&block.phase, status))).collect()
    }
}

/// Blend two colors.
///
/// Parameters: from, to - colors; share - part of `to`.
/// Returns: the color between them.
fn mix(from: Rgb, to: Rgb, share: f64) -> Rgb {
    std::array::from_fn(|at| {
        let (from, to) = (f64::from(from[at]), f64::from(to[at]));
        (from + (to - from) * share).round_ties_even() as u8
    })
}

/// Find the row in work, else the next open one.
///
/// Parameters: rows - plan rows.
/// Returns: the row, or nothing when all are closed.
fn current<'a>(rows: &[&'a Step]) -> Option<&'a Step> {
    let working = rows.iter().find(|row| row.status == "in_progress");
    working.or_else(|| rows.iter().find(|row| plan::is_open(&row.status))).copied()
}

/// Name the phase in work.
///
/// Parameters: progress - plan state.
/// Returns: the outcome of an ended turn, else the phase; `Complete` when all are closed.
fn stage_name(progress: &Progress) -> &str {
    let tasks = &progress.tables.tasks;
    if !progress.ended.is_empty() {
        return &progress.ended;
    }
    let with = |status: &str| tasks.iter().find(|task| task.status == status);
    match with("in_progress").or_else(|| with("pending")) {
        Some(task) => &task.name,
        None if with("complete").is_some() => "Complete",
        None => "",
    }
}

/// Write the title of a plan with rows.
///
/// Parameters: progress - plan state.
/// Returns: the title.
fn title(progress: &Progress) -> String {
    if progress.mode == "steering" {
        let task = title(&Progress { mode: String::new(), ..progress.clone() });
        return if task == "Complete" { "Updating plan".into() } else { format!("Updating plan · {task}") };
    }
    if progress.mode == "question" || progress.task_pending {
        let prefix = match (progress.mode.as_str(), progress.state.as_str()) {
            ("question", "complete") => "Question answered",
            ("question", _) => "Question",
            _ => "Task pending",
        };
        let task = Progress { mode: String::new(), state: String::new(), task_pending: false, ..progress.clone() };
        return format!("{prefix} · {}", title(&task));
    }
    if !progress.ended.is_empty() {
        return progress.ended.clone();
    }
    let steps: Vec<&Step> = progress.tables.steps.iter().collect();
    let phase = stage_name(progress);
    let (order, legacy) = stages::phase_order(&progress.tables);
    let code = numbered(&steps, WRITE_CODE);
    let features = distinct(code.iter().map(|row| row.feature.as_str()));
    let place = |features: &[&str], step: &Step| features.iter().position(|name| *name == step.feature).unwrap_or(0);
    let major = order.iter().position(|name| *name == phase).map(|at| at + 1);
    let mut result = phase.to_string();
    if let Some(step) = current(&code).filter(|_| phase == WRITE_CODE) {
        let at = code.iter().rposition(|row| row.number == step.number).unwrap_or(0);
        let major = order.iter().position(|name| *name == WRITE_CODE).unwrap_or(0) + 1 + place(&features, step);
        result = format!("{major}.{} {}", stage_number(step).unwrap_or(0), roles(&code)[at].title());
    } else if let Some(major) = major.filter(|_| !code.is_empty() || !legacy) {
        result = format!("{major} {phase}");
        if phase == DOCUMENTATION {
            let mut docs: Vec<&Step> = steps.iter().copied().filter(|step| step.phase == phase).collect();
            docs.sort_by_key(|step| stage_number(step).is_none());
            let names = distinct(docs.iter().map(|row| row.feature.as_str()));
            let step = current(&docs);
            let major = major + features.len().saturating_sub(1) + step.map_or(0, |step| place(&names, step));
            let minor = step.and_then(stage_number).map(|number| format!(".{number}")).unwrap_or_default();
            result = format!("{major}{minor} {phase}");
        }
    }
    if phase == DOCUMENTATION {
        let mut docs: Vec<&Step> = steps.iter().copied().filter(|step| step.phase == phase).collect();
        docs.sort_by_key(|step| stage_number(step).is_none());
        if let Some(step) = current(&docs).filter(|_| docs.len() > 1) {
            result += &format!(" · {}", step.action);
        }
    }
    let rows: Vec<&&Step> = steps.iter().filter(|step| step.phase == phase && step.status != "skipped").collect();
    if !rows.is_empty() {
        let done = rows.iter().filter(|row| row.status == "complete").count();
        let separator = if legacy && code.is_empty() { " " } else { " · " };
        result += &format!("{separator}{done} out of {}", rows.len());
    }
    result + if progress.checkpoint_due { " · Plan update overdue" } else { "" }
}

/// Name the skipped work.
///
/// Parameters: progress - plan state.
/// Returns: up to two lines.
fn skipped(progress: &Progress) -> Vec<String> {
    let tables = &progress.tables;
    let steps: Vec<&Step> = tables.steps.iter().collect();
    let code = numbered(&steps, WRITE_CODE);
    let code_roles: BTreeMap<u64, Role> = code.iter().map(|row| row.number).zip(roles(&code)).collect();
    let features = distinct(code.iter().map(|row| row.feature.as_str()));
    let order = stages::phase_order(tables).0;
    let base = order.iter().position(|name| *name == WRITE_CODE).unwrap_or(0) + 1;
    let closed = |phase: &str| tables.tasks.iter().rfind(|task| task.name == phase).is_some_and(|task| task.status == "skipped");
    let hidden_phase = |task: &&plan::Task| task.status == "skipped" && !progress.unreported.contains(&task.name);
    let mut names: Vec<String> = tables.tasks.iter().filter(hidden_phase).map(|task| task.name.clone()).collect();
    let mut groups: Vec<(Option<Role>, &str, Vec<&Step>)> = Vec::new();
    for step in steps.iter().filter(|step| step.status == "skipped" && !closed(&step.phase)) {
        let role = code_roles.get(&step.number).copied();
        let action = if role.is_some() { "" } else { step.action.as_str() };
        match groups.iter_mut().find(|group| group.0 == role && group.1 == action) {
            Some(group) => group.2.push(step),
            None => groups.push((role, action, vec![step])),
        }
    }
    for (role, action, rows) in groups.iter().take(PREVIEW) {
        let name = match role {
            Some(role) => role.title(),
            None => action,
        };
        names.push(match (rows.as_slice(), role) {
            ([row], Some(_)) => {
                let major = base + features.iter().position(|name| *name == row.feature).unwrap_or(0);
                format!("{major}.{} {name}", stage_number(row).unwrap_or(0))
            }
            ([_], None) => name.to_string(),
            (rows, _) => format!("{name} ×{}", rows.len()),
        });
    }
    let hidden: usize = groups.iter().skip(PREVIEW).map(|group| group.2.len()).sum();
    if hidden > 0 {
        names.push(format!("{hidden} more in plan"));
    }
    let mut lines = Vec::new();
    if !names.is_empty() {
        lines.push(format!("Skipped: {}", names.join(", ")));
    }
    if !progress.unreported.is_empty() {
        lines.push(format!("Skipped (not reported): {} · {}", progress.unreported.join(", "), progress.skip_reason));
    }
    lines
}

/// List the documentation work.
///
/// Parameters: progress - plan state.
/// Returns: row position, action, status and whether it is a numbered feature.
fn documentation(progress: &Progress) -> Vec<(usize, &str, &str, bool)> {
    let tables = &progress.tables;
    if tables.tasks.iter().rfind(|task| task.name == DOCUMENTATION).is_some_and(|task| task.status == "skipped") {
        return Vec::new();
    }
    let steps: Vec<&Step> = tables.steps.iter().collect();
    let position = |own: &Step| steps.iter().rposition(|step| step.number == own.number).map_or(0, |at| at + 1);
    let cycles = numbered(&steps, DOCUMENTATION);
    let mut result = Vec::new();
    for feature in distinct(cycles.iter().map(|row| row.feature.as_str())) {
        let rows: Vec<&Step> = cycles.iter().copied().filter(|row| row.feature == feature).collect();
        let writing = rows.iter().rfind(|row| row.stage == "3.2").unwrap_or(&rows[0]);
        let enabled: Vec<&str> = rows.iter().map(|row| row.status.as_str()).filter(|status| *status != "skipped").collect();
        let status = if enabled.is_empty() {
            "skipped"
        } else if enabled.contains(&"in_progress") {
            "in_progress"
        } else if enabled.iter().all(|status| *status == "complete") {
            "complete"
        } else {
            "pending"
        };
        result.push((position(writing), writing.action.as_str(), status, true));
    }
    let plain: Vec<&&Step> = steps.iter().filter(|row| row.phase == DOCUMENTATION && stage_number(row).is_none()).collect();
    if !cycles.is_empty() || plain.len() > 1 {
        result.extend(plain.iter().map(|row| (position(row), row.action.as_str(), row.status.as_str(), false)));
    }
    result
}

/// Preview finished work, features before other actions.
///
/// Parameters: done - position, text and whether it is a feature.
/// Returns: the lines, the newest last, and a count of the rest.
fn finished(mut done: Vec<(usize, String, bool)>) -> Vec<String> {
    let total = done.len();
    done.sort_by_key(|entry| entry.0);
    done.reverse();
    let mut lines: Vec<(String, usize, bool)> = Vec::new();
    for (_, text, feature) in done {
        match lines.iter_mut().find(|line| line.0 == text) {
            Some(line) => {
                line.1 += 1;
                line.2 |= feature;
            }
            None => lines.push((text, 1, feature)),
        }
    }
    let mut order: Vec<usize> = (0..lines.len()).collect();
    order.sort_by_key(|at| !lines[*at].2);
    order.truncate(PREVIEW);
    let hidden = total - order.iter().map(|at| lines[*at].1).sum::<usize>();
    let shown = (0..lines.len()).rev().filter(|at| order.contains(at)).map(|at| &lines[at]);
    let mut result: Vec<String> =
        shown.map(|(text, count, _)| if *count > 1 { format!("{text} ×{count}") } else { text.clone() }).collect();
    if hidden > 0 {
        result.push(format!("… {hidden} earlier completions"));
    }
    result
}

/// Break a line at spaces and hyphens.
///
/// Parameters: text - one line; width - longest line; indent - start of the following lines.
/// Returns: the lines.
fn wrap(text: &str, width: usize, indent: &str) -> Vec<String> {
    let mut lines: Vec<String> = Vec::new();
    let mut line = String::new();
    let size = |text: &str| text.chars().count();
    for word in text.split_whitespace() {
        for (at, piece) in pieces(word).into_iter().enumerate() {
            let space = if at == 0 && size(&line) > 0 && line != indent { " " } else { "" };
            if size(&line) + space.len() + size(piece) <= width {
                line += space;
                line += piece;
                continue;
            }
            let mut rest: Vec<char> = piece.chars().collect();
            // A piece longer than a whole line is cut to fill the lines.
            if rest.len() > width - if lines.is_empty() && line.is_empty() { 0 } else { size(indent) } {
                let room = width.saturating_sub(size(&line) + space.len());
                if room > 0 {
                    line += space;
                    line.extend(rest.drain(..room));
                }
            }
            loop {
                lines.push(std::mem::replace(&mut line, indent.to_string()));
                let room = width - size(indent);
                line.extend(rest.drain(..rest.len().min(room)));
                if rest.is_empty() {
                    break;
                }
            }
        }
    }
    if line != indent || lines.is_empty() && !line.is_empty() {
        lines.push(line);
    }
    lines
}

/// Split a word after hyphens between letters.
///
/// Parameters: word - text without spaces.
/// Returns: the pieces.
fn pieces(word: &str) -> Vec<&str> {
    let chars: Vec<(usize, char)> = word.char_indices().collect();
    let letter = |at: usize| chars.get(at).is_some_and(|(_, c)| c.is_alphabetic() || *c == '_');
    let word_part = |at: usize| chars.get(at).is_some_and(|(_, c)| c.is_alphanumeric() || *c == '_');
    let mut result = Vec::new();
    let mut start = 0;
    for at in 2..chars.len() {
        if chars[at].1 == '-' && letter(at - 1) && word_part(at - 2) && word_part(at + 1) && letter(at + 2) {
            let end = chars[at].0 + 1;
            result.push(&word[start..end]);
            start = end;
        }
    }
    result.push(&word[start..]);
    result
}
