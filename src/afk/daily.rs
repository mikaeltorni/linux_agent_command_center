//! Daily activity popup data.
use super::presence::compact;
use serde::Serialize;
use serde_json::Value;
use std::collections::{BTreeMap, BTreeSet};
use std::path::Path;

#[derive(Serialize)]
pub struct Harness<'a> {
    kind: &'a str,
    seconds: f64,
    label: &'a str,
    color: &'a str,
    estimated: bool,
    tokens: i64,
    commits: Option<i64>,
    commits_estimated: bool,
}

/// Divide commits by runtime or token use, resolving ties by harness name.
/// Parameters: rows - alphabetically ordered harnesses, total - commits made that day.
/// Returns: None.
fn distribute(rows: &mut [Harness], total: i64) {
    eprintln!("rows=<redacted> total={total}");
    let by_time = rows.iter().any(|r| r.seconds > 0.);
    let weight = |r: &Harness| {
        if by_time {
            r.seconds.max(0.)
        } else {
            r.tokens as f64
        }
    };
    let sum: f64 = rows.iter().map(weight).sum();
    if sum > 0. {
        let mut left = total;
        let mut fractions = Vec::new();
        for (index, row) in rows.iter_mut().enumerate() {
            let share = total as f64 * weight(row) / sum;
            row.commits = Some(share as i64);
            row.commits_estimated = total > 0;
            left -= share as i64;
            fractions.push((index, share.fract()));
        }
        fractions.sort_by(|a, b| b.1.total_cmp(&a.1));
        for (index, _) in fractions.into_iter().take(left.max(0) as usize) {
            rows[index].commits = rows[index].commits.map(|n| n + 1);
        }
    }
    eprintln!("result=()");
}

/// Normalize a daily count.
/// Parameters: value - published numeric field.
/// Returns: nonnegative whole count.
fn count(value: &Value) -> i64 {
    eprintln!("value=<numeric field>");
    let result = value
        .as_i64()
        .unwrap_or_else(|| value.as_f64().unwrap_or_default() as i64)
        .max(0);
    eprintln!("result={result}");
    result
}

/// Rank harnesses by time and token use.
/// Parameters: activity - publication, day - selected date.
/// Returns: rows with estimated commit shares.
pub fn harnesses<'a>(activity: &'a Value, day: &str) -> Vec<Harness<'a>> {
    eprintln!("activity=<redacted> day={day}");
    let daily = &activity["daily"];
    let times = &daily["runtime_by_harness"][day];
    let tokens = &daily["tokens_by_harness"];
    let mut kinds: BTreeSet<_> = times
        .as_object()
        .into_iter()
        .flat_map(|m| m.keys())
        .collect();
    for (kind, days) in tokens.as_object().into_iter().flatten() {
        if days[day].as_f64().unwrap_or_default() != 0. {
            kinds.insert(kind);
        }
    }
    let mut rows: Vec<_> = kinds
        .into_iter()
        .map(|kind| {
            let cell = &times[kind];
            Harness {
                kind: kind.as_str(),
                seconds: cell["seconds"].as_f64().unwrap_or_default(),
                label: cell["label"].as_str().unwrap_or_default(),
                color: cell["color"]
                    .as_str()
                    .filter(|s| !s.is_empty())
                    .unwrap_or("#8ca3bb"),
                estimated: cell["estimated"] == true,
                tokens: count(&tokens[kind][day]),
                commits: None,
                commits_estimated: false,
            }
        })
        .collect();
    distribute(&mut rows, count(&daily["commits"][day]));
    rows.sort_by(|a, b| {
        b.seconds
            .total_cmp(&a.seconds)
            .then(b.tokens.cmp(&a.tokens))
    });
    eprintln!("result=<redacted harnesses> count={}", rows.len());
    rows
}

#[derive(Serialize)]
pub struct Stars<'a> {
    repo: &'a str,
    added: Vec<&'a str>,
    removed: Vec<&'a str>,
}

/// Select projects with named star changes.
/// Parameters: activity - publication, day - selected date.
/// Returns: actors ordered by project path then name.
pub fn stars<'a>(activity: &'a Value, day: &str) -> Vec<Stars<'a>> {
    eprintln!("activity=<redacted> day={day}");
    let projects: BTreeMap<_, _> = activity["projects"]
        .as_object()
        .into_iter()
        .flatten()
        .collect();
    let mut result = Vec::new();
    for (path, project) in projects {
        let entry = &project["star_actors"][day];
        let actors = |key: &str| {
            let mut names: Vec<_> = entry[key]
                .as_array()
                .into_iter()
                .flatten()
                .filter_map(Value::as_str)
                .filter(|s| !s.is_empty())
                .collect();
            names.sort_unstable();
            names
        };
        let added = actors("added");
        let removed = actors("removed");
        if !added.is_empty() || !removed.is_empty() {
            let repo = project["slug"]
                .as_str()
                .map(str::trim)
                .filter(|s| !s.is_empty())
                .or_else(|| Path::new(path).file_name()?.to_str())
                .unwrap_or(path);
            result.push(Stars {
                repo,
                added,
                removed,
            });
        }
    }
    eprintln!("result=<redacted projects> count={}", result.len());
    result
}

/// Compose colored popup rows using the localized date heading.
/// Parameters: activity - publication, day - selected date, header - localized heading.
/// Returns: text, color and boldness for each line.
pub fn lines<'a>(activity: &'a Value, day: &str, header: String) -> Vec<(String, &'a str, bool)> {
    eprintln!("activity=<redacted> day={day} header={header}");
    let daily = &activity["daily"];
    let commits = count(&daily["commits"][day]);
    let tokens = count(&daily["tokens"][day]);
    let time = daily["runtime"][day]["label"].as_str().unwrap_or_default();
    let mut result = vec![(header, "#f2f7ff", true)];
    if commits > 0 || tokens > 0 || !time.is_empty() {
        let mut totals = format!("commits {commits}  ·  tokens {}", compact(tokens));
        if !time.is_empty() {
            totals.push_str(&format!("  ·  time {time}"));
        }
        result.push((totals, "#c0e1d6", false));
    } else {
        result.push(("no activity recorded".into(), "#7d9aab", false));
    }
    for star in stars(activity, day) {
        if !star.added.is_empty() {
            result.push((
                format!("★ {}  +{}", star.repo, star.added.join(", +")),
                "#f6cf53",
                false,
            ));
        }
        if !star.removed.is_empty() {
            result.push((
                format!("✖ {}  -{}", star.repo, star.removed.join(", -")),
                "#ff6b6b",
                false,
            ));
        }
    }
    let rows = harnesses(activity, day);
    if !rows.is_empty() {
        result.push((
            "HARNESS   TIME      TOKENS   COMMITS".into(),
            "#7d9aab",
            true,
        ));
    }
    for row in rows {
        let commits = row
            .commits
            .map(|n| format!("~{n}"))
            .unwrap_or_else(|| "—".into());
        let label = if row.label.is_empty() {
            "0s"
        } else {
            row.label
        };
        result.push((
            format!(
                "{:<8} {label:>8}  {:>7}  {commits:>7}",
                row.kind.to_uppercase(),
                compact(row.tokens)
            ),
            row.color,
            false,
        ));
    }
    eprintln!("result=<redacted popup> count={}", result.len());
    result
}
