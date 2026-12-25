"""End-to-end tests for the NVIDIA Responses-to-Chat proxy binary.

The proxy accepts only the real NVIDIA origin, so the tests put a local
HTTPS_PROXY in front of it that ends TLS with a throwaway certificate.
"""

import contextlib
import json
import socket
import ssl
import subprocess
import threading
import time
import urllib.error
import urllib.request

import pytest

from rust_tools import tool_path

SSE = "data: "


class Upstream:
    """A fake integrate.api.nvidia.com behind an HTTP CONNECT proxy."""

    def __init__(self, directory):
        """Create the certificate and start accepting connections.

        Parameters: directory - writable directory for the certificate.
        Returns: None.
        """
        print(f"self={type(self).__name__} directory={directory}")
        self.certificate = directory / "cert.pem"
        key = directory / "key.pem"
        subprocess.run(
            ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
             "-keyout", key, "-out", self.certificate, "-subj", "/CN=integrate.api.nvidia.com",
             "-addext", "subjectAltName=DNS:integrate.api.nvidia.com",
             "-addext", "basicConstraints=critical,CA:FALSE"],
            check=True, capture_output=True,
        )
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.load_cert_chain(self.certificate, key)
        self.status, self.content_type, self.parts = "200 OK", "text/event-stream", []
        self.seen = []
        self.release = threading.Event()
        self.release.set()
        self.socket = socket.create_server(("127.0.0.1", 0))
        self.port = self.socket.getsockname()[1]
        threading.Thread(target=self.accept, daemon=True).start()
        print(None)

    def accept(self):
        """Answer connections one at a time until the socket closes.

        Parameters: self - fake upstream.
        Returns: None.
        """
        print(f"port={self.port}")
        while True:
            try:
                client, _ = self.socket.accept()
            except OSError:
                break
            with client:
                head = b""
                while b"\r\n\r\n" not in head:
                    head += client.recv(4096)
                client.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
                with self.context.wrap_socket(client, server_side=True) as secure:
                    self.answer(secure, head.split(b"\r\n")[0].decode())
        print(None)

    def answer(self, secure, connect):
        """Record one request and send the prepared reply.

        Parameters: secure - TLS connection; connect - the CONNECT line.
        Returns: None.
        """
        print(f"connect={connect}")
        with secure.makefile("rb") as reader:
            start = reader.readline().decode().split()
            headers = {}
            while (line := reader.readline().decode().strip()):
                name, value = line.split(":", 1)
                headers[name.lower()] = value.strip()
            body = reader.read(int(headers.get("content-length", 0)))
        # Behind a proxy, ureq names the full URL in the request line.
        path = start[1].removeprefix("https://integrate.api.nvidia.com")
        self.seen.append((connect, start[0], path, headers, body))
        secure.sendall(f"HTTP/1.1 {self.status}\r\nContent-Type: {self.content_type}\r\n"
                       "Connection: close\r\n\r\n".encode())
        for index, part in enumerate(self.parts):
            if index:
                assert self.release.wait(10)
            secure.sendall(part)
        # End TLS properly; the proxy may close first without answering.
        secure.settimeout(0.2)
        with contextlib.suppress(OSError):
            secure.unwrap()
        print(None)


class Proxy:
    """A running proxy process and its fake upstream."""

    def __init__(self, directory):
        """Start the proxy on a free loopback port.

        Parameters: directory - temporary state directory.
        Returns: None.
        """
        print(f"self={type(self).__name__} directory={directory}")
        self.upstream = Upstream(directory)
        self.state = directory / "state"
        with socket.create_server(("127.0.0.1", 0)) as probe:
            self.port = probe.getsockname()[1]
        self.log = directory / "proxy.log"
        with self.log.open("w") as log:
            self.process = subprocess.Popen(
                [tool_path("nvidia-responses-proxy")], stderr=log,
                env={"HTTPS_PROXY": f"http://127.0.0.1:{self.upstream.port}", "XDG_STATE_HOME": str(self.state),
                     "SSL_CERT_FILE": str(self.upstream.certificate), "NVIDIA_PROXY_PORT": str(self.port)},
            )
        deadline = time.monotonic() + 10
        while "listening on" not in self.log.read_text():
            assert self.process.poll() is None and time.monotonic() < deadline, self.log.read_text()
            time.sleep(0.02)
        print(None)

    def open(self, path, body=None):
        """Send one request with test credentials.

        Parameters: path - request path; body - bytes or JSON value, None for GET.
        Returns: the open response.
        """
        print(f"path={path} body={body}")
        data = body if body is None or isinstance(body, bytes) else json.dumps(body).encode()
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data,
                                         headers={"Authorization": "Bearer test-secret", "api-key": "test-key"})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        result = opener.open(request, timeout=20)
        print(result.status)
        return result

    def events(self, body):
        """Send a Responses request and read every reply event.

        Parameters: body - Responses request.
        Returns: the parsed events.
        """
        print(f"body={body}")
        with self.open("/v1/responses", body) as response:
            assert response.headers["Content-Type"] == "text/event-stream"
            result = [json.loads(line[len(SSE):]) for line in response.read().decode().splitlines() if line]
        print(result)
        return result


@pytest.fixture
def proxy(tmp_path):
    """Run a proxy for one test.

    Parameters: tmp_path - test directory.
    Returns: the running proxy.
    """
    print(f"tmp_path={tmp_path}")
    running = Proxy(tmp_path)
    yield running
    running.process.kill()
    running.process.wait()
    running.upstream.socket.close()
    print(None)


def chunk(delta=None, **extra):
    """Frame one upstream chunk.

    Parameters: delta - choice delta, None for no choices; extra - other chunk fields.
    Returns: the event bytes.
    """
    print(f"delta={delta} extra={extra}")
    choices = [] if delta is None else [{"delta": delta}]
    result = f"data: {json.dumps({'choices': choices, **extra})}\n\n".encode()
    print(result)
    return result


def test_request_is_translated_with_credentials(proxy):
    """Every supported input item and tool reaches NVIDIA in chat form.

    Parameters: proxy - running proxy.
    Returns: None.
    """
    print("proxy=running")
    proxy.upstream.parts = [b"data: [DONE]\n\n"]
    proxy.events({
        "model": "z-ai/glm-5.2", "instructions": "Be terse.", "max_output_tokens": 9, "temperature": 0,
        "tool_choice": "auto", "parallel_tool_calls": False,
        "input": [
            {"role": "developer", "content": "dev"},
            {"role": "user", "content": [{"type": "input_text", "text": "hi "}, {"type": "input_image"}, "thére"]},
            {"type": "reasoning", "summary": []},
            {"type": "function_call", "call_id": "c1", "name": "shell", "arguments": "{}"},
            {"type": "function_call_output", "call_id": "c1", "output": "file.txt"},
            {"type": "function_call_output", "id": "c2", "output": {"é": [1, 2]}},
        ],
        "tools": [{"type": "function", "name": "shell", "description": "run", "parameters": {"type": "object"}},
                  {"type": "web_search"}],
    })
    connect, method, path, headers, body = proxy.upstream.seen[0]
    assert connect.startswith("CONNECT integrate.api.nvidia.com:443")
    assert (method, path) == ("POST", "/v1/chat/completions")
    assert (headers["authorization"], headers["api-key"]) == ("Bearer test-secret", "test-key")
    assert json.loads(body) == {
        "model": "z-ai/glm-5.2", "stream": True, "stream_options": {"include_usage": True},
        "max_tokens": 9, "temperature": 0, "tool_choice": "auto", "parallel_tool_calls": False,
        "messages": [
            {"role": "system", "content": "Be terse."}, {"role": "system", "content": "dev"},
            {"role": "user", "content": "hi thére"},
            {"role": "assistant", "content": None, "tool_calls": [
                {"id": "c1", "type": "function", "function": {"name": "shell", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "c1", "content": "file.txt"},
            {"role": "tool", "tool_call_id": "c2", "content": '{"\\u00e9": [1, 2]}'},
        ],
        "tools": [{"type": "function", "function": {
            "name": "shell", "description": "run", "parameters": {"type": "object"}}}],
    }
    counts = json.loads((proxy.state / "nvidia-responses-proxy" / "requests.json").read_text())
    assert list(counts.values()) == [1]
    log = proxy.log.read_text()
    assert "test-secret" not in log and "test-key" not in log and "Be terse" not in log


def test_stream_becomes_ordered_responses_events(proxy):
    """Reasoning, text and split tool calls become numbered output items.

    Parameters: proxy - running proxy.
    Returns: None.
    """
    print("proxy=running")
    call = {"index": 0, "id": "call_1", "function": {"name": "shell", "arguments": '{"cmd":'}}
    proxy.upstream.parts = [
        b": comment\n\ndata: not json\n\n", chunk({"reasoning_content": "thin"}), chunk({"reasoning": "king"}),
        chunk({"content": "HEL"}), chunk({"content": "LO"}), chunk({"tool_calls": [call]}),
        chunk({"tool_calls": [{"index": 0, "function": {"arguments": '"ls"}'}}]}),
        chunk(usage={"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7}),
        b"data: [DONE]\n\n", chunk({"content": "ignored"}),
    ]
    events = proxy.events({"model": "M", "input": "hi"})
    assert [event["type"].removeprefix("response.") for event in events] == [
        "created", "output_item.added", "reasoning_summary_text.delta", "reasoning_summary_text.delta",
        "output_item.added", "output_text.delta", "output_text.delta",
        "reasoning_summary_text.done", "output_item.done", "output_text.done", "output_item.done",
        "output_item.added", "output_item.done", "completed"]
    completed = events[-1]["response"]
    assert completed["status"] == "completed" and completed["model"] == "M"
    assert completed["usage"] == {"input_tokens": 5, "output_tokens": 2, "total_tokens": 7}
    reasoning, message, function = completed["output"]
    assert reasoning["summary"] == [{"type": "summary_text", "text": "thinking"}]
    assert message["content"] == [{"type": "output_text", "text": "HELLO", "annotations": []}]
    assert (function["call_id"], function["name"], function["arguments"]) == ("call_1", "shell", '{"cmd":"ls"}')
    assert [event["output_index"] for event in events if event["type"].endswith("item.done")] == [0, 1, 2]


def test_text_arrives_before_the_upstream_finishes(proxy):
    """Deltas are streamed at once, not collected until the end.

    Parameters: proxy - running proxy.
    Returns: None.
    """
    print("proxy=running")
    proxy.upstream.release.clear()
    proxy.upstream.parts = [chunk({"content": "early"}), b"data: [DONE]\n\n"]
    with proxy.open("/v1/responses", {"model": "M", "input": "hi"}) as response:
        seen = ""
        while "early" not in seen:
            seen += response.readline().decode()
        assert "response.completed" not in seen
        proxy.upstream.release.set()
        assert "response.completed" in response.read().decode()
    print(None)


def test_upstream_errors_reach_codex(proxy):
    """HTTP and connection errors become a response.failed event.

    Parameters: proxy - running proxy.
    Returns: None.
    """
    print("proxy=running")
    proxy.upstream.status, proxy.upstream.parts = "401 Unauthorized", [b"bad key"]
    (failed,) = proxy.events({"model": "M"})
    assert failed["type"] == "response.failed"
    assert failed["response"]["error"]["message"] == "upstream 401: bad key"
    proxy.upstream.socket.shutdown(socket.SHUT_RDWR)
    proxy.upstream.socket.close()
    (failed,) = proxy.events({"model": "M"})
    assert failed["response"]["error"]["message"].startswith("upstream error: ")
    with pytest.raises(urllib.error.HTTPError) as error:
        proxy.open("/v1/models")
    assert error.value.code == 502


def test_other_requests_pass_through(proxy):
    """Model lists, other posts and their error statuses are relayed as they are.

    Parameters: proxy - running proxy.
    Returns: None.
    """
    print("proxy=running")
    proxy.upstream.content_type, proxy.upstream.parts = "application/json", [b'{"data": []}']
    with proxy.open("/v1/models?limit=1") as response:
        assert (response.status, response.headers["Content-Type"]) == (200, "application/json")
        assert response.read() == b'{"data": []}'
    proxy.upstream.status = "429 Too Many Requests"
    with pytest.raises(urllib.error.HTTPError) as error:
        proxy.open("/v1/embeddings", b"raw body")
    assert error.value.code == 429 and error.value.read() == b'{"data": []}'
    assert [entry[1:3] for entry in proxy.upstream.seen] == [("GET", "/v1/models?limit=1"), ("POST", "/v1/embeddings")]
    assert proxy.upstream.seen[1][4] == b"raw body"
    assert not proxy.state.exists()


@pytest.mark.parametrize("body", [b"{not json", b"[]"])
def test_malformed_requests_are_rejected(proxy, body):
    """A body that is not a JSON object gets status 400 and no upstream call.

    Parameters: proxy - running proxy; body - malformed request.
    Returns: None.
    """
    print(f"proxy=running body={body}")
    with pytest.raises(urllib.error.HTTPError) as error:
        proxy.open("/v1/responses", body)
    assert error.value.code == 400
    assert proxy.upstream.seen == []


@pytest.mark.parametrize("name, value", [
    ("NVIDIA_PROXY_HOST", "0.0.0.0"), ("NVIDIA_PROXY_HOST", ""), ("NVIDIA_PROXY_PORT", "x"),
    ("NVIDIA_PROXY_UPSTREAM", "https://evil.example.com/v1"),
    ("NVIDIA_PROXY_UPSTREAM", "https://integrate.api.nvidia.com.evil.com/v1"),
])
def test_unsafe_settings_refuse_to_start(name, value):
    """A setting that could leak the API key stops the proxy with status 2.

    Parameters: name - environment variable; value - refused value.
    Returns: None.
    """
    print(f"name={name} value={value}")
    done = subprocess.run([tool_path("nvidia-responses-proxy")], env={name: value},
                          capture_output=True, text=True, timeout=10)
    assert done.returncode == 2, done.stderr
    assert "refusing to start" in done.stderr
