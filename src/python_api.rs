//! Lets the remaining Python programs call this library inside their process.
//!
//! A request and its reply are JSON texts. Reply: `{"result": ..., "events": [[LEVEL, MESSAGE], ...]}`,
//! or `{"error": TEXT}`. One resolver lives as long as the process.

use crate::codex_accounts;
use crate::goal_clock;
use crate::lifecycle;
use crate::opencode_session;
use crate::opencode_theme;
use crate::pane;
use crate::afk::{activity_socket, card_geometry, card_helpers, daily, daily_geometry, dashboard, media, presence, presentation, review, snapshot, snapshot_readers, spotify, workflow_format};
use crate::sessions;
use crate::cli_windows::{self, done, ids};
use crate::logo;
use crate::outline::sync::{self, Outlines};
use crate::placement::{desktop, primary, registry, resolve};
use crate::tracker::nested::is_nested_hook;
use crate::note_link;
use crate::project;
use crate::recovery;
use crate::session_goal;
use crate::skills::{self, session::Entry};
use crate::prompt_history;
use crate::run_record;
use crate::runtime_history;
use crate::window_select::index::state_dir as state_folder;
use crate::window_icons;
use crate::{task_category, task_time};
use crate::window_select::grid::{assign_monitors, numbers, Area, Tile};
use crate::window_snapshot::{Reader, WindowState};
use crate::workflow;
use crate::worktree::{self, Resolver, Session};
use serde::{Deserialize, Serialize};
use serde_json::{json, Number, Value};
use std::collections::BTreeMap;
use std::ffi::{CStr, CString, c_char};
use std::fmt::Display;
use std::io;
use std::panic::{AssertUnwindSafe, catch_unwind};
use std::path::PathBuf;
use std::sync::{LazyLock, Mutex, PoisonError};
use std::time::Duration;

/// X11 connection kept between polls; opened by the first request.
static WINDOWS: Mutex<Option<Reader>> = Mutex::new(None);
/// Outlines of this process, started by the first request.
static OUTLINES: LazyLock<Mutex<Outlines>> = LazyLock::new(Mutex::default);
static RESOLVER: LazyLock<Mutex<Resolver>> = LazyLock::new(Mutex::default);

/// One request from Python.
#[derive(Deserialize)]
#[serde(tag = "op", rename_all = "snake_case")]
enum Request {
    TrackerCommands,
    ScanSnapshot(crate::tracker::scan::snapshot::Query),
    TrackerFlags(crate::tracker_commands::flags::Group),
    ScanCandidate { words: Vec<String>, home: std::path::PathBuf },
    ScanIdentity { launch: crate::tracker::scan::Candidate, codex_home: String, digits: String },
    TrackerHelp(crate::tracker_help::Operation),
    OpencodeLaunch(crate::opencode_launch::Operation),
    ProviderLaunch(crate::provider_launch::Operation),
    WindowStates { windows: Vec<u32> },
    WindowIcons(window_icons::api::Operation),
    ActivityAge(crate::outline::activity::Operation),
    ModelCatalog(crate::model_catalog::Query),
    AfkReview(review::Operation),
    AfkActivitySocket(activity_socket::Operation),
    AfkMedia(media::Operation),
    AfkSpotify(spotify::Operation),
    AfkCardGeometry(card_geometry::Operation),
    AfkSnapshot(snapshot::Operation),
    AfkSnapshotReaders(snapshot_readers::Operation),
    AfkPresentation(presentation::Operation),
    AfkWorkflowFormat(workflow_format::Operation),
    AfkCardHelpers(card_helpers::Operation),
    AfkDailyGeometry(daily_geometry::Operation),
    LatestWorktree(Session),
    LinkedWorktrees(Session),
    SessionFiles(Session),
    SkillReads { root: PathBuf, sessions: Vec<Entry> },
    AntigravityEdits(Session),
    VibeRecords { files: Vec<PathBuf>, tail_only: bool },
    WorktreeRoot { path: String },
    SessionGoal(session_goal::Query),
    GoalClock(goal_clock::Query),
    Sessions(sessions::Operation),
    SessionRestore(sessions::restore::Operation),
    SessionLaunch(sessions::launch::Operation),
    SessionLifecycle(sessions::lifecycle::Operation),
    SessionTitle(sessions::titles::Operation),
    Project(project::Query),
    ProjectRegistry(registry::Operation),
    Recovery(recovery::Query),
    NoteLink(note_link::Operation),
    CodexAccounts(codex_accounts::Operation),
    CodexFailover(crate::codex_failover::Query),
    StalePane(crate::stale_pane::Query),
    CodexTurns { files: Vec<PathBuf>, metadata: bool, agent: bool },
    HarnessTurns { kind: String, files: Vec<PathBuf>, launch: String, agent: bool },
    PromptRecords(prompt_history::records::Query),
    PromptText { content: Value, unicode_version: crate::pytext::UnicodeVersion },
    ClaudePrompt { record: Value },
    OpencodeTurns { path: PathBuf, session: String },
    OpencodeTurn { path: PathBuf, session: String, now_ms: i64 },
    OpencodeGoal { path: PathBuf, session: String },
    OpencodeFreeLimit { path: PathBuf, session: String },
    OpencodeFind(opencode_session::Search),
    CleanPrompt { text: String, kind: String, images: usize },
    CompactImages { text: String, tags: bool },
    PreviewPrompt { text: String, limit: usize },
    PromptIdentity { text: String },
    ImagePaths { text: String },
    PaneFacts { text: String },
    PanePlain { styled: String },
    Lifecycle { terminal: Value },
    ChangeTimes { paths: Vec<String> },
    NumberWindows { windows: Vec<(String, Option<i64>, [i64; 4])>, monitors: Vec<[i64; 4]> },
    CliWindowAssign { windows: Vec<cli_windows::Row>, state_dir: Option<PathBuf> },
    CliWindowPublish { windows: Vec<cli_windows::Row>, path: Option<PathBuf> },
    CliWindowRemember { windows: Vec<cli_windows::Row>, state_dir: Option<PathBuf>, env_file: Option<PathBuf> },
    CliWindowSelect { selector: String, state_dir: Option<PathBuf> },
    CliWindowDone { env_file: Option<PathBuf> },
    LogoSync(logo::Request),
    OutlineSync(sync::Request),
    OutlineTargets { sessions: BTreeMap<String, String> },
    OutlineClose,
    DashboardSources { state: PathBuf },
    DashboardEntries { rows: Vec<Value>, now: i64 },
    DashboardSections { rows: Vec<(Value, Option<i64>)> },
    PresenceLine(Value),
    IdleSample(Value),
    WakeSample(Value),
    QuotaDeadline(Value),
    QuotaDetail(Value),
    AccountBadge { instance: Value, count: i64 },
    CodexRows(Value),
    ProviderRow(Value),
    PositionsStart(Value),
    PositionsTick(Value),
    DashboardProgress { workflow: Value, estimated: bool, seconds: Value },
    DashboardElapsed { seconds: i64 },
    DailyHarnesses { activity: Value, day: String },
    DailyStars { activity: Value, day: String },
    DailyLines { activity: Value, day: String, header: String },
    CompactTokens { count: i64 },
    PlacementNotes(resolve::Query),
    PlacementResolve(resolve::Query),
    PlacementRun(desktop::Job),
    PlacementSchedule { program: String, job: desktop::Job },
    PrimaryMonitor,
    CurrentWindow,
    CurrentWindowClass,
    RuntimeSpans { home: PathBuf, state: PathBuf },
    RuntimeRecovery(runtime_history::RecoveryOperation),
    SourceSpans { kind: String, path: PathBuf },
    TrackerState { path: PathBuf },
    NestedHook { root: PathBuf, command: String, token: String },
    OpencodeTheme(opencode_theme::Environment),
    TaskCategory(task_category::Operation),
    LmRefresh { models: Value },
    LmSummary { stats: Value },
    LatestSessionId { folder: PathBuf, cwd: String },
    NoteTagIndex { catalog: Vec<(String, String)>, notes: Vec<(String, Vec<String>)> },
    MonitorMetric(crate::tracker::console::Metric),
    MonitorLines { agents: Vec<Value>, usage: Value, models: Value, displays: Value },
    ModelRead { path: PathBuf, now: i64 },
    ModelText { payload: Value, now: i64 },
    ModelPhase { agent: Value, now: i64 },
    // serde cannot read an f64 in a tagged request while numbers keep their exact text.
    // The same applies to the numbers inside `work` and `pass`.
    RunRecords { pass: Value },
    StatusEntries(crate::status_entries::Query),
    StatusMetadata(crate::status_metadata::Query),
    StatusRows(crate::status_rows::Query),
    WorkflowPayload { source: Option<PathBuf>, now: i64 },
    QueueDecision(crate::tracker::slots::Operation),
    Completion(crate::tracker::finish::publisher::Operation),
    Activity(crate::afk::activity::Operation),
    DailyRuntime(crate::afk::daily_runtime::Operation),
    QuotaAlert(crate::tracker::quota::Operation),
    SessionOwner(crate::tracker::ownership::Operation),
    QueueDisplay(crate::tracker::queue::display::Operation),
    QueueLaunch(crate::tracker::queue::launch::Operation),
    SessionWatch(crate::tracker::watch::Operation),
    WorkflowActivity(workflow::activity::Operation),
    WorkflowRows { rows: Vec<workflow::row::Row>, observed: String, now: i64 },
    TaskInputs(task_time::inputs::Query),
    TaskTime { path: PathBuf, timeout: Number, work: Value },
    TurnSpans { turn: String, start: Number, end: Number, journals: Vec<PathBuf> },
}

/// Read the state of several windows, reconnecting after a lost connection.
///
/// Parameters: windows - window IDs.
/// Returns: one state per window, or why the display could not be read.
fn window_states(windows: &[u32]) -> Result<Vec<WindowState>, String> {
    let mut reader = WINDOWS.lock().unwrap_or_else(PoisonError::into_inner);
    if reader.is_none() {
        *reader = Some(Reader::open().map_err(|error| error.to_string())?);
    }
    let result = reader.as_ref().expect("opened above").read(windows);
    if result.is_err() {
        *reader = None;
    }
    result.map_err(|error| error.to_string())
}

/// Number the terminals of every workspace.
///
/// Parameters: windows - key, workspace and `[x, y, width, height]` of each; monitors - rectangles.
/// Returns: number and monitor rank per key.
fn number_windows(windows: Vec<(String, Option<i64>, [i64; 4])>, monitors: Vec<[i64; 4]>) -> Value {
    let mut tiles: Vec<Tile> = windows
        .into_iter()
        .map(|(key, desktop, area)| Tile { key, desktop, area: area.into(), monitor: None, order: None })
        .collect();
    assign_monitors(&mut tiles, &monitors.into_iter().map(Area::from).collect::<Vec<_>>());
    let numbers = numbers(&tiles);
    tiles.iter().map(|tile| (tile.key.clone(), json!([numbers[tile.key.as_str()], tile.monitor]))).collect()
}

/// Answer one request.
///
/// Parameters: request - decoded request.
/// Returns: the reply object.
fn answer(request: Request) -> Value {
    eprintln!("request=<redacted>");
    let reply = match request {
        Request::ScanSnapshot(query) => json!({"result":crate::tracker::scan::snapshot::answer(query),"events":[]}),
        Request::ScanCandidate { words, home } => {
            json!({"result": crate::tracker::scan::candidate(&words, &home, ".local/bin"), "events": []})
        }
        Request::ScanIdentity { launch, codex_home, digits } => {
            json!({"result": launch.identity(&codex_home, &digits), "events": []})
        }
        Request::TrackerCommands => crate::tracker_commands::registry(),
        Request::TrackerFlags(group) => crate::tracker_commands::flags::answer(group),
        Request::TrackerHelp(operation) => crate::tracker_help::answer(operation),
        Request::OpencodeLaunch(operation) => crate::opencode_launch::answer(operation),
        Request::ProviderLaunch(operation) => crate::provider_launch::answer(operation),
        Request::WindowStates { windows } => finish(window_states(&windows), json!([])),
        Request::WindowIcons(operation) => window_icons::api::answer(operation),
        Request::ActivityAge(operation) => crate::outline::activity::answer(operation),
        Request::ModelCatalog(query) => crate::model_catalog::answer(query),
        Request::AfkReview(operation) => review::answer(operation),
        Request::AfkActivitySocket(operation) => activity_socket::answer(operation),
        Request::AfkMedia(operation) => media::answer(operation),
        Request::AfkSpotify(operation) => spotify::answer(operation),
        Request::AfkCardGeometry(operation) => card_geometry::answer(operation),
        Request::AfkSnapshot(operation) => snapshot::answer(operation),
        Request::AfkSnapshotReaders(operation) => snapshot_readers::answer(operation),
        Request::AfkPresentation(operation) => presentation::answer(operation),
        Request::AfkWorkflowFormat(operation) => workflow_format::answer(operation),
        Request::AfkCardHelpers(operation) => card_helpers::answer(operation),
        Request::AfkDailyGeometry(operation) => daily_geometry::answer(operation),
        Request::NumberWindows { windows, monitors } => json!({"result": number_windows(windows, monitors), "events": []}),
        Request::CliWindowAssign { windows, state_dir } => {
            let folder = state_dir.unwrap_or_else(state_folder);
            finish(ids::assign(windows, &folder).map_err(|error| error.to_string()), json!([]))
        }
        Request::CliWindowPublish { windows, path } => {
            let target = path.unwrap_or_else(|| ids::path(&state_folder()));
            finish(ids::publish(&windows, &target).map_err(|error| error.to_string()), json!([]))
        }
        Request::CliWindowRemember { windows, state_dir, env_file } => {
            let folder = state_dir.unwrap_or_else(state_folder);
            let recorded = done::remember(&windows, &folder, done::env_path(env_file).as_deref());
            finish(recorded.map_err(|error| error.to_string()), json!([]))
        }
        Request::CliWindowSelect { selector, state_dir } => {
            let folder = state_dir.unwrap_or_else(state_folder);
            json!({"result": cli_windows::select::answer(&selector, &folder), "events": []})
        }
        Request::CliWindowDone { env_file } => {
            json!({"result": done::read(done::env_path(env_file).as_deref()), "events": []})
        }
        Request::OutlineSync(request) => {
            let problems = OUTLINES.lock().unwrap_or_else(PoisonError::into_inner).sync(&request);
            json!({"result": null, "events": problems.iter().map(|text| ("warning", text)).collect::<Vec<_>>()})
        }
        Request::OutlineTargets { sessions } => {
            json!({"result": OUTLINES.lock().unwrap_or_else(PoisonError::into_inner).find(&sessions), "events": []})
        }
        Request::DashboardSources { state } => json!({"result": dashboard::sources(&state), "events": []}),
        Request::DashboardEntries { rows, now } => json!({"result": dashboard::entries(&rows, now), "events": []}),
        Request::DashboardSections { rows } => json!({"result": dashboard::sections(&rows), "events": []}),
        Request::DashboardProgress { workflow, estimated, seconds } => {
            json!({"result": crate::afk::labels::progress(&workflow, estimated, seconds.as_f64()), "events": []})
        }
        Request::DashboardElapsed { seconds } => json!({"result": crate::afk::labels::elapsed(seconds), "events": []}),
        Request::DailyHarnesses { activity, day } => json!({"result": daily::harnesses(&activity, &day), "events": []}),
        Request::DailyStars { activity, day } => json!({"result": daily::stars(&activity, &day), "events": []}),
        Request::DailyLines { activity, day, header } => json!({"result": daily::lines(&activity, &day, header), "events": []}),
        Request::PositionsStart(fields) => {
            let args = serde_json::from_value::<(String,String,f64)>(fields["args"].clone());
            finish(args.map(|(text,boot,now)|crate::afk::positions::start(&text,boot,now)),json!([]))
        }
        Request::PositionsTick(fields) => {
            finish(serde_json::from_value(fields).map(crate::afk::positions::tick),json!([]))
        }
        Request::QuotaDeadline(fields) => finish(serde_json::from_value(fields).map(|r| crate::afk::rate::deadline(&r).0),json!([])),
        Request::QuotaDetail(fields) => finish(serde_json::from_value(fields).map(|r| crate::afk::rate::detail(&r)),json!([])),
        Request::AccountBadge { instance, count } => json!({"result": crate::afk::allowance::badge(&instance, count), "events":[]}),
        Request::CodexRows(fields) => json!({"result": crate::afk::allowance::codex(&fields), "events":[]}),
        Request::ProviderRow(fields) => json!({"result": crate::afk::allowance::provider(&fields), "events":[]}),
        Request::WakeSample(fields) => {
            finish(serde_json::from_value(fields).map(crate::afk::wake::advance),json!([]))
        }
        Request::IdleSample(fields) => {
            let sample = serde_json::from_value(fields);
            finish(sample.map(crate::afk::idle::update), json!([]))
        }
        Request::PresenceLine(fields) => {
            // Decode fractional timestamps after serde has removed the operation tag.
            let request = serde_json::from_value(fields);
            finish(request.as_ref().map(presence::line), json!([]))
        }
        Request::CompactTokens { count } => json!({"result": presence::compact(count), "events": []}),
        Request::OutlineClose => {
            OUTLINES.lock().unwrap_or_else(PoisonError::into_inner).close();
            json!({"result": null, "events": []})
        }
        Request::LogoSync(request) => json!({"result": logo::sync(&request), "events": []}),
        Request::PlacementNotes(query) => json!({"result": resolve::notes_files(&query), "events": []}),
        Request::PlacementResolve(query) => {
            let mut events = Vec::new();
            let found = resolve::placement(&query, &mut events);
            finish(found, json!(events))
        }
        Request::PlacementRun(job) => json!({"result": desktop::place_now(&job), "events": []}),
        Request::PlacementSchedule { program, job } => finish(desktop::schedule(&program, &job), json!([])),
        Request::PrimaryMonitor => json!({"result": primary::monitor(), "events": []}),
        Request::CurrentWindow => json!({"result": primary::window(), "events": []}),
        Request::CurrentWindowClass => json!({"result": primary::window_class(), "events": []}),
        Request::ChangeTimes { paths } => json!({"result": worktree::change_times(&paths), "events": []}),
        Request::WorktreeRoot { path } => json!({"result": worktree::root(&path), "events": []}),
        Request::CodexFailover(query) => json!({"result": crate::codex_failover::answer(query), "events": []}),
        Request::StalePane(query) => json!({"result": crate::stale_pane::answer(query), "events": []}),
        // A refusal is an ordinary answer, so that the caller can tell it from a broken library.
        Request::CodexAccounts(operation) => {
            let result = codex_accounts::run(operation).map_or_else(|reason| json!({"refused": reason}), |value| json!({"done": value}));
            json!({"result": result, "events": []})
        }
        Request::NoteLink(operation) => json!({"result": note_link::run(&operation), "events": []}),
        Request::Recovery(query) => json!({"result": recovery::answer(&query), "events": []}),
        Request::Project(query) => json!({"result": project::answer(&query), "events": []}),
        Request::ProjectRegistry(operation) => finish(registry::answer(&operation), json!([])),
        Request::Sessions(operation) => finish(sessions::run(operation), json!([])),
        Request::SessionRestore(operation) => sessions::restore::answer(operation),
        Request::SessionLaunch(operation) => sessions::launch::answer(operation),
        Request::SessionLifecycle(operation) => sessions::lifecycle::answer(operation),
        Request::SessionTitle(operation) => sessions::titles::answer(operation),
        Request::SessionGoal(query) => json!({"result": session_goal::read(&query), "events": []}),
        Request::GoalClock(query) => json!({"result": goal_clock::read(&query), "events": []}),
        Request::CodexTurns { files, metadata, agent } => {
            let (turns, events) = prompt_history::codex::turns(&files, metadata, agent);
            json!({"result": turns, "events": events})
        }
        Request::HarnessTurns { kind, files, launch, agent } => {
            let (mut turns, events) = prompt_history::turns(&kind, &files, &launch);
            turns.retain(|turn| agent || turn.is_user());
            json!({"result": turns, "events": events})
        }
        Request::PromptRecords(query) => {
            let (records, events) = prompt_history::records::read(&query);
            json!({"result": records, "events": events})
        }
        Request::PromptText { content, unicode_version } => json!({"result": prompt_history::content::python_text(&content, unicode_version), "events": []}),
        Request::ClaudePrompt { record } => json!({"result": prompt_history::claude::prompt(&record), "events": []}),
        Request::OpencodeTurns { path, session } => {
            let (turns, events) = prompt_history::opencode::turns(&path, &session);
            json!({"result": turns, "events": events})
        }
        Request::OpencodeTurn { path, session, now_ms } => {
            json!({"result": opencode_session::turn(&path, &session, now_ms), "events": []})
        }
        Request::OpencodeGoal { path, session } => {
            json!({"result": opencode_session::goal(&path, &session), "events": []})
        }
        Request::OpencodeFreeLimit { path, session } => {
            json!({"result": opencode_session::free_limit(&path, &session), "events": []})
        }
        Request::OpencodeFind(search) => json!({"result": opencode_session::find(&search), "events": []}),
        Request::CleanPrompt { text, kind, images } => {
            json!({"result": prompt_history::cleaning::clean(&text, &kind, images), "events": []})
        }
        Request::CompactImages { text, tags } => {
            json!({"result": prompt_history::attachments::compact(&text, tags), "events": []})
        }
        Request::PreviewPrompt { text, limit } => {
            json!({"result": prompt_history::attachments::preview(&text, limit), "events": []})
        }
        Request::PromptIdentity { text } => {
            json!({"result": prompt_history::attachments::identity(&text), "events": []})
        }
        Request::ImagePaths { text } => json!({"result": prompt_history::attachments::paths(&text), "events": []}),
        Request::PaneFacts { text } => json!({"result": pane::facts(&text), "events": []}),
        Request::PanePlain { styled } => json!({"result": pane::without_suggestion(&styled), "events": []}),
        Request::Lifecycle { terminal } => finish(lifecycle::read(terminal), json!([])),
        Request::QueueDecision(operation) => crate::tracker::slots::answer(operation),
        Request::Completion(operation) => finish(crate::tracker::finish::publisher::answer(operation), json!([])),
        Request::Activity(operation) => finish(crate::afk::activity::answer(operation), json!([])),
        Request::DailyRuntime(operation) => finish(crate::afk::daily_runtime::answer(operation), json!([])),
        Request::QuotaAlert(operation) => crate::tracker::quota::answer(operation),
        Request::SessionOwner(operation) => crate::tracker::ownership::answer(operation),
        Request::QueueDisplay(operation) => operation.answer(),
        Request::QueueLaunch(operation) => operation.answer(),
        Request::SessionWatch(operation) => crate::tracker::watch::answer(operation),
        Request::WorkflowActivity(operation) => workflow::activity::answer(operation),
        Request::WorkflowRows { rows, observed, now } => {
            let rows: Vec<Value> = rows.iter().map(|row| workflow::row::present(row, &observed, now)).collect();
            json!({"result": rows, "events": []})
        }
        Request::WorkflowPayload { source, now } => {
            let progress = source.map(|path| workflow::progress::read_at(&path, now)).unwrap_or_default();
            json!({"result": progress.payload(), "events": []})
        }
        Request::StatusEntries(query) => json!({"result": crate::status_entries::answer(query), "events": []}),
        Request::StatusMetadata(query) => json!({"result": crate::status_metadata::answer(query), "events": []}),
        Request::StatusRows(query) => json!({"result": crate::status_rows::answer(query), "events": []}),
        Request::RunRecords { pass } => {
            let mut events = Vec::new();
            let result = serde_json::from_value(pass).map_err(|error| error.to_string())
                .and_then(|query| run_record::read(&query, &mut events));
            finish(result, json!(events))
        }
        Request::RuntimeSpans { home, state } => {
            let mut problems = Vec::new();
            let spans = runtime_history::collect(&home, &state, &mut problems);
            let events: Vec<_> = problems.into_iter().map(|problem| ("warning", problem)).collect();
            finish(spans, json!(events))
        }
        Request::RuntimeRecovery(operation) => finish(runtime_history::recovery(&operation), json!([])),
        Request::SourceSpans { kind, path } => finish(runtime_history::source_spans(&kind, &path, &[]), json!([])),
        Request::TrackerState { path } => finish(crate::tracker::load_state(&path), json!([])),
        Request::NestedHook { root, command, token } => {
            let pid = std::process::id().cast_signed();
            finish(is_nested_hook(&root, &command, &token, pid), json!([]))
        }
        Request::OpencodeTheme(environment) => finish(opencode_theme::overrides(&environment), json!([])),
        Request::TaskCategory(operation) => {
            let (result, events) = task_category::run(&operation);
            json!({"result": result, "events": events})
        }
        Request::LmRefresh { models } => json!({"result": crate::tracker::lmstudio::refresh(models), "events":[]}),
        Request::LatestSessionId { folder, cwd } =>
            json!({"result": crate::tracker::latest::lookup(&folder, &cwd), "events":[]}),
        Request::NoteTagIndex { catalog, notes } => json!({"result":crate::outline::tags::index(catalog, notes),"events":[]}),
        Request::MonitorMetric(metric) => json!({"result": crate::tracker::console::metric(metric), "events":[]}),
        Request::MonitorLines { agents, usage, models, displays } =>
            json!({"result": crate::tracker::console::lines(&agents, &usage, &models, &displays), "events":[]}),
        Request::LmSummary { stats } => json!({"result": crate::tracker::lmstudio::summary(&stats), "events":[]}),
        Request::ModelRead { path, now } => json!({"result": crate::tracker::model_status::read(&path,now), "events":[]}),
        Request::ModelText { payload, now } => json!({"result": crate::tracker::model_status::render(&payload,now), "events":[]}),
        Request::ModelPhase { agent, now } => json!({"result": crate::tracker::model_status::phase(&agent,now), "events":[]}),
        Request::TaskInputs(query) => json!({"result": task_time::inputs::answer(query), "events": []}),
        Request::TaskTime { path, timeout, work } => {
            let timeout = Duration::from_secs_f64(timeout.as_f64().unwrap_or_default().clamp(0.0, 60.0));
            let result = serde_json::from_value(work).map_err(|error| error.to_string())
                .and_then(|work| task_time::run(&path, timeout, work).map_err(|error| error.to_string()));
            finish(result, json!([]))
        }
        Request::TurnSpans { turn, start, end, journals } => {
            let [start, end] = [start, end].map(|at| at.as_f64().unwrap_or_default());
            finish(runtime_history::turn_spans(&turn, start, end, &journals), json!([]))
        }
        Request::SkillReads { root, sessions } => {
            let mut events = Vec::new();
            let result: io::Result<Vec<Value>> = sessions.iter().map(|entry| {
                let Some(scope) = entry.scope(&root) else { return Ok(json!([])) };
                let session = Session::new(&scope.provider, &scope.runtime, &scope.home);
                let mut resolver = RESOLVER.lock().unwrap_or_else(PoisonError::into_inner);
                let files = resolver.files(&session);
                events.append(&mut resolver.events);
                // Another process can hold the state lock, so let other lookups go on.
                drop(resolver);
                skills::collect(&scope, &files)
            }).collect();
            finish(result, json!(events))
        }
        request => look_up(request),
    };
    eprintln!("reply=<redacted>");
    reply
}

/// Turn an outcome into a reply.
///
/// Parameters: outcome - result or error; events - messages for the caller's log.
/// Returns: the reply object.
fn finish<T: Serialize, E: Display>(outcome: Result<T, E>, events: Value) -> Value {
    match outcome {
        Ok(result) => json!({"result": result, "events": events}),
        Err(error) => json!({"error": error.to_string()}),
    }
}

/// Answer a request about sessions from what earlier requests found.
///
/// Parameters: request - decoded request.
/// Returns: the reply object.
fn look_up(request: Request) -> Value {
    let mut resolver = RESOLVER.lock().unwrap_or_else(PoisonError::into_inner);
    let result = match request {
        Request::LatestWorktree(session) => json!(resolver.latest(&session)),
        Request::LinkedWorktrees(session) => json!(resolver.all(&session)),
        Request::SessionFiles(session) => json!(resolver.files(&session)),
        Request::AntigravityEdits(session) => json!(resolver.antigravity_edits(&session)),
        Request::VibeRecords { files, tail_only } => Value::Array(resolver.vibe_records(&files, tail_only)),
        _ => Value::Null,
    };
    json!({"result": result, "events": std::mem::take(&mut resolver.events)})
}

/// Answer a JSON request.
///
/// Parameters: request - NUL-terminated JSON text.
/// Returns: a NUL-terminated JSON reply, which the caller gives back to `acc_free`.
///
/// # Safety
/// `request` must point to a NUL-terminated string that stays valid during the call.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn acc_call(request: *const c_char) -> *mut c_char {
    let bytes = unsafe { CStr::from_ptr(request) }.to_bytes();
    let reply = catch_unwind(AssertUnwindSafe(|| match serde_json::from_slice(bytes) {
        Ok(request) => answer(request),
        Err(error) => json!({"error": error.to_string()}),
    }))
    .unwrap_or_else(|_| json!({"error": "the native library failed"}));
    // JSON text escapes NUL, so the conversion cannot fail.
    CString::new(reply.to_string()).unwrap_or_default().into_raw()
}

/// Release a reply of `acc_call`.
///
/// Parameters: reply - pointer returned by `acc_call`, or null.
/// Returns: None.
///
/// # Safety
/// `reply` must come from `acc_call` and be released once.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn acc_free(reply: *mut c_char) {
    if !reply.is_null() {
        drop(unsafe { CString::from_raw(reply) });
    }
}
