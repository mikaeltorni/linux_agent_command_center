//! Requests and answers of the usage API of the web console.
use super::Failure;
use crate::clock;
use crate::token_usage::Days;
use serde_json::{json, Value};

pub const ORIGIN: &str = "https://admin.mistral.ai";
const DAY: f64 = 86_400.0;
/// API keys are billed as `vibe`; a subscription login as `usage`.
const USAGE_TYPES: [&str; 2] = ["vibe", "usage"];
const TOKEN_GROUPS: [&str; 3] = ["input", "output", "cached"];

/// Find the UTC time at which a local day starts.
/// Parameters: day - days since 1970-01-01.
/// Returns: epoch seconds.
fn day_start(day: i64) -> f64 {
    clock::from_local(day as f64 * DAY)
}

/// Choose the time range of a read.
/// Parameters: days - local days before today; now - epoch seconds.
/// Returns: start and end in UTC; the end is after today and tomorrow.
pub fn range(days: i64, now: f64) -> (String, String) {
    let today = clock::days(&clock::local_date(now)).unwrap_or_default();
    let text = |seconds| clock::iso_time(seconds).replace("+00:00", "Z");
    (text(day_start(today - days.max(1))), text(day_start(today) + 2.0 * DAY))
}

/// Build the address of the daily usage.
/// Parameters: workspace - workspace ID; range - start and end in UTC; granularity - `day` or `week`.
/// Returns: the address.
pub fn usage_url(workspace: &str, range: &(String, String), granularity: &str) -> String {
    let input = json!({
        "json": {"start": range.0, "end": range.1, "workspaceIds": [workspace], "untracked": false, "granularity": granularity},
        "meta": {"values": {"start": ["Date"], "end": ["Date"]}},
    });
    format!("{ORIGIN}/api/local-trpc/usage.costTimeseries?input={}", quote(&input.to_string()))
}

/// Escape text for use in an address.
/// Parameters: text - any text.
/// Returns: the text with percent escapes; a slash is escaped too.
pub fn quote(text: &str) -> String {
    text.bytes()
        .map(|byte| match byte {
            b'a'..=b'z' | b'A'..=b'Z' | b'0'..=b'9' | b'_' | b'.' | b'-' | b'~' => char::from(byte).to_string(),
            _ => format!("%{byte:02X}"),
        })
        .collect()
}

/// Read the page that Chrome shows for an API answer.
/// Parameters: page - HTML of the page.
/// Returns: tokens by local day, or why there are none.
pub fn tokens(page: &str) -> Result<Days, Failure> {
    let other = |text: &str| Err(Failure::Other(text.into()));
    let Some(body) = page.split_once("<pre>").and_then(|(_, rest)| rest.split_once("</pre>")) else {
        if page.to_lowercase().contains("<html") {
            return Err(Failure::Login("login page returned instead of API JSON".into()));
        }
        return other("empty or non-JSON response");
    };
    let answer: Value = serde_json::from_str(&unescape(body.0)).unwrap_or_default();
    if answer["result"].is_object() {
        return match answer["result"]["data"]["json"]["groups"].as_array() {
            Some(groups) => Ok(sum(groups)),
            None => other("missing usage groups"),
        };
    }
    if !answer["error"].is_object() {
        return other("unexpected API response");
    }
    let message = match &answer["error"]["json"]["message"] {
        Value::String(text) if !text.is_empty() => text.clone(),
        Value::Null | Value::String(_) => "api error".into(),
        value => value.to_string(),
    };
    let lower = message.to_lowercase();
    let login = ["login", "auth", "session", "unauthorized", "401", "forbidden"].iter().any(|word| lower.contains(word));
    Err(if login { Failure::Login(message) } else { Failure::Other(message) })
}

/// Undo the escapes that Chrome uses in page text.
/// Parameters: text - HTML text without tags.
/// Returns: the plain text.
fn unescape(text: &str) -> String {
    let named = [("&lt;", "<"), ("&gt;", ">"), ("&quot;", "\""), ("&#39;", "'"), ("&#x27;", "'"), ("&nbsp;", "\u{a0}")];
    // The ampersand comes last, so that an escaped escape stays text.
    named.iter().fold(text.to_string(), |text, (from, to)| text.replace(from, to)).replace("&amp;", "&")
}

/// Add up the Vibe tokens of each local day.
/// Parameters: groups - usage groups of the answer.
/// Returns: tokens by day; other usage and unusable groups are skipped.
fn sum(groups: &[Value]) -> Days {
    let mut days = Days::new();
    let one_of = |value: &Value, names: &[&str]| value.as_str().is_some_and(|name| names.contains(&name));
    for group in groups {
        if !one_of(&group["usageType"], &USAGE_TYPES) || !one_of(&group["billingGroup"], &TOKEN_GROUPS) {
            continue;
        }
        let Some(tokens) = group["value"].as_i64().filter(|tokens| *tokens > 0) else { continue };
        let Some(time) = group["timeBucket"].as_str().and_then(clock::parse_iso) else { continue };
        *days.entry(clock::local_date(time as f64 / 1e6)).or_default() += tokens;
    }
    days
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Wrap an API answer the way Chrome shows it.
    /// Parameters: answer - JSON answer.
    /// Returns: the page.
    fn page(answer: Value) -> String {
        format!("<html><body><pre>{}</pre></body></html>", answer.to_string().replace('&', "&amp;").replace('<', "&lt;"))
    }

    /// Only token groups of Vibe with a positive count and a valid time are added.
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn sums_token_groups() {
        let group = |usage: &str, billing: &str, value: Value, time: &str| {
            json!({"usageType": usage, "billingGroup": billing, "value": value, "timeBucket": time})
        };
        let noon = "2026-11-25T12:00:00.000Z";
        let groups = json!([
            group("vibe", "input", json!(100), noon), group("usage", "output", json!(40), noon),
            group("vibe", "cached", json!(7), noon), group("vibe", "calls", json!(5), noon),
            group("other", "input", json!(999), noon), group("vibe", "input", json!(-3), noon),
            group("vibe", "input", json!(1.5), noon), group("vibe", "input", json!(true), noon),
            group("vibe", "input", json!(9), "bad"), "text",
        ]);
        let days = tokens(&page(json!({"result": {"data": {"json": {"groups": groups}}}}))).ok().unwrap();
        let day = clock::local_date(clock::parse_iso(noon).unwrap() as f64 / 1e6);
        assert_eq!(days.into_iter().collect::<Vec<_>>(), [(day, 147)]);
    }

    /// A lost login differs from other errors.
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn tells_login_from_other_errors() {
        let error = |message: &str| page(json!({"error": {"json": {"message": message}}}));
        for (page, login, text) in [
            (error("Unauthorized"), true, "Unauthorized"),
            (error("Granularity <day> & more"), false, "Granularity <day> & more"),
            (error(""), false, "api error"),
            ("<HTML>Sign in</HTML>".into(), true, "login page returned instead of API JSON"),
            (String::new(), false, "empty or non-JSON response"),
            (page(json!({"result": {"data": {}}})), false, "missing usage groups"),
            ("<pre>broken</pre>".into(), false, "unexpected API response"),
        ] {
            match tokens(&page) {
                Err(Failure::Login(message)) => assert_eq!((login, message.as_str()), (true, text)),
                Err(Failure::Other(message)) => assert_eq!((login, message.as_str()), (false, text)),
                _ => panic!("no error for {page}"),
            }
        }
    }

    /// The address carries the escaped request.
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn escapes_the_request() {
        let url = usage_url("a/b", &("S".into(), "E".into()), "week");
        assert!(url.starts_with("https://admin.mistral.ai/api/local-trpc/usage.costTimeseries?input=%7B%22json%22%3A%7B%22start%22%3A%22S%22"));
        assert!(url.contains("%5B%22a%2Fb%22%5D") && url.contains("%22granularity%22%3A%22week%22"));
    }
}
