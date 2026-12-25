//! Bridge Codex's Responses API onto NVIDIA's Chat Completions API.
//!
//! Codex speaks only `POST /v1/responses`; the NVIDIA build API speaks only
//! `POST /v1/chat/completions`. The proxy translates between them, passes other
//! requests through, and forwards the client's credentials without storing them.

pub mod events;
pub mod requests_log;
pub mod server;
pub mod settings;
pub mod translate;
