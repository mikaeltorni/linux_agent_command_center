#!/usr/bin/env python3
"""freellmapi_responses_proxy.py — Translate Codex Responses API calls.

Components:
  - response_input_to_messages(): Converts Responses `input` payloads to chat
    completion messages.
  - chat_completion_payload(): Builds a FreeLLMAPI chat-completions request.
  - ProxyHandler: Minimal HTTP handler for `/v1/responses` and `/v1/models`.
  - main(): Starts the local compatibility proxy.

Usage:
  FREELLMAPI_TARGET_BASE_URL=http://localhost:3001/v1 \
    FREELLMAPI_API_KEY=freellmapi-your-key \
    python3 scripts/freellmapi_responses_proxy.py --host 127.0.0.1 --port 3311
"""

from __future__ import annotations

import argparse
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def response_input_to_messages(response_input: Any) -> list[dict[str, Any]]:
    """Convert a Responses API input field to chat-completion messages.

    Args:
        response_input: String or list from a `/v1/responses` request.

    Returns:
        OpenAI chat-completions style messages.
    """
    if isinstance(response_input, str):
        return [{"role": "user", "content": response_input}]

    messages: list[dict[str, Any]] = []
    if not isinstance(response_input, list):
        return [{"role": "user", "content": str(response_input)}]

    for item in response_input:
        if not isinstance(item, dict):
            messages.append({"role": "user", "content": str(item)})
            continue

        role = item.get("role") or "user"
        content = item.get("content", "")
        if isinstance(content, str):
            text = content
        elif isinstance(content, list):
            parts: list[str] = []
            for part in content:
                if not isinstance(part, dict):
                    parts.append(str(part))
                    continue
                if "text" in part:
                    parts.append(str(part["text"]))
                elif "content" in part:
                    parts.append(str(part["content"]))
                elif "input_text" in part:
                    parts.append(str(part["input_text"]))
            text = "\n".join(part for part in parts if part)
        else:
            text = str(content)
        messages.append({"role": role, "content": text})
    return messages


def chat_completion_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Build a FreeLLMAPI chat-completions payload from a Responses payload.

    Args:
        payload: Decoded JSON request sent by Codex to `/v1/responses`.

    Returns:
        JSON payload for `/v1/chat/completions`.
    """
    chat_payload: dict[str, Any] = {
        "model": payload.get("model") or os.environ.get("FREELLMAPI_MODEL", "auto"),
        "messages": response_input_to_messages(payload.get("input", "")),
        "stream": bool(payload.get("stream", False)),
    }
    if "temperature" in payload:
        chat_payload["temperature"] = payload["temperature"]
    if "top_p" in payload:
        chat_payload["top_p"] = payload["top_p"]
    if "max_output_tokens" in payload:
        chat_payload["max_tokens"] = payload["max_output_tokens"]
    if "tools" in payload:
        chat_payload["tools"] = payload["tools"]
    if "tool_choice" in payload:
        chat_payload["tool_choice"] = payload["tool_choice"]
    return chat_payload


def response_object(model: str, text: str) -> dict[str, Any]:
    """Create a minimal Responses API JSON object for Codex.

    Args:
        model: Model name returned to Codex.
        text: Assistant text content.

    Returns:
        Responses-compatible JSON object.
    """
    return {
        "id": "resp_freellmapi",
        "object": "response",
        "created_at": 0,
        "status": "completed",
        "model": model,
        "output": [
            {
                "id": "msg_freellmapi",
                "type": "message",
                "status": "completed",
                "role": "assistant",
                "content": [{"type": "output_text", "text": text, "annotations": []}],
            }
        ],
        "output_text": text,
        "usage": None,
    }


def error_response_object(model: str, message: str, status: int = 429) -> dict[str, Any]:
    """Create a minimal failed Responses API object.

    Args:
        model: Model name returned to Codex.
        message: User-facing failure message.
        status: HTTP-style status code associated with the failure.

    Returns:
        Responses-compatible failure JSON.
    """
    return {
        "id": "resp_freellmapi_error",
        "object": "response",
        "created_at": 0,
        "status": "failed",
        "model": model,
        "output": [],
        "output_text": "",
        "error": {"message": message, "type": "provider_error", "code": str(status)},
        "usage": None,
    }


class ProxyHandler(BaseHTTPRequestHandler):
    """HTTP handler that translates Codex Responses requests to FreeLLMAPI."""

    server_version = "FreeLLMAPIResponsesProxy/1.0"

    def log_message(self, fmt: str, *args: object) -> None:
        """Write compact request logs to stderr."""
        if os.environ.get("FREELLMAPI_PROXY_DEBUG"):
            super().log_message(fmt, *args)

    def do_GET(self) -> None:
        """Handle lightweight health and models requests."""
        if self.path in {"/health", "/v1/health"}:
            self.send_json({"status": "ok"})
            return
        if self.path == "/v1/models":
            self.send_json({"object": "list", "data": [{"id": os.environ.get("FREELLMAPI_MODEL", "auto"), "object": "model"}]})
            return
        self.send_error(404, "not found")

    def do_POST(self) -> None:
        """Handle `/v1/responses` by calling FreeLLMAPI chat completions."""
        if self.path != "/v1/responses":
            self.send_error(404, "not found")
            return

        try:
            length = int(self.headers.get("content-length", "0"))
            payload = json.loads(self.rfile.read(length) or b"{}")
        except Exception as exc:
            self.send_error(400, f"invalid JSON: {exc}")
            return

        chat_payload = chat_completion_payload(payload)
        if chat_payload.get("stream"):
            self.proxy_stream(chat_payload)
        else:
            self.proxy_json(chat_payload)

    def send_json(self, payload: dict[str, Any], status: int = 200) -> None:
        """Send a JSON response."""
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def upstream_request(self, payload: dict[str, Any]) -> Request:
        """Create an upstream FreeLLMAPI request."""
        base_url = os.environ.get("FREELLMAPI_TARGET_BASE_URL", "http://localhost:3001/v1").rstrip("/")
        api_key = os.environ.get("FREELLMAPI_API_KEY", "freellmapi-dev-key")
        return Request(
            f"{base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "authorization": f"Bearer {api_key}",
                "content-type": "application/json",
                "accept": "text/event-stream" if payload.get("stream") else "application/json",
            },
            method="POST",
        )

    def proxy_json(self, payload: dict[str, Any]) -> None:
        """Proxy a non-streaming completion and return a Responses object."""
        try:
            with urlopen(self.upstream_request(payload), timeout=120) as response:
                upstream = json.loads(response.read())
        except HTTPError as exc:
            message = exc.read().decode("utf-8", errors="replace")
            self.send_json(error_response_object(payload.get("model", "auto"), message, exc.code), status=200)
            return
        except URLError as exc:
            self.send_error(502, str(exc))
            return

        choice = (upstream.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        content = message.get("content") or ""
        self.send_json(response_object(payload.get("model", "auto"), content))

    def proxy_stream(self, payload: dict[str, Any]) -> None:
        """Proxy a streaming completion as Responses-style SSE events."""
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.send_header("cache-control", "no-cache")
        self.end_headers()

        self.send_sse("response.created", {"type": "response.created", "response": response_object(payload.get("model", "auto"), "")})
        self.send_sse("response.output_item.added", {"type": "response.output_item.added", "output_index": 0, "item": {"id": "msg_freellmapi", "type": "message", "role": "assistant", "content": []}})
        self.send_sse("response.content_part.added", {"type": "response.content_part.added", "item_id": "msg_freellmapi", "output_index": 0, "content_index": 0, "part": {"type": "output_text", "text": ""}})

        full_text: list[str] = []
        try:
            with urlopen(self.upstream_request(payload), timeout=120) as response:
                for raw_line in response:
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line.startswith("data:"):
                        continue
                    data = line.removeprefix("data:").strip()
                    if data == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    delta = ((chunk.get("choices") or [{}])[0].get("delta") or {}).get("content") or ""
                    if delta:
                        full_text.append(delta)
                        self.send_sse("response.output_text.delta", {"type": "response.output_text.delta", "item_id": "msg_freellmapi", "output_index": 0, "content_index": 0, "delta": delta})
        except Exception as exc:
            self.send_sse("response.failed", {"type": "response.failed", "response": {"status": "failed", "error": {"message": str(exc)}}})
            return

        text = "".join(full_text)
        self.send_sse("response.content_part.done", {"type": "response.content_part.done", "item_id": "msg_freellmapi", "output_index": 0, "content_index": 0, "part": {"type": "output_text", "text": text}})
        self.send_sse("response.output_item.done", {"type": "response.output_item.done", "output_index": 0, "item": response_object(payload.get("model", "auto"), text)["output"][0]})
        self.send_sse("response.completed", {"type": "response.completed", "response": response_object(payload.get("model", "auto"), text)})
        self.wfile.write(b"data: [DONE]\n\n")

    def send_sse(self, event: str, payload: dict[str, Any]) -> None:
        """Write one Server-Sent Event."""
        self.wfile.write(f"event: {event}\n".encode("utf-8"))
        self.wfile.write(f"data: {json.dumps(payload)}\n\n".encode("utf-8"))
        self.wfile.flush()


def main() -> int:
    """Start the compatibility proxy server."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default=os.environ.get("FREELLMAPI_PROXY_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("FREELLMAPI_PROXY_PORT", "3311")))
    parser.add_argument("--self-test", action="store_true", help="Run an end-to-end proxy test with a mock chat backend.")
    args = parser.parse_args()
    if args.self_test:
        return run_self_test()
    ThreadingHTTPServer((args.host, args.port), ProxyHandler).serve_forever()
    return 0


class MockFreeLLMAPIHandler(BaseHTTPRequestHandler):
    """Tiny mock FreeLLMAPI chat-completions backend for proxy tests."""

    def log_message(self, fmt: str, *args: object) -> None:
        """Suppress mock server logs."""
        return None

    def do_POST(self) -> None:
        """Return a deterministic chat-completions response."""
        if self.path != "/v1/chat/completions":
            self.send_error(404)
            return
        length = int(self.headers.get("content-length", "0"))
        self.rfile.read(length)
        body = json.dumps(
            {
                "id": "chatcmpl_mock",
                "object": "chat.completion",
                "choices": [{"index": 0, "message": {"role": "assistant", "content": "OK"}, "finish_reason": "stop"}],
            }
        ).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def run_server(server: ThreadingHTTPServer) -> threading.Thread:
    """Run an HTTP server in a daemon thread."""
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return thread


def run_self_test() -> int:
    """Run an end-to-end Codex Responses-to-chat proxy test.

    Returns:
        0 when a request through `/v1/responses` returns the mock response.
    """
    mock_server = ThreadingHTTPServer(("127.0.0.1", 0), MockFreeLLMAPIHandler)
    mock_port = mock_server.server_address[1]
    proxy_server = ThreadingHTTPServer(("127.0.0.1", 0), ProxyHandler)
    proxy_port = proxy_server.server_address[1]

    previous_base = os.environ.get("FREELLMAPI_TARGET_BASE_URL")
    previous_key = os.environ.get("FREELLMAPI_API_KEY")
    os.environ["FREELLMAPI_TARGET_BASE_URL"] = f"http://127.0.0.1:{mock_port}/v1"
    os.environ["FREELLMAPI_API_KEY"] = "freellmapi-test-key"

    run_server(mock_server)
    run_server(proxy_server)
    try:
        payload = json.dumps({"model": "auto", "input": "Return exactly OK", "stream": False}).encode()
        request = Request(
            f"http://127.0.0.1:{proxy_port}/v1/responses",
            data=payload,
            headers={"content-type": "application/json", "authorization": "Bearer freellmapi-test-key"},
            method="POST",
        )
        response = json.loads(urlopen(request, timeout=5).read())
        if response.get("output_text") != "OK":
            print(f"Unexpected proxy response: {response}", file=sys.stderr)
            return 1
        with tempfile.TemporaryDirectory() as codex_home:
            config = Path(codex_home) / "config.toml"
            config.write_text(
                "\n".join(
                    [
                        'model_provider = "freellmapi"',
                        'model = "auto"',
                        'approval_policy = "never"',
                        'sandbox_mode = "danger-full-access"',
                        "",
                        "[model_providers.freellmapi]",
                        'name = "FreeLLMAPI"',
                        f'base_url = "http://127.0.0.1:{proxy_port}/v1"',
                        'env_key = "FREELLMAPI_API_KEY"',
                        'wire_api = "responses"',
                        "requires_openai_auth = false",
                        "",
                    ]
                ),
                encoding="utf-8",
            )
            doctor = subprocess.run(
                ["codex", "doctor", "--summary", "--no-color", "--ascii"],
                env={**os.environ, "CODEX_HOME": codex_home, "FREELLMAPI_API_KEY": "freellmapi-test-key"},
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                check=False,
                timeout=10,
            )
            if doctor.returncode != 0:
                print(doctor.stdout, file=sys.stderr)
                print(doctor.stderr, file=sys.stderr)
                return doctor.returncode
        print("FreeLLMAPI Responses proxy self-test passed.")
        return 0
    finally:
        proxy_server.shutdown()
        mock_server.shutdown()
        if previous_base is None:
            os.environ.pop("FREELLMAPI_TARGET_BASE_URL", None)
        else:
            os.environ["FREELLMAPI_TARGET_BASE_URL"] = previous_base
        if previous_key is None:
            os.environ.pop("FREELLMAPI_API_KEY", None)
        else:
            os.environ["FREELLMAPI_API_KEY"] = previous_key


if __name__ == "__main__":
    raise SystemExit(main())
