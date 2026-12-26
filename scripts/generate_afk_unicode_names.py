"""Generate versioned Rust data for Python-compatible named Unicode escapes."""

import argparse
import ast
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re
import sys
import unicodedata


VERSIONS = ("15.0.0", "15.1.0", "16.0.0")
EXTRA_REJECTED_ALIASES = (
    "LINE FEED (LF)",
    "FORM FEED (FF)",
    "CARRIAGE RETURN (CR)",
    "NEXT LINE (NEL)",
)
EXPECTED_HASHES = {
    "15.0.0": {
        "aliases": "3e39509e8fae3e5d50ba73759d0b97194501d14a9c63107a6372a46b38be18e8",
        "sequences": "1d5202155f14841973aa540b1625f4befbde185ac77ce5aceaaaa0501a68bd66",
        "canonical": "5c38bc510fdce0134004b163db5fc23a2893d3ad9eaf83d4290055b0bf80d74b",
    },
    "15.1.0": {
        "aliases": "fbf0e640bab36e165c4da5b6a98bdd963fcb4f923b5097f26f6f7f18b9678698",
        "sequences": "7700f03419912fc58c26962b6252e2fcac135240a26925440aff6a4c8b714795",
        "canonical": "967c836f580cce4fed0c1b97a5016ff594141895b311923f93b404421922a4e8",
    },
    "16.0.0": {
        "aliases": "9953f0fcebf5ea8091c5c581e4df0e43f20d2533c84ccca7987a9bb819a896a8",
        "sequences": "4ff660cb922480cd5aab9a689b1a6905d0a54575baf9967d0f1e00ac866f04dd",
        "canonical": "9c66497df96b5f40e72b3218ad7a05c5816d0c712a83260e7a96a5af42f4d69e",
    },
}


def parse_args(argv):
    """Parse the interpreter-specific source and output arguments.

    Parameters: argv - command-line arguments after the program name.
    Returns: parsed generator arguments.
    """
    print(f"argv={argv}")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", choices=VERSIONS, required=True)
    parser.add_argument("--canonical", type=Path, required=True)
    parser.add_argument("--aliases", type=Path, required=True)
    parser.add_argument("--sequences", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    result = parser.parse_args(argv)
    print(f"result=version={result.version} output={result.output}")
    return result


def file_sha256(path):
    """Return the SHA-256 digest of one provenance source.

    Parameters: path - source file to hash.
    Returns: lowercase hexadecimal SHA-256 digest.
    """
    print(f"path={path}")
    result = hashlib.sha256(path.read_bytes()).hexdigest()
    print(f"result={result}")
    return result


def validate_sources(args):
    """Verify the interpreter, canonical oracle, and official source hashes.

    Parameters: args - parsed generator arguments.
    Returns: provenance metadata for embedding in the generated Rust file.
    """
    print(f"args=version={args.version} canonical={args.canonical} aliases={args.aliases} sequences={args.sequences}")
    if unicodedata.unidata_version != args.version:
        raise ValueError(f"Python Unicode {unicodedata.unidata_version} != {args.version}")
    paths = {"canonical": args.canonical, "aliases": args.aliases, "sequences": args.sequences}
    hashes = {name: file_sha256(path) for name, path in paths.items()}
    if hashes != EXPECTED_HASHES[args.version]:
        raise ValueError(f"source hashes differ: {hashes}")
    result = {
        "version": args.version,
        "python": sys.version.split()[0],
        "hashes": hashes,
        "generator": file_sha256(Path(__file__).resolve()),
    }
    print(f"result=<verified Python {result['python']} Unicode {args.version}>")
    return result


def read_canonical(path, version):
    """Read and independently regenerate the canonical code-point/name oracle.

    Parameters: path - canonical TSV from the matching interpreter; version - expected Unicode version.
    Returns: sorted (code point, canonical name) pairs.
    """
    print(f"path={path} version={version}")
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        code, name = line.split("\t", 1)
        rows.append((int(code, 16), name))
    expected = []
    for codepoint in range(0x110000):
        name = unicodedata.name(chr(codepoint), None)
        if name is not None:
            expected.append((codepoint, name))
    if rows != expected:
        raise ValueError("canonical TSV differs from this interpreter's unicodedata")
    result = rows
    print(f"result=<canonical={len(result)}>")
    return result


def read_aliases(path):
    """Read official scalar name aliases without applying lookup semantics.

    Parameters: path - official NameAliases.txt source.
    Returns: (code point, alias name) pairs.
    """
    print(f"path={path}")
    result = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        fields = [field.strip() for field in line.split(";")]
        if len(fields) >= 3:
            result.append((int(fields[0], 16), fields[1]))
    print(f"result=<aliases={len(result)}>")
    return result


def read_sequences(path):
    """Read official named sequences for rejection verification.

    Parameters: path - official NamedSequences.txt source.
    Returns: named-sequence strings.
    """
    print(f"path={path}")
    result = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        fields = [field.strip() for field in line.split(";")]
        if len(fields) >= 2:
            result.append(fields[0])
    print(f"result=<sequences={len(result)}>")
    return result


def oracle_values(names):
    """Evaluate a batch with the matching Python string-literal parser.

    Parameters: names - sequence of names without\\N braces.
    Returns: decoded strings or None for each rejected name.
    """
    print(f"names=<batch count={len(names)}>")
    result = []
    for name in names:
        try:
            value = ast.literal_eval("'\\N{" + name + "}'")
        except (ValueError, SyntaxError, KeyError):
            value = None
        result.append(value)
    accepted = sum(value is not None for value in result)
    print(f"result=<batch={len(result)} accepted={accepted}>")
    return result


def classify_canonical(canonical):
    """Classify canonical names using the matching literal oracle.

    Parameters: canonical - canonical (code point, name) pairs.
    Returns: explicit mapping, algorithmic rows, Hangul rows, and counts.
    """
    print(f"canonical=<count={len(canonical)}>")
    canonical_values = oracle_values([name for _, name in canonical])
    explicit = {}
    algorithmic = []
    hangul = []
    counts = Counter()
    for (codepoint, name), value in zip(canonical, canonical_values):
        if value != chr(codepoint):
            raise ValueError(f"canonical literal rejected: {name}")
        counts["canonical"] += 1
        if name.startswith("HANGUL SYLLABLE "):
            hangul.append((codepoint, name))
            counts["hangul"] += 1
            continue
        match = re.fullmatch(r"(.+)-([0-9A-F]{4,6})", name)
        if match and int(match.group(2), 16) == codepoint:
            algorithmic.append((codepoint, name, match.group(1), match.group(2)))
            counts["suffixed"] += 1
        else:
            explicit[name] = codepoint
            counts["canonical_explicit"] += 1
    result = (explicit, algorithmic, hangul, counts)
    print(f"result=<explicit={len(explicit)} algorithmic={len(algorithmic)} hangul={len(hangul)}>")
    return result


def merge_aliases(explicit, aliases, sequences, counts):
    """Merge accepted scalar aliases and verify rejected name families.

    Parameters: explicit - mutable explicit mapping; aliases - scalar aliases; sequences - named sequences; counts - mutable count metadata.
    Returns: sorted rejected official alias names.
    """
    print(f"aliases=<count={len(aliases)}> sequences=<count={len(sequences)}>")
    alias_values = oracle_values([name for _, name in aliases])
    rejected_aliases = []
    for (codepoint, name), value in zip(aliases, alias_values):
        if value is None:
            rejected_aliases.append(name)
            continue
        if value != chr(codepoint):
            raise ValueError(f"alias value mismatch: {name}")
        if name in explicit and explicit[name] != codepoint:
            raise ValueError(f"alias code-point conflict: {name}")
        explicit[name] = codepoint
        counts["aliases_accepted"] += 1
    if any(value is not None for value in oracle_values(sequences)):
        raise ValueError("a named sequence was accepted by a Python string literal")
    if any(value is not None for value in oracle_values(list(EXTRA_REJECTED_ALIASES))):
        raise ValueError("a reviewed control alias was accepted")
    counts["aliases_rejected"] = len(rejected_aliases) + len(EXTRA_REJECTED_ALIASES)
    counts["sequences_rejected"] = len(sequences)
    result = sorted(rejected_aliases)
    print(f"result=<rejected={len(result)}>")
    return result


def explicit_case_records(explicit):
    """Derive explicit-name ASCII case behavior from literal variants.

    Parameters: explicit - accepted explicit name/code-point mapping.
    Returns: sorted (name, code point, case-insensitive) records.
    """
    print(f"explicit=<count={len(explicit)}>")
    explicit_items = sorted(explicit.items())
    explicit_names = [name for name, _ in explicit_items]
    lower_values = oracle_values([name.lower() for name in explicit_names])
    alternating_names = ["".join(char.lower() if index % 2 else char.upper() for index, char in enumerate(name)) for name in explicit_names]
    alternating_values = oracle_values(alternating_names)
    explicit_records = []
    for (name, codepoint), lower, alternating in zip(explicit_items, lower_values, alternating_values):
        expected = chr(codepoint)
        insensitive = lower == expected
        if (alternating == expected) != insensitive:
            raise ValueError(f"explicit mixed-case rule is not representable: {name}")
        explicit_records.append((name, codepoint, insensitive))
    result = explicit_records
    print(f"result=<explicit_records={len(result)}>")
    return result


def algorithmic_case_records(algorithmic):
    """Derive algorithmic-family case rules from literal variants.

    Parameters: algorithmic - classified (code point, name, prefix, suffix) rows.
    Returns: mutable records with zero leading-zero masks initially.
    """
    print(f"algorithmic=<count={len(algorithmic)}>")
    algorithmic_variants = []
    for codepoint, name, prefix, suffix in algorithmic:
        algorithmic_variants.extend((prefix.lower() + "-" + suffix, name.lower(), prefix + "-" + suffix.lower(), "".join(char.lower() if index % 2 else char.upper() for index, char in enumerate(name))))
    variant_values = oracle_values(algorithmic_variants)
    algorithmic_records = []
    for index, (codepoint, name, prefix, suffix) in enumerate(algorithmic):
        expected = chr(codepoint)
        prefix_lower, whole_lower, suffix_lower, alternating = variant_values[index * 4:index * 4 + 4]
        insensitive = prefix_lower == expected
        expected_lower = expected if insensitive else None
        expected_suffix_lower = expected if insensitive or suffix.lower() == suffix else None
        if whole_lower != expected_lower or suffix_lower != expected_suffix_lower or (alternating == expected) != insensitive:
            raise ValueError(f"algorithmic case rule is not representable: {name}")
        algorithmic_records.append([codepoint, prefix, len(suffix), insensitive, 0])
    result = algorithmic_records
    print(f"result=<algorithmic_records={len(result)}>")
    return result


def apply_leading_zero_rules(algorithmic, records):
    """Apply exhaustively observed algorithmic leading-zero acceptance masks.

    Parameters: algorithmic - classified algorithmic rows; records - mutable records from algorithmic_case_records.
    Returns: the same records with leading-zero masks populated.
    """
    print(f"algorithmic=<count={len(algorithmic)}> records=<count={len(records)}>")
    zero_names = []
    zero_references = []
    for index, (codepoint, name, prefix, suffix) in enumerate(algorithmic):
        for zeros in range(1, 7 - len(suffix)):
            zero_names.append(prefix + "-" + "0" * zeros + suffix)
            zero_references.append((index, zeros))
    zero_values = oracle_values(zero_names)
    for (index, zeros), value in zip(zero_references, zero_values):
        codepoint = algorithmic[index][0]
        if value == chr(codepoint):
            records[index][4] |= 1 << zeros
        elif value is not None:
            raise ValueError(f"leading-zero value mismatch: {algorithmic[index][1]}")
    print(f"result=<records={len(records)}>")
    return records


def hangul_case_rule(hangul):
    """Derive the uniform Hangul ASCII case rule from literal variants.

    Parameters: hangul - canonical (code point, Hangul name) rows.
    Returns: True when lowercase and alternating-case forms are accepted.
    """
    print(f"hangul=<count={len(hangul)}>")
    hangul_lower = oracle_values([name.lower() for _, name in hangul])
    hangul_alternating = oracle_values(["".join(char.lower() if index % 2 else char.upper() for index, char in enumerate(name)) for _, name in hangul])
    hangul_rules = set()
    for (codepoint, name), lower, alternating in zip(hangul, hangul_lower, hangul_alternating):
        expected = chr(codepoint)
        insensitive = lower == expected
        if (alternating == expected) != insensitive:
            raise ValueError(f"Hangul mixed-case rule is not representable: {name}")
        hangul_rules.add(insensitive)
    if len(hangul_rules) != 1:
        raise ValueError(f"Hangul case rule is not uniform: {hangul_rules}")
    result = hangul_rules.pop()
    print(f"result=<hangul_case_insensitive={result}>")
    return result


def group_algorithmic_ranges(records):
    """Group algorithmic records into contiguous ranges with identical rules.

    Parameters: records - algorithmic records with case and leading-zero rules.
    Returns: sorted (prefix, low, high, width, case rule, zero mask) ranges.
    """
    print(f"records=<count={len(records)}>")
    groups = defaultdict(list)
    for codepoint, prefix, width, insensitive, mask in records:
        groups[(prefix, width, insensitive, mask)].append(codepoint)
    ranges = []
    for (prefix, width, insensitive, mask), values in sorted(groups.items()):
        values.sort()
        low = previous = values[0]
        for codepoint in values[1:]:
            if codepoint != previous + 1:
                ranges.append((prefix, low, previous, width, insensitive, mask))
                low = codepoint
            previous = codepoint
        ranges.append((prefix, low, previous, width, insensitive, mask))
    ranges.sort(key=lambda row: (row[0], row[1], row[3]))
    result = ranges
    print(f"result=<ranges={len(result)}>")
    return result


def build_records(canonical, aliases, sequences):
    """Derive explicit, range, and Hangul records solely from literal oracles.

    Parameters: canonical - canonical pairs; aliases - scalar aliases; sequences - named sequences.
    Returns: explicit records, range records, Hangul case rule, and count metadata.
    """
    print(f"canonical=<count={len(canonical)}> aliases=<count={len(aliases)}> sequences=<count={len(sequences)}>")
    explicit, algorithmic, hangul, counts = classify_canonical(canonical)
    rejected_aliases = merge_aliases(explicit, aliases, sequences, counts)
    explicit_records = explicit_case_records(explicit)
    algorithmic_records = algorithmic_case_records(algorithmic)
    algorithmic_records = apply_leading_zero_rules(algorithmic, algorithmic_records)
    hangul_case_insensitive = hangul_case_rule(hangul)
    ranges = group_algorithmic_ranges(algorithmic_records)
    counts["explicit"] = len(explicit_records)
    counts["ranges"] = len(ranges)
    result = (explicit_records, ranges, hangul_case_insensitive, dict(counts), rejected_aliases)
    print(f"result=<explicit={len(explicit_records)} ranges={len(ranges)} hangul_case_insensitive={hangul_case_insensitive} counts={dict(counts)}>")
    return result


def render_data(explicit, ranges, hangul_case_insensitive, counts, rejected_aliases, provenance):
    """Render provenance-stamped Rust data below the 50 MB generation cap.

    Parameters: explicit - explicit records; ranges - algorithmic ranges; hangul_case_insensitive - Hangul rule; counts - oracle counts; rejected_aliases - rejected official aliases; provenance - verified source metadata.
    Returns: generated Rust source text.
    """
    print(f"explicit=<count={len(explicit)}> ranges=<count={len(ranges)}> counts={counts}")
    version = provenance["version"]
    hashes = provenance["hashes"]
    lines = [
        "// Generated by scripts/generate_afk_unicode_names.py; do not edit.",
        f"// Unicode version: {version}; Python {provenance['python']} unicodedata: {version} (built-in).",
        "// Sources: https://www.unicode.org/Public/{version}/ucd/NameAliases.txt and NamedSequences.txt.".format(version=version),
        f"// Canonical oracle SHA-256: {hashes['canonical']}",
        f"// NameAliases SHA-256: {hashes['aliases']}",
        f"// NamedSequences SHA-256: {hashes['sequences']}",
        f"// Generator SHA-256: {provenance['generator']}",
        "// Oracle: exhaustive matching-interpreter ast.literal_eval \\N{name} checks.",
        f"pub const UNICODE_VERSION: &str = {json.dumps(version)};",
        f"pub const PYTHON_VERSION: &str = {json.dumps(provenance['python'])};",
        f"pub const EXPLICIT_NAME_COUNT: usize = {len(explicit)};",
        f"pub const REJECTED_ALIAS_COUNT: usize = {counts['aliases_rejected']};",
        f"pub const REJECTED_SEQUENCE_COUNT: usize = {counts['sequences_rejected']};",
        f"pub const CANONICAL_NAME_COUNT: usize = {counts['canonical']};",
        f"pub const ALGORITHMIC_RANGE_COUNT: usize = {len(ranges)};",
        f"pub const HANGUL_NAME_COUNT: usize = {counts['hangul']};",
        f"pub const HANGUL_CASE_INSENSITIVE: bool = {str(hangul_case_insensitive).lower()};",
        "// Rejected official aliases: " + json.dumps(rejected_aliases),
        "// (name, code point, ASCII-case-insensitive)",
        "pub const EXPLICIT_NAMES: &[(&str, u32, bool)] = &[",
    ]
    lines.extend(f"    ({json.dumps(name)}, 0x{codepoint:X}, {str(insensitive).lower()})," for name, codepoint, insensitive in explicit)
    lines.append("];\n")
    lines.append("// (prefix, low, high, canonical suffix width, ASCII-case-insensitive, leading-zero bit mask)")
    lines.append("pub const ALGORITHMIC_RANGES: &[(&str, u32, u32, u8, bool, u8)] = &[")
    lines.extend(
        f"    ({json.dumps(prefix)}, 0x{low:X}, 0x{high:X}, {width}, {str(insensitive).lower()}, 0x{mask:X}),"
        for prefix, low, high, width, insensitive, mask in ranges
    )
    lines.append("];\n")
    result = "\n".join(lines)
    size = len(result.encode("utf-8"))
    if size >= 50_000_000:
        raise ValueError(f"generated data too large: {size}")
    print(f"result=<bytes={size}>")
    return result


def main():
    """Generate and verify one interpreter-specific standalone data file.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    args = parse_args(None)
    provenance = validate_sources(args)
    canonical = read_canonical(args.canonical, args.version)
    aliases = read_aliases(args.aliases)
    sequences = read_sequences(args.sequences)
    explicit, ranges, hangul_rule, counts, rejected = build_records(canonical, aliases, sequences)
    if args.version == "15.0.0":
        expected = {"canonical": 143041, "canonical_explicit": 32943, "suffixed": 98926, "hangul": 11172, "explicit": 33416, "ranges": 14, "aliases_rejected": 4, "sequences_rejected": 461}
        for key, value in expected.items():
            if counts.get(key) != value:
                raise ValueError(f"15.0 regression count {key}: {counts.get(key)} != {value}")
        if set(rejected) != set():
            raise ValueError(f"unexpected official rejected aliases: {rejected}")
    text = render_data(explicit, ranges, hangul_rule, counts, rejected, provenance)
    args.output.write_text(text, encoding="utf-8")
    payload = text.encode("utf-8")
    digest = hashlib.sha256(payload).hexdigest()
    print(f"output={args.output} bytes={len(payload)} sha256={digest}")
    print(None)


if __name__ == "__main__":
    main()
