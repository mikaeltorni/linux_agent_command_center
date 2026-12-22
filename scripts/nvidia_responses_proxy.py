#!/usr/bin/env python3
"""nvidia_responses_proxy — bridge Codex's Responses API onto Chat Completions.

Recent Codex CLI (>= the 0.116 line) removed ``wire_api = "chat"`` entirely and
speaks **only** the OpenAI Responses API (``POST /v1/responses``). The NVIDIA
build API (``integrate.api.nvidia.com``) implements **only** Chat Completions
(``POST /v1/chat/completions``) and returns 404 for ``/v1/responses``. This
local proxy sits between them: Codex points at ``http://127.0.0.1:PORT/v1`` with
``wire_api = "responses"``; the proxy translates each streaming Responses request
into a Chat Completions request against the real NVIDIA endpoint and translates
the streamed chat deltas back into the Responses SSE events Codex consumes.

It is dependency-free (Python stdlib only), forwards the client's own
``Authorization`` header upstream (so the proxy never stores the key), and is
otherwise a transparent pass-through for ``GET /v1/models``.

Env:
  NVIDIA_PROXY_UPSTREAM   upstream base URL — allowlisted only:
                          https://integrate.api.nvidia.com/ prefix (default
                          https://integrate.api.nvidia.com/v1; empty -> default;
                          any other value fails closed before the server starts)
  NVIDIA_PROXY_HOST       bind host — loopback only: 127.0.0.1, ::1, localhost
                          (default 127.0.0.1; any other value fails closed)
  NVIDIA_PROXY_PORT       bind port  (default 11435)

Components:
  - responses_to_chat(): translate a Responses request body into a Chat body.
  - iter_chat_stream_events(): parse an upstream chat SSE byte stream.
  - build_responses_events(): turn accumulated chat deltas into Responses SSE.
  - resolve_bind_host(): validate NVIDIA_PROXY_HOST is loopback-only (fail closed).
  - resolve_upstream(): validate NVIDIA_PROXY_UPSTREAM against the upstream
    allowlist (fail closed) — the forwarded Authorization bearer may only ever
    target the allowlisted NVIDIA API.
  - Handler / main(): the HTTP server wiring.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request
import urllib.error
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DEFAULT_UPSTREAM = "https://integrate.api.nvidia.com/v1"
# Upstream allowlist (fail closed). The proxy forwards the client's
# Authorization Bearer header to whatever NVIDIA_PROXY_UPSTREAM points at, so
# only the NVIDIA integrate API is an accepted upstream: any other value
# (other hosts, look-alike hosts such as integrate.api.nvidia.com.evil.com,
# userinfo tricks, non-https schemes, local paths) is rejected before the
# server starts and the module refuses to import with it in the environment.
UPSTREAM_ALLOWLIST = ("https://integrate.api.nvidia.com/",)


def resolve_upstream(value: str | None = None) -> str:
    """Return the validated upstream base URL for NVIDIA_PROXY_UPSTREAM.

    Parameters:
      value: upstream candidate to validate; when None, NVIDIA_PROXY_UPSTREAM
        is read from the environment. An unset or empty/whitespace-only value
        resolves to DEFAULT_UPSTREAM.
    Returns:
      The normalized upstream base URL (surrounding whitespace and trailing
      slashes stripped).
    Raises:
      ValueError: when the value is set but not allowlisted.
    """
    raw = os.environ.get("NVIDIA_PROXY_UPSTREAM") if value is None else value
    if raw is None or not raw.strip():
        raw = DEFAULT_UPSTREAM
    candidate = raw.strip().rstrip("/")
    for prefix in UPSTREAM_ALLOWLIST:
        base = prefix.rstrip("/")
        if candidate == base or candidate.startswith(base + "/"):
            return candidate
    raise ValueError(
        f"NVIDIA_PROXY_UPSTREAM={raw!r} is not allowlisted "
        f"(allowed prefixes: {', '.join(UPSTREAM_ALLOWLIST)})"
    )


# Fail closed at import: with a non-allowlisted NVIDIA_PROXY_UPSTREAM in the
# environment the module raises instead of loading, so the Authorization
# bearer can never be redirected to a non-allowlisted upstream.
UPSTREAM = resolve_upstream()
HOST = os.environ.get("NVIDIA_PROXY_HOST", "127.0.0.1")
PORT = int(os.environ.get("NVIDIA_PROXY_PORT", "11435"))

# The proxy forwards the client's Authorization header upstream and is the only
# local hop in front of the NVIDIA API, so it must never bind a non-loopback
# address (that would expose the API key bearer traffic to the network). Only
# loopback hosts are allowed; anything else fails closed before binding.
LOOPBACK_BIND_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})


def resolve_bind_host(value: str | None = None) -> str:
    """Return the validated loopback bind host for NVIDIA_PROXY_HOST.

    Parameters:
      value: host string to validate; when None, NVIDIA_PROXY_HOST is read
        from the environment (default 127.0.0.1).
    Returns:
      The normalized loopback host (lowercased, brackets stripped).
    Raises:
      ValueError: when the value is empty or not a loopback host.
    """
    raw = os.environ.get("NVIDIA_PROXY_HOST", "127.0.0.1") if value is None else value
    host = raw.strip().lower()
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    if host not in LOOPBACK_BIND_HOSTS:
        raise ValueError(
            f"NVIDIA_PROXY_HOST={raw!r} is not loopback "
            f"(allowed: {', '.join(sorted(LOOPBACK_BIND_HOSTS))})"
        )
    return host

# ── Daily request counter (monitoring data source) ─────────────────────────
#
# Every Codex turn reaches NVIDIA through exactly one POST /v1/responses here,
# so this proxy is the single, authoritative choke point for the daily request
# count the agentic-cli-status poller surfaces (NVIDIA's build API exposes no
# usage/rate-limit endpoint). The count is persisted to a small JSON file under
# XDG_STATE_HOME, pruned to the last week, and written atomically under a lock
# (the server is multi-threaded). The poller reads the same file headlessly.

import threading as _threading
import datetime as _dt
from pathlib import Path as _Path

NVIDIA_REQUESTS_STATE_DIR = "nvidia-responses-proxy"
NVIDIA_REQUESTS_STATE_FILE = "requests.json"
NVIDIA_REQUESTS_KEEP_DAYS = 7


def nvidia_requests_state_path() -> _Path:
    """Return the daily-request counter path under XDG_STATE_HOME."""
    base = os.environ.get("XDG_STATE_HOME")
    root = _Path(base) if base else _Path.home() / ".local" / "state"
    return root / NVIDIA_REQUESTS_STATE_DIR / NVIDIA_REQUESTS_STATE_FILE


class _NvidiaDailyRequestLog:
    """Thread-safe per-day request counter persisted as JSON under XDG_STATE_HOME."""

    def __init__(self) -> None:
        """Create an unlocked per-day request counter."""
        self._lock = _threading.Lock()

    def _read(self) -> dict:
        """Load the persisted daily request counts, returning {} on missing/corrupt data."""
        try:
            import json as _json
            return _json.loads(nvidia_requests_state_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def record(self, now: float | None = None) -> None:
        """Increment today's request count, pruning entries older than a week."""
        try:
            import json as _json
            now = now if now is not None else time.time()
            date = _dt.datetime.fromtimestamp(now, tz=_dt.timezone.utc).strftime("%Y-%m-%d")
            with self._lock:
                data = self._read()
                if not isinstance(data, dict):
                    data = {}
                data[date] = int(data.get(date, 0)) + 1
                cutoff = (_dt.datetime.fromtimestamp(now, tz=_dt.timezone.utc)
                          - _dt.timedelta(days=NVIDIA_REQUESTS_KEEP_DAYS))
                cutoff_str = cutoff.strftime("%Y-%m-%d")
                data = {d: c for d, c in data.items() if d >= cutoff_str}
                path = nvidia_requests_state_path()
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp = path.with_suffix(".tmp")
                tmp.write_text(_json.dumps(data, indent=2) + "\n", encoding="utf-8")
                os.replace(tmp, path)
        except Exception:  # noqa: BLE001 - counting must never break a request
            pass


_nvidia_request_log = _NvidiaDailyRequestLog()


# ── Request translation: Responses -> Chat Completions ───────────────────────

def _content_to_text(content) -> str:
    """Flatten a Responses content value into a plain string.

    Responses message content is either a string or a list of typed parts
    (``input_text`` / ``output_text`` / ``text``). Non-text parts (images) are
    ignored — the NVIDIA text models cannot consume them anyway.
    """
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for part in content:
            if isinstance(part, dict) and part.get("type") in ("input_text", "output_text", "text"):
                parts.append(part.get("text", ""))
            elif isinstance(part, str):
                parts.append(part)
        return "".join(parts)
    return ""


def responses_to_chat(body: dict) -> dict:
    """Translate an OpenAI *Responses* request into a *Chat Completions* request.

    Thin wrapper delegating to _responses_to_chat_impl.
    Parameters: body.
    Returns: the _responses_to_chat_impl result.
    """
    print(f"body={body}", file=sys.stderr)
    _result = _responses_to_chat_impl(body)
    print(_result, file=sys.stderr)
    return _result

def _responses_to_chat_impl(body: dict) -> dict:
    """Translate an OpenAI *Responses* request into a *Chat Completions* request.

    Args:
        body: The parsed ``/v1/responses`` request JSON that Codex sent.

    Returns:
        A ``/v1/chat/completions`` request body targeting the same model.
    """
    messages: list[dict] = []
    instructions = body.get("instructions")
    if isinstance(instructions, str) and instructions:
        messages.append({"role": "system", "content": instructions})

    raw_input = body.get("input", [])
    if isinstance(raw_input, str):
        raw_input = [{"role": "user", "content": raw_input}]

    for item in raw_input:
        if not isinstance(item, dict):
            continue
        itype = item.get("type")
        if itype == "function_call":
            messages.append({
                "role": "assistant",
                "content": None,
                "tool_calls": [{
                    "id": item.get("call_id") or item.get("id") or "",
                    "type": "function",
                    "function": {
                        "name": item.get("name", ""),
                        "arguments": item.get("arguments", "") or "",
                    },
                }],
            })
        elif itype == "function_call_output":
            output = item.get("output", "")
            if not isinstance(output, str):
                output = json.dumps(output)
            messages.append({
                "role": "tool",
                "tool_call_id": item.get("call_id") or item.get("id") or "",
                "content": output,
            })
        elif itype == "reasoning":
            # Reasoning items have no Chat Completions equivalent; drop them.
            continue
        elif "role" in item:
            role = item["role"]
            if role == "developer":
                role = "system"
            messages.append({"role": role, "content": _content_to_text(item.get("content", ""))})

    # include_usage makes the upstream emit a final usage chunk in streaming mode
    # so token counts propagate to Codex (otherwise they read as 0).
    chat: dict = {"model": body.get("model"), "messages": messages, "stream": True,
                  "stream_options": {"include_usage": True}}

    tools = []
    for tool in body.get("tools", []) or []:
        if not isinstance(tool, dict):
            continue
        if tool.get("type") == "function":
            # Responses puts name/description/parameters at the top level; Chat
            # nests them under "function".
            fn = tool.get("function")
            if isinstance(fn, dict):
                tools.append({"type": "function", "function": fn})
            else:
                tools.append({"type": "function", "function": {
                    "name": tool.get("name", ""),
                    "description": tool.get("description", ""),
                    "parameters": tool.get("parameters", {}) or {},
                }})
    if tools:
        chat["tools"] = tools
        tool_choice = body.get("tool_choice")
        if tool_choice is not None:
            chat["tool_choice"] = tool_choice
        if body.get("parallel_tool_calls") is not None:
            chat["parallel_tool_calls"] = body["parallel_tool_calls"]

    for src, dst in (("temperature", "temperature"), ("top_p", "top_p"),
                     ("max_output_tokens", "max_tokens")):
        if body.get(src) is not None:
            chat[dst] = body[src]
    return chat


# ── Response translation: Chat stream -> Responses SSE events ────────────────

def iter_chat_stream_events(raw_lines):
    """Yield parsed JSON chunks from an upstream Chat Completions SSE stream.

    Args:
        raw_lines: Iterable of raw byte (or str) lines from the upstream body.

    Yields:
        Decoded ``dict`` chunks; the terminal ``[DONE]`` sentinel is skipped.
    """
    for line in raw_lines:
        if isinstance(line, bytes):
            line = line.decode("utf-8", "replace")
        line = line.strip()
        if not line or not line.startswith("data:"):
            continue
        payload = line[len("data:"):].strip()
        if payload == "[DONE]":
            break
        try:
            yield json.loads(payload)
        except json.JSONDecodeError:
            continue


def _sse(event: dict) -> str:
    """Serialize one Responses event as an SSE ``data:`` frame."""
    return f"data: {json.dumps(event)}\n\n"


def build_responses_events(chunks, *, model: str, response_id: str):
    """Translate accumulated Chat chunks into a Responses SSE event stream.

    Thin wrapper delegating to _build_responses_events_impl.
    Parameters: chunks, model, response_id.
    Returns: the _build_responses_events_impl result.
    """
    print(f"chunks={chunks}, model={model}, response_id={response_id}", file=sys.stderr)
    _gen_result = yield from _build_responses_events_impl(chunks, model=model, response_id=response_id)
    print(_gen_result, file=sys.stderr)
    return _gen_result

def _build_responses_events_impl(chunks, *, model: str, response_id: str):
    """Translate accumulated Chat chunks into a Responses SSE event stream.

    Emits ``response.created``, incremental ``response.output_text.delta`` for
    assistant text, ``response.output_item.done`` for the finished message and
    for each tool call, and a terminal ``response.completed`` carrying the full
    output list and token usage — the subset Codex actually consumes.

    Args:
        chunks: Iterable of upstream chat chunk dicts (see iter_chat_stream_events).
        model: Model id to echo back in the response object.
        response_id: Stable id for this response.

    Yields:
        SSE frame strings (already ``data: ...\\n\\n`` formatted).
    """
    msg_id = f"msg_{response_id}"
    reasoning_id = f"rs_{response_id}"
    reasoning_parts: list[str] = []
    text_parts: list[str] = []
    tool_calls: dict[int, dict] = {}
    usage = None
    reasoning_started = False
    message_started = False
    # Output items are numbered in the order they first appear (reasoning, then
    # message, then tool calls), matching the OpenAI Responses ordering.
    next_index = 0
    reasoning_index = None
    message_index = None

    created = {
        "type": "response.created",
        "response": {"id": response_id, "object": "response", "status": "in_progress", "model": model},
    }
    yield _sse(created)

    for chunk in chunks:
        if chunk.get("usage"):
            usage = chunk["usage"]
        for choice in chunk.get("choices", []) or []:
            delta = choice.get("delta") or {}
            reasoning = delta.get("reasoning_content") or delta.get("reasoning")
            if reasoning:
                if not reasoning_started:
                    reasoning_started = True
                    reasoning_index = next_index
                    next_index += 1
                    yield _sse({
                        "type": "response.output_item.added",
                        "output_index": reasoning_index,
                        "item": {"id": reasoning_id, "type": "reasoning", "summary": []},
                    })
                reasoning_parts.append(reasoning)
                yield _sse({
                    "type": "response.reasoning_summary_text.delta",
                    "item_id": reasoning_id, "output_index": reasoning_index,
                    "summary_index": 0, "delta": reasoning,
                })
            content = delta.get("content")
            if content:
                if not message_started:
                    message_started = True
                    message_index = next_index
                    next_index += 1
                    yield _sse({
                        "type": "response.output_item.added",
                        "output_index": message_index,
                        "item": {"id": msg_id, "type": "message", "status": "in_progress",
                                 "role": "assistant", "content": []},
                    })
                text_parts.append(content)
                yield _sse({
                    "type": "response.output_text.delta",
                    "item_id": msg_id, "output_index": message_index,
                    "content_index": 0, "delta": content,
                })
            for tc in delta.get("tool_calls", []) or []:
                idx = tc.get("index", 0)
                slot = tool_calls.setdefault(idx, {"id": None, "name": "", "arguments": ""})
                if tc.get("id"):
                    slot["id"] = tc["id"]
                fn = tc.get("function") or {}
                if fn.get("name"):
                    slot["name"] = fn["name"]
                if fn.get("arguments"):
                    slot["arguments"] += fn["arguments"]

    output_items: list[dict] = []

    if reasoning_started:
        summary_text = "".join(reasoning_parts)
        yield _sse({
            "type": "response.reasoning_summary_text.done",
            "item_id": reasoning_id, "output_index": reasoning_index,
            "summary_index": 0, "text": summary_text,
        })
        reasoning_item = {"id": reasoning_id, "type": "reasoning",
                          "summary": [{"type": "summary_text", "text": summary_text}]}
        yield _sse({"type": "response.output_item.done", "output_index": reasoning_index, "item": reasoning_item})
        output_items.append(reasoning_item)

    if message_started or text_parts:
        full_text = "".join(text_parts)
        if message_index is None:
            message_index = next_index
            next_index += 1
        yield _sse({
            "type": "response.output_text.done",
            "item_id": msg_id, "output_index": message_index,
            "content_index": 0, "text": full_text,
        })
        message_item = {"id": msg_id, "type": "message", "status": "completed",
                        "role": "assistant",
                        "content": [{"type": "output_text", "text": full_text, "annotations": []}]}
        yield _sse({"type": "response.output_item.done", "output_index": message_index, "item": message_item})
        output_items.append(message_item)

    output_index = next_index
    for idx in sorted(tool_calls):
        call = tool_calls[idx]
        call_id = call["id"] or f"call_{response_id}_{idx}"
        fc_item = {"id": f"fc_{response_id}_{idx}", "type": "function_call", "status": "completed",
                   "call_id": call_id, "name": call["name"], "arguments": call["arguments"]}
        yield _sse({
            "type": "response.output_item.added", "output_index": output_index,
            "item": {**fc_item, "status": "in_progress"},
        })
        yield _sse({"type": "response.output_item.done", "output_index": output_index, "item": fc_item})
        output_items.append(fc_item)
        output_index += 1

    completed_usage = {
        "input_tokens": (usage or {}).get("prompt_tokens", 0),
        "output_tokens": (usage or {}).get("completion_tokens", 0),
        "total_tokens": (usage or {}).get("total_tokens", 0),
    }
    yield _sse({
        "type": "response.completed",
        "response": {"id": response_id, "object": "response", "status": "completed",
                     "model": model, "output": output_items, "usage": completed_usage},
    })


# ── HTTP server ──────────────────────────────────────────────────────────────

class Handler(BaseHTTPRequestHandler):
    """Translate ``/v1/responses`` to upstream Chat Completions; pass others through."""

    server_version = "nvidia-responses-proxy/1.0"

    def log_message(self, *args):  # noqa: D401 - quiet by default
        """Silence default request logging."""
        return

    def _read_body(self) -> bytes:
        """Read the full request body per the Content-Length header."""
        length = int(self.headers.get("Content-Length", 0) or 0)
        return self.rfile.read(length) if length else b""

    def _auth_headers(self) -> dict:
        """Build upstream headers, forwarding the client's own credentials."""
        headers = {"Content-Type": "application/json"}
        auth = self.headers.get("Authorization")
        if auth:
            headers["Authorization"] = auth
        api_key = self.headers.get("api-key")
        if api_key:
            headers["api-key"] = api_key
        return headers

    def do_GET(self):
        """Pass through GET requests (e.g. /v1/models) to the upstream."""
        self._passthrough_get()

    def do_POST(self):
        """Bridge /v1/responses; pass any other POST straight through."""
        body = self._read_body()
        if os.environ.get("NVIDIA_PROXY_DEBUG") == "1":
            print(f"[proxy] POST {self.path} len={len(body)}", file=sys.stderr, flush=True)
        if self.path.rstrip("/").endswith("/responses"):
            _nvidia_request_log.record()
            self._bridge_responses(body)
        else:
            self._passthrough_post(body)

    def _bridge_responses(self, body: bytes) -> None:
        """Translate a Responses request to upstream Chat and stream events back."""
        try:
            req = json.loads(body or b"{}")
        except json.JSONDecodeError:
            self._send_json(400, {"error": {"message": "invalid JSON in responses request"}})
            return
        chat_body = responses_to_chat(req)
        chat_body["stream"] = True
        model = chat_body.get("model") or req.get("model") or ""
        response_id = f"resp_{os.urandom(8).hex()}"

        upstream_req = urllib.request.Request(
            f"{UPSTREAM}/chat/completions",
            data=json.dumps(chat_body).encode(),
            headers=self._auth_headers(),
            method="POST",
        )
        try:
            upstream = urllib.request.urlopen(upstream_req, timeout=600)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")
            self._emit_failure(response_id, model, f"upstream {exc.code}: {detail}")
            return
        except Exception as exc:  # noqa: BLE001 - surface any connect error to Codex
            self._emit_failure(response_id, model, f"upstream error: {exc}")
            return

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        chunks = iter_chat_stream_events(upstream)
        try:
            for frame in build_responses_events(chunks, model=model, response_id=response_id):
                self.wfile.write(frame.encode())
                self.wfile.flush()
        except BrokenPipeError:
            return

    def _emit_failure(self, response_id: str, model: str, message: str) -> None:
        """Stream a Responses ``response.failed`` event so Codex surfaces the error."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        event = {
            "type": "response.failed",
            "response": {"id": response_id, "object": "response", "status": "failed",
                         "model": model, "error": {"message": message}},
        }
        try:
            self.wfile.write(_sse(event).encode())
            self.wfile.flush()
        except BrokenPipeError:
            return

    def _passthrough_get(self) -> None:
        """Relay a GET (e.g. /v1/models) verbatim to the upstream."""
        # Preserve the request path after /v1 against the upstream base URL.
        req = urllib.request.Request(self._upstream_url(), headers=self._auth_headers())
        try:
            resp = urllib.request.urlopen(req, timeout=120)
            self._relay(resp)
        except urllib.error.HTTPError as exc:
            self._send_raw(exc.code, exc.headers.get_content_type(), exc.read())
        except Exception as exc:  # noqa: BLE001
            self._send_json(502, {"error": {"message": str(exc)}})

    def _passthrough_post(self, body: bytes) -> None:
        """Relay a non-Responses POST verbatim to the upstream."""
        req = urllib.request.Request(self._upstream_url(), data=body, headers=self._auth_headers(), method="POST")
        try:
            resp = urllib.request.urlopen(req, timeout=600)
            self._relay(resp)
        except urllib.error.HTTPError as exc:
            self._send_raw(exc.code, exc.headers.get_content_type(), exc.read())
        except Exception as exc:  # noqa: BLE001
            self._send_json(502, {"error": {"message": str(exc)}})

    def _upstream_url(self) -> str:
        """Map the incoming path onto the configured upstream base URL."""
        idx = self.path.find("/v1")
        tail = self.path[idx + 3:] if idx != -1 else self.path
        return f"{UPSTREAM}{tail}"

    def _relay(self, resp) -> None:
        """Copy an upstream response (status, content-type, body) to the client."""
        self._send_raw(resp.status, resp.headers.get_content_type() or "application/json", resp.read())

    def _send_raw(self, code: int, content_type: str, data: bytes) -> None:
        """Write a complete (non-streamed) response with the given body."""
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_json(self, code: int, obj: dict) -> None:
        """Write a complete JSON response."""
        self._send_raw(code, "application/json", json.dumps(obj).encode())


def main(argv: list[str] | None = None) -> int:
    """Run the proxy server until interrupted.

    Parameters:
      argv: unused CLI arguments (kept for symmetry with other scripts).
    Returns:
      0 on clean shutdown, 2 when the configured bind host is not loopback or
      NVIDIA_PROXY_UPSTREAM is not allowlisted (fail closed: the server never
      binds a non-loopback address nor forwards the bearer to a
      non-allowlisted upstream).
    """
    try:
        host = resolve_bind_host()
        resolve_upstream()
    except ValueError as exc:
        print(f"nvidia-responses-proxy: refusing to start: {exc}", file=sys.stderr)
        return 2
    server = ThreadingHTTPServer((host, PORT), Handler)
    print(f"nvidia-responses-proxy listening on http://{host}:{PORT} -> {UPSTREAM}", file=sys.stderr)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
