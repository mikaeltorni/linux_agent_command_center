//! Environment settings, checked before the proxy starts.

const DEFAULT_UPSTREAM: &str = "https://integrate.api.nvidia.com/v1";
const UPSTREAM_BASE: &str = "https://integrate.api.nvidia.com";
const LOOPBACK_HOSTS: [&str; 3] = ["127.0.0.1", "::1", "localhost"];

/// Validated proxy settings.
#[derive(Clone, Debug)]
pub struct Settings {
    pub upstream: String,
    pub host: String,
    pub port: u16,
    pub debug: bool,
}

/// Read and validate every proxy setting.
/// Parameters: get - environment lookup.
/// Returns: the settings, or the reason the proxy must not start.
pub fn load(get: impl Fn(&str) -> Option<String>) -> Result<Settings, String> {
    eprintln!("settings::load parameters=environment");
    let port = get("NVIDIA_PROXY_PORT").unwrap_or_else(|| "11435".into());
    let settings = Settings {
        host: resolve_bind_host(&get("NVIDIA_PROXY_HOST").unwrap_or_else(|| "127.0.0.1".into()))?,
        upstream: resolve_upstream(&get("NVIDIA_PROXY_UPSTREAM").unwrap_or_default())?,
        port: port.trim().parse().map_err(|_| format!("NVIDIA_PROXY_PORT={port:?} is not a port number"))?,
        debug: get("NVIDIA_PROXY_DEBUG").as_deref() == Some("1"),
    };
    eprintln!("settings::load {settings:?}");
    Ok(settings)
}

/// Accept only the NVIDIA API, because the client's bearer token goes there.
/// Parameters: raw - configured URL; blank selects the default.
/// Returns: the URL without surrounding space or trailing slashes, or an error.
pub fn resolve_upstream(raw: &str) -> Result<String, String> {
    let trimmed = raw.trim();
    let candidate = if trimmed.is_empty() { DEFAULT_UPSTREAM } else { trimmed }.trim_end_matches('/');
    match candidate.strip_prefix(UPSTREAM_BASE) {
        Some(rest) if rest.is_empty() || rest.starts_with('/') => Ok(candidate.to_string()),
        _ => Err(format!("NVIDIA_PROXY_UPSTREAM={raw:?} is not allowlisted (allowed prefixes: {UPSTREAM_BASE}/)")),
    }
}

/// Accept only loopback hosts, so the bearer token never crosses the network.
/// Parameters: raw - configured host, optionally in IPv6 brackets.
/// Returns: the lowercase host without brackets, or an error.
pub fn resolve_bind_host(raw: &str) -> Result<String, String> {
    let lowered = raw.trim().to_lowercase();
    let host = lowered.strip_prefix('[').and_then(|rest| rest.strip_suffix(']')).unwrap_or(&lowered);
    if LOOPBACK_HOSTS.contains(&host) {
        return Ok(host.to_string());
    }
    Err(format!("NVIDIA_PROXY_HOST={raw:?} is not loopback (allowed: {})", LOOPBACK_HOSTS.join(", ")))
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Only the NVIDIA origin is accepted as an upstream.
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn upstream_is_allowlisted() {
        for blank in ["", "  "] {
            assert_eq!(resolve_upstream(blank).unwrap(), DEFAULT_UPSTREAM);
        }
        for good in [UPSTREAM_BASE, DEFAULT_UPSTREAM, "https://integrate.api.nvidia.com/v2"] {
            assert_eq!(resolve_upstream(good).unwrap(), good);
            assert_eq!(resolve_upstream(&format!(" {good}/ ")).unwrap(), good);
        }
        for bad in [
            "https://evil.example.com/v1",
            "http://integrate.api.nvidia.com/v1",
            "https://integrate.api.nvidia.com.evil.com/v1",
            "https://integrate.api.nvidia.com@evil.com/",
            "https://integrate.api.nvidia.com:443@evil.com/",
            "ftp://integrate.api.nvidia.com/",
            "file:///etc/passwd",
            "/tmp/evil",
            "127.0.0.1:11435",
            "integrate.api.nvidia.com/v1",
        ] {
            assert!(resolve_upstream(bad).is_err(), "accepted {bad}");
        }
    }

    /// Only loopback bind hosts are accepted.
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn bind_host_is_loopback() {
        for (raw, host) in [("127.0.0.1", "127.0.0.1"), ("[::1]", "::1"), ("::1", "::1"), (" LocalHost ", "localhost")] {
            assert_eq!(resolve_bind_host(raw).unwrap(), host);
        }
        for bad in ["0.0.0.0", "192.168.1.10", "10.0.0.5", "example.com", "", "   ", "::", "127.0.0.1.evil.com"] {
            assert!(resolve_bind_host(bad).is_err(), "accepted {bad:?}");
        }
    }
}
