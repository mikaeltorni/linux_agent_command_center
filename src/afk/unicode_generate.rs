//! Standalone owner for provenanced, interpreter-specific Unicode data generation.

use super::unicode_generate_oracle::{Oracle, VersionReply};
use super::unicode_generate_provenance::{entrypoint, generator};
use super::unicode_generate_records::{build_records, Counts, Records};
use serde::Deserialize;
use sha2::{Digest, Sha256};
use std::collections::BTreeMap;
use std::fs;
use std::io;
use std::path::{Path, PathBuf};

const OPTIONS_ENV: &str = "ACC_AFK_UNICODE_OPTIONS";
const PYTHON_ENV: &str = "ACC_AFK_UNICODE_ORACLE_PYTHON";
const SCRIPT_ENV: &str = "ACC_AFK_UNICODE_ORACLE_SCRIPT";

/// Fully parsed public options supplied by the Python compatibility facade.
#[derive(Deserialize)]
pub struct Options {
    version: String,
    canonical: PathBuf,
    aliases: PathBuf,
    sequences: PathBuf,
    output: PathBuf,
}

/// Verified source and implementation identity embedded in generated data.
struct Provenance {
    version: String,
    python: String,
    hashes: BTreeMap<String, String>,
    generator: String,
    native_generator: String,
    native_entrypoint: String,
}

/// Construct a public invalid-data error.
/// Parameters: message - validation or protocol failure.
/// Returns: an I/O error for the binary entrypoint.
fn invalid(message: impl Into<String>) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, message.into())
}

/// Hash bytes with SHA-256.
/// Parameters: bytes - source or generated content.
/// Returns: lowercase hexadecimal digest.
fn hash_bytes(bytes: &[u8]) -> String {
    format!("{:x}", Sha256::digest(bytes))
}

/// Hash one provenance source file.
/// Parameters: path - source file.
/// Returns: lowercase hexadecimal SHA-256 digest.
fn file_sha256(path: &Path) -> io::Result<String> {
    eprintln!("path={}", path.display());
    let result = hash_bytes(&fs::read(path)?);
    eprintln!("result={result}");
    Ok(result)
}

/// Return the reviewed public-input hashes for one supported Unicode version.
/// Parameters: version - requested Unicode data version.
/// Returns: canonical, alias, and sequence hashes; unknown versions are rejected.
fn expected_hashes(version: &str) -> io::Result<BTreeMap<String, String>> {
    let rows: [(&str, &str); 3] = match version {
        "15.0.0" => [
            (
                "canonical",
                "5c38bc510fdce0134004b163db5fc23a2893d3ad9eaf83d4290055b0bf80d74b",
            ),
            (
                "aliases",
                "3e39509e8fae3e5d50ba73759d0b97194501d14a9c63107a6372a46b38be18e8",
            ),
            (
                "sequences",
                "1d5202155f14841973aa540b1625f4befbde185ac77ce5aceaaaa0501a68bd66",
            ),
        ],
        "15.1.0" => [
            (
                "canonical",
                "967c836f580cce4fed0c1b97a5016ff594141895b311923f93b404421922a4e8",
            ),
            (
                "aliases",
                "fbf0e640bab36e165c4da5b6a98bdd963fcb4f923b5097f26f6f7f18b9678698",
            ),
            (
                "sequences",
                "7700f03419912fc58c26962b6252e2fcac135240a26925440aff6a4c8b714795",
            ),
        ],
        "16.0.0" => [
            (
                "canonical",
                "9c66497df96b5f40e72b3218ad7a05c5816d0c712a83260e7a96a5af42f4d69e",
            ),
            (
                "aliases",
                "9953f0fcebf5ea8091c5c581e4df0e43f20d2533c84ccca7987a9bb819a896a8",
            ),
            (
                "sequences",
                "4ff660cb922480cd5aab9a689b1a6905d0a54575baf9967d0f1e00ac866f04dd",
            ),
        ],
        _ => return Err(invalid(format!("unsupported Unicode version: {version}"))),
    };
    Ok(rows
        .into_iter()
        .map(|(name, hash)| (name.to_string(), hash.to_string()))
        .collect())
}

/// Verify interpreter identity and every public source hash.
/// Parameters: options - parsed paths/version; identity - broker versions; script - facade path.
/// Returns: complete source and implementation provenance.
fn validate_sources(
    options: &Options,
    identity: &VersionReply,
    script: &str,
) -> io::Result<Provenance> {
    eprintln!(
        "args=version={} canonical={} aliases={} sequences={}",
        options.version,
        options.canonical.display(),
        options.aliases.display(),
        options.sequences.display()
    );
    if identity.unicode != options.version {
        return Err(invalid(format!(
            "Python Unicode {} != {}",
            identity.unicode, options.version
        )));
    }
    let paths = [
        ("canonical", &options.canonical),
        ("aliases", &options.aliases),
        ("sequences", &options.sequences),
    ];
    let mut hashes = BTreeMap::new();
    for (name, path) in paths {
        hashes.insert(name.to_string(), file_sha256(path)?);
    }
    if hashes != expected_hashes(&options.version)? {
        return Err(invalid(format!("source hashes differ: {hashes:?}")));
    }
    let result = Provenance {
        version: options.version.clone(),
        python: identity.python.clone(),
        hashes,
        generator: file_sha256(Path::new(script))?,
        native_generator: generator(),
        native_entrypoint: entrypoint(),
    };
    eprintln!(
        "result=<verified Python {} Unicode {}>",
        result.python, result.version
    );
    Ok(result)
}

/// Read official scalar name aliases without applying lookup semantics.
/// Parameters: path - official NameAliases.txt source.
/// Returns: code-point and alias-name pairs.
fn read_aliases(path: &Path) -> io::Result<Vec<(u32, String)>> {
    eprintln!("path={}", path.display());
    let text = fs::read_to_string(path)?;
    let mut result = Vec::new();
    for line in text.lines() {
        if line.is_empty() || line.starts_with('#') {
            continue;
        }
        let fields: Vec<&str> = line.split(';').map(crate::pytext::strip).collect();
        if fields.len() >= 3 {
            let codepoint = u32::from_str_radix(fields[0], 16)
                .map_err(|error| invalid(format!("invalid alias code point: {error}")))?;
            result.push((codepoint, fields[1].to_string()));
        }
    }
    eprintln!("result=<aliases={}>", result.len());
    Ok(result)
}

/// Read official named sequences for rejection verification.
/// Parameters: path - official NamedSequences.txt source.
/// Returns: named-sequence strings.
fn read_sequences(path: &Path) -> io::Result<Vec<String>> {
    eprintln!("path={}", path.display());
    let text = fs::read_to_string(path)?;
    let mut result = Vec::new();
    for line in text.lines() {
        if line.is_empty() || line.starts_with('#') {
            continue;
        }
        let fields: Vec<&str> = line.split(';').map(crate::pytext::strip).collect();
        if fields.len() >= 2 {
            result.push(fields[0].to_string());
        }
    }
    eprintln!("result=<sequences={}>", result.len());
    Ok(result)
}

/// Encode one string with JSON's ordinary string spelling.
/// Parameters: value - ASCII version, Python version, or Unicode name.
/// Returns: quoted JSON string.
fn json_string(value: &str) -> String {
    serde_json::to_string(value).expect("serializing a string cannot fail")
}

/// Encode rejected aliases with Python json.dumps list spacing.
/// Parameters: values - sorted rejected names.
/// Returns: a JSON array string.
fn json_list(values: &[String]) -> String {
    let fields: Vec<String> = values.iter().map(|value| json_string(value)).collect();
    format!("[{}]", fields.join(", "))
}

/// Read a required generation counter.
/// Parameters: counts - generation metadata; key - required counter name.
/// Returns: the counter or an invalid-data error.
fn required_count(counts: &Counts, key: &str) -> io::Result<usize> {
    counts
        .get(key)
        .copied()
        .ok_or_else(|| invalid(format!("missing generation count: {key}")))
}

/// Render Boolean constants with Rust spelling.
/// Parameters: value - derived rule.
/// Returns: true or false.
fn bool_text(value: bool) -> &'static str {
    if value {
        "true"
    } else {
        "false"
    }
}

/// Render provenance-stamped Rust data below the 50 MB generation cap.
/// Parameters: records - derived semantic data; provenance - verified source identity.
/// Returns: generated Rust source text.
fn render_data(records: &Records, provenance: &Provenance) -> io::Result<String> {
    eprintln!(
        "explicit=<count={}> ranges=<count={}>",
        records.explicit.len(),
        records.ranges.len()
    );
    let version = json_string(&provenance.version);
    let python = json_string(&provenance.python);
    let mut lines = vec![
        "// Generated by scripts/generate_afk_unicode_names.py; do not edit.".to_string(),
        format!("// Unicode version: {}; Python {} unicodedata: {} (built-in).", provenance.version, provenance.python, provenance.version),
        format!("// Sources: https://www.unicode.org/Public/{}/ucd/NameAliases.txt and NamedSequences.txt.", provenance.version),
        format!("// Canonical oracle SHA-256: {}", provenance.hashes["canonical"]),
        format!("// NameAliases SHA-256: {}", provenance.hashes["aliases"]),
        format!("// NamedSequences SHA-256: {}", provenance.hashes["sequences"]),
        format!("// Generator SHA-256: {}", provenance.generator),
        format!("// Native generator SHA-256: {}", provenance.native_generator),
        format!("// Native entrypoint SHA-256: {}", provenance.native_entrypoint),
        "// Oracle: exhaustive matching-interpreter ast.literal_eval \\N{name} checks.".to_string(),
        format!("pub const UNICODE_VERSION: &str = {version};"),
        format!("pub const PYTHON_VERSION: &str = {python};"),
        format!("pub const EXPLICIT_NAME_COUNT: usize = {};", records.explicit.len()),
        format!("pub const REJECTED_ALIAS_COUNT: usize = {};", required_count(&records.counts, "aliases_rejected")?),
        format!("pub const REJECTED_SEQUENCE_COUNT: usize = {};", required_count(&records.counts, "sequences_rejected")?),
        format!("pub const CANONICAL_NAME_COUNT: usize = {};", required_count(&records.counts, "canonical")?),
        format!("pub const ALGORITHMIC_RANGE_COUNT: usize = {};", records.ranges.len()),
        format!("pub const HANGUL_NAME_COUNT: usize = {};", required_count(&records.counts, "hangul")?),
        format!("pub const HANGUL_CASE_INSENSITIVE: bool = {};", bool_text(records.hangul_case_insensitive)),
        format!("// Rejected official aliases: {}", json_list(&records.rejected_aliases)),
        "// (name, code point, ASCII-case-insensitive)".to_string(),
        "pub const EXPLICIT_NAMES: &[(&str, u32, bool)] = &[".to_string(),
    ];
    for (name, codepoint, insensitive) in &records.explicit {
        lines.push(format!(
            "    ({}, 0x{codepoint:X}, {}),",
            json_string(name),
            bool_text(*insensitive)
        ));
    }
    lines.push("];\n".to_string());
    lines.push("// (prefix, low, high, canonical suffix width, ASCII-case-insensitive, leading-zero bit mask)".to_string());
    lines.push("pub const ALGORITHMIC_RANGES: &[(&str, u32, u32, u8, bool, u8)] = &[".to_string());
    for (prefix, low, high, width, insensitive, mask) in &records.ranges {
        lines.push(format!(
            "    ({}, 0x{low:X}, 0x{high:X}, {width}, {}, 0x{mask:X}),",
            json_string(prefix),
            bool_text(*insensitive)
        ));
    }
    lines.push("];\n".to_string());
    let result = lines.join("\n");
    if result.len() >= 50_000_000 {
        return Err(invalid(format!(
            "generated data too large: {}",
            result.len()
        )));
    }
    eprintln!("result=<bytes={}>", result.len());
    Ok(result)
}

/// Enforce the reviewed Unicode 15.0 regression counts and rejected set.
/// Parameters: version - generated Unicode version; records - derived semantic data.
/// Returns: None or the baseline regression error.
fn validate_regression(version: &str, records: &Records) -> io::Result<()> {
    if version != "15.0.0" {
        return Ok(());
    }
    let expected = [
        ("canonical", 143041),
        ("canonical_explicit", 32943),
        ("suffixed", 98926),
        ("hangul", 11172),
        ("explicit", 33416),
        ("ranges", 14),
        ("aliases_rejected", 4),
        ("sequences_rejected", 461),
    ];
    for (key, value) in expected {
        let actual = records.counts.get(key).copied();
        if actual != Some(value) {
            return Err(invalid(format!(
                "15.0 regression count {key}: {actual:?} != {value}"
            )));
        }
    }
    if !records.rejected_aliases.is_empty() {
        return Err(invalid(format!(
            "unexpected official rejected aliases: {:?}",
            records.rejected_aliases
        )));
    }
    Ok(())
}

/// Generate and verify one interpreter-specific standalone data file.
/// Parameters: options - parsed public paths/version; python - matching interpreter; script - facade path.
/// Returns: None after the output and oracle complete successfully.
fn generate(options: Options, python: &str, script: &str) -> io::Result<()> {
    let mut oracle = Oracle::new(python, script)?;
    let identity = oracle.version()?;
    let provenance = validate_sources(&options, &identity, script)?;
    let canonical = oracle.canonical(
        options.canonical.to_string_lossy().as_ref(),
        &options.version,
    )?;
    let aliases = read_aliases(&options.aliases)?;
    let sequences = read_sequences(&options.sequences)?;
    let records = build_records(&canonical, &aliases, &sequences, &mut oracle)?;
    validate_regression(&options.version, &records)?;
    let text = render_data(&records, &provenance)?;
    fs::write(&options.output, text.as_bytes())?;
    let digest = hash_bytes(text.as_bytes());
    eprintln!(
        "output={} bytes={} sha256={digest}",
        options.output.display(),
        text.len()
    );
    oracle.close()
}

/// Read one required internal environment variable without dumping its value.
/// Parameters: name - internal variable name.
/// Returns: its value or a missing-variable error.
fn environment(name: &str) -> io::Result<String> {
    eprintln!("name={name}");
    let result = std::env::var(name).map_err(|_| {
        io::Error::new(
            io::ErrorKind::InvalidInput,
            format!("missing internal environment variable: {name}"),
        )
    })?;
    eprintln!("result=<set>");
    Ok(result)
}

/// Read the facade's parsed options and oracle identity from its private environment.
/// Parameters: none; reads the three internal ACC_AFK_UNICODE variables.
/// Returns: None after successful generation.
pub fn generate_from_env() -> io::Result<()> {
    eprintln!("parameters=none");
    let options: Options = serde_json::from_str(&environment(OPTIONS_ENV)?)
        .map_err(|error| invalid(format!("invalid generator options: {error}")))?;
    let python = environment(PYTHON_ENV)?;
    let script = environment(SCRIPT_ENV)?;
    generate(options, &python, &script)?;
    eprintln!("result=<generation complete>");
    Ok(())
}
