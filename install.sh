#!/usr/bin/env bash
# devkit installer. devkit is for Macs with Apple silicon: Homebrew, which it needs, no longer installs on Intel
# Macs. An Intel Mac that already has Homebrew can still run it.
# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
#
# On a new Mac (gets the newest release into ~/Development/fireflysoftwaresolutions/devkit):
#   curl -fsSL https://raw.githubusercontent.com/fireflysoftwaresolutions/devkit/main/install.sh | bash
#   curl -fsSL https://raw.githubusercontent.com/fireflysoftwaresolutions/devkit/main/install.sh | bash -s -- --yes
# From a clone of devkit:
#   ./install.sh [--yes] [--skip-packages] [--no-setup]
#
# In a terminal it first says what it will do and waits for Enter (nothing changes before that). Then, in five
# steps, it checks the Mac, makes sure Homebrew, git, Python, and the GitHub CLI are present, gets devkit, signs you
# in to GitHub, and starts the setup wizard (`dev setup`), whose `dev install` pins a read-only copy of devkit for the
# hooks in ~/.local/share/devkit/releases. git's and Homebrew's own output goes to
# ~/.local/state/devkit/logs/install.log and is shown only when a step fails. Safe to run again.
# `install.sh --help` lists the options.
#
# Everything is inside functions, and only the last line runs them: a download cut short runs nothing.

usage() {
  cat <<EOF
devkit installer. devkit is for Macs with Apple silicon.

It makes sure Homebrew, git, Python, and the GitHub CLI are present, gets devkit (the newest
release), signs you in to GitHub, and starts the setup wizard. Safe to run again.

In a terminal it first says what it will do and waits for Enter: nothing changes before that.

An Intel Mac can run it only if it already has Homebrew: Homebrew no longer installs on Intel.

Usage:
  curl -fsSL $INSTALL_URL | bash
  curl -fsSL $INSTALL_URL | bash -s -- [options]
  ./install.sh [options]                       (from a clone of devkit)

Options:
  -y, --yes          start without waiting at the welcome, and accept every default in the setup wizard
  --skip-packages    configure only; do not install the toolchain packages for your stacks
  --no-setup         get devkit and its prerequisites, but do not sign in or run the setup wizard
  -h, --help         show this help
  Other options are passed to the setup wizard (dev setup).

Environment:
  DEVKIT_HOME   where devkit goes (default: ~/Development/fireflysoftwaresolutions/devkit)
  DEVKIT_REPO   the repository to clone (default: $DEFAULT_REPO)
  DEVKIT_REF    a release tag (or a branch) to check out instead of the newest release; dev install
                pins a branch only after its tests pass here (bin/dev ci --run), and the installer
                stops before the sign-in when it would not
  GH_TOKEN      a GitHub token for installs without a terminal (read by the GitHub CLI)
  DEVKIT_THEME  dark or light: the colors for your terminal's background, when the terminal
                does not say (Terminal.app does not); the setup gets it too
  DEVKIT_PLAIN  1: words only, no block-letter wordmark (for a screen reader)

Without a terminal (CI, scripts), it starts at once, Homebrew installs non-interactively, the
GitHub sign-in is skipped unless the GitHub CLI is already signed in, and the wizard takes every
default. The output of git and Homebrew is in ~/.local/state/devkit/logs/install.log.
EOF
}

# --------------------------------------------------------------------------- output

# The colors of devkit's roles by the terminal's depth and theme, as lib/devkit/ui.py decides them. The theme comes
# from DEVKIT_THEME, else COLORFGBG ("fg;bg": bg 7 or 15 is light); truecolor values only with a known theme, and a
# theme nobody tells takes the values that read on white and on black alike (Terminal.app tells none). C_ACC is the
# spark (the i's dot, the needs-you !), C_Q quiet text (never faint where the theme is unknown: faint is 3.95:1 on
# Terminal.app's white), C_DIM rules only. A known theme goes on to the setup in DEVKIT_THEME.
colors() {
  local depth=16 spark="" quiet="" good=32 bad=31 bg theme semi=";"
  THEME=""
  # The theme in any case, lowered with tr. Semgrep's shell parser cannot read a semicolon inside an expansion, a
  # one-line case, or a case that follows a line of several assignments, and the security scan fails on a file it
  # cannot parse: so the separator is a variable, and the color variables start empty after this case.
  theme=$(printf '%s' "${DEVKIT_THEME:-}" | tr '[:upper:]' '[:lower:]')
  case "$theme" in
    dark) THEME=dark ;;
    light) THEME=light ;;
    *)
      bg="${COLORFGBG:-}"
      bg="${bg##*$semi}"
      case "$bg" in
        7 | 15) THEME=light ;;
        '' | *[!0-9]*) ;;
        *) THEME=dark ;;
      esac
      ;;
  esac
  C_B="" C_DIM="" C_ACC="" C_OK="" C_WARN="" C_BAD="" C_Q="" C_OFF=""
  if [ -n "$THEME" ]; then export DEVKIT_THEME="$THEME"; fi
  if [ ! -t 1 ] || [ -n "${NO_COLOR:-}" ] || [ "${TERM:-dumb}" = dumb ]; then return 0; fi
  if [ "${COLORTERM:-}" = truecolor ] || [ "${COLORTERM:-}" = 24bit ]; then depth=24; fi
  case "$depth/${TERM:-}" in
    16/*256color*) depth=256 ;;
  esac
  if [ "$depth" = 24 ] && [ -z "$THEME" ]; then depth=256; fi
  case "$depth/${THEME:-unknown}" in
    24/dark) spark='38;2;255;179;74' quiet='38;2;191;184;171' good='38;2;124;198;143' bad='38;2;229;103;95' ;;
    24/light) spark='38;2;163;95;0' quiet='38;2;98;100;91' good='38;2;47;125;74' bad='38;2;179;38;30' ;;
    256/dark) spark='38;5;215' quiet='38;5;250' good='38;5;114' bad='38;5;203' ;;
    256/light) spark='38;5;130' quiet='38;5;241' good='38;5;28' bad='38;5;160' ;;
    256/unknown) spark='38;5;130' good='38;5;28' bad='38;5;160' ;;
    16/dark) spark=33 quiet=2 ;;
  esac
  C_B=$'\033[1m' C_DIM=$'\033[2m' C_OFF=$'\033[0m'
  C_ACC=$'\033[1'"${spark:+$semi$spark}m" C_OK=$'\033['"${good}m" C_BAD=$'\033['"${bad}m"
  C_WARN="$C_ACC"
  if [ -n "$quiet" ]; then C_Q=$'\033['"${quiet}m"; fi
}

# Whether the terminal shows UTF-8: the locale's variables, else `locale charmap`.
is_utf8() {
  case "${LC_ALL:-${LC_CTYPE:-${LANG:-}}}" in
    *[Uu][Tt][Ff]-8* | *[Uu][Tt][Ff]8*) return 0 ;;
  esac
  [ "$(locale charmap 2>/dev/null || true)" = UTF-8 ]
}

# The first lines: in a terminal that shows UTF-8, the wordmark with the i's dot in the spark, the tagline, then
# "devkit installer" (with the version of a checkout, $1) quiet; the words alone without a terminal, with TERM=dumb,
# without UTF-8 or with DEVKIT_PLAIN set (a screen reader reads ▀▄█ as "upper half block").
banner() {
  local meta="devkit installer${1:+ $1}" tagline="Every repo in its place. Every agent on the same page."
  if [ -t 1 ] && [ "${TERM:-dumb}" != dumb ] && { [ -z "${DEVKIT_PLAIN:-}" ] || [ "$DEVKIT_PLAIN" = 0 ]; } &&
    is_utf8; then
    printf '\n      ██                  ██      %s▀▀%s   ▄▄\n' "$C_ACC" "$C_OFF"
    printf '  ▄█▀▀██  ▄█▀▀█▄  ██  ██  ██ ▄█▀  ██  ▀██▀▀\n'
    printf '  ██  ██  ██▀▀▀▀  ▀█  █▀  ██▀█▄   ██   ██\n'
    printf '  ▀█▄▄██  ▀█▄▄▄▄   ▀██▀   ██  ██  ██   ▀█▄▄\n'
    printf '\n  %s\n  %s%s%s\n' "$tagline" "$C_Q" "$meta" "$C_OFF"
  else
    printf '%s\n%s\n' "$meta" "$tagline"
  fi
}

# The text width: the window's columns, at most 100, minus 1; 80 columns when the window does not say.
text_width() {
  local cols
  cols="$( (stty size 2>/dev/null </dev/tty) 2>/dev/null | cut -d ' ' -f 2 || true)"
  case "$cols" in
    '' | *[!0-9]* | 0) cols=80 ;;
  esac
  if [ "$cols" -gt 100 ]; then cols=100; fi
  printf '%s\n' "$((cols - 1))"
}

# Text wrapped between words at the text width: `indent` spaces before each line, at most `max` lines (0: all).
wrapped() {
  local text="$1" indent="${2:-4}" max="${3:-0}" pad
  pad="$(printf '%*s' "$indent" '')"
  printf '%s\n' "$text" | fold -s -w "$((TW - indent))" | sed -e 's/ *$//' -e "s/^/$pad/" |
    awk -v m="$max" 'm == 0 || NR <= m'
}

# A notice's first line: `mark` (a colored glyph), then the sentence in bold, wrapped under itself.
headline() {
  printf '%s\n' "$2" | fold -s -w "$((TW - 4))" | sed -e 's/ *$//' | {
    first=1
    while IFS= read -r line; do
      if [ "$first" = 1 ]; then printf '  %s %s%s%s\n' "$1" "$C_B" "$line" "$C_OFF"; else
        printf '    %s%s%s\n' "$C_B" "$line" "$C_OFF"; fi
      first=0
    done
  }
}

# A command or path to copy, on a line of its own, never wrapped.
cmd_line() { printf '      %s%s%s\n' "$C_B" "$1" "$C_OFF"; }

# One of the five steps: "Step N of 5 · <name>", with the names the welcome lists, then, on a first run, one quiet
# sentence on what it does and why.
step() {
  STEP_N="$1" STEP="$2"
  printf '\n  %sStep %s of 5 · %s%s\n' "$C_B" "$1" "$2" "$C_OFF"
  if [ "$FIRST" = 1 ] && [ -n "${3:-}" ]; then printf '  %s%s%s\n' "$C_Q" "$3" "$C_OFF"; fi
}
ok()   { printf '  %s✓%s %s\n' "$C_OK" "$C_OFF" "$*"; }
note() { printf '  %s!%s %s\n' "$C_WARN" "$C_OFF" "$*"; }
fail() { printf '  %s✗%s %s\n' "$C_BAD" "$C_OFF" "$*" >&2; }
die()  { fail "$*"; exit 1; }
tildify() {
  case "$1" in
    "$HOME"/*) printf '~%s\n' "${1#"$HOME"}" ;;
    *) printf '%s\n' "$1" ;;
  esac
}

# In a terminal, a quiet line that says what runs now (a command whose output goes to the log), such as "Installing
# the GitHub CLI (a few minutes)"; unbusy clears it. No spinner glyph: one that cannot turn reads as a hang.
busy() {
  if [ -t 1 ]; then printf '  %s%s%s' "$C_Q" "$1" "$C_OFF"; BUSY=1; fi
}
unbusy() {
  if [ "$BUSY" = 1 ]; then printf '\r\033[K'; BUSY=0; fi
}

# The local installer with the options of this run, once devkit is on this Mac: the command to run again. Before
# the download there is none, and messages say "the same command you started with" instead: the person may have
# used `gh api … | bash` (a private repository refuses curl), so a URL here could be one they never used.
again_cmd() {
  printf '%s%s\n' "$(tildify "$DEVKIT_HOME/install.sh")" "${ARGS:+ $ARGS}"
}

# --------------------------------------------------------------------------- the log, and failures

# git's and Homebrew's own output goes here, not on the screen; a failed step shows its error line and this path.
# A log that cannot be written (a full disk, a folder this account cannot write) is no log: the installer goes on,
# and a failed command's error line comes from its own output instead. The first line is written in a subshell of
# its own: when the write fails, bash 3.2 flushes what it could not write to the subshell's stdout, here /dev/null.
open_log() {
  local f="$HOME/.local/state/devkit/logs/install.log" first
  first="devkit installer, $(date '+%Y-%m-%d %H:%M:%S')"
  if mkdir -p "$(dirname "$f")" 2>/dev/null && (umask 077 && : >"$f") 2>/dev/null &&
    (printf '%s\n' "$first" >>"$f") >/dev/null 2>&1; then
    chmod 600 "$f"
    LOG="$f"
  else
    LOG=/dev/null
    note "The install log could not be written ($(tildify "$f")): a failed step shows its own error line instead."
  fi
  log_done
}

log_done() { LOG_MARK="$(wc -l <"$LOG" | tr -d ' ')"; }

# Before a command whose output goes to the log: names it there, and marks where its output starts.
log_start() {
  printf '\n$ %s\n' "$*" >>"$LOG"
  log_done
}

# The line that says why a command failed, from its output on stdin: its first error line (fatal:, error:, Error:),
# else its last line that says anything; without colors or leading spaces, at most 200 characters.
error_line() {
  local text first
  text="$(sed $'s/\x1b\\[[0-9;?]*[A-Za-z]//g' | tr -d '\r' | sed -e 's/^[[:space:]]*//' -e '/^$/d' || true)"
  first="$(printf '%s\n' "$text" | grep -m 1 -E '^(fatal|error|Error|ERROR)[: ]' || true)"
  [ -n "$first" ] || first="$(printf '%s\n' "$text" | tail -n 1)"
  printf '%s\n' "$first" | cut -c 1-200
}

# Runs a command with its output in the log, never on the screen; when it fails, the step fails with `what`. Without a
# log, the output is kept in memory for its error line.
run_logged() {
  local what="$1" rc=0 out=""
  shift
  log_start "$@"
  if [ "$LOG" = /dev/null ]; then
    out="$("$@" </dev/null 2>&1)" || rc=$?
  else
    "$@" </dev/null >>"$LOG" 2>&1 || rc=$?
  fi
  unbusy
  [ "$rc" = 0 ] || fail_step "$what" "$rc" "$1" "$(printf '%s\n' "$out" | error_line)"
  log_done
}

# A step that did not finish: which step, the reason (`what` did not happen, then the failed command's own error line
# from the log, or `reason`), wrapped at the text width and cut at 3 lines, the fix with the command on a line of its
# own, and where the full output is. Exits 1: every step of the installer is needed for the next.
fail_step() {
  local what="$1" rc="$2" cmd="${3:-the command}" reason="${4:-}" title="The installer did not finish."
  trap - ERR INT
  unbusy
  drop_download
  [ -n "$reason" ] || reason="$(tail -n +"$((LOG_MARK + 1))" "$LOG" 2>/dev/null | error_line || true)"
  [ -n "$reason" ] || reason="$cmd stopped with exit code $rc and gave no reason."
  if [ -n "$what" ]; then reason="${what%.}: $reason"; fi
  if [ -n "$STEP_N" ]; then title="Step $STEP_N of 5 did not finish: $STEP"; fi
  {
    printf '\n  %s✗%s %s%s%s\n' "$C_BAD" "$C_OFF" "$C_B" "$title" "$C_OFF"
    wrapped "Reason: $reason" 4 3
    if [ "$DOWNLOADED" = 1 ]; then
      printf '    Fix: run the installer again; finished steps are not repeated:\n'
      cmd_line "$(again_cmd)"
    else
      wrapped "Fix: run the same command you started with again; finished steps are not repeated."
    fi
    if [ "$LOG" != /dev/null ]; then
      printf '    Full output: %s\n' "$(tildify "$LOG")"
      printf '    If it fails the same way, send that file to your devkit contact.\n\n'
    else
      printf '    If it fails the same way, send this output to your devkit contact.\n\n'
    fi
  } >&2
  exit 1
}

# Any other command that fails stops the installer the same way. A failure inside $(…) or a pipeline also fails the
# command that ran it: report it once, from there.
on_error() {
  local rc=$? cmd="$BASH_COMMAND"
  [ "${BASH_SUBSHELL:-0}" -eq 0 ] || exit "$rc"
  fail_step "" "$rc" "$cmd"
}

# Ctrl+C during a step: it stops there; what is done stays done.
on_interrupt() {
  trap - INT ERR
  stop_reader
  unbusy
  drop_download
  {
    printf '\n'
    if [ -n "$STEP_N" ]; then
      headline "${C_WARN}!${C_OFF}" "Stopped during step $STEP_N of 5, $STEP. Nothing is broken."
    else
      headline "${C_WARN}!${C_OFF}" "Stopped. Nothing is broken."
    fi
    if [ "$DOWNLOADED" = 1 ]; then
      printf '    To go on, run this; finished steps are not repeated:\n'
      cmd_line "$(again_cmd)"
    else
      wrapped "To go on, run the same command you started with again; finished steps are not repeated."
    fi
    printf '\n'
  } >&2
  exit 130
}

# --------------------------------------------------------------------------- the terminal

# Run a command that may ask questions: from the terminal, also when this script arrives through a pipe; with
# no input at all when there is no terminal.
with_tty() {
  case "$TTY" in
    stdin) "$@" ;;
    "") "$@" </dev/null ;;
    *) "$@" <"$TTY" ;;
  esac
}

# A line typed in the terminal, into ANSWER; fails when the terminal is gone. A background `head` reads it while
# the installer waits: bash 3.2 runs a Ctrl+C trap only after its own `read` returns (Ctrl+C at a prompt would wait
# for Enter), but `wait` returns at once. The trap stops the reader (stop_reader), so it cannot keep the next line.
read_answer() {
  local f
  ANSWER=""
  f="$(mktemp "${TMPDIR:-/tmp}/devkit-answer.XXXXXX")"
  case "$TTY" in
    stdin) head -n 1 <&0 >"$f" & ;;
    *) head -n 1 <"$TTY" >"$f" & ;;
  esac
  READER=$!
  wait "$READER" || true
  READER=""
  if [ ! -s "$f" ]; then rm -f "$f"; return 1; fi
  IFS= read -r ANSWER <"$f" || true
  rm -f "$f"
}

stop_reader() {
  if [ -n "$READER" ]; then kill "$READER" 2>/dev/null || true; READER=""; fi
}

# Prints the terminal's own device (/dev/ttys003), or fails when there is no terminal. Never /dev/tty, its alias:
# macOS's kqueue refuses a descriptor opened from /dev/tty (EINVAL), so Claude Code, whose runtime watches its input
# with kqueue, crashed at sign-in when it got /dev/tty.
terminal_device() {
  local fd d
  for fd in 0 1 2; do
    if [ -t "$fd" ]; then
      d="$(tty <&"$fd" 2>/dev/null || true)"
      case "$d" in
        /dev/tty) ;;
        /dev/*) if [ -c "$d" ]; then printf '%s\n' "$d"; return 0; fi ;;
      esac
    fi
  done
  d="$(ps -o tty= -p $$ 2>/dev/null | tr -d ' ' || true)"
  case "$d" in
    tty?*) if [ -c "/dev/$d" ] && (exec <"/dev/$d") 2>/dev/null; then printf '/dev/%s\n' "$d"; return 0; fi ;;
  esac
  return 1
}

# Whether Homebrew, git, Python and the GitHub CLI are all here, looked up without running any of them.
tools_present() {
  local b
  b="$(find_brew)" || return 1
  command -v git >/dev/null 2>&1 && command -v gh >/dev/null 2>&1 && [ -x "$(dirname "$(dirname "$b")")/bin/python3" ]
}

# The consent: what the installer will do, in the five steps' own names, then it waits for Enter. Ctrl+C here ends it
# with nothing changed. On a run after an earlier one, the steps already done say so at the right edge.
welcome() {
  local tools=0 where
  where="$(tildify "$DEVKIT_HOME")"
  if tools_present; then tools=1; fi
  printf '\n'
  if [ "$tools" = 1 ] && [ "$DOWNLOADED" = 1 ]; then
    wrapped "This goes on with your setup. Steps 1 to 3 are done, so it takes a minute before the setup opens." 2
    printf '\n'
    plan_row 1 "Check this Mac" 1
  else
    wrapped "This sets up devkit on this Mac in five steps. It takes 15 to 30 minutes, most of it installing on its own." 2
    printf '\n'
    plan_row 1 "Check this Mac"
  fi
  if [ "$tools" = 1 ]; then plan_row 2 "Install the developer tools" 1; else
    plan_row 2 "Install the developer tools: Homebrew, git, Python and the GitHub CLI"; fi
  if [ "$DOWNLOADED" = 1 ]; then plan_row 3 "Download devkit" 1; else plan_row 3 "Download devkit to $where"; fi
  plan_row 4 "Sign in to GitHub, in your browser"
  plan_row 5 "Choose your agents and tools, then install them"
  printf '\n'
  wrapped "In step 5 you choose and review everything before it is installed." 2
  if ! find_brew >/dev/null; then wrapped "Homebrew may ask once for the password you use to log in to this Mac." 2; fi
  wrapped "Nothing has changed yet." 2
  printf '\n'
  trap welcome_stopped INT
  printf '  %sPress Enter%s to start, or %sCtrl+C%s to stop. ' "$C_B" "$C_OFF" "$C_B" "$C_OFF"
  if ! read_answer; then welcome_stopped; fi
  trap - INT
}

# One step of the welcome's plan: its number, quiet, and its name; a step already done ($3 = 1) is quiet too and
# says "done" at the right edge of the text width.
plan_row() {
  local pad
  if [ "${3:-0}" = 1 ]; then
    pad=$((TW - 7 - ${#2} - 4))
    if [ "$pad" -lt 2 ]; then pad=2; fi
    printf '    %s%s  %s%*s%s%s\n' "$C_Q" "$1" "$2" "$pad" '' 'done' "$C_OFF"
  else
    printf '    %s%s%s  %s\n' "$C_Q" "$1" "$C_OFF" "$2"
  fi
}

welcome_stopped() {
  trap - INT
  stop_reader
  printf '\n\n  Stopped. Nothing has changed.\n\n'
  exit 1
}

# --------------------------------------------------------------------------- releases

# Reads tag names and prints the newest release tag (vYY.MM.PATCH), compared as numbers: v26.11.10 is newer
# than v26.11.2. Prints nothing when no tag is a release.
newest_release() {
  awk -F. '/^v[0-9]+\.[0-9]+\.[0-9]+$/ {
    a = substr($1, 2) + 0; b = $2 + 0; c = $3 + 0
    if (!n || a > A || (a == A && (b > B || (b == B && c > C)))) { A = a; B = b; C = c; T = $0; n = 1 }
  } END { if (n) print T }'
}

# Where the checkout is: its release tag, its branch, or its commit.
describe() {
  local b t
  if b="$(git -C "$DEVKIT_HOME" symbolic-ref -q --short HEAD)"; then
    printf 'branch %s\n' "$b"
    return 0
  fi
  t="$(git -C "$DEVKIT_HOME" tag --points-at HEAD | newest_release)"
  if [ -n "$t" ]; then printf '%s\n' "$t"; else git -C "$DEVKIT_HOME" rev-parse --short HEAD; fi
}

# --------------------------------------------------------------------------- steps

# What macOS devkit cannot run on, refused before the welcome waits for Enter: another system, a terminal under
# Rosetta, an Intel Mac without Homebrew. Sets MACHINE. Only reads (uname, sysctl), and prints only a refusal.
refuse_unsupported_mac() {
  local os sysctl
  os="$(uname -s)"
  if [ "$os" != Darwin ]; then
    fail "This computer runs $os. devkit is for Macs with Apple silicon; nothing was changed."
    exit 1
  fi
  MACHINE="$(uname -m)"
  # Under Rosetta, uname -m says x86_64 on Apple silicon too; hw.optional.arm64 is 1 on Apple silicon only, Rosetta
  # included. Such a terminal would run the Intel Homebrew in /usr/local, or none: it needs a native one. sysctl is in
  # /usr/sbin, which a PATH may leave out. A Terminal that still runs keeps Rosetta in each new window: quit it first.
  sysctl="$(command -v sysctl || true)"
  sysctl="${sysctl:-/usr/sbin/sysctl}"
  if [ "$MACHINE" = x86_64 ] && [ "$("$sysctl" -n hw.optional.arm64 2>/dev/null || true)" = 1 ]; then
    fail "This terminal runs under Rosetta, so this Mac with Apple silicon reports an x86_64 processor." \
      "Nothing was changed."
    {
      printf '    devkit and Homebrew need a native terminal:\n'
      printf '    1. Quit Terminal (Command-Q).\n'
      printf '    2. In Finder, select Terminal in Applications > Utilities, choose File > Get Info,\n'
      printf '       and clear "Open using Rosetta".\n'
      if [ "$DOWNLOADED" = 1 ]; then
        printf '    3. Open Terminal again and run the installer:\n      %s\n' "$(again_cmd)"
      else
        printf '    3. Open Terminal again and run the same command you started with.\n'
      fi
      printf '    In a shell started with arch -x86_64, type exit instead, then run the installer again.\n'
      printf '    Another terminal app, such as iTerm2: see\n      %s\n' \
        "$DOCS_URL/troubleshooting.md#the-installer-stops-on-an-intel-mac-or-in-a-rosetta-terminal"
    } >&2
    exit 1
  fi
  # Homebrew's own installer stops on Intel Macs (Homebrew/install PR #1140): only a Homebrew already there can serve.
  if [ "$MACHINE" != arm64 ] && ! find_brew >/dev/null; then
    fail "devkit needs a Mac with Apple silicon for a new install, because Homebrew no longer installs on Intel Macs." \
      "Nothing was changed."
    printf '    This Mac reports an Intel processor (%s) and has no Homebrew.\n' "$MACHINE" >&2
    printf '    An Intel Mac that already has Homebrew can still run this installer.\n' >&2
    exit 1
  fi
}

# Step 1: what refuse_unsupported_mac found, said once the person chose to start.
check_mac() {
  step 1 "Check this Mac" "devkit runs on macOS; this checks the system before anything changes."
  local arch ver
  case "$MACHINE" in
    arm64) arch="Apple silicon" ;;
    x86_64) arch="Intel" ;;
    *) arch="$MACHINE" ;;
  esac
  ver="$(sw_vers -productVersion 2>/dev/null || true)"
  ok "macOS${ver:+ $ver} on $arch"
  if [ "$MACHINE" != arm64 ]; then
    note "Homebrew no longer supports Intel Macs: devkit uses the Homebrew you have, but some tools may build slowly" \
      "from source."
  fi
}

# Prints the brew to use: the one on PATH, else Homebrew's brew for Apple silicon, else the one for Intel, by absolute
# path only. Fails when there is none.
find_brew() {
  local b
  if command -v brew >/dev/null 2>&1; then command -v brew; return 0; fi
  for b in "$BREW_ARM" "$BREW_INTEL"; do
    case "$b" in
      /*) ;;
      *) continue ;;
    esac
    if [ -x "$b" ]; then printf '%s\n' "$b"; return 0; fi
  done
  return 1
}

prepare_tools() {
  step 2 "Install the developer tools" "devkit needs git, Python and the GitHub CLI; Homebrew installs them."
  ensure_homebrew
  ensure_tools
}

ensure_homebrew() {
  local brew_bin installer on_path=1 v rc=0
  command -v brew >/dev/null 2>&1 || on_path=0
  if ! brew_bin="$(find_brew)"; then
    printf '  Homebrew is the standard way to install developer tools on a Mac.\n'
    note "Its installer asks for the password you use to log in to this Mac."
    printf '    Nothing appears while you type it; that is normal. Then press Enter.\n'
    if [ -z "$TTY" ]; then
      export NONINTERACTIVE=1
    elif [ "$YES" = 1 ]; then
      # --yes: Homebrew's installer asks nothing (NONINTERACTIVE, so no "Press RETURN"), and its sudo then cannot ask
      # for the password: sudo asks for it here, once, and Homebrew's sudo uses that sign-in. Homebrew clears a
      # sign-in only when none was cached as it started, so one cached here would stay for every later step (the
      # setup, brew bundle, npm's install scripts, the agents' installers): when nobody had signed in before
      # (sudo -n -v fails), the installer clears it again (forget_sudo).
      if ! with_tty "$SUDO" -n -v 2>/dev/null; then SUDO_OURS=1; fi
      with_tty "$SUDO" -v || fail_step "Homebrew did not install." $? sudo \
        "sudo did not accept the password, or this account is not an administrator of this Mac."
      export NONINTERACTIVE=1
    fi
    log_start curl -fsSL "$BREW_INSTALLER"
    installer="$(curl -fsSL "$BREW_INSTALLER" 2>>"$LOG")" || fail_step "Homebrew did not download." $? curl
    log_done
    # Homebrew's installer talks to the person (the password), so its output stays on the screen.
    with_tty /bin/bash -c "$installer" || rc=$?
    forget_sudo
    [ "$rc" = 0 ] || fail_step "Homebrew did not install." "$rc" "Homebrew's installer" \
      "Homebrew's installer stopped; its own messages are above."
    brew_bin="$(find_brew)" || die "Homebrew's installer finished, but brew is in neither /opt/homebrew nor /usr/local."
  fi
  eval "$("$brew_bin" shellenv)"
  BREW_PREFIX="$(brew --prefix)"
  [ "$on_path" = 1 ] || add_brew_to_zprofile "$brew_bin"
  v="$(brew --version)"
  ok "${v%%$'\n'*} in $BREW_PREFIX"
  analytics_off
}

# The admin sign-in the installer cached for Homebrew's installer (SUDO_OURS), cleared: right after that installer,
# whatever its result, and again when the installer ends (a failed step, Ctrl+C, the end), best effort.
forget_sudo() {
  # sudo clears the sign-in of the terminal the process belongs to, not of its input: no terminal redirect, which
  # would fail (and skip the clear) once the terminal cannot be opened
  if [ "$SUDO_OURS" = 1 ]; then "$SUDO" -k </dev/null 2>/dev/null || true; fi
}

# HOMEBREW_NO_ANALYTICS reaches only the commands of this installer and devkit's agents and shell: Homebrew's own
# setting keeps analytics off for a brew that any other app or terminal runs. A failure does not stop the install;
# `dev doctor` reports the setting.
analytics_off() {
  log_start brew analytics off
  if brew analytics off </dev/null >>"$LOG" 2>&1; then
    ok "Homebrew analytics off"
  else
    note "Homebrew analytics stay on: run brew analytics off"
  fi
  log_done
}

# The step Homebrew's installer asks you to do by hand, so that new terminals find brew and what it installs.
# Intel's brew is in /usr/local/bin, which is on the default PATH of macOS already.
add_brew_to_zprofile() {
  local profile="$HOME/.zprofile"
  if [ "$1" = "$BREW_INTEL" ]; then return 0; fi
  if [ -f "$profile" ] && grep -qF "brew shellenv" "$profile"; then return 0; fi
  # shellcheck disable=SC2016  # the line is written as is, for zsh to run in each new terminal
  printf '\neval "$(%s shellenv)"\n' "$1" >>"$profile"
  ok "new terminals find Homebrew too (added to ~/.zprofile)"
}

# Installs one Homebrew formula, its output in the log. Homebrew asks nothing: the welcome was the consent, and
# HOMEBREW_NO_ASK turns off its "Do you want to proceed?".
install_formula() {
  busy "Installing $1 (a few minutes)"
  run_logged "$1 did not install." brew install "$2"
}

ensure_tools() {
  local v
  git --version >/dev/null 2>&1 || install_formula git git
  PY="$BREW_PREFIX/bin/python3"
  [ -x "$PY" ] || install_formula Python python
  # Homebrew can install python@3.x and still not link python3 (another formula owns the link): brew exits 0
  [ -x "$PY" ] || fail_step "Python is not linked." 1 brew \
    "Homebrew installed Python, but $(tildify "$PY") is missing. Run brew link python, then run the installer again."
  command -v gh >/dev/null 2>&1 || install_formula "GitHub CLI" gh
  v="$(git --version)"
  v="${v#git version }"
  ok "git ${v%% *}"
  ok "$("$PY" --version 2>&1)"
  v="$(gh --version)"
  v="${v%%$'\n'*}"
  v="${v#gh version }"
  ok "GitHub CLI ${v%% *}"
}

get_devkit() {
  step 3 "Download devkit" "The newest release, in your Development folder."
  local ref tags where at
  where="$(tildify "$DEVKIT_HOME")"
  if unfinished_clone; then rm -rf "$DEVKIT_HOME"; fi
  if [ -e "$DEVKIT_HOME/.git" ]; then
    [ -f "$DEVKIT_HOME/bin/dev" ] || die "$where is a git checkout, but not of devkit. Choose another folder with DEVKIT_HOME."
    update_existing "$where"
    DOWNLOADED=1
    return 0
  fi
  if [ -e "$DEVKIT_HOME" ] && [ -n "$(ls -A "$DEVKIT_HOME")" ]; then
    die "$where exists and is not a git checkout, so it was left untouched. Move it away, or choose another folder with DEVKIT_HOME."
  fi
  ref="${DEVKIT_REF:-}"
  busy "Downloading devkit"
  if [ -z "$ref" ]; then
    log_start git ls-remote --tags --refs "$DEVKIT_REPO"
    tags="$(git ls-remote --tags --refs "$DEVKIT_REPO" 2>>"$LOG")" || fail_step "devkit did not download." $? git
    log_done
    ref="$(printf '%s\n' "$tags" | sed 's#.*refs/tags/##' | newest_release)"
    [ -n "$ref" ] || { unbusy; note "$DEVKIT_REPO has no release tag yet: using its default branch"; }
  fi
  # In a folder of its own beside DEVKIT_HOME, moved into place whole: a download that stops halfway (no network,
  # Ctrl+C, a kill, a full disk) never leaves a DEVKIT_HOME that the next run cannot use.
  mkdir -p "$(dirname "$DEVKIT_HOME")"
  drop_dead_downloads
  DOWNLOAD="$(dirname "$DEVKIT_HOME")/.devkit-download.$$"
  if [ -n "$ref" ]; then
    run_logged "devkit did not download." git clone --quiet --no-checkout "$DEVKIT_REPO" "$DOWNLOAD"
    check_out "$DOWNLOAD" "$ref"
  else
    run_logged "devkit did not download." git clone --quiet "$DEVKIT_REPO" "$DOWNLOAD"
  fi
  if [ -d "$DEVKIT_HOME" ]; then run_logged "devkit did not download." rmdir "$DEVKIT_HOME"; fi  # empty: see above
  run_logged "devkit did not download." mv "$DOWNLOAD" "$DEVKIT_HOME"
  DOWNLOAD=""
  unbusy
  DOWNLOADED=1
  at="$(describe)"
  case "$at" in
    v*) at="" ;;
    *) at=" ($at)" ;;
  esac
  ok "Downloaded devkit $(cat "$DEVKIT_HOME/VERSION" 2>/dev/null || printf 'unknown') to $where$at"
}

# Checks out a fresh clone at a release tag (detached, on the tag's commit) or at a branch, and removes the default
# branch the clone made. Not `git clone --branch <tag>`: for an annotated tag, which every release is, git prints
# "warning: refs/tags/… is not a commit!". The tag stays on HEAD, which dev install checks before it pins devkit.
check_out() {
  local dir="$1" ref="$2" made
  made="$(git -C "$dir" symbolic-ref -q --short HEAD || true)"
  if git -C "$dir" rev-parse -q --verify "refs/tags/$ref^{commit}" >/dev/null ||
    git -C "$dir" fetch --quiet origin "refs/tags/$ref:refs/tags/$ref" >>"$LOG" 2>&1; then
    run_logged "devkit did not download." \
      git -C "$dir" -c advice.detachedHead=false checkout --quiet --detach "refs/tags/$ref^{commit}"
  else
    run_logged "devkit did not download." git -C "$dir" checkout --quiet "$ref"
  fi
  if [ -n "$made" ] && [ "$(git -C "$dir" symbolic-ref -q --short HEAD || true)" != "$made" ]; then
    run_logged "devkit did not download." git -C "$dir" branch --quiet -D "$made"
  fi
}

# The download that has not moved into place yet goes with a run that stops.
drop_download() {
  if [ -n "$DOWNLOAD" ]; then rm -rf "$DOWNLOAD"; DOWNLOAD=""; fi
}

# What a run that was killed left behind: a download whose process is gone. Another installer's, still running, stays.
drop_dead_downloads() {
  local d
  for d in "$(dirname "$DEVKIT_HOME")"/.devkit-download.*; do
    if [ -d "$d" ] && ! kill -0 "${d##*.}" 2>/dev/null; then rm -rf "$d"; fi
  done
}

# Whether DEVKIT_HOME is a download that an earlier installer left without its files (they cloned in place): a clone of
# this repository that holds nothing but .git, and in it no commit and no stash of anyone's own.
unfinished_clone() {
  [ -d "$DEVKIT_HOME/.git" ] && [ "$(ls -A "$DEVKIT_HOME")" = .git ] || return 1
  [ "$(git -C "$DEVKIT_HOME" config --get remote.origin.url 2>/dev/null || true)" = "$DEVKIT_REPO" ] || return 1
  local own
  own="$(git -C "$DEVKIT_HOME" log --all --not --remotes --tags -n 1 --format=%H 2>/dev/null)" || return 1
  [ -z "$own" ]
}

# An existing checkout at a release moves to the newest release (or to DEVKIT_REF); anything else stays as it is.
# MOVED_FROM: the version it moved from, for the last words when the install of the new one does not run.
update_existing() {
  local where="$1" branch current target newest unused=""
  if [ -n "${DEVKIT_REF:-}" ]; then unused=", so DEVKIT_REF=$DEVKIT_REF is not used"; fi
  if branch="$(git -C "$DEVKIT_HOME" symbolic-ref -q --short HEAD)"; then
    note "$where is on branch $branch$unused: left as it is (dev update pulls the branch)"
    return 0
  fi
  if [ -n "$(git -C "$DEVKIT_HOME" status --porcelain --untracked-files=no)" ]; then
    note "$where has local changes$unused: left as it is"
    return 0
  fi
  current="$(git -C "$DEVKIT_HOME" tag --points-at HEAD | newest_release)"
  if [ -z "$current" ] && [ -z "${DEVKIT_REF:-}" ]; then
    newest="$(git -C "$DEVKIT_HOME" tag --list 'v*' | newest_release)"
    note "$where is at commit $(describe), not at a release: left as it is"
    if [ -n "$newest" ]; then
      printf '    For the newest release: git -C %s checkout %s, then run the installer again.\n' "$where" "$newest"
    fi
    return 0
  fi
  busy "Looking for a newer devkit"
  run_logged "devkit did not update." git -C "$DEVKIT_HOME" fetch --quiet --tags
  unbusy
  target="${DEVKIT_REF:-}"
  if [ -z "$target" ]; then
    target="$(git -C "$DEVKIT_HOME" tag --list 'v*' | newest_release)"
    if [ "$(printf '%s\n%s\n' "$current" "$target" | newest_release)" = "$current" ]; then
      ok "$where is at the newest release, $current"
      return 0
    fi
  fi
  local from
  from="${current:-$(git -C "$DEVKIT_HOME" rev-parse --short HEAD)}"
  run_logged "devkit did not update." git -C "$DEVKIT_HOME" -c advice.detachedHead=false checkout --quiet "$target"
  if [ "$(git -C "$DEVKIT_HOME" rev-parse HEAD)" != "$(git -C "$DEVKIT_HOME" rev-parse "$from^{commit}")" ]; then
    MOVED_FROM="${from#v}"
  fi
  ok "$where moved from ${current:-its commit} to $(describe)"
}

use_checkout() {
  step 3 "Download devkit" "devkit itself: the checkout this script is in."
  ok "this checkout: $(tildify "$DEVKIT_HOME") ($(describe))"
  if [ -z "$(git -C "$DEVKIT_HOME" tag --points-at HEAD 2>/dev/null | newest_release || true)" ]; then
    note "not a release: dev install pins it for the hooks only after its tests pass here (bin/dev ci --run)"
  fi
}

# Stops before the GitHub sign-in and the wizard when `dev install` would refuse to pin this checkout (local changes, a
# commit that is neither a release nor tested): the wizard would otherwise install everything else first and fail at
# its end. `dev install --check-pin` is the check `dev install` makes, and pins nothing. A devkit too old to have it
# (any exit code but 0 and 1) goes on, and its wizard reports a refused pin as before.
check_pin() {
  local says rc=0 reason
  busy "Checking that dev install accepts this checkout"
  says="$("$PY" "$DEVKIT_HOME/bin/dev" install --check-pin </dev/null 2>&1)" || rc=$?
  unbusy
  [ "$rc" = 1 ] || return 0
  reason="$(printf '%s\n' "$says" | sed -e $'s/\x1b\\[[0-9;?]*[A-Za-z]//g' -n -e 's/^[[:space:]]*✗[[:space:]]*//p' |
    tail -n 1)"
  [ -n "$reason" ] || reason="$(printf '%s\n' "$says" | error_line)"
  trap - ERR INT
  {
    printf '\n  %s✗%s dev install would refuse this checkout, so the setup stops here.\n' "$C_BAD" "$C_OFF"
    printf '    Reason: %s\n' "${reason:-dev install --check-pin gave no reason.}"
    printf '    Nothing else changed: the GitHub sign-in and the setup wizard did not run.\n'
    printf '    When that is fixed, run the installer again:\n      %s\n\n' "$(again_cmd)"
  } >&2
  exit 1
}

# The version the hooks still run, when the checkout moved (MOVED_FROM) and its install has not finished:
# ~/.local/share/devkit/install.json names another commit, or an install that stopped before its last step. Fails
# when nothing is left to install.
install_left() {
  local head
  [ -n "$MOVED_FROM" ] && [ -n "$PY" ] || return 1
  head="$(git -C "$DEVKIT_HOME" rev-parse HEAD 2>/dev/null)" || return 1
  "$PY" -I -S -c '
import json, sys
try:
    rec = json.load(open(sys.argv[1]))
except (OSError, ValueError):
    rec = {}
rec = rec if isinstance(rec, dict) else {}
if rec.get("commit") == sys.argv[2] and rec.get("finished") is not False:
    sys.exit(1)
print(rec.get("version") or sys.argv[3])
' "$HOME/.local/share/devkit/install.json" "$head" "$MOVED_FROM" 2>/dev/null
}

# The installer's very last words when it moved the checkout and the new version is not installed yet (the wizard
# stopped, failed, or did not run): the agents run the old one until `dev install` pins the new one.
say_install_left() {
  local old new
  old="$(install_left)" || return 0
  new="$(cat "$DEVKIT_HOME/VERSION" 2>/dev/null || printf 'the newest release')"
  printf '\n'
  note "devkit $new is downloaded, but your agents still run devkit $old."
  printf '    To finish the update, run:  %s install\n\n' "$(tildify "$DEVKIT_HOME/bin/dev")"
}

# Every way the installer ends (a failed step, Ctrl+C, the wizard's own end) closes with say_install_left.
on_exit() {
  local rc=$?
  trap - EXIT ERR
  forget_sudo || true
  say_install_left || true
  exit "$rc"
}

# Whether the GitHub CLI is signed in to github.com, whose account devkit uses. `gh auth status` alone fails when any
# account on any host has a problem (an expired GitHub Enterprise token, an older second account), so it asks about
# github.com's active account only. A GitHub CLI older than 2.40 has no --active, and one account per host.
gh_signed_in() {
  gh auth status --hostname github.com --active >/dev/null 2>&1 && return 0
  case "$(gh auth status --help 2>/dev/null || true)" in
    *--active*) return 1 ;;
  esac
  gh auth status --hostname github.com >/dev/null 2>&1
}

# Sets GITHUB=0 when the GitHub CLI is not signed in and there is no terminal to sign in from. In a terminal, a
# sign-in that does not finish offers to try again or to quit; the installer never goes on without GitHub.
sign_in_github() {
  step 4 "Sign in to GitHub"
  local login
  GITHUB=1
  if ! gh_signed_in; then
    if [ -z "$TTY" ]; then
      printf '  %s–%s Skipped: there is no terminal to sign in from.\n' "$C_Q" "$C_OFF"
      GITHUB=0
      return 0
    fi
    github_login
  fi
  login="$(gh api user --jq .login 2>/dev/null || true)"
  ok "Signed in to GitHub${login:+ as $login}"
}

github_login() {
  local help clip=() code='Type the one-time code. It is on the line that starts with "First copy".'
  help="$(gh auth login --help 2>/dev/null || true)"
  case "$help" in
    *--clipboard*)
      clip=(--clipboard)
      code='Paste the one-time code. It is on the line that starts with "First copy", and it is copied for you.'
      ;;
  esac
  printf '  %sdevkit keeps your project notes in a private GitHub repository.%s\n\n' "$C_Q" "$C_OFF"
  numbered 1 "Press Enter when the GitHub CLI asks; your browser opens GitHub."
  numbered 2 "$code"
  numbered 3 "Choose Authorize. If your company's organization is listed, authorize it too."
  printf '  Then come back here. This waits up to 10 minutes; Ctrl+C stops it.\n\n'
  while :; do
    # gh's own lines stay as gh writes them, at column 0 (its prompt has no newline), between two quiet rules
    printf '  %sGitHub CLI%s %s%s%s\n' "$C_Q" "$C_OFF" "$C_DIM" "$(rule $((TW - 13)))" "$C_OFF"
    gh_login ${clip[@]+"${clip[@]}"}
    printf '  %s%s%s\n' "$C_DIM" "$(rule $((TW - 2)))" "$C_OFF"
    if [ "$GH_RC" = 0 ] && gh_signed_in; then return 0; fi
    printf '\n'
    headline "${C_BAD}✗${C_OFF}" "You are not signed in to GitHub."
    wrapped "Reason: $GH_REASON"
    wrapped "devkit needs GitHub for your project notes, so the setup cannot go on without it."
    printf '\n  Press Enter to try again, or type q and press Enter to quit. '
    read_answer || ANSWER=q
    case "$ANSWER" in
      q | Q | quit)
        printf '\n'
        headline "${C_WARN}!${C_OFF}" "Stopped before the setup. devkit is downloaded; nothing else is set up."
        printf '    To go on later, run:\n'
        cmd_line "$(again_cmd)"
        printf '\n'
        exit 2
        ;;
    esac
    printf '\n'
  done
}

# "  N. <text>", the text wrapped under itself.
numbered() {
  printf '%s\n' "$2" | fold -s -w "$((TW - 5))" | sed -e 's/ *$//' -e "1s/^/  $1. /" -e '2,$s/^/     /'
}

# A rule of n box-drawing characters.
rule() {
  local out="" i=0
  while [ "$i" -lt "$1" ]; do out="${out}─"; i=$((i + 1)); done
  printf '%s' "$out"
}

# One browser sign-in to GitHub, with the terminal for its questions, its error lines kept, and a time limit (a
# watchdog stops it) -> GH_RC and GH_REASON. Ctrl+C stops this sign-in only.
gh_login() {
  local dir pidf flag errf wd limit="${DEVKIT_TEST_GH_LIMIT:-600}"
  case "$limit" in
    '' | *[!0-9]*) limit=600 ;;
  esac
  dir="$(mktemp -d "${TMPDIR:-/tmp}/devkit-gh.XXXXXX")"
  pidf="$dir/pid" flag="$dir/timeout" errf="$dir/err"
  : >"$errf"
  GH_STOPPED=0 GH_RC=0;
  (
    trap - ERR
    set +e
    sleep "$limit" &
    s=$!
    trap 'kill "$s" 2>/dev/null; exit 0' TERM
    wait "$s"
    : >"$flag"
    [ -s "$pidf" ] && kill "$(cat "$pidf")" 2>/dev/null
    exit 0
  ) &
  wd=$!
  trap 'GH_STOPPED=1' INT
  trap - ERR
  set +e
  # gh's stderr (its code, its errors) goes through tee: to the screen as it comes, and to a file for the reason. The
  # wrapper writes gh's process id first, for the watchdog.
  # shellcheck disable=SC2016  # $$, $0 and $@ are the wrapper's own, expanded by /bin/sh
  {
    with_tty /bin/sh -c 'echo $$ >"$0"; exec "$@"' "$pidf" gh auth login -h github.com -p https -w \
      -s repo,read:org,workflow,gist "$@" 2>&1 1>&3 3>&- | tee -i -a "$errf" >&2
    GH_RC=${PIPESTATUS[0]}
  } 3>&1
  kill "$wd" 2>/dev/null
  wait "$wd" 2>/dev/null
  set -e
  trap on_error ERR
  trap on_interrupt INT
  if [ -f "$flag" ]; then
    GH_REASON="the browser page was not finished within 10 minutes."
  elif [ "$GH_STOPPED" = 1 ] || [ "$GH_RC" = 130 ]; then
    GH_REASON="you stopped the sign-in."
  else
    GH_REASON="$(error_line <"$errf")"
    GH_REASON="${GH_REASON:+GitHub said: $GH_REASON}"
    GH_REASON="${GH_REASON:-the sign-in did not finish.}"
  fi
  { printf '\n$ gh auth login (exit %s)\n' "$GH_RC"; cat "$errf"; } >>"$LOG"
  rm -rf "$dir"
}

# Without a terminal, or with --yes, the installer adds no line of its own: the setup's notice says why it asks
# nothing and how to choose instead.
run_setup() {
  step 5 "Choose your agents and tools"
  local args=()
  args=(${SETUP_ARGS[@]+"${SETUP_ARGS[@]}"})
  if [ -z "$TTY" ] && [ "$YES" = 0 ]; then
    args+=(--yes)
  elif [ "$YES" = 0 ]; then
    wrapped "The setup opens full screen: ↑↓ to move, Enter to choose. Nothing is installed until you choose Apply." 2
  fi
  # The wizard's "run it again" lines name this local installer; DEVKIT_MOVED_FROM, the version this run moved the
  # checkout from, lets its quit and failure texts say that the agents still run that version.
  export DEVKIT_INSTALLER="$DEVKIT_HOME/install.sh"
  if [ -n "$MOVED_FROM" ]; then export DEVKIT_MOVED_FROM="$MOVED_FROM"; fi
  SETUP_RC=0
  # Ctrl+C belongs to the wizard now: it stops one of its steps, or asks before it quits. The installer only waits.
  trap ':' INT
  with_tty "$PY" "$DEVKIT_HOME/bin/dev" setup ${args[@]+"${args[@]}"} || SETUP_RC=$?
  trap on_interrupt INT
}

# The installer's own last words, only for what the wizard does not report: no setup asked for, no GitHub, or a
# wizard that stopped before its own summary.
summary() {
  local log="$HOME/.local/state/devkit/logs/setup.log"
  [ -f "$log" ] || log="$LOG"
  printf '\n'
  case "$1" in
    no-setup)
      headline "${C_WARN}!${C_OFF}" "devkit is downloaded; nothing else is set up yet (--no-setup)."
      printf '    To set it up, run:\n'
      cmd_line "$(tildify "$DEVKIT_HOME/install.sh")"
      printf '\n'
      ;;
    no-github)
      headline "${C_WARN}!${C_OFF}" "Not finished: the GitHub CLI is not signed in, and there is no terminal to sign in from."
      printf '    To finish, in a terminal, run these two commands:\n'
      cmd_line "gh auth login -h github.com -p https -w -s repo,read:org,workflow,gist"
      cmd_line "$(again_cmd)"
      printf '    In CI, set GH_TOKEN instead of the first command.\n\n'
      ;;
    wizard)
      {
        headline "${C_BAD}✗${C_OFF}" "The setup could not start."
        wrapped "Reason: dev setup stopped with exit code $SETUP_RC before its own summary."
        printf '    Fix: run the installer again; finished steps are not repeated:\n'
        cmd_line "$(again_cmd)"
        printf '    Full output: %s\n\n' "$(tildify "$log")"
      } >&2
      ;;
  esac
}

# --------------------------------------------------------------------------- main

main() {
  set -eEuo pipefail
  INSTALL_URL="https://raw.githubusercontent.com/fireflysoftwaresolutions/devkit/main/install.sh"
  DEFAULT_REPO="https://github.com/fireflysoftwaresolutions/devkit.git"
  DOCS_URL="https://github.com/fireflysoftwaresolutions/devkit/blob/main/docs"
  BREW_INSTALLER="https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh"
  # Where Homebrew installs brew, for when it is not on PATH: Apple silicon, then Intel.
  BREW_ARM=/opt/homebrew/bin/brew BREW_INTEL=/usr/local/bin/brew
  # Test hooks only; not supported settings. DEVKIT_TEST_BREW_PATHS: "<Apple silicon brew>:<Intel brew>" in a
  # temporary folder, so that the tests never reach this Mac's Homebrew; find_brew skips an entry that is not an
  # absolute path. DEVKIT_TEST_GH_LIMIT: the GitHub sign-in's time limit in seconds (gh_login), instead of 10 minutes.
  # DEVKIT_TEST_SUDO: a stand-in for /usr/bin/sudo, the only sudo the installer calls (never one first on PATH); a
  # value that is not an absolute path is ignored.
  # (Parameter expansion, not a here-string: bash 3.2 writes a here-string to a temporary file, which a full disk
  # refuses.)
  if [ -n "${DEVKIT_TEST_BREW_PATHS:-}" ]; then
    BREW_ARM="${DEVKIT_TEST_BREW_PATHS%%:*}" BREW_INTEL="${DEVKIT_TEST_BREW_PATHS#*:}"
  fi
  # only an absolute path stands in for sudo: a bare name would bring back the PATH lookup this avoids
  SUDO_OURS=0
  SUDO=/usr/bin/sudo
  case "${DEVKIT_TEST_SUDO:-}" in
    /*) SUDO="$DEVKIT_TEST_SUDO" ;;
  esac
  SETUP_ARGS=() NO_SETUP=0 YES=0 STEP="start" STEP_N="" TW=79 BREW_PREFIX="" PY="" SETUP_RC=0 GITHUB=0 BUSY=0 MACHINE=""
  LOG=/dev/null LOG_MARK=0 DOWNLOAD="" DOWNLOADED=0 FIRST=1 ARGS="" READER="" MOVED_FROM=""
  # each argument quoted for the shell, so that "run it again" gives back an argument with spaces whole
  if [ "$#" -gt 0 ]; then ARGS="$(printf '%q ' "$@")" && ARGS="${ARGS% }"; fi
  local arg src here=""
  for arg in "$@"; do
    case "$arg" in
      -h | --help) usage; return 0 ;;
      --no-setup) NO_SETUP=1 ;;
      -y | --yes) YES=1; SETUP_ARGS+=("$arg") ;;
      *) SETUP_ARGS+=("$arg") ;;
    esac
  done
  colors
  TW="$(text_width)"

  # From a clone (./install.sh): set up that checkout. Through a pipe, or as a file on its own: get devkit first.
  src="${BASH_SOURCE[0]:-}"
  if [ -n "$src" ] && [ -f "$src" ]; then here="$(cd "$(dirname "$src")" && pwd)"; fi
  if [ -n "$here" ] && [ -f "$here/bin/dev" ] && [ -f "$here/VERSION" ]; then
    MODE=local DEVKIT_HOME="$here" DOWNLOADED=1
  else
    MODE=bootstrap
    DEVKIT_HOME="${DEVKIT_HOME:-$HOME/Development/fireflysoftwaresolutions/devkit}"
    case "$DEVKIT_HOME" in
      /*) ;;
      *) DEVKIT_HOME="$PWD/$DEVKIT_HOME" ;;
    esac
    DEVKIT_REPO="${DEVKIT_REPO:-$DEFAULT_REPO}"
    if [ -e "$DEVKIT_HOME/.git" ] && [ -f "$DEVKIT_HOME/bin/dev" ]; then DOWNLOADED=1; fi
  fi
  if [ "$MODE" = local ]; then banner "$(cat "$DEVKIT_HOME/VERSION" 2>/dev/null || true)"; else banner; fi
  if [ "$DOWNLOADED" = 1 ] && tools_present; then FIRST=0; fi

  # Questions go to the terminal, also when this script arrives through a pipe; without a terminal, nothing asks.
  # Through a pipe, stdin is this script: every other command reads /dev/null instead, never what is left of it.
  if [ -t 0 ] && [ "$(tty 2>/dev/null || true)" != /dev/tty ]; then TTY=stdin
  elif TTY="$(terminal_device)"; then exec </dev/null
  else TTY="" && exec </dev/null
  fi
  # Homebrew asks before it installs ("Do you want to proceed? [y/n]") unless HOMEBREW_NO_ASK is set: the switch it
  # documents. The welcome below was the consent; --yes or no terminal stand for it. HOMEBREW_NO_ANALYTICS: no brew
  # command of this installer sends analytics, Homebrew's own installer included (ensure_homebrew saves it too).
  export HOMEBREW_NO_ASK=1 HOMEBREW_NO_ENV_HINTS=1 HOMEBREW_NO_ANALYTICS=1

  # A Mac devkit cannot run on is refused before the welcome asks for Enter.
  refuse_unsupported_mac
  if [ -n "$TTY" ] && [ "$YES" = 0 ]; then welcome; fi
  # The traps come before the log: a log that cannot be opened is reported like any other failure.
  trap on_error ERR
  trap on_interrupt INT
  trap on_exit EXIT
  open_log
  check_mac
  prepare_tools
  if [ "$MODE" = local ]; then use_checkout; else get_devkit; fi
  if [ "$NO_SETUP" = 1 ]; then
    summary no-setup
    return 0
  fi
  check_pin
  sign_in_github
  if [ "$GITHUB" = 0 ]; then
    summary no-github
    exit 2
  fi
  run_setup
  # The wizard ended with its own last words (0 ready, 1 not ready or quit, 130 paused; 2 it changed nothing: no
  # GitHub, or the run was not authorized, and its own line says which): nothing to add.
  case "$SETUP_RC" in
    0 | 1 | 2 | 130) exit "$SETUP_RC" ;;
  esac
  summary wizard
  exit 1
}

main "$@"
