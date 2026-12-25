//! Loopback HTTP server that relays requests to NVIDIA.

use super::events::{frame, next_chunk, Translator};
use super::requests_log::RequestsLog;
use super::settings::Settings;
use super::translate::{responses_to_chat, truthy};
use serde_json::{json, Map, Value};
use std::io::{self, BufRead, BufReader, Read, Write};
use std::net::{TcpListener, TcpStream};
use std::sync::Arc;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

const MAX_HEAD_BYTES: u64 = 256 * 1024;
const READ_TIMEOUT: Duration = Duration::from_secs(600);

/// State shared by all connections.
struct Proxy {
    settings: Settings,
    agent: ureq::Agent,
    requests: RequestsLog,
}

/// One parsed client request.
struct Request {
    method: String,
    path: String,
    authorization: Option<String>,
    api_key: Option<String>,
    body: Vec<u8>,
}

/// Serve until the process is stopped, one thread per connection.
/// Parameters: settings - validated settings; requests - daily counter.
/// Returns: only an error that prevents listening.
pub fn serve(settings: Settings, requests: RequestsLog) -> io::Result<()> {
    eprintln!("serve settings={settings:?}");
    let listener = TcpListener::bind((settings.host.as_str(), settings.port))?;
    eprintln!("nvidia-responses-proxy listening on {} -> {}", listener.local_addr()?, settings.upstream);
    let agent = ureq::AgentBuilder::new()
        .timeout_connect(READ_TIMEOUT)
        .timeout_read(READ_TIMEOUT)
        .try_proxy_from_env(true)
        .user_agent("nvidia-responses-proxy/1.0")
        .build();
    let proxy = Arc::new(Proxy { settings, agent, requests });
    for stream in listener.incoming() {
        let stream = match stream {
            Ok(stream) => stream,
            Err(error) => {
                // Running out of descriptors would otherwise spin this loop.
                eprintln!("accept failed: {error}");
                std::thread::sleep(Duration::from_millis(100));
                continue;
            }
        };
        let proxy = Arc::clone(&proxy);
        let started = std::thread::Builder::new().spawn(move || {
            if let Err(error) = proxy.handle(stream) {
                eprintln!("connection ended: {error}");
            }
        });
        if let Err(error) = started {
            eprintln!("thread failed: {error}");
        }
    }
    Ok(())
}

/// Read one HTTP request.
/// Parameters: stream - client connection.
/// Returns: the request, None when the client sent nothing, or an error.
fn read_request(stream: &TcpStream) -> io::Result<Option<Request>> {
    let mut reader = BufReader::new(stream);
    let mut head = Vec::new();
    loop {
        let mut line = Vec::new();
        let left = MAX_HEAD_BYTES - (head.len() as u64).min(MAX_HEAD_BYTES);
        if (&mut reader).take(left).read_until(b'\n', &mut line)? == 0 {
            if head.is_empty() {
                return Ok(None);
            }
            return Err(io::Error::new(io::ErrorKind::InvalidData, "incomplete or oversized request head"));
        }
        if line == b"\r\n" || line == b"\n" {
            break;
        }
        head.extend(line);
    }
    let head = String::from_utf8_lossy(&head);
    let mut lines = head.lines();
    let mut start = lines.next().unwrap_or("").split_whitespace();
    let mut request = Request {
        method: start.next().unwrap_or("").to_string(),
        path: start.next().unwrap_or("/").to_string(),
        authorization: None,
        api_key: None,
        body: Vec::new(),
    };
    let mut length = 0;
    for (name, value) in lines.filter_map(|line| line.split_once(':')) {
        let value = value.trim();
        match name.to_ascii_lowercase().as_str() {
            "authorization" => request.authorization = Some(value.to_string()),
            "api-key" => request.api_key = Some(value.to_string()),
            "content-length" => {
                length = value.parse().map_err(|_| io::Error::new(io::ErrorKind::InvalidData, "bad Content-Length"))?
            }
            _ => {}
        }
    }
    let received = reader.take(length).read_to_end(&mut request.body)?;
    if received as u64 != length {
        return Err(io::Error::new(io::ErrorKind::UnexpectedEof, "incomplete request body"));
    }
    Ok(Some(request))
}

/// Write a complete reply.
/// Parameters: stream - client connection; code - HTTP status; content_type - media type; body - reply bytes.
/// Returns: nothing, or a write error.
fn reply(mut stream: &TcpStream, code: u16, content_type: &str, body: &[u8]) -> io::Result<()> {
    eprintln!("reply code={code} bytes={}", body.len());
    let head = format!(
        "HTTP/1.0 {code} {}\r\nContent-Type: {content_type}\r\nContent-Length: {}\r\n\r\n",
        reason(code),
        body.len()
    );
    stream.write_all(head.as_bytes())?;
    stream.write_all(body)
}

/// Name an HTTP status.
/// Parameters: code - HTTP status.
/// Returns: a short reason phrase.
fn reason(code: u16) -> &'static str {
    match code {
        200..=299 => "OK",
        400 => "Bad Request",
        501 => "Not Implemented",
        502 => "Bad Gateway",
        _ => "Upstream Status",
    }
}

impl Proxy {
    /// Answer one client connection.
    /// Parameters: stream - client connection.
    /// Returns: nothing, or the I/O error that ended it.
    fn handle(&self, stream: TcpStream) -> io::Result<()> {
        let Some(request) = read_request(&stream)? else { return Ok(()) };
        if self.settings.debug {
            eprintln!("[proxy] {} {} len={}", request.method, request.path, request.body.len());
        }
        match request.method.as_str() {
            "POST" if request.path.trim_end_matches('/').ends_with("/responses") => {
                let now = SystemTime::now().duration_since(UNIX_EPOCH).map_or(0, |elapsed| elapsed.as_secs());
                self.requests.record(now);
                self.bridge(&stream, &request)
            }
            "GET" | "POST" => self.pass_through(&stream, &request),
            _ => reply(&stream, 501, "application/json", br#"{"error": {"message": "Unsupported method"}}"#),
        }
    }

    /// Prepare an upstream request that carries the client's credentials.
    /// Parameters: request - client request; method - HTTP method; url - upstream URL.
    /// Returns: the prepared request.
    fn upstream(&self, request: &Request, method: &str, url: &str) -> ureq::Request {
        let mut upstream = self.agent.request(method, url).set("Content-Type", "application/json");
        for (name, value) in [("Authorization", &request.authorization), ("api-key", &request.api_key)] {
            if let Some(value) = value.as_deref().filter(|value| !value.is_empty()) {
                upstream = upstream.set(name, value);
            }
        }
        upstream
    }

    /// Translate a Responses request and stream the reply events.
    /// Parameters: stream - client connection; request - client request.
    /// Returns: nothing, or the client write error.
    fn bridge(&self, mut stream: &TcpStream, request: &Request) -> io::Result<()> {
        let bytes: &[u8] = if request.body.is_empty() { b"{}" } else { &request.body };
        let Ok(body) = serde_json::from_slice::<Map<String, Value>>(bytes) else {
            let message = json!({"error": {"message": "invalid JSON in responses request"}});
            return reply(stream, 400, "application/json", message.to_string().as_bytes());
        };
        let chat = responses_to_chat(&body);
        let model = if truthy(&chat["model"]) { chat["model"].clone() } else { json!("") };
        let mut translator = Translator::new(model, &format!("resp_{}", random_hex()?));
        let url = format!("{}/chat/completions", self.settings.upstream);
        let sent = self.upstream(request, "POST", &url).send_string(&chat.to_string());
        let head = "HTTP/1.0 200 OK\r\nContent-Type: text/event-stream\r\nCache-Control: no-cache\r\n\r\n";
        stream.write_all(head.as_bytes())?;
        let mut upstream = match sent {
            Ok(response) => BufReader::new(response.into_reader()),
            Err(error) => {
                let message = match error {
                    ureq::Error::Status(code, response) => {
                        let mut detail = Vec::new();
                        let _ = response.into_reader().read_to_end(&mut detail);
                        format!("upstream {code}: {}", String::from_utf8_lossy(&detail))
                    }
                    other => format!("upstream error: {other}"),
                };
                return stream.write_all(frame(&translator.failed(&message)).as_bytes());
            }
        };
        stream.write_all(frame(&translator.created()).as_bytes())?;
        loop {
            match next_chunk(&mut upstream) {
                Ok(Some(chunk)) => {
                    for event in translator.chunk(&chunk) {
                        stream.write_all(frame(&event).as_bytes())?;
                    }
                }
                Ok(None) => break,
                Err(error) => {
                    let failure = translator.failed(&format!("upstream error: {error}"));
                    return stream.write_all(frame(&failure).as_bytes());
                }
            }
        }
        let closing: String = translator.finish().iter().map(frame).collect();
        stream.write_all(closing.as_bytes())
    }

    /// Relay any other request unchanged.
    /// Parameters: stream - client connection; request - client request.
    /// Returns: nothing, or the client write error.
    fn pass_through(&self, stream: &TcpStream, request: &Request) -> io::Result<()> {
        let tail = request.path.find("/v1").map_or(request.path.as_str(), |start| &request.path[start + 3..]);
        let upstream = self.upstream(request, &request.method, &format!("{}{tail}", self.settings.upstream));
        let sent = if request.method == "GET" {
            upstream.timeout(Duration::from_secs(120)).call()
        } else {
            upstream.send_bytes(&request.body)
        };
        let failure = |message: String| json!({"error": {"message": message}}).to_string();
        let response = match sent {
            Ok(response) | Err(ureq::Error::Status(_, response)) => response,
            Err(error) => return reply(stream, 502, "application/json", failure(error.to_string()).as_bytes()),
        };
        let code = response.status();
        let content_type = response.content_type().to_string();
        let mut body = Vec::new();
        match response.into_reader().read_to_end(&mut body) {
            Ok(_) => reply(stream, code, &content_type, &body),
            Err(error) => reply(stream, 502, "application/json", failure(error.to_string()).as_bytes()),
        }
    }
}

/// Create a response identifier suffix.
/// Parameters: none.
/// Returns: 16 random hexadecimal digits, or a read error.
fn random_hex() -> io::Result<String> {
    let mut bytes = [0u8; 8];
    std::fs::File::open("/dev/urandom")?.read_exact(&mut bytes)?;
    Ok(format!("{:016x}", u64::from_be_bytes(bytes)))
}
