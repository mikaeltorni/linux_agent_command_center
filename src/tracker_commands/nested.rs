use serde_json::{json, Value};

/// Describe session operations in public help order.
/// Parameters: none.
/// Returns: ordered session subcommands and their argument lists.
fn sessions() -> Value {
    eprintln!("parameters=none");
    let children = json!([
        {"name":"rename","help":"replace a session's AI summary","arguments":[
            {"names":["session_id"],"help":"stable ACC session id"},
            {"names":["summary"],"help":"replacement summary; quote multiword text"},
            {"names":["--category"],"default":"","help":"explicit task category (feature, bugfix, docs, query, config, refactor, test, prompt, other, performance); the F2 rename editors map the first nine to Alt+1..Alt+9; without it the AI picks one from the new title and the session's prompt history"}
        ]},
        {"name":"list","help":"list recorded sessions","arguments":[
            {"names":["--plain"],"action":"store_true","help":"machine-readable TSV rows"}
        ]},
        {"name":"worktrees","help":"list linked Git worktrees established by a session","arguments":[
            {"names":["--kind"],"default":"codex","help":"ACC agent kind"},
            {"names":["--runtime-id"],"help":"native runtime session id"},
            {"names":["--project"],"help":"launch repository path"},
            {"names":["--codex-home"],"default":"","help":"Codex home for the session"},
            {"names":["--title"],"default":"","help":"focused Kitty window title; lists only that session's worktrees"},
            {"names":["--all"],"action":"store_true","help":"list linked worktrees for every recorded session"},
            {"names":["--gui"],"action":"store_true","help":"show the list in a zenity overlay"}
        ]},
        {"name":"browse","help":"arrow-key browser; Enter attaches"},
        {"name":"attach","help":"attach to one session by id","arguments":[{"names":["session_id"]}]},
        {"name":"reload","help":"reload one session in its default project checkout","arguments":[{"names":["session_id"]}]},
        {"name":"record-model","help":"persist a Claude/Codex model observed in a live tmux pane","arguments":[
            {"names":["tmux_name"]},{"names":["--model"],"required":true}
        ]},
        {"name":"restore","help":"restore selected detached tmux panes without opening windows"},
        {"name":"prune-greeting","help":"kill and unregister installation_scripts greeting harness rows"},
        {"name":"prune","help":"kill and unregister every wrapped session except the current tmux session"},
        {"name":"close-transfer-source","help":"close the old tmux session authorized for this transfer receiver"}
    ]);
    eprintln!("children=<session command metadata>");
    children
}

/// Build each skill action with an independent selector list.
/// Parameters: none.
/// Returns: ordered programming prompt commands including configuration.
fn prompts() -> Vec<Value> {
    eprintln!("parameters=none");
    let mut children = Vec::new();
    for action in ["enable", "disable", "status", "rebuild"] {
        children.push(json!({
            "name":action,"help":format!("{action} programming prompts for selected harnesses"),
            "callback":"cmd_programming_prompts","defaults":{"action":action},
            "arguments":[
                {"group":{},"members":[
                    {"names":["-v2","--v2"],"dest":"version2","action":"store_true","help":"target all currently discovered V2 skills"},
                    {"names":["-linux","--linux"],"dest":"linux","action":"store_true","help":"target the Linux desktop configuration skill family"},
                    {"names":["-both","--both"],"dest":"both","action":"store_true","help":"target ORIGINAL and all currently discovered V2 skills together"}
                ]},
                {"names":["--skill","--skills"],"dest":"skill_selectors","action":"append","default":[],"metavar":"NAME[,NAME...]","help":"target individual discovered skills (repeatable; use family:name when ambiguous)"},
                {"names":["--check"],"dest":"check","action":"store_true","help":"report whether each --skill is currently applied; prints one machine-readable line per skill and exits 0 in use, 1 idle"},
                {"flags":"prompt_harness"}
            ]
        }));
    }
    children.push(json!({"name":"configure","aliases":["config"],"help":"open the arrow-key menu for both prompt versions",
        "callback":"cmd_programming_prompts_configure","defaults":{"action":"configure"}}));
    eprintln!("children=<prompt command metadata>");
    children
}

/// Keep nested selectors and their required status together.
/// Parameters: none.
/// Returns: registry entries for grouped commands.
pub(super) fn groups() -> Value {
    eprintln!("parameters=none");
    let mut queue = Vec::new();
    for action in ["list", "cancel", "retry", "clear-done"] {
        let mut child = json!({"name":action,"native":{}});
        if matches!(action, "cancel" | "retry") {
            child["arguments"] = json!([{"names":["id"]}]);
            child["native"] = json!({"values":["id"]});
        }
        queue.push(child);
    }
    let commands = json!({
        "sessions":{"parser":{"help":"list and attach wrapped agent tmux sessions"},
            "selector":{"dest":"sessions_command","required":true},"children":sessions()},
        "queue":{"parser":{},"selector":{"dest":"queue_command","required":true},"children":queue},
        "pp":{"parser":{"help":"enable, disable, or report native programming prompts"},
            "selector":{"dest":"pp_action","required":false},"children":prompts(),
            "handler":{"callback":"cmd_programming_prompts"},"defaults":{"action":"status"}}
    });
    eprintln!("commands=<nested command metadata>");
    commands
}
