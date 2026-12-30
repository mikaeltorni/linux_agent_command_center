//! Find Codex-style agents that were started outside ACC.

pub mod snapshot;
use crate::monitor_trace as eprintln;
use super::speech::variable;
use super::{pid, rows, text, Object, Tracker};
use crate::state::home_dir;
use serde_json::{json, Value};
use std::collections::{BTreeMap, HashMap, HashSet};
use std::fs;
use std::path::Path;

/// Programs whose command line mentions an agent but which are not agents.
const IGNORED: [&str; 5] = ["codex-agent-tracker", "/notify_agent.py", "kokoro-tts", "app-server --analytics-default-enabled", "/.cursor/extensions/"];

/// Add agents that no other row tracks.
/// Parameters: tracker - files and log; state - agent table.
/// Returns: labels of the added agents.
pub fn discover(tracker: &Tracker, state: &mut Object) -> Vec<String> {
    eprintln!("tracker=<redacted> state=<redacted>");
    let commands = own_commands();
    let found: BTreeMap<i32, Object> = commands.iter().filter_map(|(id, words)| Some((*id, classify(*id, words)?))).collect();
    let tracked: HashSet<i32> = rows(state, "agents").map(|(_, agent)| pid(agent, "pid")).collect();
    let nested = |id: i32| ancestors(id, &commands).any(|parent| found.contains_key(&parent));
    let new: Vec<(&i32, &Object)> = found.iter().filter(|(id, _)| !tracked.contains(id) && !nested(**id)).collect();
    let Some(agents) = state.get_mut("agents").and_then(Value::as_object_mut) else { eprintln!("result=false"); return Vec::new() };
    for (id, agent) in &new {
        let token = format!("scan-{id}-{}", parent_and_start(**id).1);
        let mut agent = (*agent).clone();
        agent.insert("token".into(), token.as_str().into());
        agents.insert(token, Value::Object(agent));
    }
    let added: Vec<String> = new.iter().map(|(_, agent)| text(agent, "label").to_string()).collect();
    if !added.is_empty() {
        tracker.log.add(&format!("discovered: {}", added.join(", ")));
    }
    eprintln!("result={}", !added.is_empty());
    added
}

/// List the processes of this user.
/// Parameters: none.
/// Returns: the command line of each process that has one.
pub fn own_commands() -> HashMap<i32, Vec<String>> {
    // SAFETY: getuid cannot fail.
    let user = unsafe { libc::getuid() }.to_string();
    let ids = fs::read_dir("/proc").into_iter().flatten().flatten().filter_map(|entry| entry.file_name().to_str()?.parse::<i32>().ok());
    ids.filter_map(|id| {
        let raw = fs::read(format!("/proc/{id}/cmdline")).ok()?;
        let words: Vec<String> = raw.split(|byte| *byte == 0).filter(|word| !word.is_empty()).map(|word| String::from_utf8_lossy(word).into_owned()).collect();
        let status = fs::read(format!("/proc/{id}/status")).ok().filter(|_| !words.is_empty())?;
        let status = String::from_utf8_lossy(&status);
        let owner = status.lines().find_map(|line| line.strip_prefix("Uid:"))?.split_whitespace().next()?;
        (owner == user).then_some((id, words))
    })
    .collect()
}

/// Read the parent of a process and the time it started.
/// Parameters: id - process identifier.
/// Returns: the parent identifier and the start in clock ticks, zeros for a process that is gone.
pub fn parent_and_start(id: i32) -> (i32, u64) {
    let raw = fs::read(format!("/proc/{id}/stat")).unwrap_or_default();
    let line = String::from_utf8_lossy(&raw);
    let fields: Vec<&str> = line.rsplit_once(") ").map(|(_, rest)| rest.split_whitespace().collect()).unwrap_or_default();
    let field = |index: usize| fields.get(index).and_then(|text| text.parse::<u64>().ok()).unwrap_or(0);
    (field(1) as i32, field(19))
}

/// Walk up from a process through the processes of this user.
/// Parameters: id - process identifier; commands - processes of this user.
/// Returns: the parents, nearest first.
fn ancestors<'a>(id: i32, commands: &'a HashMap<i32, Vec<String>>) -> impl Iterator<Item = i32> + 'a {
    let mut seen = HashSet::new();
    std::iter::successors(Some(id), move |child| {
        let parent = parent_and_start(*child).0;
        (parent > 0 && commands.contains_key(&parent) && seen.insert(parent)).then_some(parent)
    })
    .skip(1)
}

#[derive(serde::Serialize, serde::Deserialize)]
pub struct Candidate {
    api: bool,
    qwen: bool,
    profile: bool,
    wrapper: Option<String>,
}

/// Identify launcher evidence before opening the potentially private process environment.
/// Parameters: words - process arguments; home - account directory; wrapper_dir - caller's wrapper prefix.
/// Returns: launch evidence for recognized commands.
pub fn candidate(words: &[String], home: &Path, wrapper_dir: &str) -> Option<Candidate> {
    eprintln!("words=<redacted command> home={home:?} wrapper_dir={wrapper_dir}");
    let joined = words.join(" ");
    if IGNORED.iter().any(|fragment| joined.contains(fragment)) {
        eprintln!("result=None");
        return None;
    }
    let program = words.first()?.as_str();
    let inside = |path: &str| home.join(path).to_string_lossy().into_owned();
    let shell = matches!(program, "bash" | "sh") || program.ends_with("/bash") || program.ends_with("/sh");
    let commands = inside(wrapper_dir);
    let wrapper = words[1..].iter().take(if shell { 2 } else { 0 }).filter(|word| word.starts_with(&commands)).find_map(|word| {
        let name = Path::new(word).file_name()?.to_str()?;
        ["codex", "qwen", "api"].iter().any(|kind| name.starts_with(kind)).then_some(name)
    });
    let runs = |folder: &str| {
        let script = inside(&format!(".local/{folder}/bin/codex"));
        let vendor = format!("/.local/{folder}/lib/node_modules/@openai/codex/");
        (program == "node" && words[1..].contains(&script)) || (program.contains(&vendor) && program.ends_with("/codex"))
    };
    let forks = [".local/share/linux_codex_claude_code_setup/npm/bin/codex", ".local/codex-openrouter/bin/codex", ".local/codex-nvidia/bin/codex"];
    let (api, qwen) = (runs("codex-api"), runs("codex-qwen") || program == inside(".local/codex-qwen/bin/codex"));
    if !(wrapper.is_some() || api || qwen || runs("node") || forks.iter().any(|path| program == inside(path))) {
        eprintln!("result=None");
        return None;
    }
    let result = Candidate {
        api, qwen, wrapper: wrapper.map(str::to_owned), profile: joined.contains("--profile qwen")
    };
    eprintln!("result=<launcher evidence>");
    Some(result)
}

impl Candidate {
    /// Apply profile and environment precedence to an identified launcher.
    /// Parameters: self - launch evidence; codex_home - configured runtime home; digits - extra wrapper digits accepted by the host.
    /// Returns: runtime key and optional wrapper label.
    pub fn identity(&self, codex_home: &str, digits: &str) -> (&'static str, Option<String>) {
        eprintln!("self=<launcher evidence> codex_home={codex_home} digits={digits}");
        let starts = |kind: &str| self.wrapper.as_deref().is_some_and(|name| name.starts_with(kind));
        let kind = if self.api || starts("api") || codex_home.ends_with(".codex-api") {
            "api"
        } else if self.qwen || starts("qwen") || codex_home.ends_with(".codex-qwen") || self.profile {
            "qwen"
        } else {
            "codex"
        };
        let label = self.wrapper.as_deref().map(|name| wrapper_label(name, digits));
        eprintln!("result=({kind}, {label:?})");
        (kind, label)
    }
}

/// Recognize an agent by its command line.
/// Parameters: id - process identifier; words - its command line.
/// Returns: the row for the agent table, or None for other programs.
fn classify(id: i32, words: &[String]) -> Option<Object> {
    eprintln!("id={id} words=<redacted command>");
    let home = home_dir();
    let launch = candidate(words, &home, ".local/bin/")?;
    let joined = words.join(" ");
    let inside = |path: &str| home.join(path).to_string_lossy().into_owned();
    let env = environment(id);
    let value = |key: &str| env.get(key).map_or("", String::as_str);
    let (kind, wrapper) = launch.identity(value("CODEX_HOME"), "");
    let display = match kind {
        "api" => "API",
        "qwen" => "Local",
        _ => "Codex Agent",
    };
    let label = match (value("ACC_LABEL"), wrapper) {
        ("", Some(label)) => label,
        ("", None) => display.into(),
        (label, _) => label.into(),
    };
    let codex_home = match (value("CODEX_HOME"), kind) {
        ("", "codex") => inside(".codex"),
        ("", kind) => inside(&format!(".codex-{kind}")),
        (path, _) => path.into(),
    };
    let folder = fs::read_link(format!("/proc/{id}/cwd")).map_or_else(|_| value("PWD").to_string(), |path| path.to_string_lossy().into_owned());
    let agent = json!({
        "pid": id,
        "started_at": super::now(),
        "label": label,
        "kind": kind,
        "cwd": folder,
        "command": joined,
        "voice": voice(kind, &env),
        "codex_home": codex_home,
        "lmstudio_model": value("ACC_LMSTUDIO_MODEL"),
        "model_name": value("ACC_MODEL_NAME"),
        "project_path": value("ACC_PROJECT_PATH"),
        "project_name": value("ACC_AGENT_PROJECT_NAME"),
        "instance_number": value("ACC_INSTANCE"),
        "agent_display": env.get("ACC_DISPLAY").map_or(display, String::as_str),
        "feature_key": value("ACC_FEATURE_KEY"),
        "discovered": true,
    });
    eprintln!("result=<redacted agent>");
    agent.as_object().cloned()
}

/// Name an agent after its numbered wrapper.
/// Parameters: name - wrapper file name; digits - additional accepted digit characters.
/// Returns: a label such as `Local 2`.
fn wrapper_label(name: &str, digits: &str) -> String {
    eprintln!("name={name} digits={digits}");
    for (prefix, label) in [("codex", "Codex"), ("qwen", "Local"), ("api", "API")] {
        if let Some(number) = name.strip_prefix(prefix).filter(|rest| !rest.is_empty() && rest.chars().all(|ch| ch.is_ascii_digit() || digits.contains(ch))) {
            let result = format!("{label} {number}");
            eprintln!("result={result}");
            return result;
        }
    }
    let result = match name {
        "qwen" => "Local",
        "api" => "API",
        _ => "Codex",
    }
    .into();
    eprintln!("result={result}");
    result
}

/// Read the environment of a process, adding the current names of renamed ACC variables.
/// Parameters: id - process identifier.
/// Returns: the variables, empty for a process that cannot be read.
pub fn environment(id: i32) -> HashMap<String, String> {
    let raw = fs::read(format!("/proc/{id}/environ")).unwrap_or_default();
    let pairs: Vec<(String, String)> = raw
        .split(|byte| *byte == 0)
        .filter_map(|part| String::from_utf8_lossy(part).split_once('=').map(|(key, value)| (key.to_string(), value.to_string())))
        .collect();
    current_names(pairs)
}

/// Add the current names of renamed ACC variables.
/// Parameters: pairs - names and values.
/// Returns: all variables; a value under its current name wins.
pub fn current_names(pairs: Vec<(String, String)>) -> HashMap<String, String> {
    let mut result: HashMap<String, String> = pairs.iter().cloned().collect();
    for (key, value) in &pairs {
        let Some(name) = key.strip_prefix("CODEX_AGENT_").or_else(|| key.strip_prefix("AGENT_COMMAND_CENTER_")) else { continue };
        let target = if key == "CODEX_AGENT_PROJECT_NAME" { "ACC_AGENT_PROJECT_NAME".into() } else { format!("ACC_{name}") };
        let slot = result.entry(target).or_default();
        if slot.is_empty() {
            slot.clone_from(value);
        }
    }
    result
}

/// Choose the voice of an agent.
/// Parameters: kind - agent kind; env - its environment.
/// Returns: the voice from the environment or the saved settings, or the default.
fn voice(kind: &str, env: &HashMap<String, String>) -> String {
    let either = |name: &str| env.get(name).filter(|value| !value.is_empty()).cloned().or_else(|| variable(name));
    let (legacy, default) = if kind == "qwen" { ("QWEN_CODEX_TTS_VOICE", "af_heart") } else { ("CODEX_TTS_VOICE", "af_aoede") };
    either("ATTS_VOICE")
        .or_else(|| either(&format!("ATTS_{}_VOICE", kind.to_uppercase())))
        .or_else(|| saved_voice(kind))
        .or_else(|| env.get("CODEX__TTS_VOICE").filter(|value| !value.is_empty()).cloned())
        .or_else(|| either(legacy))
        .unwrap_or_else(|| default.into())
}

/// Read the voice chosen in the agent-tts settings.
/// Parameters: kind - agent kind.
/// Returns: the voice, or None when it is not set or the file is damaged.
fn saved_voice(kind: &str) -> Option<String> {
    let choices = super::read_or_empty(&home_dir().join(".config/agent-tts/voices.json"));
    let valid = choices.values().all(|value| value.as_str().is_some_and(|name| !crate::pytext::strip(name).is_empty()));
    choices.get(kind).filter(|_| valid)?.as_str().map(str::to_string)
}
