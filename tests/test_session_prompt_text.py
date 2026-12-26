"""Public differential checks for provider-neutral transcript text extraction."""

from __future__ import annotations

import sys
import unicodedata

import pytest

import acc_native
from session_prompt_text import text_content


class DistinctStr(str):
    """String subclass whose Python conversion differs from its JSON encoding."""

    def __str__(self) -> str:
        """Return text that exposes accidental JSON coercion.

        Parameters: self - distinct string marker.
        Returns: synthetic subclass-specific text.
        """
        print(f"self={type(self).__name__}", file=sys.stderr)
        result = "custom-str"
        print(f"result={result}", file=sys.stderr)
        return result


CASES = [
    ("string", "  hello\nworld\t", "hello\nworld"),
    ("empty", "", ""),
    ("null", None, ""),
    ("top-level-scalars", True, ""),
    ("typed-text", {"type": "text", "text": "  hello  "}, "hello"),
    ("typed-image", {"type": "input_image", "text": "hidden"}, ""),
    ("literal-unicode", {"type": "text", "text": " \u200b "}, "\u200b"),
    (
        "mixed-parts",
        [
            {"type": "text", "text": " first "},
            {"type": "input_image", "text": "hidden"},
            {"type": "output_text", "text": "second\n"},
            {"type": "tool_result", "text": "hidden"},
        ],
        "first \nsecond",
    ),
    (
        "blank-parts",
        [{"type": "text", "text": " "}, {"type": "text"}, {"type": "text", "text": ""}],
        "",
    ),
    (
        "scalar-parts",
        [
            {"type": "text", "text": True},
            {"type": "text", "text": False},
            {"type": "text", "text": None},
            {"type": "text", "text": 0},
            {"type": "text", "text": 12.5},
            {"type": "text", "text": -0.0},
        ],
        "True\n12.5",
    ),
    (
        "nested-containers",
        {
            "type": "text",
            "text": {
                "quote": "a'b",
                "slash": "a\\b",
                "controls": "a\n\t",
                "unicode": "a\u200b\u2028",
                "empty": [],
                "nested": [1, False, None],
            },
        },
        "{'quote': \"a'b\", 'slash': 'a\\\\b', 'controls': 'a\\n\\t', "
        "'unicode': 'a\\u200b\\u2028', 'empty': [], 'nested': [1, False, None]}",
    ),
    (
        "nested-list",
        [{"type": "text", "text": ["a\u200b", "x\u2028", {"k": "v"}]}],
        "['a\\u200b', 'x\\u2028', {'k': 'v'}]",
    ),
    (
        "empty-containers",
        [
            {"type": "text", "text": []},
            {"type": "text", "text": {}},
            {"type": "text", "text": [[]]},
        ],
        "[[]]",
    ),
    (
        "float-exponents",
        {"type": "text", "text": [1e-5, 1e-4, 1e20, 1.2345678901234567, -0.0]},
        "[1e-05, 0.0001, 1e+20, 1.2345678901234567, -0.0]",
    ),
    (
        "large-integers",
        {
            "type": "text",
            "text": [123456789012345678901234567890, -123456789012345678901234567890],
        },
        "[123456789012345678901234567890, -123456789012345678901234567890]",
    ),
    (
        "non-text-values",
        [None, True, 3, "raw", {"type": "image"}, {"text": "no type"}],
        "",
    ),
]


def native_text(content: object) -> str:
    """Call the proposed public native extraction operation.

    Parameters: content - JSON-compatible transcript content.
    Returns: visible text reported by the native library.
    """
    print(f"content_type={type(content).__name__} version={unicodedata.unidata_version}", file=sys.stderr)
    result = acc_native.call(
        None,
        "prompt_text",
        content=content,
        unicode_version=unicodedata.unidata_version,
    )
    print(f"result_length={len(result)}", file=sys.stderr)
    return result


@pytest.mark.parametrize("program", ["python", "native"])
@pytest.mark.parametrize("name, content, expected", CASES)
def test_text_content(program, name, content, expected):
    """Match Python text extraction through both public entrypoints.

    Parameters: program - Python function or direct native operation; name - case label;
        content - transcript payload; expected - independent Python result.
    Returns: None.
    """
    print(f"program={program} name={name} content_type={type(content).__name__}")
    result = text_content(content) if program == "python" else native_text(content)
    assert result == expected
    print(f"result_length={len(result)}")


@pytest.mark.parametrize("program", ["python", "native"])
@pytest.mark.parametrize("character", ["\U0002ebf0", "\u1c89"])
def test_text_content_uses_running_unicode_version(program, character):
    """Select nested repr printability from the running Python runtime.

    Parameters: program - Python function or direct native operation; character - versioned code point.
    Returns: None.
    """
    print(f"program={program} code_point=U+{ord(character):04X} version={unicodedata.unidata_version}")
    content = [{"type": "text", "text": [character]}]
    expected = str([character])
    result = text_content(content) if program == "python" else native_text(content)
    assert result == expected
    print(f"result_length={len(result)}")


@pytest.mark.parametrize("nested", [False, True])
def test_text_content_preserves_non_json_compatibility(nested):
    """Retain the Python fallback for objects outside decoded JSON transcripts.

    Parameters: nested - place the object in a text field instead of at the top level.
    Returns: None.
    """
    print(f"nested={nested}")
    value = object()
    content = {"type": "text", "text": value} if nested else value
    expected = str(value).strip() if nested else ""
    result = text_content(content)
    assert result == expected
    print(f"result_length={len(result)}")


@pytest.mark.parametrize(
    "version, match",
    [(None, "missing field"), ("15.2.0", "15.2.0")],
)
def test_prompt_text_rejects_missing_or_unknown_unicode_version(version, match):
    """Fail closed instead of silently choosing a Unicode table.

    Parameters: version - omitted or unsupported version input; match - expected error text.
    Returns: None.
    """
    print(f"version={version} match={match}")
    fields = {"content": {"type": "text", "text": ["\u200b"]}}
    if version is not None:
        fields["unicode_version"] = version
    with pytest.raises(RuntimeError, match=match):
        acc_native.call(None, "prompt_text", **fields)
    print(None)


@pytest.mark.parametrize(
    "name, content, expected",
    [
        ("top-level-tuple", ({"type": "text", "text": "tuple"},), ""),
        ("nested-tuple", {"type": "text", "text": ("a", "b")}, "('a', 'b')"),
        (
            "integer-keys",
            {"type": "text", "text": {1: "one", "two": 2}},
            "{1: 'one', 'two': 2}",
        ),
        (
            "string-subclass",
            {"type": "text", "text": DistinctStr("native")},
            "custom-str",
        ),
    ],
)
def test_text_content_non_decoded_json_uses_python(name, content, expected):
    """Route values outside decoded JSON through the compatibility fallback.

    Parameters: name - regression label; content - non-decoded-JSON payload;
        expected - original Python result.
    Returns: None.
    """
    print(f"name={name} content_type={type(content).__name__}")
    result = text_content(content)
    assert result == expected
    print(f"result_length={len(result)}")


@pytest.mark.parametrize("nested", [False, True])
@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_text_content_nonfinite_uses_python(nested, value):
    """Keep nonfinite floats out of the native JSON request.

    Parameters: nested - place the float in a text field instead of at the top level;
        value - nonfinite float.
    Returns: None.
    """
    print(f"nested={nested} value={value}")
    content = {"type": "text", "text": value} if nested else value
    expected = str(value).strip() if nested else ""
    result = text_content(content)
    assert result == expected
    print(f"result_length={len(result)}")
