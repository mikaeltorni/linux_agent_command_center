use serde_json::{json, Value};

/// Build launch, resume and commit options in help display order.
/// Parameters: name - CLI selector; callback - dispatcher function; defaults - additional namespace values.
/// Returns: registration metadata for one launcher.
fn launcher(name: &str, callback: &str, defaults: Value) -> Value {
    eprintln!("name={name} callback={callback} defaults={defaults}");
    let mut args = vec![json!({"names":["--help"],"action":"help"})];
    if matches!(
        name,
        "na" | "cca" | "cla" | "qa" | "ca" | "oa" | "ga" | "oca"
    ) {
        args.push(json!({"flags":"image"}));
    }
    if matches!(name, "qr" | "qra") {
        args.push(json!({"names":["--session-id"],"default":""}));
    }
    let commit = defaults["commit_mode"] == true;
    args.push(json!({"flags":"goal","commit":commit}));
    args.push(json!({"flags":"note"}));
    if matches!(name, "cca" | "ccr" | "ccc") {
        let help = if commit {
            "run the prompt through Claude's bundled /loop skill before applying the commit skill"
        } else {
            "run the prompt through Claude's /loop skill"
        };
        args.push(json!({"names":["-r","--recursive"],"dest":"recursive","action":"store_true","help":help}));
    }
    if name == "clr" {
        args.push(json!({"names":["--id"],"dest":"session_id","default":""}));
    }
    let grok = matches!(name, "ga" | "gr" | "gra" | "gac");
    let opencode = matches!(name, "oca" | "ocr" | "ocac");
    if grok {
        args.push(json!({"flags":"grok_reasoning"}));
    }
    if !grok && !opencode && !matches!(name, "cla" | "clr" | "clac") {
        args.push(json!({"names":["-sg","--supergoal"],"dest":"supergoal_repo","default":""}));
    }
    let model = match name {
        "na" | "cla" | "clr" | "clac" | "oa" | "ca" => Some(""),
        _ if grok || opencode => Some(""),
        "cca" => Some("@claude_model"),
        "ccc" => Some("claude-haiku-4-5-20251001"),
        _ => None,
    };
    if let Some(value) = model {
        args.push(json!({"names":["--model"],"default":value}));
    } else if name == "cac" {
        args.push(json!({"names":["--model"]}));
    }
    if opencode {
        args.push(json!({"flags":"opencode_variant"}));
    }
    let effort = match name {
        "na" | "nr" | "oa" => Some("high"),
        "ca" => Some("@codex_effort"),
        "cca" | "cla" | "clr" | "clac" => Some("medium"),
        "cr" | "ccr" | "cra" | "cac" | "ccc" => Some("low"),
        _ => None,
    };
    if let Some(level) = effort {
        args.push(json!({"flags":"reasoning_effort","default":level,
            "include_persistent":matches!(name,"cr"|"cra"|"cac"|"ca")}));
    }
    args.push(json!({"names":["prompt"],"nargs":"..."}));
    let mut parser = json!({"add_help":false});
    if name == "ca" {
        parser["aliases"] = json!(["cx"]);
    }
    let spec = json!({"parser":parser,"arguments":args,
        "handler":{"callback":callback},"defaults":defaults});
    eprintln!("spec=<command metadata>");
    spec
}

/// Associate launchers with live tracker handlers and mode defaults.
/// Parameters: none.
/// Returns: launch and resume commands keyed by selector.
pub(super) fn launchers() -> Value {
    eprintln!("parameters=none");
    let mut commands = serde_json::Map::new();
    for (name, callback, defaults) in [
        ("ca", "cmd_launch_codex", json!({})),
        ("oa", "cmd_launch_codex", json!({"kind":"openrouter"})),
        ("ga", "cmd_launch_grok", json!({})),
        ("gr", "cmd_resume_grok", json!({})),
        ("gra", "cmd_resume_grok", json!({})),
        ("gac", "cmd_launch_grok", json!({"commit_mode":true})),
        (
            "oca",
            "cmd_launch_opencode",
            json!({"opencode_variant":null}),
        ),
        (
            "ocr",
            "cmd_resume_opencode",
            json!({"opencode_variant":null}),
        ),
        (
            "ocac",
            "cmd_launch_opencode",
            json!({"opencode_variant":null,"commit_mode":true}),
        ),
        ("na", "cmd_launch_codex", json!({"kind":"nvidia"})),
        ("nr", "cmd_resume_codex", json!({"kind":"nvidia"})),
        ("cca", "cmd_launch_claude", json!({})),
        ("cla", "cmd_launch_cline", json!({})),
        ("clr", "cmd_resume_cline", json!({})),
        ("cr", "cmd_resume_codex", json!({})),
        ("ccr", "cmd_resume_claude", json!({})),
        ("cra", "cmd_resume_codex", json!({"resume_all":true})),
        ("qa", "cmd_queue_qwen", json!({})),
        ("qr", "cmd_resume_qwen", json!({})),
        ("qra", "cmd_resume_qwen", json!({"resume_all":true})),
        ("cac", "cmd_launch_codex", json!({"commit_mode":true})),
        ("ccc", "cmd_launch_claude", json!({"commit_mode":true})),
        ("clac", "cmd_launch_cline", json!({"commit_mode":true})),
        (
            "qac",
            "cmd_queue_qwen",
            json!({"commit_mode":true,"reasoning_effort":"low"}),
        ),
    ] {
        commands.insert(name.to_owned(), launcher(name, callback, defaults));
    }
    for (name, kind, resume) in [
        ("ora", "openrouter", true),
        ("nra", "nvidia", true),
        ("oac", "openrouter", false),
        ("nac", "nvidia", false),
    ] {
        let callback = if resume {
            "cmd_resume_codex"
        } else {
            "cmd_launch_codex"
        };
        let defaults = json!({"kind":kind,"resume_all":resume,"commit_mode":!resume});
        commands.insert(name.to_owned(), launcher(name, callback, defaults));
    }
    eprintln!("commands=<command metadata>");
    Value::Object(commands)
}
