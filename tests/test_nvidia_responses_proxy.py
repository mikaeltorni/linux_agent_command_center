"""Tests for the NVIDIA Responses->Chat translating proxy.

Codex speaks only the OpenAI Responses API; the NVIDIA build endpoint speaks only
Chat Completions. `nvidia_responses_proxy` bridges them. These tests lock the
request translation (Responses input/tools -> chat messages/tools) and the
streaming response translation (chat deltas -> Responses SSE events), which is
the behavior Codex depends on.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_proxy():
    """Load the proxy module by path (it lives under scripts/)."""
    path = ROOT / "scripts" / "nvidia_responses_proxy.py"
    spec = importlib.util.spec_from_file_location("nvidia_responses_proxy", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _events(frames):
    """Parse a list of SSE frame strings into event dicts."""
    out = []
    for frame in frames:
        line = frame.strip()
        assert line.startswith("data:"), frame
        out.append(json.loads(line[len("data:"):].strip()))
    return out


def test_responses_to_chat_maps_instructions_and_messages():
    """Instructions become a system message and typed content is flattened."""
    proxy = load_proxy()
    chat = proxy.responses_to_chat({
        "model": "z-ai/glm-5.2",
        "instructions": "Be terse.",
        "input": [{"role": "user", "content": [{"type": "input_text", "text": "hi there"}]}],
    })
    assert chat["model"] == "z-ai/glm-5.2"
    assert chat["stream"] is True
    assert chat["messages"][0] == {"role": "system", "content": "Be terse."}
    assert chat["messages"][1] == {"role": "user", "content": "hi there"}


def test_responses_to_chat_maps_tools_and_tool_turns():
    """Responses function tools and function_call/_output items map to chat form."""
    proxy = load_proxy()
    chat = proxy.responses_to_chat({
        "model": "m",
        "input": [
            {"type": "function_call", "call_id": "c1", "name": "shell", "arguments": "{\"cmd\":\"ls\"}"},
            {"type": "function_call_output", "call_id": "c1", "output": "file.txt"},
        ],
        "tools": [{"type": "function", "name": "shell", "description": "run", "parameters": {"type": "object"}}],
    })
    assert chat["tools"][0]["type"] == "function"
    assert chat["tools"][0]["function"]["name"] == "shell"
    assistant = chat["messages"][0]
    assert assistant["role"] == "assistant"
    assert assistant["tool_calls"][0]["id"] == "c1"
    assert assistant["tool_calls"][0]["function"]["name"] == "shell"
    tool_msg = chat["messages"][1]
    assert tool_msg == {"role": "tool", "tool_call_id": "c1", "content": "file.txt"}


def test_stream_translation_emits_responses_events_for_text():
    """Chat text deltas become created/added/delta/done/completed Responses events."""
    proxy = load_proxy()
    chunks = [
        {"choices": [{"delta": {"content": "HEL"}}]},
        {"choices": [{"delta": {"content": "LO"}}]},
        {"choices": [{"delta": {}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7}},
    ]
    events = _events(proxy.build_responses_events(chunks, model="m", response_id="resp_x"))
    types = [e["type"] for e in events]
    assert types[0] == "response.created"
    assert "response.output_item.added" in types
    deltas = [e["delta"] for e in events if e["type"] == "response.output_text.delta"]
    assert "".join(deltas) == "HELLO"
    completed = events[-1]
    assert completed["type"] == "response.completed"
    assert completed["response"]["status"] == "completed"
    assert completed["response"]["output"][0]["content"][0]["text"] == "HELLO"
    assert completed["response"]["usage"] == {"input_tokens": 5, "output_tokens": 2, "total_tokens": 7}


def test_reasoning_content_becomes_reasoning_item_before_message():
    """A reasoning model's reasoning_content maps to a Responses reasoning item.

    The reasoning item is emitted before the assistant message (OpenAI ordering),
    and the answer still arrives as output_text.
    """
    proxy = load_proxy()
    chunks = [
        {"choices": [{"delta": {"reasoning_content": "thinking..."}}]},
        {"choices": [{"delta": {"content": "Hi"}}]},
        {"choices": [{"delta": {}, "finish_reason": "stop"}],
         "usage": {"prompt_tokens": 3, "completion_tokens": 4, "total_tokens": 7}},
    ]
    events = _events(proxy.build_responses_events(chunks, model="m", response_id="r"))
    types = [e["type"] for e in events]
    assert "response.reasoning_summary_text.delta" in types
    completed = events[-1]
    out = completed["response"]["output"]
    assert out[0]["type"] == "reasoning"
    assert out[0]["summary"][0]["text"] == "thinking..."
    assert out[1]["type"] == "message"
    assert out[1]["content"][0]["text"] == "Hi"
    assert completed["response"]["usage"]["total_tokens"] == 7


def test_responses_to_chat_requests_usage_in_stream():
    """The upstream chat request opts into streamed usage so tokens propagate."""
    proxy = load_proxy()
    chat = proxy.responses_to_chat({"model": "m", "input": "hi"})
    assert chat["stream_options"] == {"include_usage": True}


def test_stream_translation_emits_function_call_item():
    """Streamed chat tool_calls become a Responses function_call output item."""
    proxy = load_proxy()
    chunks = [
        {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "call_1", "function": {"name": "shell", "arguments": "{\"cmd"}}]}}]},
        {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": "\":\"ls\"}"}}]}}]},
        {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]},
    ]
    events = _events(proxy.build_responses_events(chunks, model="m", response_id="r"))
    completed = events[-1]
    fc = [i for i in completed["response"]["output"] if i["type"] == "function_call"]
    assert len(fc) == 1
    assert fc[0]["call_id"] == "call_1"
    assert fc[0]["name"] == "shell"
    assert fc[0]["arguments"] == '{"cmd":"ls"}'


def test_iter_chat_stream_events_parses_sse_and_stops_on_done():
    """The upstream SSE parser yields JSON chunks and halts at [DONE]."""
    proxy = load_proxy()
    lines = [
        b'data: {"choices":[{"delta":{"content":"a"}}]}',
        b"",
        b'data: {"choices":[{"delta":{"content":"b"}}]}',
        b"data: [DONE]",
        b'data: {"choices":[{"delta":{"content":"ignored"}}]}',
    ]
    got = list(proxy.iter_chat_stream_events(lines))
    assert [c["choices"][0]["delta"]["content"] for c in got] == ["a", "b"]


def test_resolve_bind_host_accepts_loopback_only():
    """resolve_bind_host normalizes and accepts 127.0.0.1, ::1 and localhost."""
    proxy = load_proxy()
    assert proxy.resolve_bind_host("127.0.0.1") == "127.0.0.1"
    assert proxy.resolve_bind_host("::1") == "::1"
    assert proxy.resolve_bind_host("[::1]") == "::1"
    assert proxy.resolve_bind_host("localhost") == "localhost"
    assert proxy.resolve_bind_host(" LocalHost ") == "localhost"


def test_resolve_bind_host_rejects_non_loopback():
    """resolve_bind_host raises ValueError for anything that is not loopback."""
    proxy = load_proxy()
    for bad in ["0.0.0.0", "192.168.1.10", "10.0.0.5", "example.com", "", "   ", "::", "127.0.0.1.evil.com"]:
        try:
            proxy.resolve_bind_host(bad)
        except ValueError:
            continue
        raise AssertionError(f"accepted non-loopback host {bad!r}")


def test_main_fails_closed_on_non_loopback_host(monkeypatch):
    """main() must refuse to bind a non-loopback NVIDIA_PROXY_HOST (exit 2)."""
    proxy = load_proxy()
    monkeypatch.setenv("NVIDIA_PROXY_HOST", "0.0.0.0")
    assert proxy.main([]) == 2
    monkeypatch.setenv("NVIDIA_PROXY_HOST", "")
    assert proxy.main([]) == 2


def test_resolve_upstream_defaults_when_unset_or_empty(monkeypatch):
    """Unset/empty NVIDIA_PROXY_UPSTREAM resolves to the default NVIDIA upstream."""
    monkeypatch.delenv("NVIDIA_PROXY_UPSTREAM", raising=False)
    proxy = load_proxy()
    assert proxy.UPSTREAM == proxy.DEFAULT_UPSTREAM == "https://integrate.api.nvidia.com/v1"
    assert proxy.resolve_upstream() == proxy.DEFAULT_UPSTREAM
    assert proxy.resolve_upstream("") == proxy.DEFAULT_UPSTREAM
    assert proxy.resolve_upstream("   ") == proxy.DEFAULT_UPSTREAM
    monkeypatch.setenv("NVIDIA_PROXY_UPSTREAM", "https://integrate.api.nvidia.com/v2")
    assert proxy.resolve_upstream() == "https://integrate.api.nvidia.com/v2"


def test_resolve_upstream_accepts_only_allowlisted_nvidia_urls():
    """Only https://integrate.api.nvidia.com/ prefix URLs pass the allowlist."""
    proxy = load_proxy()
    for good in ["https://integrate.api.nvidia.com",
                 "https://integrate.api.nvidia.com/",
                 "https://integrate.api.nvidia.com/v1",
                 "https://integrate.api.nvidia.com/v1/",
                 "https://integrate.api.nvidia.com/v2"]:
        assert proxy.resolve_upstream(good) == good.rstrip("/")


def test_resolve_upstream_rejects_non_allowlisted_fail_closed():
    """Other hosts, look-alikes, userinfo tricks, non-https schemes, paths reject."""
    proxy = load_proxy()
    bad_values = [
        "https://evil.example.com/v1",
        "http://integrate.api.nvidia.com/v1",
        "https://integrate.api.nvidia.com.evil.com/",
        "https://integrate.api.nvidia.com@evil.com/",
        "https://integrate.api.nvidia.com:443@evil.com/",
        "ftp://integrate.api.nvidia.com/",
        "file:///etc/passwd",
        "/tmp/evil",
        "127.0.0.1:11435",
        "integrate.api.nvidia.com/v1",
    ]
    for bad in bad_values:
        try:
            proxy.resolve_upstream(bad)
        except ValueError:
            continue
        raise AssertionError(f"accepted non-allowlisted upstream {bad!r}")


def test_module_refuses_to_import_with_non_allowlisted_upstream(monkeypatch):
    """Loading the proxy with a poisoned NVIDIA_PROXY_UPSTREAM must fail closed."""
    monkeypatch.setenv("NVIDIA_PROXY_UPSTREAM", "https://evil.example.com/v1")
    try:
        load_proxy()
    except ValueError:
        return
    raise AssertionError("proxy module imported despite non-allowlisted upstream")


def test_main_fails_closed_on_non_allowlisted_upstream(monkeypatch):
    """main() must refuse to start (exit 2) on a non-allowlisted upstream."""
    proxy = load_proxy()
    monkeypatch.setenv("NVIDIA_PROXY_UPSTREAM", "https://evil.example.com/v1")
    assert proxy.main([]) == 2
    monkeypatch.setenv("NVIDIA_PROXY_UPSTREAM", "http://integrate.api.nvidia.com/v1")
    assert proxy.main([]) == 2
    monkeypatch.setenv("NVIDIA_PROXY_UPSTREAM", "https://integrate.api.nvidia.com.evil.com/")
    assert proxy.main([]) == 2
