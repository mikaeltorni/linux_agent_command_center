//! Derive versioned Unicode lookup records from matching-interpreter literal oracles.

use super::unicode_generate_oracle::LiteralOracle;
use std::collections::BTreeMap;
use std::io;

const EXTRA_REJECTED_ALIASES: [&str; 4] = [
    "LINE FEED (LF)",
    "FORM FEED (FF)",
    "CARRIAGE RETURN (CR)",
    "NEXT LINE (NEL)",
];

pub(crate) type Counts = BTreeMap<String, usize>;
pub(crate) type ExplicitRecord = (String, u32, bool);
pub(crate) type RangeRecord = (String, u32, u32, u8, bool, u8);

/// One canonical algorithmic name split into its prefix and hexadecimal suffix.
struct Algorithmic {
    codepoint: u32,
    name: String,
    prefix: String,
    suffix: String,
}

/// Case and leading-zero behavior for one algorithmic code point.
struct AlgorithmicRecord {
    codepoint: u32,
    prefix: String,
    width: u8,
    insensitive: bool,
    mask: u8,
}

/// Canonical classification shared by the independent derivation steps.
struct Classification {
    explicit: BTreeMap<String, u32>,
    algorithmic: Vec<Algorithmic>,
    hangul: Vec<(u32, String)>,
    counts: Counts,
}

/// Complete semantic data rendered into a versioned Rust table.
pub(crate) struct Records {
    pub explicit: Vec<ExplicitRecord>,
    pub ranges: Vec<RangeRecord>,
    pub hangul_case_insensitive: bool,
    pub counts: Counts,
    pub rejected_aliases: Vec<String>,
}

/// Construct an invalid-data error with the baseline message.
/// Parameters: message - public validation failure.
/// Returns: an I/O error suitable for the standalone entrypoint.
fn invalid(message: impl Into<String>) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, message.into())
}

/// Increment one public generation counter.
/// Parameters: counts - mutable metadata; key - counter name.
/// Returns: None.
fn increment(counts: &mut Counts, key: &str) {
    *counts.entry(key.to_string()).or_default() += 1;
}

/// Decode one Unicode scalar for comparisons with literal results.
/// Parameters: codepoint - canonical scalar value.
/// Returns: its one-character string or an invalid-data error.
fn character(codepoint: u32) -> io::Result<String> {
    char::from_u32(codepoint)
        .map(|value| value.to_string())
        .ok_or_else(|| invalid(format!("invalid Unicode scalar: {codepoint:X}")))
}

/// Apply Python's alternating uppercase/lowercase variant rule.
/// Parameters: name - ASCII Unicode name.
/// Returns: characters uppercased at even indexes and lowercased at odd indexes.
fn alternating(name: &str) -> String {
    let mut result = String::with_capacity(name.len());
    for (index, value) in name.chars().enumerate() {
        if index % 2 == 0 {
            result.extend(value.to_uppercase());
        } else {
            result.extend(value.to_lowercase());
        }
    }
    result
}

/// Recognize the baseline's uppercase algorithmic suffix form.
/// Parameters: name - canonical name; codepoint - expected scalar value.
/// Returns: a nonempty prefix and 4–6 digit suffix when the suffix equals the code point.
fn algorithmic_parts(name: &str, codepoint: u32) -> Option<(String, String)> {
    let (prefix, suffix) = name.rsplit_once('-')?;
    if prefix.is_empty()
        || !(4..=6).contains(&suffix.len())
        || !suffix
            .bytes()
            .all(|byte| byte.is_ascii_digit() || (b'A'..=b'F').contains(&byte))
    {
        return None;
    }
    (u32::from_str_radix(suffix, 16).ok() == Some(codepoint))
        .then(|| (prefix.to_string(), suffix.to_string()))
}

/// Classify canonical names using literal acceptance and algorithmic suffixes.
/// Parameters: canonical - sorted code-point/name rows; oracle - matching literal evaluator.
/// Returns: explicit names, algorithmic rows, Hangul rows, and counters.
fn classify_canonical(
    canonical: &[(u32, String)],
    oracle: &mut dyn LiteralOracle,
) -> io::Result<Classification> {
    eprintln!("canonical=<count={}>", canonical.len());
    let names: Vec<String> = canonical.iter().map(|row| row.1.clone()).collect();
    let values = oracle.literal_values(&names)?;
    let mut explicit = BTreeMap::new();
    let mut algorithmic = Vec::new();
    let mut hangul = Vec::new();
    let mut counts = Counts::new();
    for ((codepoint, name), value) in canonical.iter().zip(values.iter()) {
        let expected = character(*codepoint)?;
        if value.as_ref() != Some(&expected) {
            return Err(invalid(format!("canonical literal rejected: {name}")));
        }
        increment(&mut counts, "canonical");
        if name.starts_with("HANGUL SYLLABLE ") {
            hangul.push((*codepoint, name.clone()));
            increment(&mut counts, "hangul");
        } else if let Some((prefix, suffix)) = algorithmic_parts(name, *codepoint) {
            algorithmic.push(Algorithmic {
                codepoint: *codepoint,
                name: name.clone(),
                prefix,
                suffix,
            });
            increment(&mut counts, "suffixed");
        } else {
            explicit.insert(name.clone(), *codepoint);
            increment(&mut counts, "canonical_explicit");
        }
    }
    eprintln!(
        "result=<explicit={} algorithmic={} hangul={}>",
        explicit.len(),
        algorithmic.len(),
        hangul.len()
    );
    Ok(Classification {
        explicit,
        algorithmic,
        hangul,
        counts,
    })
}

/// Merge accepted scalar aliases and verify rejected official families.
/// Parameters: explicit - mutable explicit mapping; aliases - scalar rows; sequences - named sequences;
///     counts - mutable metadata; oracle - matching literal evaluator.
/// Returns: sorted officially rejected alias names.
fn merge_aliases(
    explicit: &mut BTreeMap<String, u32>,
    aliases: &[(u32, String)],
    sequences: &[String],
    counts: &mut Counts,
    oracle: &mut dyn LiteralOracle,
) -> io::Result<Vec<String>> {
    eprintln!(
        "aliases=<count={}> sequences=<count={}>",
        aliases.len(),
        sequences.len()
    );
    let names: Vec<String> = aliases.iter().map(|row| row.1.clone()).collect();
    let values = oracle.literal_values(&names)?;
    let mut rejected = Vec::new();
    for ((codepoint, name), value) in aliases.iter().zip(values.iter()) {
        if value.is_none() {
            rejected.push(name.clone());
            continue;
        }
        let expected = character(*codepoint)?;
        if value.as_ref() != Some(&expected) {
            return Err(invalid(format!("alias value mismatch: {name}")));
        }
        if explicit.get(name).is_some_and(|saved| saved != codepoint) {
            return Err(invalid(format!("alias code-point conflict: {name}")));
        }
        explicit.insert(name.clone(), *codepoint);
        increment(counts, "aliases_accepted");
    }
    if oracle
        .literal_values(sequences)?
        .iter()
        .any(|value| value.is_some())
    {
        return Err(invalid(
            "a named sequence was accepted by a Python string literal",
        ));
    }
    let extra: Vec<String> = EXTRA_REJECTED_ALIASES
        .iter()
        .map(|name| name.to_string())
        .collect();
    if oracle
        .literal_values(&extra)?
        .iter()
        .any(|value| value.is_some())
    {
        return Err(invalid("a reviewed control alias was accepted"));
    }
    counts.insert(
        "aliases_rejected".into(),
        rejected.len() + EXTRA_REJECTED_ALIASES.len(),
    );
    counts.insert("sequences_rejected".into(), sequences.len());
    rejected.sort();
    eprintln!("result=<rejected={}>", rejected.len());
    Ok(rejected)
}

/// Derive explicit-name ASCII case behavior from literal variants.
/// Parameters: explicit - accepted name/code-point mapping; oracle - matching literal evaluator.
/// Returns: sorted name, code-point, and case-insensitive records.
fn explicit_case_records(
    explicit: &BTreeMap<String, u32>,
    oracle: &mut dyn LiteralOracle,
) -> io::Result<Vec<ExplicitRecord>> {
    eprintln!("explicit=<count={}>", explicit.len());
    let names: Vec<String> = explicit.keys().cloned().collect();
    let lower_names: Vec<String> = names.iter().map(|name| name.to_lowercase()).collect();
    let alternating_names: Vec<String> = names.iter().map(|name| alternating(name)).collect();
    let lower = oracle.literal_values(&lower_names)?;
    let mixed = oracle.literal_values(&alternating_names)?;
    let mut result = Vec::with_capacity(names.len());
    for (index, (name, codepoint)) in explicit.iter().enumerate() {
        let expected = character(*codepoint)?;
        let insensitive = lower[index].as_ref() == Some(&expected);
        if (mixed[index].as_ref() == Some(&expected)) != insensitive {
            return Err(invalid(format!(
                "explicit mixed-case rule is not representable: {name}"
            )));
        }
        result.push((name.clone(), *codepoint, insensitive));
    }
    eprintln!("result=<explicit_records={}>", result.len());
    Ok(result)
}

/// Derive algorithmic-family case rules from four literal variants per row.
/// Parameters: algorithmic - classified rows; oracle - matching literal evaluator.
/// Returns: records with case rules and initially empty leading-zero masks.
fn algorithmic_case_records(
    algorithmic: &[Algorithmic],
    oracle: &mut dyn LiteralOracle,
) -> io::Result<Vec<AlgorithmicRecord>> {
    eprintln!("algorithmic=<count={}>", algorithmic.len());
    let mut variants = Vec::with_capacity(algorithmic.len() * 4);
    for row in algorithmic {
        variants.extend([
            format!("{}-{}", row.prefix.to_lowercase(), row.suffix),
            row.name.to_lowercase(),
            format!("{}-{}", row.prefix, row.suffix.to_lowercase()),
            alternating(&row.name),
        ]);
    }
    let values = oracle.literal_values(&variants)?;
    let mut result = Vec::with_capacity(algorithmic.len());
    for (index, row) in algorithmic.iter().enumerate() {
        let expected = character(row.codepoint)?;
        let prefix_lower = &values[index * 4];
        let whole_lower = &values[index * 4 + 1];
        let suffix_lower = &values[index * 4 + 2];
        let mixed = &values[index * 4 + 3];
        let insensitive = prefix_lower.as_ref() == Some(&expected);
        let expected_lower = insensitive.then(|| expected.clone());
        let expected_suffix =
            (insensitive || row.suffix.to_lowercase() == row.suffix).then(|| expected.clone());
        if whole_lower != &expected_lower
            || suffix_lower != &expected_suffix
            || (mixed.as_ref() == Some(&expected)) != insensitive
        {
            return Err(invalid(format!(
                "algorithmic case rule is not representable: {}",
                row.name
            )));
        }
        result.push(AlgorithmicRecord {
            codepoint: row.codepoint,
            prefix: row.prefix.clone(),
            width: row.suffix.len() as u8,
            insensitive,
            mask: 0,
        });
    }
    eprintln!("result=<algorithmic_records={}>", result.len());
    Ok(result)
}

/// Apply exhaustively observed algorithmic leading-zero acceptance masks.
/// Parameters: algorithmic - classified rows; records - mutable case records; oracle - literal evaluator.
/// Returns: None; masks are updated in place.
fn apply_leading_zero_rules(
    algorithmic: &[Algorithmic],
    records: &mut [AlgorithmicRecord],
    oracle: &mut dyn LiteralOracle,
) -> io::Result<()> {
    eprintln!(
        "algorithmic=<count={}> records=<count={}>",
        algorithmic.len(),
        records.len()
    );
    let mut names = Vec::new();
    let mut references = Vec::new();
    for (index, row) in algorithmic.iter().enumerate() {
        for zeros in 1..7 - row.suffix.len() {
            names.push(format!(
                "{}-{}{}",
                row.prefix,
                "0".repeat(zeros),
                row.suffix
            ));
            references.push((index, zeros));
        }
    }
    let values = oracle.literal_values(&names)?;
    for ((index, zeros), value) in references.iter().zip(values.iter()) {
        let row = &algorithmic[*index];
        let expected = character(row.codepoint)?;
        if value.as_ref() == Some(&expected) {
            records[*index].mask |= 1u8 << zeros;
        } else if value.is_some() {
            return Err(invalid(format!(
                "leading-zero value mismatch: {}",
                row.name
            )));
        }
    }
    eprintln!("result=<records={}>", records.len());
    Ok(())
}

/// Derive the uniform Hangul ASCII case rule from literal variants.
/// Parameters: hangul - canonical Hangul rows; oracle - matching literal evaluator.
/// Returns: true when lowercase and alternating forms are accepted.
fn hangul_case_rule(hangul: &[(u32, String)], oracle: &mut dyn LiteralOracle) -> io::Result<bool> {
    eprintln!("hangul=<count={}>", hangul.len());
    let names: Vec<String> = hangul.iter().map(|row| row.1.clone()).collect();
    let lower_names: Vec<String> = names.iter().map(|name| name.to_lowercase()).collect();
    let mixed_names: Vec<String> = names.iter().map(|name| alternating(name)).collect();
    let lower = oracle.literal_values(&lower_names)?;
    let mixed = oracle.literal_values(&mixed_names)?;
    let mut rules = std::collections::BTreeSet::new();
    for (index, (codepoint, name)) in hangul.iter().enumerate() {
        let expected = character(*codepoint)?;
        let insensitive = lower[index].as_ref() == Some(&expected);
        if (mixed[index].as_ref() == Some(&expected)) != insensitive {
            return Err(invalid(format!(
                "Hangul mixed-case rule is not representable: {name}"
            )));
        }
        rules.insert(insensitive);
    }
    if rules.len() != 1 {
        return Err(invalid("Hangul case rule is not uniform"));
    }
    let result = rules.pop_first().unwrap_or(false);
    eprintln!("result=<hangul_case_insensitive={result}>");
    Ok(result)
}

/// Group adjacent algorithmic code points with identical rules.
/// Parameters: records - derived algorithmic records.
/// Returns: sorted prefix, low, high, width, case-rule, and zero-mask ranges.
fn group_algorithmic_ranges(records: Vec<AlgorithmicRecord>) -> Vec<RangeRecord> {
    eprintln!("records=<count={}>", records.len());
    let mut groups: BTreeMap<(String, u8, bool, u8), Vec<u32>> = BTreeMap::new();
    for record in records {
        groups
            .entry((record.prefix, record.width, record.insensitive, record.mask))
            .or_default()
            .push(record.codepoint);
    }
    let mut ranges = Vec::new();
    for ((prefix, width, insensitive, mask), mut values) in groups {
        values.sort_unstable();
        let mut low = values[0];
        let mut previous = low;
        for codepoint in values.into_iter().skip(1) {
            if codepoint != previous + 1 {
                ranges.push((prefix.clone(), low, previous, width, insensitive, mask));
                low = codepoint;
            }
            previous = codepoint;
        }
        ranges.push((prefix, low, previous, width, insensitive, mask));
    }
    ranges.sort_by(|left, right| {
        left.0
            .cmp(&right.0)
            .then(left.1.cmp(&right.1))
            .then(left.3.cmp(&right.3))
    });
    eprintln!("result=<ranges={}>", ranges.len());
    ranges
}

/// Derive all semantic records solely from matching literal oracles.
/// Parameters: canonical - canonical rows; aliases - scalar aliases; sequences - named sequences;
///     oracle - matching literal evaluator.
/// Returns: explicit records, ranges, Hangul rule, counters, and rejected aliases.
pub(crate) fn build_records(
    canonical: &[(u32, String)],
    aliases: &[(u32, String)],
    sequences: &[String],
    oracle: &mut dyn LiteralOracle,
) -> io::Result<Records> {
    eprintln!(
        "canonical=<count={}> aliases=<count={}> sequences=<count={}>",
        canonical.len(),
        aliases.len(),
        sequences.len()
    );
    let Classification {
        mut explicit,
        algorithmic,
        hangul,
        mut counts,
    } = classify_canonical(canonical, oracle)?;
    let rejected_aliases = merge_aliases(&mut explicit, aliases, sequences, &mut counts, oracle)?;
    let explicit = explicit_case_records(&explicit, oracle)?;
    let algorithmic_records = algorithmic_case_records(&algorithmic, oracle)?;
    let mut algorithmic_records = algorithmic_records;
    apply_leading_zero_rules(&algorithmic, &mut algorithmic_records, oracle)?;
    let hangul_case_insensitive = hangul_case_rule(&hangul, oracle)?;
    let ranges = group_algorithmic_ranges(algorithmic_records);
    counts.insert("explicit".into(), explicit.len());
    counts.insert("ranges".into(), ranges.len());
    eprintln!(
        "result=<explicit={} ranges={} hangul_case_insensitive={hangul_case_insensitive}>",
        explicit.len(),
        ranges.len()
    );
    Ok(Records {
        explicit,
        ranges,
        hangul_case_insensitive,
        counts,
        rejected_aliases,
    })
}
