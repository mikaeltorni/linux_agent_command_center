//! Persist pane observations without overwriting newer launcher settings.
use super::{
    change,
    edit::{patch, Patch},
    launch, list, Row,
};
use crate::{
    opencode_launch::set_role_models,
    pytext::{is_space, strip},
    state::registry::text,
};
use serde::Deserialize;
use serde_json::{json, Value};
use std::{io, path::PathBuf};

#[derive(Deserialize)]
pub struct Label {
    kind: String,
    model: String,
    folded: String,
    catalog: Vec<(String, Vec<String>)>,
}

impl Label {
    /// Match a Codex display label against catalog spellings in catalog order.
    /// Parameters: self - provider, original label and Unicode case-folded lookup data.
    /// Returns: matching model ID or trimmed original label.
    pub(super) fn canonical(&self) -> &str {
        eprintln!("self=<redacted model sample>");
        let key = |value: &str| {
            value
                .chars()
                .filter(char::is_ascii_alphanumeric)
                .collect::<String>()
        };
        let model = strip(&self.model);
        let result = if self.kind == "codex" && !model.is_empty() {
            let wanted = key(&self.folded);
            self.catalog
                .iter()
                .find(|(_, names)| names.iter().any(|name| key(name) == wanted))
                .map_or(model, |(id, _)| id.as_str())
        } else {
            model
        };
        eprintln!("result=<redacted model>");
        result
    }
}

#[derive(Deserialize)]
pub struct Sample {
    root: PathBuf,
    tmux: String,
    label: Label,
    kinds: Vec<String>,
    managed: Vec<String>,
}

/// Require a known provider and reject OpenCode status labels without a provider/model pair.
/// Parameters: label - observed model with its saved provider; kinds - supported providers.
/// Returns: whether the model can be saved.
fn valid(label: &Label, kinds: &[String]) -> bool {
    eprintln!("label=<redacted> kinds={kinds:?}");
    let model = strip(&label.model);
    let base = strip(model.split('#').next().unwrap_or_default());
    let result = kinds.contains(&label.kind)
        && !model.is_empty()
        && (label.kind != "opencode"
            || (base
                .split_once('/')
                .is_some_and(|(p, m)| !p.is_empty() && !m.is_empty())
                && !base.chars().any(is_space)));
    eprintln!("{result}");
    result
}

/// Preserve a prior variant unless the observed model supplies its own.
/// Parameters: env - saved environment; model - selected OpenCode model.
/// Returns: None.
fn configure(env: &mut Row, model: &str) {
    eprintln!("env=<private settings> model=<redacted>");
    let mut config: Row =
        serde_json::from_str(text(env, "OPENCODE_CONFIG_CONTENT")).unwrap_or_default();
    let prior = config
        .get("model")
        .and_then(Value::as_str)
        .unwrap_or_default();
    let spec = match prior.split_once('#') {
        Some((_, variant)) if !model.contains('#') => format!("{model}#{variant}"),
        _ => model.to_owned(),
    };
    set_role_models(&mut config, spec.into());
    env.insert("OPENCODE_MODEL".into(), model.into());
    env.insert(
        "OPENCODE_CONFIG_CONTENT".into(),
        Value::Object(config).to_string().into(),
    );
    eprintln!("None");
}

/// Prepare a conditional model update against the sampled launch settings.
/// Parameters: row - matching registry entry; sample - observed pane and provider rules.
/// Returns: patch for an accepted model, otherwise None.
fn update(row: &Row, mut sample: Sample) -> Option<Patch> {
    eprintln!("row=<private session> sample=<redacted>");
    sample.label.kind = text(row, "kind").to_owned();
    let result = valid(&sample.label, &sample.kinds).then(|| {
        let kind = &sample.label.kind;
        let model = sample.label.canonical();
        let argv = row
            .get("launch_command")
            .and_then(Value::as_array)
            .into_iter()
            .flatten()
            .filter_map(Value::as_str)
            .map(str::to_owned)
            .collect();
        let command =
            launch::with_model(argv, kind, model.to_owned(), sample.managed.contains(kind));
        let mut env = row
            .get("launch_env")
            .and_then(Value::as_object)
            .cloned()
            .unwrap_or_default();
        if launch::fullscreen(kind, &command) {
            configure(&mut env, model);
        }
        Patch {
            id: text(row, "id").into(),
            expected: ["tmux_name", "launch_command", "launch_env"]
                .into_iter()
                .map(|key| (key.to_owned(), row.get(key).cloned().unwrap_or_default()))
                .collect(),
            expected_env: Row::new(),
            newest: None,
            set: Row::from_iter([
                ("observed_model".into(), model.into()),
                ("launch_command".into(), json!(command)),
                ("launch_env".into(), env.into()),
            ]),
        }
    });
    eprintln!("result=<redacted patch>");
    result
}

/// Record the observation only if the matching pane still has its sampled settings.
/// Parameters: sample - decoded pane, model, provider metadata and registry root.
/// Returns: updated registry row, null for ignored samples, or a store error.
pub(super) fn record(sample: Sample) -> io::Result<Value> {
    eprintln!("sample=<redacted>");
    let root = sample.root.clone();
    let tmux = strip(&sample.tmux);
    let result = if tmux.is_empty() || strip(&sample.label.model).is_empty() {
        Value::Null
    } else {
        let rows = list(&root)?;
        let row = rows
            .iter()
            .filter_map(Value::as_object)
            .find(|row| text(row, "tmux_name") == tmux);
        match row.and_then(|row| update(row, sample)) {
            Some(edit) => change(&root, |rows| patch(rows, vec![edit]))?
                .pop()
                .map_or(Value::Null, Value::Object),
            None => Value::Null,
        }
    };
    eprintln!("result=<redacted session>");
    Ok(result)
}

#[derive(Deserialize)]
pub struct Efforts {
    root: PathBuf,
    observations: Vec<(String, String, String)>,
    allowed: Vec<String>,
    kinds: Vec<String>,
    observed_at: Value,
}

/// Commit eligible effort samples under the registry lock using the common freshness check.
/// Parameters: batch - pane identities, effort labels, supported values, timestamp and root.
/// Returns: null after persistence or a file error.
pub(super) fn save(batch: Efforts) -> io::Result<Value> {
    eprintln!("batch=<redacted samples>");
    let mut edits = Vec::new();
    for (id, pane, effort) in batch.observations {
        if !batch.allowed.contains(&effort) {
            continue;
        }
        for kind in &batch.kinds {
            edits.push(Patch {
                id: id.clone(),
                expected: Row::from_iter([
                    ("tmux_name".into(), json!(pane)),
                    ("kind".into(), json!(kind)),
                ]),
                expected_env: Row::new(),
                newest: Some("observed_reasoning_effort_at".into()),
                set: Row::from_iter([
                    ("observed_reasoning_effort".into(), json!(effort)),
                    (
                        "observed_reasoning_effort_at".into(),
                        batch.observed_at.clone(),
                    ),
                ]),
            });
        }
    }
    change(&batch.root, |rows| patch(rows, edits))?;
    eprintln!("null");
    Ok(Value::Null)
}
