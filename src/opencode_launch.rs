//! OpenCode model selection for the tracker, independent of file and process I/O.
use crate::opencode_free::usage::PAID;
use crate::pytext::strip;
use serde::Deserialize;
use serde_json::{json, Map, Value};

#[derive(Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub(crate) enum Operation {
    Configure {
        model: Option<String>,
        variant: Option<String>,
        data: Value,
    },
    State {
        model: Option<String>,
        variant: Option<String>,
        data: Value,
    },
    ConfigModel {
        data: Value,
    },
    ModelArg {
        model: Option<String>,
        variant: Option<String>,
    },
    CommandModel {
        command: Vec<String>,
    },
    Launch {
        command: Vec<String>,
        prompt: String,
        resume: bool,
    },
}

/// Parse the provider identifier and optional inline variant.
/// Parameters: model - selected model, possibly with an inline variant.
/// Returns: base model and explicit non-default variant.
fn selection(model: &str) -> (&str, Option<&str>) {
    eprintln!("model={model}");
    let (base, suffix) = model.split_once('#').unwrap_or((model, ""));
    let result = (strip(base), override_name(suffix));
    eprintln!("{result:?}");
    result
}

/// Identify a variant that overrides the provider default.
/// Parameters: variant - inline or separately selected variant.
/// Returns: normalized variant when one was requested.
fn override_name(variant: &str) -> Option<&str> {
    eprintln!("variant={variant}");
    let name = strip(variant);
    let result = (!matches!(name, "" | "default")).then_some(name);
    eprintln!("{result:?}");
    result
}

/// Join a model and optional variant for OpenCode.
/// Parameters: base - trimmed model; variant - selected non-default variant.
/// Returns: the complete model operand.
fn operand(base: &str, variant: Option<&str>) -> String {
    eprintln!("base={base} variant={variant:?}");
    let result = match variant {
        Some(name) if !base.is_empty() && !base.contains('#') => format!("{base}#{name}"),
        _ => base.to_owned(),
    };
    eprintln!("{result}");
    result
}

/// Reuse object settings, replacing malformed containers with an empty map.
/// Parameters: value - settings object or invalid prior value.
/// Returns: owned settings ready for mutation.
fn object(value: Value) -> Map<String, Value> {
    eprintln!("value=<private settings>");
    let result = match value {
        Value::Object(map) => map,
        _ => Map::new(),
    };
    eprintln!("result=<private settings>");
    result
}

/// Set the default and both interactive role models without changing provider policy.
/// Parameters: config - existing settings; spec - complete model and optional variant.
/// Returns: None.
pub(crate) fn set_role_models(config: &mut Map<String, Value>, spec: Value) {
    eprintln!("config=<private settings> spec=<model>");
    config.insert("model".into(), spec.clone());
    let roles = config.entry("agents").or_insert(Value::Null);
    let mut agents = object(roles.take());
    for role in ["build", "plan"] {
        let slot = agents.entry(role).or_insert(Value::Null);
        let mut settings = object(slot.take());
        settings.insert("model".into(), spec.clone());
        *slot = Value::Object(settings);
    }
    *roles = Value::Object(agents);

    eprintln!("None");
}

/// Set the model for both interactive roles while retaining provider settings.
/// Parameters: data - decoded configuration; model - selected identifier; variant - requested override.
/// Returns: updated environment configuration.
fn configure(data: Value, model: &str, variant: &str) -> Value {
    eprintln!("data=<private configuration> model={model} variant={variant}");
    let mut config = object(data);
    let (base, inline) = selection(model);
    if !base.is_empty() {
        let spec = Value::String(operand(base, override_name(variant).or(inline)));
        set_role_models(&mut config, spec);
        if matches!(base.split_once('/'), Some((provider, _)) if !provider.is_empty() && provider != PAID)
        {
            let slot = config.entry("disabled_providers").or_insert(Value::Null);
            let mut disabled = match slot.take() {
                Value::Array(values) => values,
                _ => Vec::new(),
            };
            if !disabled.iter().any(|entry| entry == PAID) {
                disabled.push(json!(PAID));
            }
            *slot = Value::Array(disabled);
        }
    }
    eprintln!("result=<private configuration>");
    Value::Object(config)
}

/// Update saved variants and put the selected model first without duplicates.
/// Parameters: data - decoded state; model - selected model; variant - explicit override only.
/// Returns: updated state or null when no model was selected.
fn state(data: Value, model: &str, variant: &str) -> Value {
    eprintln!("data=<private state> model={model} variant={variant}");
    let (base, _) = selection(model);
    if base.is_empty() {
        eprintln!("null");
        return Value::Null;
    }
    let mut data = object(data);
    let slot = data.entry("variant").or_insert(Value::Null);
    let mut variants = object(slot.take());
    if let Some(name) = override_name(variant) {
        variants.insert(base.into(), json!(name));
    } else {
        variants.shift_remove(base);
    }
    *slot = Value::Object(variants);
    if let Some((provider, name)) = base.split_once('/') {
        let recent = data.entry("recent").or_insert(Value::Null);
        let mut models = vec![json!({"providerID":provider,"modelID":name})];
        if let Value::Array(previous) = recent.take() {
            models.extend(
                previous
                    .into_iter()
                    .filter(|item| item["providerID"] != provider || item["modelID"] != name),
            );
        }
        *recent = Value::Array(models);
    }
    eprintln!("result=<private state>");
    Value::Object(data)
}

/// Read the top-level model or the current or legacy build role.
/// Parameters: data - decoded OpenCode configuration.
/// Returns: trimmed model or an empty string.
fn config_model(data: &Value) -> &str {
    eprintln!("data=<private configuration>");
    let roles = if data["agents"].is_object() {
        &data["agents"]
    } else {
        &data["agent"]
    };
    let result = data["model"]
        .as_str()
        .map(strip)
        .filter(|s| !s.is_empty())
        .or_else(|| roles["build"]["model"].as_str().map(strip))
        .unwrap_or("");
    eprintln!("{result}");
    result
}

/// Locate the first model option, supporting separate and attached operands.
/// Parameters: command - runtime argument vector.
/// Returns: the model identifier or an empty string.
fn command_model(command: &[String]) -> &str {
    eprintln!("command=<private command>");
    let result = command
        .iter()
        .enumerate()
        .find_map(|(index, token)| match token.as_str() {
            "--model" | "-m" => command.get(index + 1).map(String::as_str),
            other => other.strip_prefix("--model="),
        })
        .map(strip)
        .unwrap_or("");
    eprintln!("{result}");
    result
}

/// Append continuation and prompt arguments to the configured executable.
/// Parameters: command - configured prefix; prompt - image-aware task text; resume - continue a session.
/// Returns: the OpenCode command vector.
fn launch(mut command: Vec<String>, prompt: String, resume: bool) -> Vec<String> {
    eprintln!("command=<private command> prompt=<private> resume={resume}");
    if resume {
        command.push("--continue".into());
    }
    if !strip(&prompt).is_empty() {
        command.extend(["--prompt".into(), prompt]);
    }
    eprintln!("result=<private command>");
    command
}

/// Route decoded requests from the tracker.
/// Parameters: operation - selected action and typed operands.
/// Returns: native API response with no diagnostic events.
pub(crate) fn answer(operation: Operation) -> Value {
    eprintln!("operation=<private launcher request>");
    let result = match operation {
        Operation::Configure {
            model,
            variant,
            data,
        } => configure(
            data,
            model.as_deref().unwrap_or_default(),
            variant.as_deref().unwrap_or_default(),
        ),
        Operation::State {
            model,
            variant,
            data,
        } => state(
            data,
            model.as_deref().unwrap_or_default(),
            variant.as_deref().unwrap_or_default(),
        ),
        Operation::ConfigModel { data } => json!(config_model(&data)),
        Operation::ModelArg { model, variant } => json!(operand(
            strip(model.as_deref().unwrap_or_default()),
            override_name(variant.as_deref().unwrap_or_default())
        )),
        Operation::CommandModel { command } => json!(command_model(&command)),
        Operation::Launch {
            command,
            prompt,
            resume,
        } => json!(launch(command, prompt, resume)),
    };
    eprintln!("result=<private launcher response>");
    json!({"result":result,"events":[]})
}
