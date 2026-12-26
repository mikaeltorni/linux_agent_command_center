//! Versioned Python-compatible `\N{...}` Unicode-name lookup.

#[allow(dead_code)]
#[path = "unicode_names_data_15_0.rs"]
mod data_15_0;
#[allow(dead_code)]
#[path = "unicode_names_data_15_1.rs"]
mod data_15_1;
#[allow(dead_code)]
#[path = "unicode_names_data_16_0.rs"]
mod data_16_0;

/// Generated tables and case rules for one supported Python Unicode version.
#[derive(Clone, Copy)]
struct VersionData {
    /// Explicit scalar names and their ASCII case behavior.
    explicit: &'static [(&'static str, u32, bool)],
    /// Algorithmic code-point-suffixed ranges.
    ranges: &'static [(&'static str, u32, u32, u8, bool, u8)],
    /// Whether Hangul names accept ASCII case variations.
    hangul_case_insensitive: bool,
}

/// Select an exact supported table; unknown versions fail closed.
/// Parameters: version - Python unicodedata.unidata_version value.
/// Returns: the matching immutable table, or None for an unknown version.
fn version_data(version: &str) -> Option<VersionData> {
    eprintln!("afk::unicode_names::version_data version={version}");
    let result = match version {
        "15.0.0" => Some(VersionData {
            explicit: data_15_0::EXPLICIT_NAMES,
            ranges: data_15_0::ALGORITHMIC_RANGES,
            hangul_case_insensitive: data_15_0::HANGUL_CASE_INSENSITIVE,
        }),
        "15.1.0" => Some(VersionData {
            explicit: data_15_1::EXPLICIT_NAMES,
            ranges: data_15_1::ALGORITHMIC_RANGES,
            hangul_case_insensitive: data_15_1::HANGUL_CASE_INSENSITIVE,
        }),
        "16.0.0" => Some(VersionData {
            explicit: data_16_0::EXPLICIT_NAMES,
            ranges: data_16_0::ALGORITHMIC_RANGES,
            hangul_case_insensitive: data_16_0::HANGUL_CASE_INSENSITIVE,
        }),
        _ => None,
    };
    eprintln!(
        "afk::unicode_names::version_data matched={}",
        result.is_some()
    );
    result
}

/// Look up one scalar name using the selected Python runtime's literal rules.
/// Parameters: version - Python Unicode data version; name - name without braces.
/// Returns: the named scalar, or None for unknown names and versions.
pub fn lookup(version: &str, name: &str) -> Option<char> {
    eprintln!(
        "afk::unicode_names::lookup version={version} name_bytes={}",
        name.len()
    );
    let data = version_data(version)?;
    let result = lookup_explicit(data.explicit, name)
        .or_else(|| lookup_algorithmic(data.ranges, name))
        .or_else(|| lookup_hangul(name, data.hangul_case_insensitive));
    eprintln!("afk::unicode_names::lookup matched={}", result.is_some());
    result
}

/// Search explicit names, then retry case-insensitive records in uppercase.
/// Parameters: records - generated explicit name records; name - requested name.
/// Returns: the scalar when the exact or permitted case form matches.
fn lookup_explicit(records: &[(&str, u32, bool)], name: &str) -> Option<char> {
    eprintln!(
        "afk::unicode_names::lookup_explicit records={} name_bytes={}",
        records.len(),
        name.len()
    );
    let result = match records.binary_search_by(|(candidate, _, _)| candidate.cmp(&name)) {
        Ok(index) => char::from_u32(records[index].1),
        Err(_) => {
            let uppercase = name.to_ascii_uppercase();
            if uppercase == name {
                None
            } else {
                match records
                    .binary_search_by(|(candidate, _, _)| candidate.cmp(&uppercase.as_str()))
                {
                    Ok(index) if records[index].2 => char::from_u32(records[index].1),
                    _ => None,
                }
            }
        }
    };
    eprintln!(
        "afk::unicode_names::lookup_explicit matched={}",
        result.is_some()
    );
    result
}

/// Look up generated code-point-suffixed ranges and their suffix variants.
/// Parameters: ranges - generated range records; name - requested name.
/// Returns: the scalar in a matching range with an accepted suffix form.
fn lookup_algorithmic(ranges: &[(&str, u32, u32, u8, bool, u8)], name: &str) -> Option<char> {
    eprintln!(
        "afk::unicode_names::lookup_algorithmic ranges={} name_bytes={}",
        ranges.len(),
        name.len()
    );
    let uppercase = name.to_ascii_uppercase();
    let mut result = None;
    for (prefix, low, high, width, insensitive, zero_mask) in ranges {
        let candidate = if *insensitive {
            uppercase.as_str()
        } else {
            name
        };
        let Some(suffix) = candidate
            .strip_prefix(prefix)
            .and_then(|rest| rest.strip_prefix('-'))
        else {
            continue;
        };
        if !suffix.is_ascii() || suffix.len() < usize::from(*width) || suffix.len() > 6 {
            continue;
        }
        let zeros = suffix.len() - usize::from(*width);
        if zeros > 0
            && (zero_mask & (1_u8 << zeros) == 0
                || !suffix.as_bytes()[..zeros].iter().all(|byte| *byte == b'0'))
        {
            continue;
        }
        let digits = &suffix[zeros..];
        if digits.len() != usize::from(*width)
            || !digits
                .bytes()
                .all(|byte| byte.is_ascii_digit() || (b'A'..=b'F').contains(&byte))
        {
            continue;
        }
        let Ok(codepoint) = u32::from_str_radix(digits, 16) else {
            continue;
        };
        if codepoint >= *low && codepoint <= *high {
            result = char::from_u32(codepoint);
            break;
        }
    }
    eprintln!(
        "afk::unicode_names::lookup_algorithmic matched={}",
        result.is_some()
    );
    result
}

/// Decode the standard algorithmic Hangul syllable name.
/// Parameters: name - requested name; insensitive - whether ASCII case is ignored.
/// Returns: the Hangul syllable for an exact canonical decomposition.
fn lookup_hangul(name: &str, insensitive: bool) -> Option<char> {
    eprintln!(
        "afk::unicode_names::lookup_hangul name_bytes={} insensitive={insensitive}",
        name.len()
    );
    const L: [&str; 19] = [
        "G", "GG", "N", "D", "DD", "R", "M", "B", "BB", "S", "SS", "", "J", "JJ", "C", "K", "T",
        "P", "H",
    ];
    const V: [&str; 21] = [
        "A", "AE", "YA", "YAE", "EO", "E", "YEO", "YE", "O", "WA", "WAE", "OE", "YO", "U", "WEO",
        "WE", "WI", "YU", "EU", "YI", "I",
    ];
    const T: [&str; 28] = [
        "", "G", "GG", "GS", "N", "NJ", "NH", "D", "L", "LG", "LM", "LB", "LS", "LT", "LP", "LH",
        "M", "B", "BS", "S", "SS", "NG", "J", "C", "K", "T", "P", "H",
    ];
    let uppercase = name.to_ascii_uppercase();
    let candidate = if insensitive {
        uppercase.as_str()
    } else {
        name
    };
    let Some(suffix) = candidate.strip_prefix("HANGUL SYLLABLE ") else {
        eprintln!("afk::unicode_names::lookup_hangul matched=false");
        return None;
    };
    let mut result = None;
    for (l_index, l_name) in L.iter().enumerate() {
        let Some(after_l) = suffix.strip_prefix(l_name) else {
            continue;
        };
        for (v_index, v_name) in V.iter().enumerate() {
            let Some(after_v) = after_l.strip_prefix(v_name) else {
                continue;
            };
            for (t_index, t_name) in T.iter().enumerate() {
                if after_v == *t_name {
                    let codepoint = 0xAC00 + ((l_index * 21 + v_index) * 28 + t_index) as u32;
                    result = char::from_u32(codepoint);
                    break;
                }
            }
            if result.is_some() {
                break;
            }
        }
        if result.is_some() {
            break;
        }
    }
    eprintln!(
        "afk::unicode_names::lookup_hangul matched={}",
        result.is_some()
    );
    result
}

/// Parse one backslash-N brace escape at a byte position.
/// Parameters: version - Python Unicode data version; text - source text; start - backslash byte position.
/// Returns: the scalar and first byte after the first closing brace, or None for malformed/unknown input.
pub fn parse_named_escape(version: &str, text: &str, start: usize) -> Option<(char, usize)> {
    eprintln!(
        "afk::unicode_names::parse_named_escape version={version} text_bytes={} start={start}",
        text.len()
    );
    let result = (|| {
        let body = text.get(start..)?.strip_prefix("\\N{")?;
        let close = body.find('}')?;
        let name = body.get(..close)?;
        if name.is_empty() {
            return None;
        }
        let character = lookup(version, name)?;
        Some((character, start + 3 + close + 1))
    })();
    eprintln!(
        "afk::unicode_names::parse_named_escape matched={}",
        result.is_some()
    );
    result
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Verify explicit version selection, case rules, and brace boundaries.
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn selects_versioned_python_literal_behavior() {
        eprintln!("parameters=none");
        assert_eq!(lookup("15.0.0", "LATIN SMALL LETTER A"), Some('a'));
        assert_eq!(lookup("15.0.0", "cjk unified ideograph-4e00"), None);
        assert_eq!(lookup("15.1.0", "cjk unified ideograph-4e00"), Some('一'));
        assert_eq!(lookup("15.0.0", "hangul syllable ga"), None);
        assert_eq!(lookup("15.1.0", "hangul syllable ga"), Some('가'));
        assert_eq!(lookup("15.1.0", "EGYPTIAN HIEROGLYPH-13460"), None);
        assert_eq!(
            lookup("16.0.0", "EGYPTIAN HIEROGLYPH-13460"),
            char::from_u32(0x13460)
        );
        assert_eq!(lookup("15.0.0", "KEYCAP DIGIT ZERO"), None);
        assert_eq!(lookup("99.0.0", "LATIN SMALL LETTER A"), None);
        assert_eq!(
            parse_named_escape("15.0.0", "x\\N{LATIN SMALL LETTER A}}y", 1),
            Some(('a', 25))
        );
        assert_eq!(
            parse_named_escape("15.0.0", "\\N{LATIN SMALL LETTER A", 0),
            None
        );
        assert_eq!(parse_named_escape("15.0.0", "\\N{}", 0), None);
        eprintln!("None");
    }
}
