//! Shared badge and running-console decisions for one verified poller snapshot.

use super::{nearby, Account};
use serde::Deserialize;
use serde_json::{json, Number, Value};

#[derive(Deserialize)]
pub struct Route {
    current: String,
    preferred: String,
    accounts: Vec<Account>,
    scheduled: Value,
    legacy: bool,
    allow_5h: bool,
    badge: bool,
    restricted: bool,
    source_blocked: bool,
    source_reset: i64,
    queued_until: Number,
    tolerance: i64,
    now: Number,
}

/// Check the active short-window reserve, including the boundary for receivers.
/// Parameters: windows - sanitized quota readings; now - epoch; incoming - receiver check.
/// Returns: whether a qualifying window is low.
pub(super) fn low(windows: &Value, now: f64, incoming: bool) -> bool {
    eprintln!("windows=<redacted> now={now} incoming={incoming}");
    let result = windows.as_array().is_some_and(|rows| {
        rows.iter().any(|w| {
            matches!(w["label"].as_str(), Some("rolling" | "5h"))
                && w["used_percent"].as_f64().is_some_and(|used| {
                    (used > 95.0 && used <= 100.0) || (incoming && used == 95.0)
                })
                && w["resets_at"].as_f64().is_some_and(|reset| reset > now)
        })
    });
    eprintln!("{result}");
    result
}

impl Route {
    /// Find a verified receiver outside the weekly restriction.
    /// Parameters: self - source snapshot; tag - requested badge.
    /// Returns: eligible account if found.
    fn account(&self, tag: &str) -> Option<&Account> {
        eprintln!("self=<redacted> tag=<redacted>");
        let result = self.accounts.iter().find(|a| a.tag == tag && !a.restricted);
        eprintln!("found={}", result.is_some());
        result
    }

    /// Prefer a nearby priority reset and honor waits remembered across refreshes.
    /// Parameters: self - source snapshot; destination - runnable alternate; now - tick epoch.
    /// Returns: priority winner or no destination while waiting.
    fn priority<'a>(&'a self, destination: &'a Account, now: f64) -> Option<&'a Account> {
        eprintln!("self=<redacted> destination=<redacted> now={now}");
        let mut result = Some(destination);
        if let Some(priority) = self.account(&self.preferred).filter(|p| {
            p.tag != destination.tag && destination.codex && self.current.starts_with("CX")
        }) {
            let near = nearby(priority.reset, destination.previous_reset, self.tolerance);
            if !priority.blocked && near {
                result = Some(priority);
            } else if priority.blocked
                && priority.reset as f64 > now
                && ((near && destination.previous_reset as f64 <= now)
                    || destination.remembered == Some(priority.reset))
            {
                result = None;
            }
        }
        eprintln!("selected={}", result.is_some());
        result
    }

    /// Choose a runnable receiver under the source's scheduling mode.
    /// Parameters: self - source snapshot; scheduled - requested badge; rotate - priority fallback; early - short-window trigger; now - epoch.
    /// Returns: verified receiver if runnable.
    fn runnable(&self, scheduled: &str, rotate: bool, early: bool, now: f64) -> Option<&Account> {
        eprintln!("self=<redacted> scheduled=<redacted> rotate={rotate} early={early} now={now}");
        let mut ready = self.accounts.iter().filter(|a| !a.restricted && !a.blocked);
        let mut result = self
            .account(scheduled)
            .filter(|a| a.tag != self.current && !a.blocked);
        if !early && self.restricted {
            result = super::weekly(
                ready.filter_map(|a| Some((a.tag.as_str(), a.balance.as_ref()?, a.instance))),
            )
            .and_then(|tag| self.account(tag));
        } else if !early && self.legacy {
            if rotate {
                result = self
                    .account(&self.preferred)
                    .filter(|p| p.tag != self.current && !p.blocked)
                    .or_else(|| ready.find(|a| a.codex && a.tag != self.current));
            }
            result = result.and_then(|a| self.priority(a, now));
        }
        eprintln!("selected={}", result.is_some());
        result
    }

    /// Look for a reset strictly before both waiting deadlines.
    /// Parameters: self - source snapshot; scheduled - authorized receiver; rotate - allow alternates; now - tick epoch.
    /// Returns: earliest matching exhausted account, preferring the scheduled account on ties.
    fn earlier(&self, scheduled: &str, rotate: bool, now: f64) -> Option<&Account> {
        eprintln!("self=<redacted> scheduled=<redacted> rotate={rotate} now={now}");
        let deadline = self
            .queued_until
            .as_f64()
            .unwrap_or_default()
            .min(self.source_reset as f64);
        let result = self
            .accounts
            .iter()
            .filter(|a| {
                a.codex
                    && a.blocked
                    && !a.restricted
                    && a.tag != self.current
                    && (!self.restricted || a.balance.as_ref().is_some())
                    && (rotate || a.tag == scheduled)
                    && now < a.reset as f64
                    && (a.reset as f64) < deadline
            })
            .min_by_key(|a| (a.reset, a.tag != scheduled));
        eprintln!("selected={}", result.is_some());
        result
    }

    /// Redirect a protected receiver to a healthy preferred or lowest-numbered peer.
    /// Parameters: self - source snapshot; target - original receiver; early - source reserve mode; now - tick epoch.
    /// Returns: safe receiver if available.
    fn redirect<'a>(&'a self, target: &'a Account, early: bool, now: f64) -> Option<&'a Account> {
        eprintln!("self=<redacted> target=<redacted> early={early} now={now}");
        let protected = |a: &Account| a.codex && (early || a.protect) && low(&a.windows, now, true);
        let result = if protected(target) {
            self.accounts
                .iter()
                .filter(|a| {
                    a.codex
                        && a.tag != target.tag
                        && a.tag != self.current
                        && !a.blocked
                        && !a.restricted
                        && !protected(a)
                })
                .min_by_key(|a| (a.tag != self.preferred, a.instance, &a.tag))
        } else {
            Some(target)
        };
        eprintln!("selected={}", result.is_some());
        result
    }

    /// Resolve a source's badge or proposed transfer before any live session effects.
    /// Parameters: self - verified readings, schedule, and pending deadline.
    /// Returns: badge value or transfer tag, absent when disabled or waiting.
    pub(super) fn resolve(&self) -> Option<Value> {
        eprintln!("self=<redacted>");
        let Some(now) = self.now.as_f64() else {
            eprintln!("None");
            return None;
        };
        let tag = match &self.scheduled {
            Value::String(tag) if !tag.is_empty() => tag.clone(),
            Value::Number(id) if id.as_i64().is_some_and(|n| n != 0) => format!("CX{id}"),
            _ => {
                eprintln!("None");
                return None;
            }
        };
        let target = self.account(&tag);
        let cx = self.current.starts_with("CX");
        let early = self.allow_5h && cx && tag.starts_with("CX");
        let rotate = cx && self.legacy && !self.preferred.is_empty() && tag == self.current;
        let result = if !self.legacy && (tag == self.current || target.is_none()) {
            None
        } else if self.badge {
            match target {
                None => Some(self.scheduled.clone()),
                Some(receiver) => self.redirect(receiver, early, now).map(|a| {
                    if a.tag == tag {
                        self.scheduled.clone()
                    } else if cx {
                        json!(a.instance)
                    } else {
                        json!(a.tag)
                    }
                }),
            }
        } else {
            let selected = match self.runnable(&tag, rotate, early, now) {
                Some(a) => self.redirect(a, early, now),
                None if !early && cx && self.source_blocked => self.earlier(&tag, rotate, now),
                None => None,
            };
            let source_low = early
                && self
                    .accounts
                    .iter()
                    .any(|a| a.tag == self.current && low(&a.windows, now, false));
            selected
                .filter(|a| !cx || !a.codex || self.source_blocked || self.restricted || source_low)
                .map(|a| json!(a.tag))
        };
        eprintln!("selected={}", result.is_some());
        result
    }
}
