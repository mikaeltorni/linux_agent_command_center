//! Text patterns of the agent CLIs' terminal screens.

use regex::{Regex, RegexBuilder};
use std::sync::LazyLock;

/// Compile one pattern. Word boundaries follow ASCII, because Unicode ones are
/// slow on rows with box-drawing characters.
///
/// Parameters: pattern - expression; ignore_case - match either case; lines - let `^` and `$` match at each line.
/// Returns: the compiled pattern; panics on an invalid one, which the tests catch.
pub fn compile(pattern: &str, ignore_case: bool, lines: bool) -> Regex {
    RegexBuilder::new(&pattern.replace(r"\b", r"(?-u:\b)"))
        .case_insensitive(ignore_case)
        .multi_line(lines)
        .build()
        .expect("valid pattern")
}

/// Prompt glyph that opens a CLI's text box.
pub static PROMPT: LazyLock<Regex> = LazyLock::new(|| compile(r"^(?:[│┃]\s*)?([›❯>])\s*", false, false));
/// Codex model status rows; `effort` holds the reasoning effort. A model name with spaces needs a `·` after it.
pub static CODEX_STATUS: LazyLock<Vec<Regex>> = LazyLock::new(|| vec![compile(r"^(?:gpt[-\w. ]+|[\w][\w./:-]*)\s+(?P<effort>default|minimal|low|medium|high|xhigh|max|ultra|persistent)(?:\s+(?:Fast|Flex|Priority))?(?:\s+·\s+.+)?$", true, false), compile(r"^\w[\w./: -]*\s+(?P<effort>default|minimal|low|medium|high|xhigh|max|ultra|persistent)(?:\s+(?:Fast|Flex|Priority))?\s+·\s+.+$", true, false)]);
/// Status rows that CLIs draw around the text box.
pub static CHROME: LazyLock<Regex> = LazyLock::new(|| compile(r"(?:Context\s+\d+%\s+left|Weekly limit left:|Goal achieved\s*\(|bypass permissions|Shift\+Tab:mode|Ctrl\+x:shortcuts|for agents|^\?\s+for shortcuts(?:\s+(?:Pursuing goal\b.*|⚠\s+\d+\s+warnings?\s+·\s+f2 to view|(?:accept-edits|auto|plan|best-of-n|default)\s+·\s+.+))?$|^\s*⚠\s+Usage limit reached\b|^\s*Continuing automatically\b.*·\s*esc to cancel\b|^⚠\s+\d+\s+warnings?\s+·\s+f2 to view$|^\s*─{8,}\s*$|^\s*━{8,}\s*$|^\s*[╭╮╯╰┌┐┘└][─━═\-╭╮╯╰┌┐┘└\s]*$|^Earlier messages available\.|^→:expand\b)", true, false));
/// Scroll-to-bottom pill shown when an interface is scrolled up into history.
pub static SCROLL_PILL: LazyLock<Regex> = LazyLock::new(|| compile(r"^(?:(?:New(?: activity)?\s*·\s*)?↓\s+(?:Back to bottom|Bottom)(?:\s*·\s*esc)?|(?:↓\s*)?Jump to bottom(?:\s*\(click\))?(?:\s*·\s*esc)?|(?:↓\s*)?Scroll to bottom(?:\s*·\s*esc)?)$", true, false));
/// Codex shortcut row shown while scrolled up into history.
pub static LATEST_SHORTCUT: LazyLock<Regex> = LazyLock::new(|| compile(r"^(?:Earlier messages available\.\s+)?(?:enter/)?esc latest\s*·\s*\?\s*(?:for\s+)?shortcuts\b", true, false));
/// Selection or scrolled shortcut footer row below the text box.
pub static SCROLLED_FOOTER: LazyLock<Regex> = LazyLock::new(|| compile(r"^(?:(?:Earlier messages available\.\s+)?(?:enter/)?esc latest\s*·\s*\?\s*(?:for\s+)?shortcuts\b|Selecting text\s*·\s*esc cancel\s*$|\?\s+for shortcuts\s+Pursuing goal\b)", true, false));
/// Words that mark a row with several `·` separators as a status row.
pub static DOTTED_STATUS: LazyLock<Regex> = LazyLock::new(|| compile(r"(?:Context|tokens|used|always-approve|\bminimal\b|\blow\b|\bmedium\b|\bhigh\b|\bxhigh\b|\bmax\b|\bultra\b|subagent\(s\))", true, false));
/// Row inside Antigravity's ruled subagent tray below the text box.
pub static ANTIGRAVITY_SUBAGENT: LazyLock<Regex> = LazyLock::new(|| compile(r"^[●○◉✓✗]\s+Agent\(", false, false));
/// Words that mark a row with several `|` separators as a status row.
pub static PIPED_STATUS: LazyLock<Regex> = LazyLock::new(|| compile(r"(?:/\$?\d|/1\.0M|context|\$\d|\bmedium\b|\bhigh\b|\blow\b|\+\d)", true, false));
/// Row made of a horizontal rule only.
pub static PLAIN_RULE: LazyLock<Regex> = LazyLock::new(|| compile(r"^(?:[─━═\-─]{8,})$", false, false));
/// Long rule inside a box border.
pub static BORDER_RULE: LazyLock<Regex> = LazyLock::new(|| compile(r"[─━═╌╍╴╶]{8,}", false, false));
/// Right border after typed text.
pub static BOX_EDGE: LazyLock<Regex> = LazyLock::new(|| compile(r"\s*│\s*$", false, false));
/// Bullet that opens an agent message.
pub static CHAT_BULLET: LazyLock<Regex> = LazyLock::new(|| compile(r"^[•◆◇◈▪\-\*]\s", false, false));
/// Notice shown just above the text box.
pub static NOTICE: LazyLock<Regex> = LazyLock::new(|| compile(r"^\s*•\s+You have \d+ usage limit resets? available\.", true, false));
/// Agent status row that is never typed text.
pub static AGENT_STATUS: LazyLock<Regex> = LazyLock::new(|| compile(r"^\s*(?:[✻◎■]\s|•\s+(?:Working|Waiting|Continuing)\b)", true, false));
/// First row of Claude's agent list.
pub static AGENT_LIST_MAIN: LazyLock<Regex> = LazyLock::new(|| compile(r"^\s*(?:[❯›]\s*)?[●◯○]\s+main\s*$", false, false));
/// Other row of Claude's agent list.
pub static AGENT_LIST_ROW: LazyLock<Regex> = LazyLock::new(|| compile(r"^\s*(?:(?:[❯›]\s*)?[●◯○]\s+\S|[↑↓]\s+\d+\s+more\s*$)", false, false));
/// Claude waits for agents it started.
pub static BACKGROUND_WAIT: LazyLock<Regex> = LazyLock::new(|| compile(r"^\s*[✻✽✢✳✶∗*·]\s+Waiting for \d+ background agents? to finish\s*$", true, false));
/// Rows of a running turn. The first is Codex's, whose `elapsed` holds its clock.
pub static TURN_RUNNING: LazyLock<Vec<Regex>> = LazyLock::new(|| vec![compile(r"^\s*[•◦]\s+\S.*\((?P<elapsed>(?:\d+\s*[hms]\s*)+)[•·]\s*esc to interrupt", true, false), compile(r"^\s*[✻✽✢✳✶∗*·●]\s+\S+…\s*\(\s*(?:[^()]*·\s*)?(?:\d+\s*[hms]|esc\b)", true, false), compile(r"^\s*[⠁-⣿]+\s+\S.*?…\s*\(\s*(?:\d+\s*[hms]\s*)+Esc/Ctrl\+C to interrupt\)", true, false), compile(r"^\s*[⠀-⣿]\s+\S.*?…\s*(?:\d+(?:\.\d+)?\s*[hms]\s*)+", true, false), compile(r"^\s*[✻✽✢✳✶∗*·]\s+Waiting for \d+ background agents? to finish\s*$", true, false)]);
/// Rows of a finished turn.
pub static TURN_COMPLETED: LazyLock<Vec<Regex>> = LazyLock::new(|| vec![compile(r"^\s*(?:[─━-]+\s*)?Worked for\s+(?:\d+\s*[hms]\s*)+(?:[─━-]|·\s*(?:(?:[A-Za-z]+\s+\d{1,2}|Yesterday|Today)\s+at\s+)?\d{1,2}:\d{2}\s*[AP]M|$)", true, false), compile(r"^\s*[✻✽✢✳✶∗*·]\s+[^\W\d_]+ for\s+(?:\d+\s*[hms]\s*)+(?:·\s*done\s+(?:(?:[A-Za-z]+\s+\d{1,2}|Yesterday|Today)\s+at\s+)?\d{1,2}:\d{2}\s*[AP]M\s*)?$", true, false)]);
/// Claude's mode row while the interrupt key works.
pub static BUSY_MODE: LazyLock<Regex> = LazyLock::new(|| compile(r"(?:^|·)[ \t]*esc to interrupt[ \t]*(?:·|$)", false, true));
/// Rule above or below Claude's text box.
pub static COMPOSER_RULE: LazyLock<Regex> = LazyLock::new(|| compile(r"^[^\S\n]*─{10,}[^\S\n]*$", false, true));
/// Row that shows an active goal.
pub static GOAL_ROW: LazyLock<Regex> = LazyLock::new(|| compile(r"^[^\S\n]*◎[^\S\n]*/goal[^\S\n]+active[^\S\n]*\(", false, true));
/// Active goal at the end of a custom status row.
pub static GOAL_SHARED_ROW: LazyLock<Regex> = LazyLock::new(|| compile(r"[^\S\n]◎[^\S\n]*/goal[^\S\n]+active[^\S\n]*\(", false, false));
/// Hints with changing text that CLIs show in an empty text box.
pub static SUGGESTION: LazyLock<Vec<Regex>> = LazyLock::new(|| vec![compile(r#"^try \"(?:fix lint errors|fix typecheck errors|how do i log an error\?|create a util logging\.py that\.\.\.|how does .+ work\?|refactor .+|edit .+ to\.\.\.|write a test for .+)\"$"#, false, false), compile(r"^message @\S.*…$", false, false)]);
/// Rule above Vibe's text box.
pub static VIBE_HEADER: LazyLock<Regex> = LazyLock::new(|| compile(r"^(?:─+ (?:.+ · [^─]+|accept edits|auto approve|smart approve|ask|custom) ─+)$", false, false));
/// Rule below Vibe's text box.
pub static VIBE_BOTTOM: LazyLock<Regex> = LazyLock::new(|| compile(r"^(?:(?:─+|(?:─+ )?(?:\S+ )?navigate ─+))$", false, false));
/// First input row in Vibe's text box.
pub static VIBE_INPUT: LazyLock<Regex> = LazyLock::new(|| compile(r"^(?:>(?: |$)|[/!])", false, false));
/// Top border of Vibe's suggestion menu.
pub static VIBE_MENU_TOP: LazyLock<Regex> = LazyLock::new(|| compile(r"^(?:┌─+┐)$", false, false));
/// Bottom border of Vibe's suggestion menu.
pub static VIBE_MENU_BOTTOM: LazyLock<Regex> = LazyLock::new(|| compile(r"^(?:└─+┘)$", false, false));
/// Prompt glyph below a banner.
pub static BANNER_PROMPT: LazyLock<Regex> = LazyLock::new(|| compile(r"^[›❯>]\s*", false, false));
/// Status rows between a banner and the end of the pane.
pub static BANNER_CHROME: LazyLock<Regex> = LazyLock::new(|| compile(r"(?:Context\s+\d+%\s+left|^\s*(?:⚠\s*)?(?:Weekly|5h) limit(?: left)?:|^\s*\? for shortcuts(?:\s+(?:⚠\s*\d+ warnings? · f2 to view|(?:accept-edits|auto|plan|best-of-n|default)\s+·\s+.+))?\s*$|^\s*⚠\s+Usage limit reached\b|^\s*Continuing automatically\b.*·\s*esc to cancel\b|^\s*⚠\s*\d+ warnings? · f2 to view\s*$|^\s*gpt-[\w.-]+\s+(?:low|medium|high|xhigh|max|ultra)\b.*$|Goal achieved\s*\(|bypass permissions|Shift\+Tab:mode|Ctrl\+x:shortcuts|for agents|^\s*─{8,}\s*$|^\s*━{8,}\s*$)", true, false));
/// Notice between a banner and the text box.
pub static BANNER_NOTICE: LazyLock<Regex> = LazyLock::new(|| compile(r"^\s*(?:•\s+You have \d+ usage limit resets? available\.|(?:⚠\s*)?Heads up, you have less than \d+% of your (?:weekly|5h) limit left\.)", true, false));
/// Banner for a model at capacity.
pub static CAPACITY: LazyLock<Regex> = LazyLock::new(|| compile(r"^(?:(?:the )?selected model is at capacity\b)", true, false));
/// Claude's option to stop instead of scheduling a retry.
pub static CLAUDE_LIMIT_OPTION: LazyLock<Regex> =
    LazyLock::new(|| compile(r"stop and wait for limit to reset", true, false));
/// Banners that stop a run.
pub static STOPPED: LazyLock<Vec<Regex>> = LazyLock::new(|| vec![compile(r"(?:the )?selected model is at capacity\b", true, false), CLAUDE_LIMIT_OPTION.clone()]);
/// Banners of an interrupted run.
pub static INTERRUPTED: LazyLock<Vec<Regex>> = LazyLock::new(|| vec![compile(r"conversation interrupted", true, false)]);
/// Numbered source or log row.
pub static NUMBERED_ROW: LazyLock<Regex> = LazyLock::new(|| compile(r"^\d+\s+\S", false, false));
/// Prose about a banner.
pub static NARRATION: LazyLock<Regex> = LazyLock::new(|| compile(r"(?:Reason:|Evidence:|verifier|false positive|should have heard|Re-ran|Fixed the|Audible verification)", true, false));
/// Prose that quotes a banner.
pub static QUOTED_STALE: LazyLock<Regex> = LazyLock::new(|| compile(r#"stale like ["\']"#, true, false));
/// Codex's retry countdown.
pub static RESUME: LazyLock<Regex> = LazyLock::new(|| compile(r"^(?:(?P<spinner>[◦•]\s+)?Resuming in\s+(?P<duration>(?:\d+\s*[dhms]\s*)+)(?P<hint>[•·]\s*esc to interrupt)?)$", false, false));
/// Header of a Codex panel above its composer.
pub static PANEL_HEADER: LazyLock<Regex> = LazyLock::new(|| compile(r"^(?:[\u2022\u25e6] (?:Queued follo|Messages to )|  ! Approval needed in )", false, false));
/// First row of Codex's composer.
pub static CODEX_COMPOSER: LazyLock<Regex> = LazyLock::new(|| compile(r"^(?:\u203a|[\u2022\u25e6] Ask Codex to)", false, false));
/// First row of a Codex transcript entry.
pub static CODEX_TRANSCRIPT: LazyLock<Regex> = LazyLock::new(|| compile(r"^[\u2022\u25e6\u2500]", false, false));
/// One number and unit of a duration.
pub static DURATION_PART: LazyLock<Regex> = LazyLock::new(|| compile(r"(\d+)\s*([dhms])", true, false));
/// Terminal control sequence; `sgr` holds style codes.
pub static ESCAPE: LazyLock<Regex> = LazyLock::new(|| compile(r"\x1b\[(?P<sgr>[0-9;:]*)m|\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|[\x0e\x0f]", false, false));
/// Row that starts with a prompt glyph.
pub static STYLED_PROMPT: LazyLock<Regex> = LazyLock::new(|| compile(r"^\s*[›❯>](?:\s|$)", false, false));
/// Row that starts with a rule or border.
pub static RULE: LazyLock<Regex> = LazyLock::new(|| compile(r"^\s*[─━╌═╭╮╰╯┌┐└┘-]{3,}", false, false));
