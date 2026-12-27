//! Plan terminal startup and decide which saved sessions can be restored.
use crate::pytext::strip;
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::BTreeSet;

#[derive(Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Operation {
    Context(super::session_context::Request),
    Shell(super::shell::Request),
    RestoreRuntime(super::restore_runtime::Task),
    TransferUi(super::transfer_ui::Request),
    TransferPlan(super::transfer_plan::Request),
    Handoff(super::handoff::Request),
    Command(super::commands::Command),
    Aliases {
        keys: Vec<(String, bool, bool)>,
    },
    Boot {
        selection: String,
        kinds: BTreeSet<String>,
        truthy: BTreeSet<String>,
    },
    Selector {
        kind: String,
        command: Vec<String>,
        images: String,
    },
    Restore {
        rows: Vec<(Option<String>, String)>,
        kinds: Option<BTreeSet<String>>,
    },
    Desktop(super::pane::Desktop),
    Composer(super::composer::Snapshot),
    InstallGuard {
        python: String,
        helper: String,
    },
    PublishedTurn {
        root: std::path::PathBuf,
        session: String,
    },
    Interrupt {
        pane: String,
        pid: i64,
        session: String,
        root: std::path::PathBuf,
        now: u64,
    },
    Monitor {
        preferred: Option<i64>,
        primary: Option<i64>,
        connected: Vec<i64>,
    },
    Terminals(Terminals),
    Login(super::boot::Login),
    Continue(super::boot::Evidence),
    Identity(super::recovery::Identity),
    Prepare(super::recovery::Prepare),
}

#[derive(Deserialize)]
pub struct Terminals {
    script: String,
    title: String,
    wm_class: String,
    hidden: String,
    close: bool,
    kitty: bool,
    gnome: bool,
    konsole: bool,
    xterm: bool,
}

/// Parse the comma-separated login selection with Python whitespace rules.
/// Parameters: selection - saved setting; truthy - toggles selecting every provider.
/// Returns: None for every kind, otherwise the selected names.
fn parse_selection(selection: &str, truthy: BTreeSet<String>) -> Option<BTreeSet<String>> {
    eprintln!("selection=<redacted> truthy={truthy:?}");
    let raw = strip(selection).to_lowercase();
    let result =
        (!truthy.contains(&raw)).then(|| raw.split(',').map(|s| strip(s).to_owned()).collect());
    eprintln!("result=<redacted selection>");
    result
}

/// Reject a login selection containing any unsupported provider.
/// Parameters: selected - parsed provider set or all; kinds - registered providers.
/// Returns: allowed providers or the empty set on rejection.
fn eligible(selected: Option<BTreeSet<String>>, kinds: BTreeSet<String>) -> BTreeSet<String> {
    eprintln!("selected=<redacted> kinds={kinds:?}");
    let result = match selected {
        None => kinds,
        Some(names) if names.is_subset(&kinds) => names,
        _ => BTreeSet::new(),
    };
    eprintln!("{result:?}");
    result
}

/// Select nonempty bookmarks before checking their live tmux state.
/// Parameters: rows - provider and bookmark ID; kinds - selected providers or all.
/// Returns: eligible indices in registry order.
fn restore(rows: Vec<(Option<String>, String)>, kinds: Option<BTreeSet<String>>) -> Vec<usize> {
    eprintln!("rows=<redacted> kinds={kinds:?}");
    let result = rows
        .into_iter()
        .enumerate()
        .filter_map(|(i, (kind, id))| {
            let selected = kinds
                .as_ref()
                .is_none_or(|names| kind.is_some_and(|k| names.contains(&k)));
            (selected && !id.is_empty()).then_some(i)
        })
        .collect();
    eprintln!("{result:?}");
    result
}

/// Build terminal command vectors in preferred launch order.
/// Parameters: options - shell script, display metadata and available emulators.
/// Returns: launch candidates, restricted to Kitty for hidden startup.
fn terminals(options: Terminals) -> Vec<Vec<String>> {
    eprintln!("options=<redacted launch>");
    let Terminals {
        script,
        title,
        wm_class: class,
        hidden,
        close,
        kitty,
        gnome,
        konsole,
        xterm,
    } = options;
    let mut result = Vec::new();
    if kitty {
        let quoted_title = super::pane::quote(&title);
        let mut args = vec!["kitty".to_owned()];
        if !class.is_empty() {
            args.extend(["--class".into(), class]);
        }
        if !hidden.is_empty() {
            args.extend([
                "--start-as=minimized".into(),
                "--name".into(),
                format!("acc-hidden-startup:{hidden}"),
            ]);
        }
        if close {
            args.extend(["--override".into(), "close_on_child_death=yes".into()]);
        }
        // An OSC title allows later renames, unlike Kitty's fixed --title option.
        args.extend([
            "bash".into(),
            "-lc".into(),
            format!(r"printf '\033]2;%s\007' {quoted_title}; {script}"),
        ]);
        result.push(args);
    }
    if hidden.is_empty() {
        if gnome {
            result.push(vec![
                "gnome-terminal".into(),
                format!("--title={title}"),
                "--".into(),
                "bash".into(),
                "-lc".into(),
                script.clone(),
            ]);
        }
        if konsole {
            result.push(vec![
                "konsole".into(),
                "-p".into(),
                format!("tabtitle={title}"),
                "-e".into(),
                "bash".into(),
                "-lc".into(),
                script.clone(),
            ]);
        }
        if xterm {
            result.push(vec![
                "xterm".into(),
                "-title".into(),
                title,
                "-e".into(),
                "bash".into(),
                "-lc".into(),
                script,
            ]);
        }
    }
    eprintln!("result=<redacted commands>");
    result
}

/// Dispatch a typed session lifecycle request.
/// Parameters: operation - decoded session operation.
/// Returns: native JSON reply with no events.
pub fn answer(operation: Operation) -> Value {
    eprintln!("operation=<redacted>");
    let result = match operation {
        Operation::Context(request) => super::session_context::answer(request),
        Operation::Shell(request) => super::shell::answer(request),
        Operation::RestoreRuntime(task) => super::restore_runtime::plan(task),
        Operation::TransferUi(request) => super::transfer_ui::answer(request),
        Operation::TransferPlan(request) => super::transfer_plan::answer(request),
        Operation::Handoff(request) => super::handoff::answer(request),
        Operation::Command(command) => super::commands::run(command),
        Operation::Aliases { keys } => json!(super::rows::aliases(keys)),
        Operation::Boot {
            selection,
            kinds,
            truthy,
        } => json!(eligible(parse_selection(&selection, truthy), kinds)),
        Operation::Selector {
            kind,
            command,
            images,
        } => json!(super::recovery::selector(&kind, command, &images)),
        Operation::Restore { rows, kinds } => json!(restore(rows, kinds)),
        Operation::Desktop(settings) => super::pane::desktop(settings),
        Operation::Composer(snapshot) => super::composer::plan(snapshot),
        Operation::InstallGuard { python, helper } => {
            json!(super::interrupt::install(&python, &helper))
        }
        Operation::PublishedTurn { root, session } => {
            json!(super::interrupt::published(&root, &session))
        }
        Operation::Interrupt {
            pane,
            pid,
            session,
            root,
            now,
        } => json!(super::interrupt::allowed(&pane, pid, &session, &root, now)),
        Operation::Monitor {
            preferred,
            primary,
            connected,
        } => json!(super::pane::monitor(preferred, primary, connected)),
        Operation::Terminals(options) => json!(terminals(options)),
        Operation::Login(request) => super::boot::begin(request),
        Operation::Continue(evidence) => super::boot::decide(evidence),
        Operation::Identity(request) => super::recovery::identity(request),
        Operation::Prepare(request) => super::recovery::prepare(request),
    };
    eprintln!("result=<redacted session response>");
    json!({"result":result,"events":[]})
}
