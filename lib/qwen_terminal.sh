#!/usr/bin/env bash
# qwen_terminal.sh — Qwen agent terminal state management and follow-up input handling
#
# Components:
#   - reset_qwen_terminal_modes(): Reset terminal to clean state (colors, cursor, mouse).
#   - drain_qwen_terminal_input(): Drain any pending terminal input.
#   - restore_qwen_terminal(): Full terminal restoration after agent run.
#   - sanitize_qwen_followup(value): Strip ANSI escape sequences from follow-up text.
#   - consume_qwen_escape_sequence(): Consume a single CSI or OSC escape sequence.
#   - append_qwen_followup_char(ch): Compatibility stub kept for wrapper tests.
#   - read_qwen_followup(): UTF-8 aware editable prompt editor using python3/raw tty I/O.
#
# Dependencies:
#   - python3 and termios for raw /dev/tty editing.
#   - Requires a controlling TTY accessible via /dev/tty.

# ── Terminal mode reset ──────────────────────────────────────────────────────

# reset_qwen_terminal_modes — Reset terminal to clean state.
#   Sets normal attributes, shows cursor, enables mouse tracking modes 0/1/2/3/4/6,
#   disables bracketed paste (mode 2004), and resets alternate screen.
reset_qwen_terminal_modes() {
  printf '\033[0m\033[?25h\033[?1l\033[?7h\033[?12l\033[?1000l\033[?1002l\033[?1003l\033[?1004l\033[?1006l\033[?2004l\033[>4;0m\033[<u\033[<u\033[=0u' >&2
}

# ── Terminal input draining ──────────────────────────────────────────────────

# drain_qwen_terminal_input — Drain any pending terminal input.
#   Temporarily disables canonical mode and reads all available characters.
drain_qwen_terminal_input() {
  local old_stty junk
  old_stty="$(stty -g 2>/dev/null || true)"
  stty -icanon min 0 time 0 2>/dev/null || true
  while IFS= read -r -s -n 1 -t 0.02 junk; do
    :
  done
  if [ -n "$old_stty" ]; then
    stty "$old_stty" 2>/dev/null || true
  fi
}

# ── Terminal restoration ─────────────────────────────────────────────────────

# restore_qwen_terminal — Full terminal restoration after agent run.
#   Restores sane terminal settings, resets modes, drains input, and prints newline.
restore_qwen_terminal() {
  stty sane 2>/dev/null || true
  reset_qwen_terminal_modes
  drain_qwen_terminal_input
  stty sane 2>/dev/null || true
  printf '\r\n' >&2
}

# ── Follow-up text sanitization ──────────────────────────────────────────────

# sanitize_qwen_followup VALUE — Strip ANSI escape sequences from follow-up text.
#   Removes CSI, OSC, and raw ESC sequences from the input string.
#   Args:
#     $1: Raw follow-up text potentially containing escape sequences.
#   Returns:
#     Sanitized text via stdout (no trailing newline).
sanitize_qwen_followup() {
  local value="$1"
  local esc=$'\033'
  local csi="${esc}["
  local osc="${esc}]"
  local csi_re='^[0-?]*[ -/]*[@-~](.*)$'
  while [[ "$value" == *"$csi"* ]]; do
    local prefix="${value%%"$csi"*}"
    local rest="${value#*"$csi"}"
    if [[ "$rest" =~ $csi_re ]]; then
      value="${prefix}${BASH_REMATCH[1]}"
    else
      value="$prefix"
    fi
  done
  while [[ "$value" == *"$osc"* ]]; do
    local prefix="${value%%"$osc"*}"
    local rest="${value#*"$osc"}"
    if [[ "$rest" == *$'\a'* ]]; then
      value="${prefix}${rest#*$'\a'}"
    elif [[ "$rest" == *"${esc}\\\\"* ]]; then
      value="${prefix}${rest#*"${esc}\\\\"}"
    else
      value="$prefix"
    fi
  done
  while [[ "$value" == *"$esc"* ]]; do
    local prefix="${value%%"$esc"*}"
    local rest="${value#*"$esc"}"
    if [ -n "$rest" ]; then
      rest="${rest#?}"
    fi
    value="${prefix}${rest}"
  done
  printf '%s' "$value"
}

# ── Escape sequence consumption ──────────────────────────────────────────────

# consume_qwen_escape_sequence — Consume a single CSI or OSC escape sequence.
#   Reads characters until the sequence is complete (CSI ends with [@-~], OSC ends with BEL).
consume_qwen_escape_sequence() {
  local ch
  IFS= read -r -s -N 1 -t 0.02 ch || return 0
  case "$ch" in
    '[')
      while IFS= read -r -s -N 1 -t 0.02 ch; do
        case "$ch" in
          [@-~]) break ;;
        esac
      done
      ;;
    ']')
      while IFS= read -r -s -N 1 -t 0.02 ch; do
        if [ "$ch" = $'\a' ]; then
          break
        fi
        if [ "$ch" = $'\033' ]; then
          IFS= read -r -s -N 1 -t 0.02 ch || break
          [ "$ch" = "\\\\" ] && break
        fi
      done
      ;;
  esac
}

qwen_followup_prompt="${QWEN_CODEX_FOLLOWUP_PROMPT:-qwen follow-up> }"

# append_qwen_followup_char CH — Compatibility stub; read_qwen_followup is editable.
append_qwen_followup_char() {
  return 0
}
# Emit part 1 of the _read_qwen_followup_python heredoc content.
_shpart__read_qwen_followup_python_0() {
  cat <<ACC_HD__READ_QWEN_FOLLOWUP_PYTHON_0
import codecs
import os
import re
import select
import time
import signal
import sys
import termios
import unicodedata


ANSI_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b][^\x07\x1b]*(?:\x07|$)")

PROMPT = sys.argv[1] if len(sys.argv) > 1 else "qwen follow-up> "
tty_fd = None
cols = 80
exit_code = 0
interrupted = False
normal_decoder = codecs.getincrementaldecoder("utf-8")()
escape_buffer = ""
buffer = ""
cursor = 0


def terminal_columns():
    global cols
    try:
        width = os.get_terminal_size(tty_fd).columns or 80
    except (termios.error, OSError, ValueError):
        try:
            width = os.get_terminal_size(2).columns or 80
        except (termios.error, OSError, ValueError):
            width = 80
    if width < 41:
        width = 80
    cols = width


def char_width(ch):
    code = ord(ch)
    if code == 0 or unicodedata.combining(ch):
        return 0
    if unicodedata.east_asian_width(ch) in ("F", "W"):
        return 2
    return 1


def visible_len(text):
    return sum(char_width(ch) for ch in text)


def render():
    global buffer, cursor
    terminal_columns()
    display = PROMPT + buffer.replace("\t", "    ")
    target = visible_len(PROMPT) + visible_len(buffer[:cursor].replace("\t", "    "))
    # Return to column 0, clear the whole line, redraw, then place the cursor at
    # the logical edit position. No full-width padding: padding to the last
    # column leaves the terminal in a pending-autowrap state, so the next byte
    # (or an echoed keystroke) spills onto a fresh line — the multi-line bug.
    sys.stderr.write(f"\r\x1b[K{display}\r")
    if target > 0:
        sys.stderr.write(f"\x1b[{target}C")
    sys.stderr.flush()


def strip_ansi(text):
    return ANSI_RE.sub("", text).replace("\x1b", "")


ACC_HD__READ_QWEN_FOLLOWUP_PYTHON_0
}

# Emit part 2 of the _read_qwen_followup_python heredoc content.
_shpart__read_qwen_followup_python_1() {
  cat <<ACC_HD__READ_QWEN_FOLLOWUP_PYTHON_1
def clean_text(text):
    text = strip_ansi(text)
    out = []
    for ch in text:
        code = ord(ch)
        if ch == "\t":
            out.append("    ")
        elif ch == "\n" or 32 <= code < 127:
            out.append(ch)
    return "".join(out)


def delete_left():
    global buffer, cursor
    if cursor > 0:
        cursor -= 1
        delete_right()
        render()


def delete_right():
    global buffer, cursor
    if buffer and cursor < len(buffer):
        buffer = buffer[:cursor] + buffer[cursor + 1:]
        render()


def insert_char(ch):
    global buffer, cursor
    ch = clean_text(ch) or ch
    if not ch:
        return
    before = buffer[:cursor]
    after = buffer[cursor:]
    buffer = f"{before}{ch}{after}"
    cursor += len(ch)
    render()


def move_home():
    global cursor
    if cursor > 0:
        cursor = 0
        render()


def move_end():
    global cursor, buffer
    if cursor < len(buffer):
        cursor = len(buffer)
        render()


def move_left():
    global cursor
    if cursor > 0:
        cursor -= 1
        render()


def move_right():
    global cursor, buffer
    if cursor < len(buffer):
        cursor += 1
        render()


def move_word_left():
    move_cursor_to_previous_word_boundary()
    render()
ACC_HD__READ_QWEN_FOLLOWUP_PYTHON_1
}

# Emit part 3 of the _read_qwen_followup_python heredoc content.
_shpart__read_qwen_followup_python_2() {
  cat <<ACC_HD__READ_QWEN_FOLLOWUP_PYTHON_2

ACC_HD__READ_QWEN_FOLLOWUP_PYTHON_2
}

# Emit part 4 of the _read_qwen_followup_python heredoc content.
_shpart__read_qwen_followup_python_3() {
  cat <<ACC_HD__READ_QWEN_FOLLOWUP_PYTHON_3

def move_word_right():
    global cursor, buffer
    while cursor < len(buffer) and buffer[cursor].isspace():
        cursor += 1
    while cursor < len(buffer) and not buffer[cursor].isspace():
        cursor += 1
    render()


def move_cursor_to_previous_word_boundary():
    global buffer, cursor
    k = cursor
    # Skip any whitespace immediately to the left, then the word itself, so
    # repeated Ctrl-Left presses keep hopping word by word instead of sticking
    # at the first boundary.
    while k > 0 and buffer[k - 1].isspace():
        k -= 1
    while k > 0 and not buffer[k - 1].isspace():
        k -= 1
    cursor = k


def delete_word_left():
    global buffer, cursor
    while cursor > 0 and buffer[cursor - 1].isspace():
        cursor -= 1
    start = cursor
    while start > 0 and not buffer[start - 1].isspace():
        start -= 1
    if start < cursor:
        buffer = f"{buffer[:start]}{buffer[cursor:]}"
        cursor = start
        render()


def delete_word_right():
    global buffer, cursor
    while cursor < len(buffer) and buffer[cursor].isspace():
        cursor += 1
    end = cursor
    while end < len(buffer) and not buffer[end].isspace():
        end += 1
    if cursor < end:
        buffer = f"{buffer[:cursor]}{buffer[end:]}"
        render()


def handle_csi_sequence(seq):
    body = seq[2:]
    if not body:
        return
    final = body[-1]
    params = body[:-1]
    parts = params.split(";") if params else []
    # A trailing "5" modifier means Ctrl, "3" means Alt — both jump word-wise.
    modifier = parts[-1] if len(parts) > 1 else ""
    word = modifier in ("5", "3")
    if final == "D":
        move_word_left() if word else move_left()
    elif final == "C":
        move_word_right() if word else move_right()
    elif final in ("A", "B"):
        pass
    elif final == "H":
        move_home()
    elif final == "F":
        move_end()
    elif final == "~":
        num = parts[0] if parts else ""
ACC_HD__READ_QWEN_FOLLOWUP_PYTHON_3
}

# Emit part 5 of the _read_qwen_followup_python heredoc content.
_shpart__read_qwen_followup_python_4() {
  cat <<ACC_HD__READ_QWEN_FOLLOWUP_PYTHON_4
        if num == "3":
            delete_right()
        elif num in ("1", "7"):
            move_home()
        elif num in ("4", "8"):
            move_end()
    elif final == "u":
        # kitty CSI-u: "<codepoint>;<modifiers>u". modifier bit 4 (==Ctrl) makes
        # Backspace delete a word; otherwise it deletes one char.
        try:
            cp = int(parts[0]) if parts else 0
        except ValueError:
            cp = 0
        try:
            mods = int(modifier) if modifier else 1
        except ValueError:
            mods = 1
        ctrl = bool((mods - 1) & 4)
        if cp in (8, 127):
            delete_word_left() if ctrl else delete_left()
        elif cp == 9:
            insert_char("    ")
        elif cp not in (13, 10) and (32 <= cp < 127 or cp > 159):
            insert_char(chr(cp))

ACC_HD__READ_QWEN_FOLLOWUP_PYTHON_4
}

# Emit part 6 of the _read_qwen_followup_python heredoc content.
_shpart__read_qwen_followup_python_5() {
  cat <<ACC_HD__READ_QWEN_FOLLOWUP_PYTHON_5

def handle_escape_sequence(seq):
    global escape_buffer, buffer, cursor

    if seq == "\x1b[1D":
        move_cursor_to_previous_word_boundary()
        escape_buffer = ""
        return True

    if seq.startswith("\x1b[") and len(seq) > 2:
        known_final_bytes = ("A", "B", "C", "D", "F", "H", "J", "K", "L", "S", "T", "U", "V", "W", "X")
        final = seq[-1]
        # Accept full CSI sequences with any intermediate parameters (e.g.
        # "\x1b[1;5D" for Ctrl-Left), not just the bare single-byte forms. "u"
        # covers kitty-protocol CSI-u chords should they slip through.
        if final in known_final_bytes or final in ("~", "u"):
            handle_csi_sequence(seq)
            escape_buffer = ""
            return True

    if seq == "\x1bOH":
        move_home()
        escape_buffer = ""
        return True
    if seq == "\x1bOF":
        move_end()
        escape_buffer = ""
        return True
    if seq == "\x1bOD":
        move_left()
        escape_buffer = ""
        return True
    if seq == "\x1bOC":
        move_right()
        escape_buffer = ""
        return True

    return False


def handle_raw_byte(byte):
    global buffer, cursor, interrupted, exit_code, escape_buffer

    if byte == 0x1B:
        escape_buffer = "\x1b"
        return False

    if escape_buffer != "":
        seq = f"{escape_buffer}{chr(byte)}"
        if ord(chr(byte)) < 32 and chr(byte) not in ("\n", "\t"):
            escape_buffer = seq
            render()
            return False
        completed = handle_escape_sequence(seq)
        if not completed:
            escape_buffer = seq
        else:
            escape_buffer = ""
        render()
        # An escape sequence (arrow keys, Home/End, word jumps, ...) is an
        # editing action, never a line submission. Returning ``completed`` here
        # meant a lone arrow-key press would terminate the prompt.
        return False

    try:
        ch = normal_decoder.decode(bytes([byte]), final=False)
        if ch == "":
            return False

    except UnicodeDecodeError:
ACC_HD__READ_QWEN_FOLLOWUP_PYTHON_5
}

# Emit part 7 of the _read_qwen_followup_python heredoc content.
_shpart__read_qwen_followup_python_6() {
  cat <<ACC_HD__READ_QWEN_FOLLOWUP_PYTHON_6
        if byte in (4,):
            interrupted = True
            exit_code = 1
            return True
        if byte == 3:
            interrupted = True
            exit_code = 1
            return True
        if byte in (0x7F, 8):
            delete_left()
            return False
        if byte == 4:
            delete_right()
            return False
        if byte in (20, 19):
            delete_word_left()
            return False
        if byte in (5, 1):
            move_end()
            return False
        if byte == 21:
            move_home()
            return False
        if byte in (11, 12):
            delete_word_right()
            return False
        return False

ACC_HD__READ_QWEN_FOLLOWUP_PYTHON_6
}

# Emit part 8 of the _read_qwen_followup_python heredoc content.
_shpart__read_qwen_followup_python_7() {
  cat <<ACC_HD__READ_QWEN_FOLLOWUP_PYTHON_7
    if ch == "\t":
        insert_char("    ")
        return False
    if ch == "\r" or ch == "\n":
        normal_decoder.decode(b"", final=True)
        render()
        return True
    if ch == "":
        # Ctrl-Backspace arrives as ^H in legacy terminals -> delete word.
        delete_word_left()
        return False
    if ch == "":
        delete_left()
        return False

    if ord(ch) < 32 and ch not in ("\n", "\t"):
        if ch == "":
            move_home()
        elif ch == "":
            move_end()
        elif ch == "":
            buffer = buffer[cursor:]
            cursor = 0
            render()
        elif ch in ("", ""):
            buffer = buffer[:cursor]
            render()
        elif ch == "":
            delete_word_left()
        elif ch == "":
            interrupted = True
            exit_code = 1
            return True
        elif ch == "":
            if buffer and cursor < len(buffer):
                delete_right()
            else:
                interrupted = True
                exit_code = 1
                return True
        return False

    insert_char(ch)
    return False


settings = None
try:
    tty_fd = os.open("/dev/tty", os.O_RDWR)
except OSError:
    sys.exit(1)

old_sigint = signal.getsignal(signal.SIGINT)


def handle_sigint(signum, frame):
    global interrupted, exit_code
    interrupted = True
    exit_code = 1
    return None


try:
    settings = termios.tcgetattr(tty_fd)
except termios.error:
    sys.exit(1)

signal.signal(signal.SIGINT, handle_sigint)
ACC_HD__READ_QWEN_FOLLOWUP_PYTHON_7
}

# Emit part 9 of the _read_qwen_followup_python heredoc content.
_shpart__read_qwen_followup_python_8() {
  cat <<ACC_HD__READ_QWEN_FOLLOWUP_PYTHON_8
settings[0] &= ~(termios.IXON | termios.ISTRIP)
settings[3] &= ~(termios.ICANON | termios.ECHO | termios.ISIG | termios.IEXTEN | termios.ECHOK | termios.ECHOE | termios.ECHONL)

ACC_HD__READ_QWEN_FOLLOWUP_PYTHON_8
}

# Emit part 10 of the _read_qwen_followup_python heredoc content.
_shpart__read_qwen_followup_python_9() {
  cat <<ACC_HD__READ_QWEN_FOLLOWUP_PYTHON_9
try:
    termios.tcsetattr(tty_fd, termios.TCSAFLUSH, settings)
except termios.error:
    pass

# Qwen (and other TUIs) often leave the terminal in the kitty keyboard
# protocol, which re-encodes Ctrl/Alt chords (Ctrl-Backspace, Ctrl-Left, ...)
# as CSI-u sequences this editor would not recognise — so they appeared "dead".
# Push a zero-flag level so keys arrive as the legacy byte sequences the shell
# prompt sees, and pop it again on the way out (see the finally block).
try:
    os.write(tty_fd, b"\x1b[>0u")
except OSError:
    pass

render()

stop_main = False
while not stop_main:
    try:
        chunk = os.read(tty_fd, 4096)
    except InterruptedError:
        continue
    if not chunk:
        interrupted = True
        exit_code = 1
        break
    for byte in chunk:
        stop_main = handle_raw_byte(byte)

timeout = float(os.environ.get("QWEN_CODEX_PASTE_CONTINUE_TIMEOUT", "0.08"))
paste_buffer = bytearray()
if not interrupted and timeout > 0:
    deadline = time.monotonic() + timeout
else:
    deadline = None

while deadline is not None and time.monotonic() < deadline:
    remaining = max(0.0, deadline - time.monotonic())
    readable, _, _ = select.select([tty_fd], [], [], min(remaining, 0.1))
    if not readable:
        continue
    try:
        chunk = os.read(tty_fd, 4096)
    except (OSError, InterruptedError):
        break
    if not chunk:
        break
    paste_buffer.extend(chunk)

if paste_buffer:
    try:
        submitted_extra = normal_decoder.decode(bytes(paste_buffer), final=True)
    except UnicodeDecodeError:
        submitted_extra = ""
    cleaned_extra = clean_text(submitted_extra).replace("\t", "    ")
    if cleaned_extra:
        buffer += cleaned_extra
        cursor = len(buffer)
        if "\n" in cleaned_extra:
            render()

try:
    if interrupted or not buffer:
        sys.exit(exit_code)
    sys.stdout.write(buffer)
finally:
    if tty_fd is not None:
        # Pop the keyboard-protocol level pushed above so the caller's terminal
        # state is restored exactly as we found it.
ACC_HD__READ_QWEN_FOLLOWUP_PYTHON_9
}

# Emit part 11 of the _read_qwen_followup_python heredoc content.
_shpart__read_qwen_followup_python_10() {
  cat <<ACC_HD__READ_QWEN_FOLLOWUP_PYTHON_10
        try:
            os.write(tty_fd, b"\x1b[<u")
        except OSError:
            pass
    if settings is not None and tty_fd is not None:
        try:
            termios.tcsetattr(tty_fd, termios.TCSAFLUSH, settings)
        except termios.error:
            pass
    signal.signal(signal.SIGINT, old_sigint)
    if tty_fd is not None:
        os.close(tty_fd)
ACC_HD__READ_QWEN_FOLLOWUP_PYTHON_10
}

# Run the embedded follow-up prompt python heredoc.
_read_qwen_followup_python() {
  {
    _shpart__read_qwen_followup_python_0
    _shpart__read_qwen_followup_python_1
    _shpart__read_qwen_followup_python_2
    _shpart__read_qwen_followup_python_3
    _shpart__read_qwen_followup_python_4
    _shpart__read_qwen_followup_python_5
    _shpart__read_qwen_followup_python_6
    _shpart__read_qwen_followup_python_7
    _shpart__read_qwen_followup_python_8
    _shpart__read_qwen_followup_python_9
    _shpart__read_qwen_followup_python_10
  } |   python3 - "$prompt"
}



# Emit the follow-up python helper and all split heredoc parts for wrapper embedding.
# Parameters: none; inspects defined _shpart__read_qwen_followup_python_* parts.
# Returns: 0 after printing bash function definitions to stdout.
emit_qwen_followup_python_helpers() {
  printf '%s\n' 'parameters=none' >&2
  local part
  for part in $(compgen -A function _shpart__read_qwen_followup_python_ | sort -V); do
    declare -f "$part"
  done
  declare -f _read_qwen_followup_python
  local status=$?
  printf '%s\n' "$status" >&2
  return "$status"
}

# ── Interactive follow-up reader ─────────────────────────────────────────────

# read_qwen_followup — UTF-8 aware editable prompt editor using python3/raw tty I/O.
#   Opens the controlling TTY directly, switches it to raw mode, and returns only
#   the submitted follow-up text on stdout. Rendering is written to stderr so a
#   shell caller can still capture the final answer cleanly. It has no overall
#   deadline: Enter submits the current line, Ctrl-C aborts without output, and
#   paste continuation accepts bytes briefly after submission for bracketed-paste
#   devices that arrive over several seconds. Returns 1 if interrupted or empty.
read_qwen_followup() {
  local prompt="${QWEN_CODEX_FOLLOWUP_PROMPT:-qwen follow-up> }" status
  _read_qwen_followup_python
  return $?
}