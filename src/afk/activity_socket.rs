//! Authenticated abstract-datagram signals for the AFK indicator.

use base64::{engine::general_purpose::STANDARD, Engine as _};
use serde::Deserialize;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::mem::{offset_of, size_of, zeroed};
use std::os::unix::ffi::OsStrExt;

/// One request from the Python AFK socket adapter.
#[derive(Debug, Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Operation {
    /// Open an abstract activity or toggle receiver.
    Open { channel: String },
    /// Drain pending signals from an owned socket descriptor.
    Capture { fd: i32, toggle: bool },
}

/// Answer one AFK socket request.
/// Parameters: operation - decoded action and arguments.
/// Returns: an owned descriptor or base64-encoded signal bytes.
pub fn answer(operation: Operation) -> Value {
    let action = match &operation {
        Operation::Open { .. } => "open",
        Operation::Capture { .. } => "capture",
    };
    eprintln!("afk::activity_socket::answer action={action}");
    let result = match operation {
        Operation::Open { channel } => json!(activity_socket(&channel)),
        Operation::Capture { fd, toggle } => json!(captured_activity(fd, toggle)),
    };
    let reply = json!({"result": result, "events": []});
    eprintln!("afk::activity_socket::answer replied=true");
    reply
}

/// Open a local, per-session authenticated datagram receiver.
/// Parameters: channel - abstract socket name prefix.
/// Returns: a nonblocking owned descriptor, or None when unavailable.
fn activity_socket(channel: &str) -> Option<i32> {
    eprintln!("afk::activity_socket::activity_socket channel={channel:?}");
    let uid = unsafe { libc::getuid() };
    let runtime =
        std::env::var_os("XDG_RUNTIME_DIR").unwrap_or_else(|| format!("/run/user/{uid}").into());
    let mut identity = runtime.as_os_str().as_bytes().to_vec();
    if channel == "acc-afk-toggle-" {
        identity.push(0);
        identity.extend(crate::state::home_dir().as_os_str().as_bytes());
        identity.push(0);
        identity.extend(
            std::env::var_os("DISPLAY")
                .unwrap_or_else(|| ":0".into())
                .as_os_str()
                .as_bytes(),
        );
    }
    let digest = format!("{:x}", Sha256::digest(&identity));
    let mut address = vec![0];
    address.extend(channel.as_bytes());
    address.extend(digest.as_bytes());
    let result = open_address(&address);
    eprintln!(
        "afk::activity_socket::activity_socket opened={}",
        result.is_some()
    );
    result
}

/// Bind one abstract unix datagram address.
/// Parameters: address - leading-NUL abstract socket name.
/// Returns: an owned nonblocking descriptor with credential passing enabled.
fn open_address(address: &[u8]) -> Option<i32> {
    eprintln!("afk::activity_socket::open_address bytes={}", address.len());
    if address.len() > 108 {
        eprintln!("afk::activity_socket::open_address result=None");
        return None;
    }
    // SAFETY: socket and setsockopt receive plain integers and a valid int pointer.
    let fd = unsafe {
        let fd = libc::socket(libc::AF_UNIX, libc::SOCK_DGRAM | libc::SOCK_NONBLOCK, 0);
        if fd < 0 {
            return None;
        }
        let enabled: libc::c_int = 1;
        if libc::setsockopt(
            fd,
            libc::SOL_SOCKET,
            libc::SO_PASSCRED,
            (&enabled as *const libc::c_int).cast(),
            size_of::<libc::c_int>() as libc::socklen_t,
        ) < 0
        {
            libc::close(fd);
            return None;
        }
        fd
    };
    // SAFETY: zero is a valid initial sockaddr_un; sun_path is filled below.
    let mut socket_address: libc::sockaddr_un = unsafe { zeroed() };
    socket_address.sun_family = libc::AF_UNIX as libc::sa_family_t;
    socket_address.sun_path[..address.len()]
        .iter_mut()
        .zip(address)
        .for_each(|(target, source)| *target = *source as libc::c_char);
    // SAFETY: the sockaddr and its exact abstract-address length remain valid for the call.
    let bound = unsafe {
        libc::bind(
            fd,
            (&socket_address as *const libc::sockaddr_un).cast(),
            (offset_of!(libc::sockaddr_un, sun_path) + address.len()) as libc::socklen_t,
        )
    };
    if bound < 0 {
        // SAFETY: fd is owned here and has not been wrapped by Python yet.
        unsafe { libc::close(fd) };
        eprintln!("afk::activity_socket::open_address result=None");
        return None;
    }
    eprintln!("afk::activity_socket::open_address fd={fd}");
    Some(fd)
}

/// Consume pending activity signals from the current user.
/// Parameters: fd - receiver descriptor; toggle - read one hotkey request instead of a batch.
/// Returns: base64-encoded accepted datagrams.
fn captured_activity(fd: i32, toggle: bool) -> Vec<String> {
    eprintln!("afk::activity_socket::captured_activity fd={fd} toggle={toggle}");
    let mut result = Vec::new();
    for _ in 0..if toggle { 1 } else { 256 } {
        let mut data = [0_u8; 32];
        let mut control = [0_u8; 64];
        // SAFETY: all pointed-to storage is valid and writable for this call.
        let (read, message) = unsafe {
            let mut iov = libc::iovec {
                iov_base: data.as_mut_ptr().cast(),
                iov_len: data.len(),
            };
            let mut message: libc::msghdr = zeroed();
            message.msg_iov = &mut iov;
            message.msg_iovlen = 1;
            message.msg_control = control.as_mut_ptr().cast();
            message.msg_controllen = libc::CMSG_SPACE(size_of::<[i32; 3]>() as u32) as usize;
            let read = libc::recvmsg(fd, &mut message, 0);
            (read, message)
        };
        if read < 0 {
            break;
        }
        let data = &data[..read as usize];
        let accepted = if toggle {
            data == b"toggle"
        } else {
            data == b"activity" || data == b"media" || data.starts_with(b"media:")
        };
        // SAFETY: message and its control buffer remain alive while credentials are parsed.
        let uid = unsafe { credential_uid(&message) };
        if accepted && uid == Some(unsafe { libc::getuid() }) {
            result.push(STANDARD.encode(data));
        }
    }
    eprintln!(
        "afk::activity_socket::captured_activity count={}",
        result.len()
    );
    result
}

/// Read the sender uid from a received message's credentials.
/// Parameters: message - completed recvmsg header and live control buffer.
/// Returns: the sender uid when Linux supplied SCM_CREDENTIALS.
///
/// # Safety
/// The message's control pointer must reference its still-live received buffer.
unsafe fn credential_uid(message: &libc::msghdr) -> Option<u32> {
    // SAFETY: guaranteed by the caller's live recvmsg buffer.
    let mut header = unsafe { libc::CMSG_FIRSTHDR(message) };
    while !header.is_null() {
        // SAFETY: header came from CMSG_FIRSTHDR or CMSG_NXTHDR for this message.
        let current = unsafe { &*header };
        if current.cmsg_level == libc::SOL_SOCKET
            && current.cmsg_type == libc::SCM_CREDENTIALS
            && current.cmsg_len >= unsafe { libc::CMSG_LEN(size_of::<[i32; 3]>() as u32) } as usize
        {
            // SAFETY: the length check covers three native ints in the control data.
            let credentials =
                unsafe { std::ptr::read_unaligned(libc::CMSG_DATA(header).cast::<[i32; 3]>()) };
            return Some(credentials[1] as u32);
        }
        // SAFETY: header belongs to the same live message.
        header = unsafe { libc::CMSG_NXTHDR(message, header) };
    }
    None
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Verify overlong abstract socket addresses are rejected.
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn rejects_long_addresses() {
        eprintln!("parameters=none");
        assert!(open_address(&[0; 109]).is_none());
        eprintln!("None");
    }
}
