//! Static tracker commands. Python binds live handlers and runtime defaults.
pub(crate) mod flags;
mod launch;
mod nested;
use serde_json::{json, Value};

/// Describe lifecycle commands in dispatcher order.
/// Parameters: none.
/// Returns: command definitions keyed by CLI name.
fn lifecycle() -> Value {
    eprintln!("parameters=none");
    let commands = json!({
        "start": {"parser": {}, "handler": {"callback": "cmd_start"}, "arguments": [
            {"names": ["--token"], "required": true},
            {"names": ["--label"], "required": true},
            {"names": ["--kind"], "required": true},
            {"names": ["--pid"], "type": "int", "required": true},
            {"names": ["--cwd"], "default": ""},
            {"names": ["--command"], "default": ""},
            {"names": ["--voice"], "default": ""},
            {"names": ["--codex-home"], "default": "@codex_home"},
            {"names": ["--lmstudio-model"], "default": ""},
            {"names": ["--model-name"], "default": ""},
            {"names": ["--project-path"], "default": ""},
            {"names": ["--project-name"], "default": ""},
            {"names": ["--completion-message"], "default": ""},
            {"names": ["--feature-key"], "default": ""},
            {"names": ["--instance-number"], "default": ""},
            {"names": ["--codex-instance"], "default": ""},
            {"names": ["--agent-display"], "default": ""},
            {"names": ["--queue-id"], "default": ""},
            {"names": ["--followup-chain"], "default": ""},
            {"names": ["--kitty-window-id"], "default": ""},
            {"names": ["--terminal-device"], "default": ""},
            {"names": ["--quiet"], "action": "store_true"},
        ]},
        "finish": {"parser": {}, "handler": {"callback": "cmd_finish"}, "arguments": [
            {"names": ["--token"], "required": true},
            {"names": ["--status"], "type": "int", "default": 0},
            {"names": ["--quiet"], "action": "store_true"},
        ]},
        "w": {"parser": {"help": "exit 0 when comma-separated CLI window ids are already done"}, "handler": {"callback": "cmd_w"}, "arguments": [
            {"names": ["selector"], "help": "window ids such as 2,4, all, or a workspace range such as WS1-8"},
        ]},
        "request-shutdown": {"parser": {"aliases": ["rs"]}, "handler": {"callback": "cmd_request_shutdown"}, "arguments": [
            {"names": ["-np", "--no-push"], "dest": "no_push", "action": "store_true", "help": "skip private repository backup"},
            {"names": ["-dc", "--dont-close-discord"], "dest": "keep_discord", "action": "store_true", "help": "leave Discord running"},
        ]},
        "model-status": {"parser": {}, "handler": {"native": {"flags": ["json"]}}, "arguments": [
            {"names": ["--json"], "action": "store_true"},
        ]},
    });
    eprintln!("commands=<command metadata>");
    commands
}

/// Describe announcements commands in dispatcher order.
/// Parameters: none.
/// Returns: command definitions keyed by CLI name.
fn announcements() -> Value {
    eprintln!("parameters=none");
    let commands = json!({
        "voice": {"parser": {}, "handler": {"native": {"options": ["text", "voice", "codex_home"], "flags": ["no_play"]}}, "arguments": [
            {"names": ["--text"], "required": true},
            {"names": ["--voice"], "required": true},
            {"names": ["--codex-home"], "required": true},
            {"names": ["--no-play"], "action": "store_true"},
        ]},
        "announce": {"parser": {}, "handler": {"callback": "cmd_announce"}, "arguments": [
            {"names": ["--event"], "required": true, "choices": ["start", "finish"]},
            {"names": ["--voice"], "required": true},
            {"names": ["--codex-home"], "required": true},
            {"names": ["--label"], "default": ""},
            {"names": ["--project-name"], "default": ""},
            {"names": ["--project-path"], "default": ""},
            {"names": ["--task-description"], "default": ""},
            {"names": ["--completion-message"], "default": ""},
            {"names": ["--model-name"], "default": ""},
            {"names": ["--feature-key"], "default": ""},
        ]},
        "clarify": {"parser": {}, "handler": {"native": {"options": ["voice", "codex_home", "project_name", "project_path"]}}, "arguments": [
            {"names": ["--voice"], "required": true},
            {"names": ["--codex-home"], "required": true},
            {"names": ["--project-name"], "default": ""},
            {"names": ["--project-path"], "default": ""},
            {"names": ["--task-description"], "default": ""},
            {"names": ["--question"], "default": ""},
        ]},
        "session-exec": {"parser": {"add_help": false}, "handler": {"callback": "cmd_session_exec"}, "arguments": [
            {"names": ["--kind"], "required": true},
            {"names": ["--project"], "required": true},
            {"names": ["--env-json"], "required": true},
            {"names": ["command"], "nargs": "..."},
        ]},
        "raw-launch": {"parser": {"help": "run a native agent wrapper through ACC tmux session handling"}, "handler": {"callback": "cmd_raw_launch"}, "arguments": [
            {"names": ["--kind"], "required": true, "choices": "agents"},
            {"names": ["command"], "nargs": "..."},
        ]},
        "capture-runtime-session-id": {"parser": {}, "handler": {"callback": "cmd_capture_runtime_session_id"}, "arguments": [
            {"names": ["--kind"], "default": ""},
            {"names": ["--project"], "default": ""},
            {"names": ["--tmux-name"], "default": ""},
            {"names": ["--attempts"], "type": "int", "default": 12},
            {"names": ["--interval"], "type": "float", "default": 5.0},
        ]},
        "reassert-session-title": {"parser": {"help": "re-apply full AI-project-worktree title for one live session"}, "handler": {"callback": "cmd_reassert_session_title"}, "arguments": [
            {"names": ["session_id"]},
        ]},
    });
    eprintln!("commands=<command metadata>");
    commands
}

/// Describe transfer commands in dispatcher order.
/// Parameters: none.
/// Returns: command definitions keyed by CLI name.
fn transfer() -> Value {
    eprintln!("parameters=none");
    let commands = json!({
        "transfer": {"parser": {"help": "continue a task inside an existing git worktree; optional source session transcript + free-text prompt (used by phrase_automation Shift+Enter transfer mode)"}, "handler": {"callback": "cmd_transfer"}, "arguments": [
            {"names": ["--worktree"], "default": "", "help": "absolute path of the existing worktree to launch in; inferred from --source-session when omitted"},
            {"names": ["--source-session"], "default": "", "help": "source ACC registry id or acc-* tmux name selected for transfer"},
            {"names": ["--prompt"], "default": "", "help": "free-text continue instructions (empty → read chat history)"},
            {"names": ["--session-id"], "default": "", "help": "optional source ACC tmux session to capture as transcript"},
            {"names": ["--compact"], "action": "store_true", "help": "compact the captured transcript into instructions before launch"},
            {"names": ["--harness"], "default": "ca", "help": "receiver harness (ca, aa/ag, va, cca, ga, oa, …); default ca"},
            {"names": ["--codex-instance"], "type": "int", "default": 0, "help": "registered CX account id for a Codex receiver"},
            {"names": ["--model"], "default": "", "help": "optional upstream model id or catalog flag"},
            {"names": ["--effort"], "default": "", "help": "optional reasoning effort (-l/-m/-h/-xh/-max or low/medium/…)"},
            {"names": ["--note-id"], "default": "", "help": "phrase_automation in-progress note id for linkage"},
            {"names": ["--notes-file"], "default": "", "help": "phrase_automation notes document path for linkage"},
            {"names": ["--note-text"], "default": "", "help": "original task note text embedded in the composed prompt"},
            {"group": {}, "members": [{"names": ["--dry-run"], "action": "store_true", "help": "print the composed prompt and exit without launching"}, {"names": ["--copy"], "dest": "copy_only", "action": "store_true", "help": "copy the handoff prompt without launching or closing any session"}]},
        ]},
        "transfer-menu": {"parser": {"help": "pick a receiving agent and edit context for one source session"}, "handler": {"callback": "cmd_transfer_menu"}, "arguments": [
            {"names": ["--source-session"], "required": true, "help": "source ACC registry id or acc-* tmux name"},
        ]},
        "transfer-window": {"parser": {"help": "choose a transfer destination in a desktop menu before opening its console"}, "handler": {"callback": "cmd_transfer_window"}, "arguments": [
            {"group": {"required": true}, "members": [{"names": ["--title"], "help": "exact focused Kitty title published by the source ACC session"}, {"names": ["--session-id"], "help": "exact registered ACC session id"}]},
        ]},
        "copy-window": {"parser": {"help": "copy the transfer handoff for the ACC session behind a Kitty title"}, "handler": {"callback": "cmd_copy_window"}, "arguments": [
            {"group": {"required": true}, "members": [{"names": ["--title"], "help": "exact focused Kitty title published by the source ACC session"}, {"names": ["--session-id"], "help": "exact registered ACC session id"}]},
        ]},
        "prompt-history": {"parser": {"help": "show this ACC session's conversation in a popup"}, "handler": {"callback": "cmd_prompt_history"}, "arguments": [
            {"group": {}, "members": [{"names": ["--session-id"], "default": ""}, {"names": ["--title"], "default": ""}]},
            {"names": ["--json"], "action": "store_true", "help": "print the exact session title, prompts, and conversation turns as JSON"},
        ]},
    });
    eprintln!("commands=<command metadata>");
    commands
}

/// Describe reference commands in dispatcher order.
/// Parameters: none.
/// Returns: command definitions keyed by CLI name.
fn reference() -> Value {
    eprintln!("parameters=none");
    let commands = json!({
        "codex-select": {"parser": {"add_help": false}, "handler": {"callback": "cmd_select_codex_instance"}, "arguments": [
            {"names": ["instance_id"]},
            {"names": ["extra"], "nargs": "..."},
        ]},
        "clra": {"parser": {"add_help": false}, "handler": {"callback": "cmd_resume_cline_all"}, "arguments": [
            {"names": ["--help"], "action": "help"},
            {"names": ["prompt"], "nargs": "..."},
        ]},
        "ccra": {"parser": {"add_help": false}, "handler": {"callback": "cmd_resume_claude_all"}, "arguments": [
            {"names": ["--help"], "action": "help"},
            {"names": ["prompt"], "nargs": "..."},
        ]},
        "help": {"parser": {"help": "print the full parameter, model, and runtime reference"}, "handler": {"callback": "cmd_help"}, "arguments": [
            {"names": ["topic"], "nargs": "?", "help": "narrow to one command (cca), runtime (grok), 'models', or 'env'"},
        ]},
        "kitty-guide": {"parser": {"help": "print a compact models, reasoning-efforts, and options tooltip for a Kitty launcher prompt"}, "handler": {"callback": "cmd_kitty_guide"}, "arguments": [
            {"names": ["--pid"], "type": "int", "default": null, "help": "Kitty process id whose active window screen is inspected"},
            {"names": ["--text"], "default": null, "help": "terminal screen text to inspect directly instead of querying Kitty"},
            {"names": ["--command"], "dest": "command_name", "default": "", "help": "explicit ACC launcher command (for example cx1, ca, va2, cca)"},
        ]},
        "sg": {"parser": {"help": "search the web for a repository supergoal"}, "handler": {"callback": "cmd_supergoal_search"}, "arguments": [
            {"names": ["repo"], "nargs": "?"},
        ]},
    });
    eprintln!("commands=<command metadata>");
    commands
}

/// Describe turns commands in dispatcher order.
/// Parameters: none.
/// Returns: command definitions keyed by CLI name.
fn turns() -> Value {
    eprintln!("parameters=none");
    let commands = json!({
        "process-pending-qwen-interrupts": {"parser": {}, "handler": {"callback": "cmd_process_pending_qwen_interrupts"}, "arguments": [
            {"names": ["--delay"], "type": "float", "default": 0.0},
        ]},
        "turn-start": {"parser": {}, "handler": {"callback": "cmd_turn_start"}, "arguments": [
            {"names": ["--token"], "default": ""},
            {"names": ["--turn-id"], "default": ""},
            {"names": ["--prompt"], "default": ""},
        ]},
        "vibe-resumed-turn": {"parser": {}, "handler": {"callback": "cmd_vibe_resumed_turn"}, "arguments": [
            {"names": ["--session"], "required": true},
            {"names": ["--transcript"], "required": true},
        ]},
        "turn-input": {"parser": {}, "handler": {"callback": "cmd_turn_input"}, "arguments": [
            {"names": ["event"], "choices": ["waiting", "answered"], "tuple_choices": true},
            {"names": ["--token"], "required": true, "help": "tracked OpenCode run token"},
            {"names": ["--turn-id"], "required": true, "help": "current native turn ID"},
            {"names": ["--request-id"], "required": true, "help": "native input request ID"},
        ]},
        "turn-complete": {"parser": {}, "handler": {"callback": "cmd_turn_complete"}, "arguments": [
            {"names": ["--queue-id"], "default": ""},
            {"names": ["--token"], "default": ""},
            {"names": ["--turn-id"], "default": ""},
            {"names": ["--status"], "type": "int", "default": 0},
        ]},
        "set-child-pid": {"parser": {}, "handler": {"native": {"options": ["token", "pid"]}}, "arguments": [
            {"names": ["--token"], "required": true},
            {"names": ["--pid"], "type": "int", "required": true},
        ]},
        "latest-session-id": {"parser": {}, "handler": {"native": {"options": ["kind", "cwd", "codex_home"]}}, "arguments": [
            {"names": ["--kind"], "choices": ["codex", "qwen", "api", "openrouter", "nvidia"], "default": "qwen"},
            {"names": ["--cwd"], "default": ""},
            {"names": ["--codex-home"], "default": ""},
        ]},
    });
    eprintln!("commands=<command metadata>");
    commands
}

/// Combine the tracker command families for the argparse adapter.
/// Parameters: none.
/// Returns: native API reply containing the command registry.
pub(crate) fn registry() -> Value {
    eprintln!("parameters=none");
    let mut root: Value = serde_json::from_str(include_str!("tracker_commands/root.json"))
        .expect("dispatcher command descriptions");
    let mut commands = root["commands"].take().as_object().expect("root commands").clone();
    for family in [
        lifecycle(),
        announcements(),
        transfer(),
        reference(),
        turns(),
        launch::launchers(),
        nested::groups(),
    ] {
        if let Value::Object(entries) = family {
            commands.extend(entries);
        }
    }
    // Keep the project owner's shared parser group in its original help position.
    commands.insert("@projects".into(), json!({"external": "projects"}));
    let mut ordered = serde_json::Map::new();
    for entry in root["order"].as_array().expect("command order") {
        let name = entry.as_str().expect("command name");
        let spec = commands.remove(name).expect("one definition per command");
        ordered.insert(name.to_owned(), spec);
    }
    assert!(commands.is_empty(), "unregistered dispatcher command");
    let reply = json!({"result": ordered, "events": []});
    eprintln!("reply=<command metadata>");
    reply
}
