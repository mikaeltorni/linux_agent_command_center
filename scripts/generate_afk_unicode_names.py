"""Generate versioned Rust data for Python-compatible named Unicode escapes."""

import argparse
import ast
import json
import os
from pathlib import Path
import subprocess
import sys
import unicodedata

from acc_native import native_path

VERSIONS = ("15.0.0", "15.1.0", "16.0.0")
BINARY = "acc-generate-afk-unicode-names"
OPTIONS_ENV = "ACC_AFK_UNICODE_OPTIONS"
PYTHON_ENV = "ACC_AFK_UNICODE_ORACLE_PYTHON"
SCRIPT_ENV = "ACC_AFK_UNICODE_ORACLE_SCRIPT"
BROKER_FLAG = "--oracle-broker"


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


def read_canonical(path, version):
    """Read and independently regenerate the canonical code-point/name oracle.

    Parameters: path - canonical TSV from the matching interpreter; version - expected Unicode version.
    Returns: sorted (code point, canonical name) pairs.
    """
    print(f"path={path} version={version}", file=sys.stderr)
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
    print(f"result=<canonical={len(result)}>", file=sys.stderr)
    return result


def oracle_values(names):
    """Evaluate a batch with the matching Python string-literal parser.

    Parameters: names - sequence of names without\\N braces.
    Returns: decoded strings or None for each rejected name.
    """
    print(f"names=<batch count={len(names)}>", file=sys.stderr)
    result = []
    for name in names:
        try:
            value = ast.literal_eval("'\\N{" + name + "}'")
        except (ValueError, SyntaxError, KeyError):
            value = None
        result.append(value)
    accepted = sum(value is not None for value in result)
    print(f"result=<batch={len(result)} accepted={accepted}>", file=sys.stderr)
    return result


def broker_reply(request):
    """Answer one native request with matching-interpreter oracle data.
    Parameters: request - decoded version, canonical, or literals operation.
    Returns: a JSON-serializable success response; raises ValueError for unknown operations.
    """
    print(f"request=<op={request.get('op')}>", file=sys.stderr)
    operation = request.get("op")
    if operation == "version":
        result = {"unicode": unicodedata.unidata_version, "python": sys.version.split()[0]}
    elif operation == "canonical":
        rows = read_canonical(Path(request["path"]), request["version"])
        result = {"rows": rows}
    elif operation == "literals":
        values = oracle_values(request["names"])
        result = {"values": values}
    else:
        raise ValueError(f"unknown oracle operation: {operation}")
    print(f"result=<op={operation} fields={sorted(result)}>", file=sys.stderr)
    return result


def serve_oracle():
    """Serve newline-delimited JSON requests until the native owner closes the pipe.
    Parameters: none; reads stdin and writes stdout.
    Returns: None; operation failures are returned as JSON error responses.
    """
    print("parameters=none", file=sys.stderr)
    for line in sys.stdin:
        try:
            reply = broker_reply(json.loads(line))
        except Exception as error:
            reply = {"error": str(error)}
        sys.stdout.write(json.dumps(reply) + "\n")
        sys.stdout.flush()
    print(None, file=sys.stderr)


def main():
    """Run the internal oracle broker or launch the standalone native generator.
    Parameters: none; reads the public command line and internal broker flag.
    Returns: None on success; raises SystemExit with the native status on failure.
    """
    print("parameters=none", file=sys.stderr if sys.argv[1:] == [BROKER_FLAG] else sys.stdout)
    if sys.argv[1:] == [BROKER_FLAG]:
        result = serve_oracle()
        print(result, file=sys.stderr)
        return result
    args = parse_args(None)
    binary = native_path(BINARY)
    names = ("version", "canonical", "aliases", "sequences", "output")
    options = {name: str(getattr(args, name)) for name in names}
    environment = os.environ.copy()
    environment[OPTIONS_ENV] = json.dumps(options)
    environment[PYTHON_ENV] = sys.executable
    environment[SCRIPT_ENV] = str(Path(__file__).resolve())
    print(f"binary={binary} options=<version={args.version}>")
    completed = subprocess.run([str(binary)], env=environment, check=False)
    print(f"result=<native exit={completed.returncode}>")
    if completed.returncode:
        raise SystemExit(completed.returncode)
    print(None)


if __name__ == "__main__":
    main()
