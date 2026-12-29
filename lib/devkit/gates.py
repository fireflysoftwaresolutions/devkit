# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""The crew gates: what a crew member owes before it stops (SubagentStop).

The main session's Stop hook checks a turn for unfinished work, tests that cannot fail and missing skills. These
gates hold a crew member to the same standard and to its own procedure (config/crew.json). They read the member's
own transcript (`agent_transcript_path` in the SubagentStop input), never the main session's, and judge it by its own
agent (`agent_of`: a Claude Code transcript or a Codex rollout), whose commands and installed skills they read:

  proofs   the `proof` of each procedure phase has a completed execution receipt in the target tree, with a known
           executable; denied, pending, quoted and help-only calls count for nothing. A positive report also needs
           a successful eligible result; completed failures may support an honest negative handoff. A proof about
           files applies only when the member changed files of its kind (`FILE_PROOFS`: no
           `dev docs check` without a docs change, no test proof without a code change); the others always apply.
           `dev ci --run`, which a brief or the project may forbid, can be met by the tech lead instead
           (`_ci_instead`): a `Waived proof:` line in the brief, or a passed `dev ci --run` on exactly the tree the
           member leaves, never the member's own `dev ci --mark-passed`; `check` audits each one it accepts
  skills   it loaded the skills of each procedure phase it worked in (a phase whose proof applied, or one whose
           devkit commands it ran) and the skills devkit's skill rules require for the files it changed: a Skill
           tool call, or a read of the skill's SKILL.md
  stubs    the files it changed leave no unfinished work and no untracked deferrals (the `stubs` module)
  tests    the test files it changed hold no test that cannot fail (`testaudit`, high findings)
  dead     the code it wrote is used and can run (`dead`, sure findings its change added)
The files it changed are those of its Write and Edit calls and, for what it wrote through its shell, the files of the
checkout's worktree diff since its lane started that one of its commands writes (`_shell_write`: a redirection into
the file, or a command naming it that the read-only classifier does not hold); a command that only reads a
file (cat, grep, sed -n, git diff) does not make it the member's, and neither does a file another caller edited with
its own edit tool during the lane (the session's edit record, progress.edits_since), unless a redirection of the
member wrote into it. Only its own lines are blamed on it (`_mine`).
  lessons  two or more hook refusals (an agent's or a project's own PreToolUse hook; devkit's refuses nothing) are
           answered with a lesson that `dev lesson add` recorded or `dev lesson recur` counted (its output shows it: a
           refused add answers nothing, `_lessons_done`), or with a vote on the bug a refusal's marker names. A
           refusal the registry served a workaround for in this session (the session ledger, by the marker's
           fingerprint and code), or that an open lesson covers (it names the lesson, or shows its error signature),
           owes nothing and does not count (`_owed`)
  background  every command it put in the background has ended: Claude Code keeps a member in its agent list while
           one still runs, after its report. Ended means its task notification arrived, a TaskStop (or KillShell)
           call stopped it, or a TaskOutput (or BashOutput) read showed it exited (`background_work`). Codex
           transcripts have no such launch, so there it finds nothing

Read-only members (`tools: read`) have no shell, so they skip the proofs and lessons gates. `check` is the hook's
entry point: it sends a member back once with every missing item, or only records it when `crew.gates.enforce` is
false. Either way the audit trail gets a `crew.gate` record. A member whose lane closes with background work still
running is kept in `sess["crew_background"]` for the tech lead's next context (`hooks.crew_background_notice`).
Everything fails open.
"""
from __future__ import annotations

import json
import functools
import os
import re
import shlex
import shutil
import sys
import time
from pathlib import Path

from . import core, skillguard
from .hooks import SHELL_TOOLS  # Bash, Monitor and Codex's shells

RULES = ("proofs", "skills", "stubs", "tests", "dead", "lessons", "background")
LABELS = {"proofs": "proof not run", "skills": "skill not loaded", "stubs": "unfinished work in",
          "tests": "tests that cannot fail in", "dead": "dead code in", "lessons": "no lesson after repeated refusals:",
          "background": "still running in the background:"}
MAX_BYTES = 8_000_000  # the end of a very long member transcript is enough
# The session record's pass tokens, {agent id: the time its stop passed}: check writes one only when it judged a stop
# and found nothing missing, with an explicit positive report. At the lane's end, a review step's Check or a member's
# --approves approves only with the
# token of that stop (progress._passed_now); without one, nothing approves.
PASSED = "crew_passed"
# The session record's stops judged clean whose report's Check is not ✓, {agent id: {ts, approves, missing}}: such a
# stop approves nothing by its own Check, but the `--approves` verdicts its member gave count: a request for changes
# always, a ✓ on one step only when `approves` (its proofs also hold for a positive report; `missing` names those
# that do not).
HEARD = "crew_heard"
# The session record's proofs that rest on a command's own record of a wrapped call, {agent id: [proof, …]}.
RECORDS = "crew_records"
# The session record's send-backs, {agent id: {who, life}}: the lane life (its start, or its last resume) whose stop
# the gates sent back. A member is sent back once per life; its next stop of that life is still judged.
GATED = "crew_gated"
# The session record's findings of a stop the gates let through, {agent id: {who, life, findings}}, for the tech
# lead (let_through); each stop of that agent replaces or drops its entry.
FINDINGS = "crew_findings"
# A hook's denial as Claude Code writes it into the tool result: "PreToolUse:Bash hook error: <the hook's reason>".
DENIAL_RE = re.compile(r"^\s*(?:PreToolUse|PermissionRequest)(?::[^\s:]+)? hook (?:blocking )?error\b", re.I)
_SPLIT = re.compile(r"\|\||&&|\$\(|[;&|()`\n]")  # where a new simple command starts
_LEAD = {"then", "do", "else", "elif", "if", "while", "until", "time", "exec", "command", "nohup", "env", "!", "{"}
_ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_PYTHON = re.compile(r"^python(\d+(\.\d+)*)?$")  # `python3 bin/dev test` runs `dev test`
PROOF_ARGS = {"dev progress step": ' "<what finished>" --check "✓ <evidence>"'}  # proofs that need arguments


def enforced() -> bool:
    """`crew.gates.enforce` (default true). False: the gates only record what they find."""
    return bool(((core.CFG.get("crew") or {}).get("gates") or {}).get("enforce", True))


# --------------------------------------------------------------------------- reading the member's transcript

def _records(path) -> list:
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as fh:
            if size > MAX_BYTES:
                fh.seek(size - MAX_BYTES)
                fh.readline()
            lines = fh.read().decode("utf-8", "replace").splitlines()
    except (OSError, TypeError, ValueError):
        return []
    out = []
    for ln in lines:
        try:
            rec = core.load_json(ln)
        except ValueError:
            continue
        if _well_formed(rec):
            out.append(rec)
    return out


def _well_formed(rec) -> bool:
    """A transcript record of the shape the gates read: a dict whose message and attachment, when present, are dicts,
    and whose message's tool calls carry a text id and name and a dict input. A record of any other shape is skipped,
    as a line that is not JSON is: read, it raised inside the gates, which fail open, so one such record let the
    member through every gate."""
    if not isinstance(rec, dict):
        return False
    msg, att = rec.get("message"), rec.get("attachment")
    if not isinstance(msg, (dict, type(None))) or not isinstance(att, (dict, type(None))):
        return False
    content = (msg or {}).get("content")
    return not isinstance(content, list) or all(
        not isinstance(c, dict) or (isinstance(c.get("input"), (dict, type(None)))
                                    and all(isinstance(c.get(k), (str, type(None))) for k in ("id", "name",
                                                                                            "tool_use_id")))
        for c in content)


def _text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text")
    return ""


CODEX_RECORDS = {"session_meta", "response_item", "event_msg", "turn_context"}  # the record types of a Codex rollout


def agent_of(path) -> str:
    """The agent that wrote a member's transcript: "codex" for a Codex rollout, else "claude"."""
    for rec in _records(path)[:20]:
        if rec.get("type") in CODEX_RECORDS and isinstance(rec.get("payload"), dict):
            return "codex"
    return "claude"


def _calls(path):
    """The shell calls and the tool results of a Claude Code transcript, in order: ("call", its id, the command) and
    ("result", the id of its call, the text)."""
    for rec in _records(path):
        content = (rec.get("message") or {}).get("content")
        for c in content if isinstance(content, list) else ():
            if not isinstance(c, dict):
                continue
            if rec.get("type") == "assistant" and c.get("type") == "tool_use" and c.get("name") in SHELL_TOOLS:
                cmd = (c.get("input") or {}).get("command") or (c.get("input") or {}).get("cmd") or ""
                yield "call", c.get("id"), " ".join(map(str, cmd)) if isinstance(cmd, list) else str(cmd)
            elif rec.get("type") == "user" and c.get("type") == "tool_result":
                yield "result", c.get("tool_use_id"), _text(c.get("content"))


def _activity(path, agent: str = "claude") -> tuple:
    """-> (shell commands, hook denials) of a member, in order. A Codex member's denials are not in its rollout."""
    if agent == "codex":
        return skillguard.read("codex", path)[2], []
    commands, refusals = [], []
    for what, _, text in _calls(path):
        if what == "call":
            commands.append(text)
        elif DENIAL_RE.match(text):
            refusals.append(text)
    return commands, refusals


# Claude Code's answer when a shell command goes to the background: `run_in_background`, the developer's ctrl+b, or
# moved aside so a message could be handled. Only an answer that starts with it is a launch (not output quoting it).
BG_LAUNCH_RE = re.compile(r"^\s*Command (?:running in background with ID|was manually backgrounded by user with ID|"
                          r"was moved to the background \(ID): ?([A-Za-z0-9_-]+)")
NOTIFICATION_RE = re.compile(r"<task-notification>(.*?)</task-notification>", re.S)
ENDED = {"completed", "failed", "killed", "stopped"}  # a task's status once it no longer runs
STOP_TOOLS = {"TaskStop", "KillShell", "KillBash"}  # KillShell and KillBash: TaskStop's older names
AGENT_TOOLS = {"Agent", "Task"}  # Task: the Agent tool's older name
# A stop call that failed ends its task only when it says the task no longer runs ("Task x is not running", "No task
# found with ID: x"); any other failure leaves it running.
NOT_RUNNING_RE = re.compile(r"\bnot running\b|\bno (?:such )?(?:task|shell|background task|agent)s? (?:found|with)\b|"
                            r"\bnot found\b|\balready (?:completed|finished|stopped|killed|exited)\b", re.I)
READ_TOOLS = {"TaskOutput", "BashOutput"}  # removed in Claude Code 2.1; older transcripts still hold them


def _tag(text: str, name: str) -> str:
    m = re.search(rf"<{name}>\s*([^<]*?)\s*</{name}>", text or "")
    return m.group(1) if m else ""


def _task_of(inp: dict) -> str:
    return str(inp.get("task_id") or inp.get("shell_id") or inp.get("bash_id") or "")


def _notifications(rec: dict) -> list:
    """The <task-notification> texts of one record: a queued_command attachment, or a user message (some Claude Code
    versions write it there); a task_status attachment as the same shape."""
    if rec.get("type") == "attachment":
        att = rec.get("attachment") or {}
        if att.get("type") == "task_status" and att.get("taskId"):
            return [f"<task-id>{att['taskId']}</task-id><status>{att.get('status') or ''}</status>"]
        return NOTIFICATION_RE.findall(str(att.get("prompt") or att.get("content") or ""))
    if rec.get("type") == "user":
        return NOTIFICATION_RE.findall(_text((rec.get("message") or {}).get("content")))
    return []


def background_work(path) -> list:
    """The shell commands (Bash, Monitor) and agents this member put in the background that have not ended, in launch
    order: [{"id": task id, "command": the command, or the agent's description}]. Ended: its task notification
    arrived with a final status, a stop call on its id succeeded or failed saying the task no longer runs
    (NOT_RUNNING_RE; a hook's refusal or any other failure leaves it running), or a read of its output shows a final
    status or an exit code."""
    shells, stops, reads = {}, {}, {}  # tool_use id -> command | task id
    launched, ended, ended_calls = [], set(), set()
    for rec in _records(path):
        for note in _notifications(rec):
            if _tag(note, "status").lower() in ENDED:
                ended.add(_tag(note, "task-id"))
                ended_calls.add(_tag(note, "tool-use-id"))
        content = (rec.get("message") or {}).get("content")
        if not isinstance(content, list):
            continue
        for c in content:
            if not isinstance(c, dict):
                continue
            if rec.get("type") == "assistant" and c.get("type") == "tool_use":
                inp, name = c.get("input") or {}, c.get("name")
                if name in SHELL_TOOLS:
                    cmd = inp.get("command") or inp.get("cmd") or ""
                    shells[c.get("id")] = " ".join(map(str, cmd)) if isinstance(cmd, list) else str(cmd)
                elif name in AGENT_TOOLS and inp.get("run_in_background"):
                    shells[c.get("id")] = f"an agent: {inp.get('description') or inp.get('subagent_type') or 'agent'}"
                elif name in STOP_TOOLS and _task_of(inp):
                    stops[c.get("id")] = _task_of(inp)
                elif name in READ_TOOLS and _task_of(inp):
                    reads[c.get("id")] = _task_of(inp)
            elif rec.get("type") == "user" and c.get("type") == "tool_result":
                use, text = c.get("tool_use_id"), _text(c.get("content"))
                result = rec.get("toolUseResult") if isinstance(rec.get("toolUseResult"), dict) else {}
                if use in shells:
                    m = BG_LAUNCH_RE.match(text)
                    tid = m.group(1) if m else str(result.get("backgroundTaskId") or (
                        result.get("agentId") if result.get("isAsync") or result.get("status") == "async_launched"
                        else "") or "")
                    if tid:
                        launched.append((tid, use, shells[use]))
                elif use in stops and (not c.get("is_error") or
                                       (not DENIAL_RE.match(text) and NOT_RUNNING_RE.search(text))):
                    ended.add(stops[use])  # stopped, or "not running" / "no task found": it no longer runs
                elif use in reads:
                    status = (_tag(text, "status") or str(result.get("status") or "")).lower()
                    if status in ENDED or re.search(r"<exit_code>\s*-?\d+\s*</exit_code>", text):
                        ended.add(reads[use])
    out = []
    for tid, use, cmd in launched:
        if tid not in ended and use not in ended_calls and all(tid != o["id"] for o in out):
            line = (" ".join(cmd.split()) or "a command").replace("`", "'")
            out.append({"id": tid, "command": line if len(line) <= 120 else line[:119] + "…"})
    return out


def _uv_command(words) -> list:
    """Unwrap an unambiguous uv run invocation; unknown options keep their original command identity."""
    if len(words) < 3 or os.path.basename(words[0]) != "uv" or words[1] != "run":
        return words
    at = 2
    flags = {"--no-project", "--offline", "--no-sync", "--locked", "--frozen", "--no-python-downloads"}
    while at < len(words):
        word = words[at]
        if word == "--":
            at += 1
            break
        if word in flags:
            at += 1
        elif word in ("--python", "-p"):
            if at + 1 >= len(words) or not words[at + 1] or words[at + 1].startswith("-"):
                return words
            at += 2
        elif word.startswith("--python=") and word[len("--python="):]:
            at += 1
        elif word.startswith("-"):
            return words
        else:
            break
    return words[at:] if at < len(words) else words


TIMEOUTS = ("timeout", "gtimeout")  # coreutils' timeout, and Homebrew's name for it
_DURATION = re.compile(r"\d+(?:\.\d+)?[smhd]?")
_TIMEOUT_FLAGS = ("--foreground", "--preserve-status", "-v", "--verbose")


def _timeout_command(words) -> list:
    """The command `timeout [options] <duration> <command>` runs, or [] when the words are not that. timeout gives
    back the command's own exit code, or 124 when the duration ends first (a failure either way), so a proof behind
    it keeps its own result. An option or duration timeout does not take leaves no command."""
    if not words or os.path.basename(words[0]) not in TIMEOUTS:
        return []
    at = 1
    while at < len(words) and words[at].startswith("-"):
        word = words[at]
        if word in ("-s", "--signal", "-k", "--kill-after"):
            at += 2
        elif word in _TIMEOUT_FLAGS or word.startswith(("--signal=", "--kill-after=")) or \
                re.fullmatch(r"-[sk]\S+", word):
            at += 1
        else:
            return []
    if at >= len(words) or not _DURATION.fullmatch(words[at]):
        return []
    return words[at + 1:]


def _invocations(commands, agent: str = "claude") -> list:
    """Every simple command the shell ran, as words; the program is its base name (`bin/dev` -> `dev`). Quoted
    strings and heredoc bodies are dropped first (`hooks.command_words`): they are text, not commands."""
    from .hooks import command_words
    out = []
    for cmd in commands:
        for part in _SPLIT.split(command_words(cmd)):
            words = part.split()
            while words and (words[0] in _LEAD or _ASSIGN.match(words[0])):
                words.pop(0)
            if agent == "codex":
                words = _uv_command(words)
            if words and _PYTHON.match(os.path.basename(words[0])):  # the script is the program: skip the flags
                rest = words[1:]
                while rest and rest[0].startswith("-") and rest[0] not in ("-m", "-c"):
                    rest.pop(0)
                if rest and not rest[0].startswith("-"):
                    words = rest
            if words:
                out.append([os.path.basename(words[0])] + words[1:])
    return out


def _written(path) -> dict:
    """{real path: (whole file?, [the text this member wrote there])} from its own Write, Edit, MultiEdit and
    NotebookEdit calls: what the stub and test gates may blame on it."""
    out = {}
    for rec in _records(path):
        if rec.get("type") != "assistant":
            continue
        for c in (rec.get("message") or {}).get("content") or []:
            if not isinstance(c, dict) or c.get("type") != "tool_use":
                continue
            inp = c.get("input") or {}
            fp = inp.get("file_path") or inp.get("notebook_path") or ""
            if not fp:
                continue
            whole, texts = out.get(os.path.realpath(fp), (False, []))
            if c.get("name") == "Write":
                whole, texts = True, texts + [str(inp.get("content") or "")]
            elif c.get("name") == "Edit":
                texts = texts + [str(inp.get("new_string") or "")]
            elif c.get("name") == "MultiEdit":
                texts = texts + [str(e.get("new_string") or "") for e in inp.get("edits") or [] if isinstance(e, dict)]
            elif c.get("name") == "NotebookEdit":
                texts = texts + [str(inp.get("new_source") or "")]
            else:
                continue
            out[os.path.realpath(fp)] = (whole, texts)
    return out


def _codex_written(path, cwd) -> dict:
    """Completed native file changes from this member, never inherited history or another thread's events.
    FileChange carries whole added files and the added lines of updates, so sibling edits remain unattributed."""
    from .codexlaunch import session_meta
    records = _records(path)
    meta = session_meta(path)
    thread = meta.get("id")
    if not isinstance(thread, str) or not thread:
        return {}
    forked = bool(meta.get("forked_from_id"))
    boundary = meta.get("subagent_history_start_ordinal")
    if forked and (not isinstance(boundary, int) or isinstance(boundary, bool) or boundary < 0):
        return {}
    truncated = not records or records[0].get("type") != "session_meta" or records[0].get("payload") != meta
    # The bounded tail may start after the child's task_started. Its native ordinal still proves the event is
    # beyond the fork boundary from the separately read header; a full transcript must also show task_started.
    start = 0 if truncated else skillguard.fork_start([json.dumps(rec) for rec in records])
    out = {}
    for rec in records[start:]:
        ordinal = rec.get("ordinal")
        if forked and (not isinstance(ordinal, int) or isinstance(ordinal, bool) or ordinal < boundary):
            continue
        payload = rec.get("payload") if rec.get("type") == "event_msg" else None
        if not isinstance(payload, dict) or payload.get("type") != "item_completed" or \
                payload.get("thread_id") != thread:
            continue
        item = payload.get("item")
        if not isinstance(item, dict) or item.get("type") != "FileChange" or item.get("status") != "completed":
            continue
        changes = item.get("changes")
        for fp, change in (changes.items() if isinstance(changes, dict) else []):
            if not isinstance(change, dict) or change.get("type") not in ("add", "update", "delete"):
                continue
            target = change.get("move_path") or fp
            if not isinstance(target, str) or not target:
                continue
            real = os.path.realpath(os.path.join(cwd or ".", target))
            whole, texts = out.get(real, (False, []))
            if change["type"] == "add":
                text = change.get("content")
                if not isinstance(text, str):
                    continue
                whole = True
            else:
                diff = change.get("unified_diff") or ""
                if not isinstance(diff, str):
                    continue
                text = "\n".join(line[1:] for line in diff.splitlines()
                                 if line.startswith("+") and not line.startswith("+++ "))
            out[real] = (whole, texts + [text])
    return out


def _lane_start(path):
    """When the member's lane started: the `timestamp` of the first record of its transcript (Claude Code writes UTC
    with milliseconds). None when the transcript has none."""
    from datetime import datetime
    for rec in _records(path):
        ts = rec.get("timestamp")
        if isinstance(ts, str) and ts:
            try:
                return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
            except ValueError:
                return None
    return None


def _shell_written(top, path, commands, known, session: str = "", lane: str = "") -> dict:
    """What the member wrote through its shell: the paths of the checkout's worktree diff (`lanescope.worktree_state`)
    changed since its lane started, other than `known` (its Write and Edit files), that one of its commands writes
    (`_shell_write`), as {real path: (whole file?, [its shell commands])}. A file another caller of `session` edited
    with its own edit tool during the lane (`_edited_by_others`) is that caller's unless a redirection of the member
    wrote into it. Whole when the file is new (untracked); otherwise only lines its commands hold are its (a
    heredoc's body, a sed expression). {} without a start."""
    start = _lane_start(path) if commands else None
    if start is None:
        return {}
    from . import lanescope
    others = _edited_by_others(session, lane, start)
    out = {}
    for rel, (status, _, mtime_ns) in (lanescope.worktree_state(top) or {}).items():
        real = os.path.realpath(os.path.join(top, rel))
        if mtime_ns is None or mtime_ns < (start - 1) * 1e9 or real in known or not os.path.isfile(real):
            continue
        how = max((_shell_write(top, real, c) for c in commands), key=WRITE_RANK.index, default="")
        if not how or (how != "redirect" and real in others):
            continue
        out[real] = (status == "??", list(commands))
    return out


WRITE_RANK = ("", "program", "redirect")  # how a command writes a file, weakest first (`_shell_write`)


def _shell_write(top, real, cmd: str) -> str:
    """How one shell command writes this file: "redirect" when one of its redirections writes into it (`> f`,
    `>> f`); "program" when a command naming it runs a program the read-only classifier does not hold (sed -i,
    cp, a script, a check with --fix: it may write it), or when only a heredoc's body names it and the command is not
    read-only; '' when it only reads it (cat, grep, sed -n, git diff) or does not name it."""
    if not _named(top, real, [cmd]):
        return ""
    from . import readonly, shellparse
    segs = shellparse.split_commands(cmd)
    if segs is None:
        return "program"  # the shell reader cannot read it: it may write anything it names
    here, named, how = str(top), False, ""
    for argv, redirs in segs:
        for r in redirs:
            p = shellparse.resolve(r, here)
            if p != shellparse.UNKNOWN and os.path.realpath(str(p)) == real:
                return "redirect"
        if argv and os.path.basename(argv[0]) in ("cd", "pushd") and len(argv) > 1 and argv[1] != "-":
            p = shellparse.resolve(argv[1], here)
            here = str(p) if p != shellparse.UNKNOWN else here
            continue
        words = " ".join(shlex.quote(a) for a in argv)
        if _named(top, real, [words]):
            named = True
            if readonly.write_reason(words, here):
                how = "program"
    if not named and readonly.write_reason(cmd, top):  # named only in a heredoc's body: a script may write it
        how = "program"
    return how


def _edited_by_others(session: str, lane: str, start) -> set:
    """The real paths that callers of `session` other than `lane` changed with their own Write, Edit or MultiEdit
    call since `start` (the session's edit record, progress.note_edit). Empty without a session or a lane."""
    if not (session and lane and start):
        return set()
    try:
        from . import progress
        return {os.path.realpath(str(e.get("path"))) for e in progress.edits_since(session, start)
                if str(e.get("caller") or "") != lane and e.get("path")}
    except Exception:
        return set()  # fails open: without the record, the member's commands decide


def _named(top, real, commands) -> bool:
    """A shell command names this file: its repository path as a word (`> docs/a.md`, `sed -i … ./a.py`), or its
    full path."""
    rel = os.path.relpath(real, os.path.realpath(top))
    word = re.compile(r"(?:^|[\s'\"=>(])(?:\./)?" + re.escape(rel) + r"(?![\w./-])|" + re.escape(real))
    return any(word.search(c) for c in commands)


def _mine(written, top, rel, *needles) -> bool:
    """Did this member write it: the whole file, or a text it wrote holds one of the needles (the finding's line, or
    its test's name)? Another member's uncommitted lines in a shared file are theirs."""
    whole, texts = written.get(os.path.realpath(os.path.join(top, rel)), (False, []))
    if whole:
        return True
    needles = [n.strip() for n in needles if n and n.strip()]
    return any(n in t for n in needles for t in texts)


DOC_SUFFIXES = (".md", ".mdx", ".rst", ".adoc", ".txt")


def _is_doc(rel: str) -> bool:
    p = rel.replace(os.sep, "/").lower()
    return p.endswith(DOC_SUFFIXES) or p.split("/")[0] in ("docs", "doc")


def _is_test(rel: str) -> bool:
    from . import testaudit
    return testaudit.is_test_file(rel)


# A proof about files is owed only when the member changed files of its kind: no docs check
# for a step that changed no docs, no test proof for a step that changed no code. Other proofs are always owed.
FILE_PROOFS = {"dev docs check": _is_doc, "dev test": lambda f: not _is_doc(f),
               "dev test prove": lambda f: not _is_doc(f), "dev test audit": _is_test,
               "dev test red": lambda f: not _is_doc(f), "dev test mutants": lambda f: not _is_doc(f)}


# A proof about a tool's own work is owed only when the member used that tool: a critique that captured screens
# with dev visual writes its report, and a design step that captured nothing owes none.
COMMAND_PROOFS = {"dev visual report": "dev visual"}


# CI services `dev ci audit` does not read (pipelines.discover): their pipeline counts as one all the same.
OTHER_CI = ("Jenkinsfile", ".circleci/config.yml", ".travis.yml", ".drone.yml", ".woodpecker.yml", ".buildkite",
            ".teamcity", "appveyor.yml", ".appveyor.yml", "cloudbuild.yaml", "buildspec.yml")


def _has_pipeline(top) -> bool:
    """The checkout has CI configuration, on any service. True when `top` is unknown."""
    from . import pipelines
    return not top or bool(pipelines.discover(top)) or any(os.path.exists(os.path.join(top, f)) for f in OTHER_CI)


def _proof_owed(phase: dict, changed, invocations=None, top="") -> bool:
    proof = " ".join(str(phase.get("proof") or "").split())
    if proof == CI_PROOF and not _has_pipeline(top):  # nothing to run: `dev ci --run` can only refuse there
        return False
    if proof in COMMAND_PROOFS:
        return invocations is not None and _ran(COMMAND_PROOFS[proof], invocations)
    kind = FILE_PROOFS.get(proof)
    return bool(proof) and (kind is None or any(kind(f) for f in changed))


def _planted(receipts, cwd, agent, repo, changed) -> bool:
    """Did the member's latest `dev test mutants` end well on a file it changed? Faults planted elsewhere say nothing
    about its work."""
    if not _proof_met("dev test mutants", receipts, cwd, agent, True, None, repo):
        return False
    planted = _attempts("dev test mutants", receipts, cwd, agent, repo)[0][-1][0].get("paths") or []
    return any(f == p or f.endswith("/" + p) or p.endswith("/" + f) for f in changed
               for p in (os.path.normpath(x) for x in planted))


def _run_of(agent: str, session: str):
    from . import progress
    return progress.load_run(agent, session)


def red_owed(phase: dict, changed, run) -> bool:
    """`dev test red` is owed for changed code in a feature or product run (flow.judged): a fix has its reproduction,
    and a run without a size has no rule. `dev test mutants` is owed for changed code in a run that carries a risk.
    Every other proof keeps its own rule."""
    from . import flow
    proof = " ".join(str(phase.get("proof") or "").split())
    if proof not in ("dev test red", "dev test mutants"):
        return True
    wanted = flow.judged(run) if proof == "dev test red" else bool((run or {}).get("risks"))
    return wanted and any(not _is_doc(f) for f in changed)


def _phase_applied(phase: dict, invocations, changed, top="") -> bool:
    """The member worked in this phase: its proof is owed, or it ran one of the phase's devkit commands."""
    return _proof_owed(phase, changed, invocations, top) or any(_ran(c, invocations) for c in phase.get("devkit") or [])


def _flag(words, name: str) -> bool:
    return any(x == name or x.startswith(name + "=") for x in words)


def _ran(command: str, invocations) -> bool:
    want = command.split()
    if not want:
        return False
    want[0] = os.path.basename(want[0])
    if want == ["dev", "progress", "step"] and any(
            w[:3] == ["dev", "progress", "note"] and _flag(w, "--step") and _flag(w, "--check") for w in invocations):
        return True  # partial evidence on a long step records it without closing it (progress.note)
    return any(w[:len(want)] == want for w in invocations)


def _trusted_runtime(program, cwd, python=False):
    """Resolve a wrapper to an installed tool, never trust its basename in an arbitrary directory."""
    name = os.path.basename(program)
    if (python and not _PYTHON.fullmatch(name)) or (not python and name not in ("uv",) + TIMEOUTS):
        return False
    path = shutil.which(program) if "/" not in program else os.path.join(cwd or ".", os.path.expanduser(program))
    if not path or not os.path.isfile(path):
        return False
    real = os.path.realpath(path)
    roots = ("/usr/bin", "/usr/local/bin", "/opt/homebrew/bin", str(core.HOME / ".local" / "bin"))
    known = {os.path.realpath(os.path.join(root, name)) for root in roots
             if os.path.isfile(os.path.join(root, name))}
    if python:
        known.add(os.path.realpath(sys.executable))
        managed = core.HOME / ".local" / "share" / "uv" / "python"
        known.update(os.path.realpath(p) for p in managed.glob(f"cpython-*/bin/{name}") if p.is_file())
    return real in known


@functools.lru_cache(maxsize=1)
def _proof_parser():
    from . import cli
    return cli.build_parser()


def _execution_receipt_words(words, receipt, cwd, repo=""):
    """Use the CLI's grammar to distinguish execution, inspection, and effective project selection."""
    import contextlib
    import io
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            args = _proof_parser().parse_args(words[1:])
    except (SystemExit, ValueError):
        return []
    if args.cmd == "test":
        sub = getattr(args, "test_cmd", None)
        if sub not in (None, "run", "prove", "audit", "red", "mutants") or getattr(args, "show", False):
            return []  # --show only lists the red runs of before
        normalized = ["dev", "test", sub or "run"]
        receipt["plain"], receipt["paths"] = sub is None, [
            str(p) for p in getattr(args, "paths", None) or getattr(args, "files", None) or []]
    elif args.cmd == "ci":
        if not args.run or args.mark_passed or args.dry_run or args.evidence \
                or args.query in ("audit", "init", "watch", "watches"):
            return []
        normalized = ["dev", "ci", "--run"]
    else:
        normalized = ["dev", "sec", "scan"]
    try:
        result = core.load_json(receipt.get("output") or "")
    except (TypeError, ValueError):
        result = {}
    target = result.get("top") if isinstance(result, dict) else None
    # The registry can change after the command. Only its observed JSON result establishes where an override ran;
    # do not resolve today's aliases and pretend they were the command's target at execution time.
    selected = getattr(args, "project", None) or (getattr(args, "query", None)
               if args.cmd in ("sec", "ci") else None)
    if selected and not target:
        return []
    if target and (not isinstance(target, str) or not os.path.isabs(target)
                   or not cwd or not _in_repository(target, cwd, repo)):
        return []
    return normalized


def _step_said(words) -> tuple:
    """(text, Check) a `dev progress step [options] <text…>` call records, read with the CLI's own grammar, so an
    option's value is never taken for its text; ('', '') when the words are not such a call."""
    import contextlib
    import io
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            args = _proof_parser().parse_args(words[1:])
    except (SystemExit, ValueError):
        return "", ""
    text = getattr(args, "text", None)
    if getattr(args, "cmd", None) != "progress" or getattr(args, "progress_cmd", None) != "step" or \
            not isinstance(text, list):
        return "", ""
    return " ".join(text).strip(), str(getattr(args, "check", "") or "").strip()


def _lane_steps(agent, session, lane, positive=False) -> list:
    """The steps the member's lane recorded in its session's run (`dev progress step` from the lane), with a ✓
    check when `positive`: devkit's own record of the proof. [] without a run, a lane, or a readable record."""
    if not session or not lane:
        return []
    try:
        from . import progress
        run = progress.load_run(agent or "claude", session)
        updates = (((run or {}).get("agents") or {}).get(lane) or {}).get("updates") or []
    except Exception:
        return []
    return [u for u in updates if isinstance(u, dict) and u.get("kind") == "step"
            and (not positive or str(u.get("check") or "").lstrip().startswith("✓"))]


def _member_checkout(cwd, agent, session) -> str:
    """The checkout of the member's repository: its session's run's repository, as a lane's scope counts from it
    (lanescope.scope_base). In a session whose folder is ~ (Claude Desktop, a terminal opened there) the stop names
    that folder, and the member's `cd <repo> && dev test` still runs in its repository, where the gates then read its
    changes too (`crew_gates`). '' without a folder, a run or its project, or when the run cannot be read: then the
    stop's own folder is the only reference."""
    if not cwd or not session:
        return ""
    try:
        from . import lanescope, progress
        run = progress.load_run(agent or "claude", session)
        project = run.get("project") if isinstance(run, dict) else None
        return lanescope.scope_base(project, cwd) if project else ""
    except Exception:
        return ""


def _in_repository(here, cwd, repo="") -> bool:
    """`here` is in the stop's own folder's repository (`_same_repository`), or in the member's (`repo`,
    `_member_checkout`): a folder of it or one of its worktrees."""
    return _same_repository(here, cwd) or bool(repo) and _same_repository(here, repo)


def _same_repository(here, cwd) -> bool:
    """`here` is the stop's own folder, a folder of the same repository, or one of its worktrees: where a member's
    `cd <dir> && dev test` still tests its own work (a lane's scope is folders of the repository)."""
    a, b = os.path.realpath(here), os.path.realpath(cwd)
    if a == b:
        return True
    if not os.path.isdir(a) or not os.path.isdir(b):
        return False
    ca = _common_dir(a)
    return bool(ca) and ca == _common_dir(b)


@functools.lru_cache(maxsize=256)
def _common_dir(folder: str) -> str:
    """The git folder `folder`'s repository shares with its worktrees, '' outside one: asked once per folder in a
    process (a stop judges many proof commands in the same few folders)."""
    found = core.gitout(folder, "rev-parse", "--git-common-dir")
    return os.path.realpath(os.path.join(folder, found)) if found else ""


def _unproven(receipt, evidence, fix="alone"):
    """Why a receipt proves nothing, for the send-back (`_proof_met`): its evidence, and which fix applies."""
    receipt["unproven"] = (evidence, fix)
    return []


def _names(proof, command) -> bool:
    """Whether a shell command runs `proof` somewhere in it: only to say why a receipt did not meet it."""
    from . import shellparse
    want = proof.split()
    for words, _ in shellparse.split_commands(command) or []:
        words = _timeout_command(words) or words
        while words and (_PYTHON.fullmatch(os.path.basename(words[0])) or words[0].startswith("-")):
            words = words[1:]
        if want and words and os.path.basename(words[0]) == want[0] and words[1:len(want)] == want[1:]:
            return True
    return False


def _runs_within(proof, command) -> bool:
    """Does a shell command's text run `proof` anywhere in it, behind any wrapper (`perl -e 'alarm …' 600 dev test`, a
    pipe, `bash -c '…'`)? It only says which of a call's own records may count (_own_receipts), never that it ran."""
    from . import shellparse
    want = proof.split()
    try:
        argvs = [words for words, _ in shellparse.split_commands(command) or []]
        argvs += [argv for argv, _ in shellparse.shell_calls(command, None) or []]
    except Exception:
        return False
    return any(os.path.basename(str(w)) == want[0] and [str(x) for x in argv[i + 1:i + len(want)]] == want[1:]
               for argv in argvs if isinstance(argv, (list, tuple)) for i, w in enumerate(argv))


def audit_text(command: str) -> str:
    from . import audit
    return audit.redact(_unstamped(command)).replace("`", "'")


def _own_receipts(proof, receipt) -> list:
    """The receipts of the `dev` commands that ran inside one shell call, from what each recorded of itself as it ended
    (proofrun): the same shape as a call that ran the command alone, with its own folder, exit code and result. Only
    for a call whose text names the proof. [] without such a record: the command was killed or never ran, or its call
    carried no token."""
    own = [r for r in receipt.get("own") or [] if r["argv"][:1] == proof.split()[1:2]]
    if not own or not receipt.get("context_ok", True) or \
            not _runs_within(proof, _unstamped(receipt["command"])):
        return []
    return [{"command": " ".join(shlex.quote(w) for w in [str(r.get("exe") or "dev"), *r["argv"]]),
             "cwd": str(r.get("cwd") or ""), "ok": r["rc"] == 0, "exit_code": r["rc"],
             "output": str(r.get("output") or ""), "context_ok": True, "ts": receipt.get("ts"), "recorded": True,
             "within": " ".join(audit_text(receipt["command"]).split())}
            for r in own]


def _recorded_proofs(roster=None) -> list:
    """The proofs of the crew's procedures whose `dev` command records its own result when its call carries the call
    token (proofrun.COMMANDS), longest first so `dev test prove` is named before `dev test`. `dev progress step` is
    not one: its lane's record proves it (_step_recorded)."""
    from . import crew, proofrun
    found = {" ".join(str(x.get("proof") or "").split()) for m in crew.members(roster)
             for x in m.get("procedure") or [] if isinstance(x, dict)}
    return sorted((p for p in found if p.split()[1:2] and p.split()[1] in proofrun.COMMANDS),
                  key=lambda p: (-len(p), p))


def wrapped_proof(command: str, cwd: str = "", roster=None) -> tuple:
    """(the proof, how it runs) for a crew procedure's proof that shell `command` runs where its exit code is not the
    proof's own: piped into a filter, behind a redirect, inside a compound command or inside a wrapper's own command
    (`bash -c '…'`, a time limit that is not `timeout`). The gates count such a call only by the record its `dev`
    command leaves of itself (_own_receipts), which it writes only when the call carries its call token (proofrun).
    ('', '') when the command runs no such proof, or runs it alone, as the gates read a call (_receipt_words), and
    for words another program only carries (`echo dev test | cat`)."""
    from . import shellparse
    command = _unstamped(command)
    if not isinstance(command, str) or "dev" not in command:
        return "", ""
    try:
        programs = [[str(w) for w in argv] for argv, _ in shellparse.shell_calls(command, None) or []]
    except Exception:  # noqa: BLE001 - a command that cannot be read is judged as the gates judge it, without advice
        return "", ""
    for at, words in enumerate(programs):  # `timeout 600 dev …`, `python3 -I bin/dev …`: the dev command they run
        words = _timeout_command(words) or words
        while words and (_PYTHON.fullmatch(os.path.basename(words[0])) or words[0].startswith("-")):
            words = words[1:]
        programs[at] = words
    named = [p for p in _recorded_proofs(roster)
             if any(words and os.path.basename(words[0]) == "dev" and words[1:len(p.split())] == p.split()[1:]
                    and not any(w in ("--help", "-h", "--version") for w in words)  # help is never a proof
                    for words in programs)]
    if not named:
        return "", ""
    receipt = {"command": command, "cwd": cwd, "ok": True, "output": ""}
    _receipt_words(receipt, cwd, "claude")
    if receipt.get("piped"):
        return named[0], f"piped into `{receipt['piped']}`"
    if (receipt.get("unproven") or ("", ""))[1] == "alone":
        return named[0], "inside a pipe, a redirect or a compound command"
    if not any(_names(p, command) for p in named):
        return named[0], "inside another program's command"
    return "", ""


# The stamps devkit's own hooks write in front of a crew member's or the tech lead's command: the lane and session
# variables, inline (`DEVKIT_SESSION=codex:<thread> DEVKIT_FROM_AGENT=<agent id> dev …`) or exported (`export
# DEVKIT_SESSION=…; …`). A Codex CommandExecution item records the command as it ran, with them; a Claude Code
# transcript records it as the model wrote it. Only these variables, with the values devkit writes, are taken off:
# any other assignment (a PATH of its own) changes which program runs, so the command stays no proof.
_STAMP_VALUE = r"[A-Za-z0-9_.:-]+"
_STAMP_RE = re.compile(rf"\A(?:export (?:DEVKIT_SESSION|DEVKIT_FROM_AGENT)={_STAMP_VALUE}; )*"
                       rf"(?:(?:DEVKIT_SESSION|DEVKIT_FROM_AGENT)={_STAMP_VALUE} )*")


def _unstamped(command: str) -> str:
    """A shell command without the stamps devkit's hooks put in front of it: the call token (identity.strip_token),
    then the lane and session variables (_STAMP_RE)."""
    try:
        from . import identity
        command = identity.strip_token(command)
    except Exception:  # noqa: BLE001 - an identity module that cannot strip leaves the token, which proves nothing
        pass
    return _STAMP_RE.sub("", command, count=1) if isinstance(command, str) else command


def _receipt_words(receipt, cwd, agent, repo=""):
    """One observed devkit command in the target tree, with a known executable, or no supported proof.

    Compound shells do not reveal which branch ran or each exit status. Only a literal `cd ... && command` or
    `cd ...; command` (or the cd on a line of its own) is unambiguous here, in this repository or one of its
    worktrees, or in the member's repository `repo` when the stop's folder is outside it (`_in_repository`): with `;`
    a cd that fails leaves the command in the folder it started in, so that folder must be one of them too. A system
    `timeout <duration>` in front of the command keeps its exit code, so the command behind it counts
    (_timeout_command); no other wrapper does. Its stderr may join its output
    (`2>&1`); a pipe into read-only filters (`| tail -40`, the read-only classifier) still shows it ran, but
    the receipt then holds the filter's exit code, so it marks the receipt `piped` and it verifies no success. In every
    other shape the command's own record of its run counts instead, when it left one (_own_receipts). General
    command parsing still serves skill attribution; it grants no execution proof.
    """
    from . import readonly, shellparse
    from urllib.parse import unquote
    receipt.pop("unproven", None)
    receipt.pop("piped", None)
    if not receipt.get("context_ok", True):
        return []
    here = receipt.get("cwd") or cwd
    if str(here).startswith("file://"):
        here = unquote(str(here)[7:])
    parts = shellparse.split_commands(_unstamped(receipt["command"]), ops=True)  # as the member typed it
    if not parts:
        return []
    start = 0
    while start < len(parts) - 1 and parts[start][0][:1] == ["cd"] and len(parts[start][0]) == 2 and \
            parts[start][2] in ("&&", ";") and not parts[start][1] and not parts[start][3]:
        if parts[start][2] == ";" and cwd and here and not _in_repository(here, cwd, repo):
            return _unproven(receipt, f"it ran after a `cd …;` from {core.tilde(here)}, where it goes on when the cd "
                                      f"fails, outside this repository and its worktrees", "folder")
        here = os.path.realpath(os.path.join(here or ".", os.path.expanduser(parts[start][0][1])))
        start += 1
    for index, (words, redirs, op, inputs) in enumerate(parts[start:start + 1], start):  # the command after the cds
        if not words or inputs:
            return []
        if redirs:
            return _unproven(receipt, f"it ran with its output redirected to `{redirs[0]}`")
        rest = parts[index + 1:]
        if op in ("|", "|&"):
            filters = []
            for at, (fwords, fredirs, fop, finputs) in enumerate(rest):
                text = " ".join(shlex.quote(w) for w in fwords)
                if not fwords or fredirs or finputs or fop not in (("",) if at == len(rest) - 1 else ("|", "|&")):
                    return _unproven(receipt, "it ran inside a compound command, whose exit code is not its own")
                if readonly.write_reason(text, here):
                    return _unproven(receipt, f"it ran piped into `{text}`, which is not a read-only filter")
                filters.append(text)
            receipt["piped"] = " | ".join(filters)
        elif rest or op:
            return _unproven(receipt, "it ran inside a compound command, whose exit code is not its own")
        if cwd and here and not _in_repository(here, cwd, repo):
            return _unproven(receipt, f"it ran in {core.tilde(here)}, outside this repository and its worktrees",
                             "folder")
        if words and os.path.basename(words[0]) in TIMEOUTS:  # `timeout 600 dev test …`: the proof's own exit code
            inner = _timeout_command(words)
            if not inner or not _trusted_runtime(words[0], here):
                return []
            words = inner
        if agent == "codex" and words and os.path.basename(words[0]) == "uv":
            if not _trusted_runtime(words[0], here) or "--no-project" not in words:
                return []
            inner = _uv_command(words)
            options = words[:len(words) - len(inner)]
            if not options:
                return []
            for at, word in enumerate(options):
                value = options[at + 1] if word in ("--python", "-p") and at + 1 < len(options) else \
                    word.split("=", 1)[1] if word.startswith("--python=") else ""
                if value and not re.fullmatch(r"\d+(?:\.\d+){0,2}", value) and not _trusted_runtime(value, here, True):
                    return []
            words = inner
        interpreted = bool(words and _PYTHON.fullmatch(os.path.basename(words[0])))
        if interpreted:
            if not _trusted_runtime(words[0], here, True):
                return []
            words = words[1:]
            while words and words[0] in ("-I", "-S", "-u", "-B"):
                words = words[1:]
        if not words:
            return []
        program = words[0]
        known = {os.path.realpath(core.DEVKIT_HOME / "bin" / "dev"),
                 os.path.realpath(core.runtime_home() / "bin" / "dev"),
                 os.path.realpath(core.source_home() / "bin" / "dev")}
        host_default = program == "dev" and not interpreted
        resolved = shutil.which(program) if host_default else os.path.join(here or ".", os.path.expanduser(program))
        if not resolved or os.path.realpath(resolved) not in known or not os.path.isfile(resolved):
            return []
        # This is host-default resolution, not a historical executable hash. Explicit source invocation has a
        # separate provenance; installed dev orchestrating source tests does not prove that its own engine changed.
        receipt["executable"] = os.path.realpath(resolved)
        receipt["provenance"] = "host-default" if host_default else "explicit-path"
        words = ["dev"] + words[1:]
        receipt["here"] = here
        return _execution_receipt_words(words, receipt, cwd, repo) if words[1:2] in (["test"], ["sec"], ["ci"]) \
            else words
    return []


def _json_result(output):
    """The JSON object a run printed: the whole output, or what stands between its first line that opens one and its
    last brace, since a call's result joins both streams and a notice may come before or after it. None for none."""
    text = str(output or "")
    opens = re.search(r"(?m)^\{", text)
    for part in (text, text[opens.start():text.rfind("}") + 1] if opens else ""):
        try:
            data = core.load_json(part)
        except (TypeError, ValueError):
            continue
        if isinstance(data, dict):
            return data
    return None


def _verification_eligible(receipt, proof):
    """A terminal success must not turn explicitly inconclusive test output into verification."""
    if not receipt["ok"] or receipt.get("piped"):
        return False  # piped: the exit code is the last filter's, and the output only what the filter let through
    output = receipt.get("output") or ""
    data = _json_result(output)
    if isinstance(data, dict) and proof.startswith("dev test"):
        if proof == "dev test prove" and isinstance(data.get("tests"), list):
            return bool(data["tests"]) and not data.get("skipped") and all(
                isinstance(r, dict) and r.get("verdict") == "proves the change" for r in data["tests"])
        runs = data.get("runs")
        if isinstance(data.get("steps"), list):
            runs = [r for step in data["steps"] if isinstance(step, dict) for r in step.get("runs") or []]
        if isinstance(runs, list):
            return bool(runs) and all(isinstance(r, dict) and r.get("passed", 0) > 0 and not r.get("failed")
                                      and not r.get("crash") and not r.get("zero") for r in runs)
    if proof.startswith("dev test") and re.search(
            r"no passing tests|nothing to run|nothing proven|not proven|cannot be proven|"
            r"verification is inconclusive|no tests (?:found|ran)|0 test\(s\) passed", output, re.I):
        return False
    if proof == "dev test prove" and re.search(r"skipped by their runner|expected failures with the change|"
                                               r"did not run without the change|does not test the change", output, re.I):
        return False
    return True


# progress writes a step's time in whole seconds (round), so the step a call recorded can read up to half a second
# before the call's own start, which the transcript gives in milliseconds
STEP_TS_SLACK = 1


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _attempts(proof, receipts, cwd, agent, repo=""):
    """The receipts that ran `proof`, oldest first, as (receipt, kind, words), and the reason the latest call that
    names it but proves nothing was not counted (`_unproven`), or None. Help and version output never counts, nor does
    `dev test audit` for `dev test`."""
    relevant, missed, every = [], None, []
    for receipt in receipts or []:
        words = _receipt_words(receipt, cwd, agent, repo)
        # a call whose exit code is not the proof's own: what the command recorded of itself stands in for it
        own = _own_receipts(proof, receipt) if not words or receipt.get("piped") else []
        every += [(r, _receipt_words(r, cwd, agent, repo)) for r in own] or [(receipt, words)]
    for receipt, words in every:
        if not words and receipt.get("unproven") and _names(proof, receipt["command"]):
            missed = receipt["unproven"]
        if any(w in ("--help", "-h", "--version") for w in words):
            continue
        if proof == "dev test" and words[:2] == ["dev", "test"] and words[2:3] in (["audit"], ["red"], ["mutants"]):
            continue  # an audit proves its own procedure, not that tests executed
        if _ran(proof, [words]):
            relevant.append((receipt, "dev test prove" if words[:3] == ["dev", "test", "prove"] else proof, words))
    return relevant, missed


def _not_started(receipt) -> bool:
    """Plain `dev test` that ran no test because the branch reaches a large part of the suite (testx._wide): neither
    a pass nor a failure, so it proves nothing and never stands in front of the run of named files it asks for."""
    return not receipt["ok"] and not receipt.get("piped") and \
        "not started: this branch differs from" in str(receipt.get("output") or "")


def _partial(receipt) -> bool:
    """Plain `dev test` that ran only the tests of the uncommitted changes, because the branch reaches too many: it
    says so on a line of its own, or as `partial` in its JSON. Committed work was not tested, so its pass alone proves
    nothing."""
    if not receipt.get("plain"):
        return False
    output = str(receipt.get("output") or "")
    return bool((_json_result(output) or {}).get("partial")) or re.search(r"(?m)^\W*partial: ", output) is not None


def _covers(receipt, rel: str) -> bool:
    """Does a `dev test run <paths…>` receipt name the test file `rel` (a repository path), itself, one of its tests
    (`file::test`) or a folder that holds it? A path counts from the folder the command ran in, or from its
    repository's root."""
    here = str(receipt.get("here") or "")
    top = core.gitout(here, "rev-parse", "--show-toplevel") if os.path.isdir(here) else ""
    for path in receipt.get("paths") or []:
        path = path.split("::", 1)[0]
        for base in {here, top} - {""}:
            named = os.path.relpath(os.path.realpath(os.path.join(base, path)), os.path.realpath(top or base))
            if named in (rel, ".") or rel.startswith(named + "/"):
                return True
    return False


def _named_runs(ran, tests) -> tuple:
    """For a `dev test` proof whose latest run is partial, or names its test files: (is it met?, the changed test files
    in `tests` that no passing run covers). A passing run of everything the change affects meets it, and so do runs of
    named files that together cover the member's changed test files, the latest run of each file deciding."""
    whole = [r for r, kind, _ in ran if kind != "dev test" or not (r.get("paths") or _partial(r))]
    if any(_verification_eligible(r, "dev test") for r in whole[-1:]):
        return True, []
    named = [r for r, _, _ in ran if r.get("paths")]
    missing = [f for f in tests if not any(_verification_eligible(r, "dev test")
                                           for r in [x for x in named if _covers(x, f)][-1:])]
    return bool(named) and not missing, missing


def _by_record(proof, receipts, cwd, agent, repo) -> str:
    """How a met proof rests on the command's own record of a wrapped call (_own_receipts), for the audit trail and the
    reviewer: the latest such run. '' when its latest run was a call that ran it alone."""
    relevant, _ = _attempts(proof, receipts, cwd, agent, repo)
    last = relevant[-1][0] if relevant else {}
    return f"devkit's own record of `{last['within'][:160]}`" if last.get("recorded") else ""


def _proof_met(proof, receipts, cwd, agent, successful=False, why=None, repo="", tests=()):
    """Whether a receipt meets `proof` (and, `successful`, its latest run verified a success). `why`: a list that gets
    (evidence, fix) for the latest attempt that did not meet it, so the send-back names the actual reason. `repo`: the
    member's repository (`_member_checkout`), where a proof counts too. A piped receipt verifies no success: a piped
    `dev progress step` can still be met by its lane's record (`_step_recorded`), which the audit trail keeps.
    `tests`: the test files the member changed, which a `dev test` proof made of named files has to cover."""
    relevant, missed = _attempts(proof, receipts, cwd, agent, repo)
    ran = [r for r in relevant if not _not_started(r[0])]
    if relevant and not successful:
        return True
    if ran and _verification_eligible(*ran[-1][:2]):
        met, missing = _named_runs(ran, tests) if proof == "dev test" else (True, [])
        if not met and why is not None:
            files = " ".join(missing[:5]) or "<test files>"
            why.append((f"no passing `dev test` covers {', '.join(missing[:5])}, which you changed" if missing else
                        "the latest `dev test` was partial: it ran only the tests of your uncommitted changes",
                        f"run `dev test run {files}`" + ("" if missing else " with the tests of the files you changed")
                        + ": it counts as this proof"))
        return met
    if relevant and not ran:
        if why is not None:
            why.append((f"the latest `{proof}` did not start (this branch reaches too many tests), so it ran none",
                        "run `dev test run <test files>` with the tests of the files you changed: it counts as this "
                        "proof"))
        return False
    relevant = ran
    if why is not None:
        run = f"`{proof}{PROOF_ARGS.get(proof, '')}`"
        last = relevant[-1][0] if relevant else None
        if last is not None and last.get("piped"):
            why.append((f"`{proof}` ran piped into `{last['piped']}`, so its receipt holds that filter's exit code "
                        "and output, not its own", f"run {run} alone, not piped: a positive report needs its own "
                                                   "exit code"))
        elif last is not None and not last["ok"]:
            why.append((f"the latest `{proof}` ended with exit code {last.get('exit_code')}",
                        f"fix what fails and run {run} again, or report Check ⚠ or ✗"))
        elif last is not None:
            why.append((f"the output of the latest `{proof}` shows no successful verification (no passing tests, "
                        "skipped, or not proven)", f"run {run} until it verifies the change, or report Check ⚠"))
        elif missed:
            why.append((f"`{proof}` {missed[0]}", f"run {run} in this repository or one of its worktrees"
                        if missed[1] == "folder" else f"run {run} alone"))
    return False


def _step_recorded(proof, receipts, cwd, agent, repo="", recorded=()) -> str:
    """How a `dev progress step` piped into a read-only filter (`| tail -3`) still proves itself: the pipe hides the
    command's exit code, not the step devkit keeps, so the member's lane holding the step that very call recorded is
    the proof. `recorded`: the lane's steps (`_lane_steps`). As for every proof, the latest call that ran it decides,
    and only a step with that call's text and Check, recorded since the call started (the receipt's `ts`), is its
    own: an earlier step of the lane, even one with the same text, never stands in for a later call that recorded
    nothing (refused, or never ran), and a call whose start no record gives is never proven this way. -> how the proof
    was met, for the audit trail, with the warning that the pipe hid the exit code; '' otherwise."""
    if " ".join(str(proof).split()) != "dev progress step":
        return ""
    relevant, _ = _attempts(proof, receipts, cwd, agent, repo)
    if not relevant or not relevant[-1][0].get("piped"):
        return ""
    receipt, _, words = relevant[-1]
    (text, check), since = _step_said(words), receipt.get("ts")
    if not text or not check or not _number(since):
        return ""
    if not any(str(u.get("text") or "").strip() == text and str(u.get("check") or "").strip() == check
               and _number(u.get("ts")) and u["ts"] >= since - STEP_TS_SLACK for u in recorded or ()):
        return ""
    return (f"its lane's record of that `dev progress step`, which ran piped into `{receipt['piped']}`, whose exit "
            "code hid its own exit code: run it alone next time")


# The full local CI run is the one proof the tech lead may meet for a member. A brief can forbid the run (in a shared
# checkout, other members' uncommitted work fails the suite, which takes ~40 minutes), and so can a project (runner
# preparation that must not run twice). In its place the gate accepts one of two records the member cannot write
# itself (`_ci_instead`). The member's own `dev ci --mark-passed` is not one: it attests a run, and a member does not
# attest its own proof (the escape-hatch rule of `--ci-passed`, gitx._evidence_or_attest).
CI_PROOF = "dev ci --run"
WAIVER_LINE = "Waived proof: dev ci --run — <why>"  # a line of the brief; <why> is a sentence, as a root cause is
_WAIVER = re.compile(r"(?im)^[ \t>*-]*(?:\d+[.)][ \t]+)?waived proof:[ \t]*`?dev[ \t]+ci[ \t]+--run`?"
                     r"(?:[ \t]*[—–:,]|[ \t]+-|[ \t]+because)[ \t]+(\S[^\n]*?)[ \t]*$")
_TEMPLATE = re.compile(r"<[^<>\n]+>")  # a <placeholder> left in the line: not a reason
CI_FIX = (f"run `{CI_PROOF}`. If your brief or the project forbids that run, only the tech lead can meet the proof "
          f"for you, with either of these: this line in your brief or in their message to you, `{WAIVER_LINE}`, or a "
          f"passed `{CI_PROOF}` of their own on exactly the tree you leave. Ask with `dev crew ask`; your own `dev ci --mark-passed` does not "
          "meet it")


def _brief(path) -> str:
    """The member's brief: the launch's prompt, which Claude Code writes as the first record of the member's own
    transcript, a user record with plain text. Read from the file's first line, since `_records` keeps only the end
    of a very long transcript. '' for any other first record, such as a Codex rollout's session metadata."""
    try:
        with open(path, "rb") as fh:
            rec = core.load_json(fh.readline().decode("utf-8", "replace"))
    except (OSError, TypeError, ValueError):
        return ""
    if not isinstance(rec, dict) or rec.get("type") != "user":
        return ""
    return _text((rec.get("message") or {}).get("content"))


def brief_waiver(path) -> str:
    """Why the member's brief waives `dev ci --run` (_waiver_in), or ''."""
    return _waiver_in(_brief(path))


# A long brief goes to its member through a file the launch prompt names ("Read the whole brief at <path>"): an absolute
# or home-relative path, up to the quote, bracket or space that ends it, without the sentence's closing punctuation.
_NAMED_PATH = re.compile(r"(?<![\w/~.-])(~?/[^\s\"'`<>()\[\]{}|;&*?]+)")
BRIEF_FILES, BRIEF_BYTES = 5, 512 * 1024  # the brief files of one prompt read, and the bytes of each
BRIEFS_DIR = "briefs"  # the folder of the session scratchpad where the tech lead writes the briefs


def brief_file_waiver(agent: str, data: dict) -> str:
    """At the tech lead's launch of a member (PreToolUse of the main session's Agent or spawn_agent call): why a brief
    file the launch prompt names waives `dev ci --run` (_waiver_in), or ''. Only a regular file inside the briefs
    folder of the session's scratchpad counts (`<scratchpad>/briefs/`, BRIEFS_DIR; progress.session_scratchpad, from
    the event's own transcript), where the tech lead writes the briefs: a lane's own scratch folder, a path outside
    the folder, or a link that leads out of it, is never read. The prompt's other paths (the files to change, a log)
    are left out first, without touching the disk for a path with no `briefs/` in it, and then the first BRIEF_FILES
    brief files are read, so a prompt that names many files still reaches its brief. A file is read now, before the
    member runs, and the launch record keeps the reason (progress._note_agent_launch), so a line written into the
    file later is never the tech lead's. '' for a member's launch of a helper."""
    if data.get("agent_id"):
        return ""
    inp = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
    prompt = str(inp.get("prompt") or inp.get("message") or "")
    named = [p for p in dict.fromkeys(m.group(1).rstrip(".,:;!") for m in _NAMED_PATH.finditer(prompt))
             if f"/{BRIEFS_DIR}/" in p]
    if not named:
        return ""
    from . import progress
    sid = str(data.get("session_id") or "")
    transcript = str(data.get("transcript_path") or "") if agent == "claude" else None
    pad = progress.session_scratchpad(agent, sid, transcript=transcript or None)
    if not pad or not os.path.isdir(pad):
        return ""
    area = os.path.join(os.path.realpath(pad), BRIEFS_DIR)
    briefs = [real for real in dict.fromkeys(os.path.realpath(os.path.expanduser(p)) for p in named)
              if core.is_under(real, area) and os.path.isfile(real)]
    for real in briefs[:BRIEF_FILES]:
        try:
            with open(real, "rb") as fh:
                why = _waiver_in(fh.read(BRIEF_BYTES).decode("utf-8", "replace"))
        except OSError:
            continue
        if why:
            return why
    return ""


def launch_waiver(agent: str, session: str, lane: str) -> str:
    """The waiver the tech lead's launch of lane `lane` recorded from its brief file (brief_file_waiver), from the
    session record's launch that bound to the lane and that the main session made; '' for none."""
    if not session or not lane:
        return ""
    from . import progress
    sess = core.read_json(progress.session_path(agent or "claude", session), {})
    launches = sess.get("launches") if isinstance(sess, dict) else None
    for rec in (launches or {}).values() if isinstance(launches, dict) else ():
        if isinstance(rec, dict) and rec.get("agent_id") == lane and rec.get("parent") == "main":
            return rec["waiver"] if isinstance(rec.get("waiver"), str) else ""
    return ""


def sent_waiver(agent, session, lane) -> str:
    """Why a message the tech lead sent this lane waives `dev ci --run` (_waiver_in), or '': a brief cannot change
    after the launch, so the tech lead's `dev crew answer` or `dev crew ask --to` carries the line. Only a message the
    run records from the main session to exactly this lane counts, never one a member wrote."""
    if not session or not lane:
        return ""
    try:
        from . import progress
        run = progress.load_run(agent or "claude", session) or {}
        sent = [m for m in progress.settled_messages(run) + list(run.get("messages") or [])
                if m.get("from") == "main" and m.get("to") == lane]
    except Exception:
        return ""
    return next((why for why in (_waiver_in(str(m.get("text") or "")) for m in reversed(sent)) if why), "")


def _waiver_in(text: str) -> str:
    """The reason of the first `Waived proof: dev ci --run — <why>` line of `text` (WAIVER_LINE; a colon, a hyphen or
    "because" may stand for the dash, and the line may be a list item and hold bold text) that gives one, a sentence
    of at least gitx.CAUSE_MIN characters with no <placeholder> left; else ''. Nothing else in the text waives it, and
    no other proof can be waived."""
    from . import gitx
    for m in _WAIVER.finditer(text.replace("**", "")):
        why = " ".join(m.group(1).split())
        if len(why) >= gitx.CAUSE_MIN and not _TEMPLATE.search(why):
            return why
    return ""


def _by_lead(lead_name: str) -> bool:
    """The main session launched the member, so the tech lead wrote its brief. `lead_name` is the name the hook
    passes (hooks._lead_name): the member's own then, "a helper of <member>" when a member launched it, and '' when
    devkit's records show neither, which counts as no (fail closed)."""
    return bool(lead_name) and not lead_name.startswith("a helper of ")


def _ci_markers(top) -> list:
    """The local CI evidence markers of the repository at `top`, newest first: what `dev ci --run` and
    `dev ci --mark-passed` record (gitx.record_evidence). [] when they cannot be read."""
    try:
        from . import gitx
        c = gitx.ctx(top)
        return gitx._markers(c) if c else []
    except Exception:
        return []


def _ci_instead(transcript_path, top, by_lead: bool, sent: str = "", launched: str = "") -> str:
    """How the tech lead met `dev ci --run` for the member, as the audit record says it, or '' (the gate refuses as
    before): (1) the tech lead's brief waives it (`brief_waiver`; `by_lead`: the main session launched the member), or
    the brief file their launch prompt named did (`launched`: launch_waiver, recorded at the launch), or a message of
    theirs to the member does (`sent`: sent_waiver);
    (2) a passed `dev ci --run` (or `--resume`) holds the checkout's tree as it is now (gitx.work_tree, computed only
    when such a marker exists). A marker does not say who ran it, but devkit writes a `run` marker only after every
    step passed, so a run on the same tree is the same evidence; a `marked` one only attests a run and never counts."""
    if not top:
        return ""
    why = brief_waiver(transcript_path) if by_lead else ""
    if why:
        return f"a waiver in the tech lead's brief: {why}"
    if launched and by_lead:
        return f"a waiver in the tech lead's brief file, as its launch recorded it: {launched}"
    if sent:
        return f"a waiver in the tech lead's message: {sent}"
    runs = [m for m in _ci_markers(top) if m.get("how") in ("run", "resumed")]
    if not runs:
        return ""
    from . import gitx
    tree = gitx.work_tree(top)
    hit = next((m for m in runs if tree and m.get("tree") == tree), None)
    return f"a passed `{CI_PROOF}` on the tree it leaves ({tree[:7]}: {gitx.describe_evidence(hit)})" if hit else ""


# A lesson a refusal shows, in the two forms devkit writes: a lesson rule's refusal ("… from lesson L-…: <title>") and
# a recalled pitfall ("Lesson L-… (recorded by …"). An id the refusal only quotes (`dev lesson release L-…`) is not one.
_SHOWN_LESSON = re.compile(r"\bfrom lesson (L-[0-9A-Za-z]{6,40}):|\bLesson (L-[0-9A-Za-z]{6,40}) \(recorded by ")


def _markers(text: str) -> list:
    """The (fingerprint, code) of each devkit-bug marker line in a refusal's text."""
    from . import bugs
    return [m.groups() for m in bugs.MARKER_RE.finditer(text)] if "devkit-bug:" in text else []


# What `dev lesson add` prints when it recorded a lesson and `dev lesson recur` when it counted one (cli.cmd_lesson):
# the lesson's id after a check mark. A refused add or a recur of no lesson prints ✗ and its problems instead.
_LESSON_DONE = re.compile(r"(?m)^[ \t]*✓ L-[0-9A-Za-z]{6,40} (?:recorded in |happened \d+×)")  # one line: one pass
_ANSI = re.compile(r"\x1b\[[0-9;]*m")


def _lessons_done(path) -> list:
    """The shell commands of a member's transcript whose output shows a lesson recorded or counted (_LESSON_DONE), in
    order. Neither the exit code nor the command alone tells: `dev lesson add … | tail` exits 0 when it is refused."""
    shells, out = {}, []
    for what, call, text in _calls(path):
        if what == "call":
            shells[call] = text
        elif call in shells and _LESSON_DONE.search(_ANSI.sub("", text)):
            out.append(shells[call])
    return out


def _answered(invocations, refusals, done=()) -> bool:
    """The lane answered its refusals: a lesson recorded or counted (`done`: the invocations of the commands whose
    output shows it, _lessons_done), or a vote on a bug that a refusal's marker names (what the refusal itself asks
    for)."""
    if _ran("dev lesson add", done) or _ran("dev lesson recur", done):
        return True
    reports = [w[3:] for w in invocations if w[:3] == ["dev", "bug", "report"]]
    named = {fp for text in refusals for fp, _ in _markers(text)}
    return any(a in named for args in reports for a in args)


def _owed(refusals, session: str, top: str) -> list:
    """The refusals that still owe a lesson: those the registry served no workaround for in this session (the session
    ledger's `served` rows, matched by the marker's fingerprint and one-time code, so text alone proves nothing) and
    that no open lesson covers (the refusal shows it, as a lesson rule's refusal or the call's recalled pitfalls do,
    or shows its error signature: the project's lessons and the global ones, or the global ones alone outside a
    checkout). A lookup that fails covers nothing: the refusal counts, as it did before."""
    try:
        from . import bugs
        served = {(r.get("served"), r.get("code")) for r in bugs.ledger(session) if r.get("served")} if session \
            else set()
    except Exception:
        served = set()
    open_ids = None
    project, inits = "global", []
    out = []
    for text in refusals:
        if any(m in served for m in _markers(text)):
            continue
        try:
            from . import lessons
            if open_ids is None:
                open_ids = {x["meta"]["id"] for x in lessons.all_lessons()
                            if x["meta"].get("status") == "open" and not x["meta"].get("superseded_by")}
                if top:
                    from . import delivery
                    project = delivery.scope_for(top) or "global"
                from . import notes
                inits = notes.initiatives_of(project) if project != "global" else []
            shown = {i for pair in _SHOWN_LESSON.findall(text) for i in pair if i}
            if open_ids & shown or lessons.for_output(project, text, limit=1, initiatives=inits):
                continue
        except Exception:
            pass
        out.append(text)
    return out


# --------------------------------------------------------------------------- the gates

def _member(member, roster):
    if isinstance(member, dict):
        return member
    from . import crew
    try:
        return crew.member(member, roster) or crew._for_label(member, roster)
    except Exception:
        return None


def _finding(rule, item, evidence, fix) -> dict:
    return {"rule": rule, "item": item, "evidence": evidence, "fix": fix}


def _rel(path, top) -> str:
    try:
        return os.path.relpath(os.path.realpath(path), top) if top and core.is_under(path, top) else core.tilde(path)
    except ValueError:
        return str(path)


def gated_skills(member, roster=None) -> list:
    """The skills the skills gate checks from a member's procedure, for its brief and for the gate itself:
    [{"skill", "phase", "always"}], one per phase and skill, in procedure order. `always`: the phase's proof is owed
    whatever files the member changes (a proof about files, FILE_PROOFS, is owed only for changes of its kind), so
    every stop owes the skill; otherwise only a stop after work in that phase does (one of its devkit commands ran,
    or its proof became owed). The skill rules add the skills of the files the member changes
    (`skillguard.rules_for_files`)."""
    m = _member(member, roster) or {}
    out = []
    for x in m.get("procedure") or []:
        if not isinstance(x, dict):
            continue
        proof = " ".join(str(x.get("proof") or "").split())
        for s in x.get("skills") or []:
            out.append({"skill": s, "phase": x.get("phase"), "always": bool(proof) and proof not in FILE_PROOFS})
    return out


def _skill_findings(m, invocations, loaded, changed, top, kinds=(), agent: str = "claude", run=None) -> list:
    """`changed`: the paths the skill rules match; `kinds`: the changed paths as the phases see them (repository
    paths), which decide the phases the member worked in. `agent`: the member's agent, whose skills it can load.
    `run`: the session's run, whose size decides whether the test-first phases apply (red_owed)."""
    need = {}  # short name -> (name as written, [why])
    phases = {}
    for x in (m or {}).get("procedure") or []:
        if isinstance(x, dict):
            phases.setdefault(x.get("phase"), x)
    for g in gated_skills(m or {}):
        phase = phases.get(g["phase"]) or {}
        if g["always"] or red_owed(phase, kinds, run) and _phase_applied(phase, invocations, kinds, top):
            need.setdefault(skillguard.short(g["skill"]), (g["skill"], []))[1].append(
                f"the {g['phase']} phase of your procedure")
    for rule, matched in skillguard.rules_for_files(skillguard.delivered(changed)):
        names = ", ".join(_rel(f, top) for f in matched[:3]) + (" …" if len(matched) > 3 else "")
        for s in skillguard.required(rule, agent):
            need.setdefault(s, (s, []))[1].append(f"your change to {names} ({rule.get('why') or rule.get('id')})")
    have = skillguard.installed(agent)
    out = []
    for key, (name, why) in need.items():
        if key in loaded or key not in have:  # loaded, or not on this Mac: nothing the member can do
            continue
        path = skillguard.skill_path(name, agent)
        if agent == "claude":
            fix = f'the Skill tool with skill "{name}"' + (f", or Read {core.tilde(path)}" if path else "")
        else:
            fix = f"read {core.tilde(path)}" if path else f"read the SKILL.md of {name} (listed among your skills)"
        out.append(_finding("skills", name, "never loaded, but " + " and ".join(why) + " need it", fix))
    return out


def _stub_findings(top, files, written=None) -> list:
    from . import stubs
    found = stubs.scan_changes(top, [os.path.relpath(f, top) for f in files])
    if written is not None:
        found = [f for f in found if _mine(written, top, f["file"], f.get("text") or "")]
    if not found:
        return []
    where = sorted({f["file"] for f in found})
    lines = "; ".join(f"{f['file']}:{f['line']} {f['rule']}: {f['text'].strip()[:80]}" for f in found[:5])
    more = f" (and {len(found) - 5} more)" if len(found) > 5 else ""
    return [_finding("stubs", ", ".join(where), lines + more,
                     'build it for real; if deferring it is the plan, run `dev task add "<the deferred work>" --why '
                     '"<why>"` and name the task on the line; then check with `dev stubs ' + " ".join(where) + "`")]


def _line(top, rel, n) -> str:
    try:
        return (Path(rel if os.path.isabs(rel) else os.path.join(top, rel)).read_text(errors="ignore")
                .splitlines() or [""])[max(0, int(n or 1) - 1)]
    except (OSError, IndexError, ValueError):
        return ""


def _test_findings(top, files, written=None) -> list:
    from . import testaudit
    tests = [f for f in files if testaudit.is_test_file(os.path.relpath(f, top))]
    high = [f for f in testaudit.audit(tests, top=top) if f.get("severity") == "high"] if tests else []
    if written is not None:
        high = [f for f in high if _mine(written, top, os.path.relpath(f["file"], top) if os.path.isabs(f["file"])
                                         else f["file"], f.get("test") or "", _line(top, f["file"], f.get("line")))]
    if not high:
        return []
    where = sorted({_rel(f["file"], top) if os.path.isabs(f["file"]) else f["file"] for f in high})
    lines = "; ".join(f"{f['file']}:{f['line']} {f.get('test') or ''} {f['rule']}".replace("  ", " ")
                      for f in high[:5])
    more = f" (and {len(high) - 5} more)" if len(high) > 5 else ""
    return [_finding("tests", ", ".join(where), lines + more,
                     "make each test able to fail for a real bug, or delete it; then check with `dev test audit "
                     + " ".join(where) + "`")]


def _dead_findings(top, files, written=None) -> list:
    """The dead code this member wrote. Another gate still judges the member when this one breaks or runs out of time."""
    from . import dead
    notes = []
    found = _or_none(lambda: dead.added_by(top, files, notes=notes)) or []
    if notes:  # the member is not held back for it, and nobody reads it as clean: dev audit --action dead.gate
        from . import audit
        audit.record("dead.gate", top, "dead code " + "; ".join(notes), "recorded")
    if written is not None:
        found = [f for f in found if _mine(written, top, f["file"], _line(top, f["file"], f["line"]))]
    if not found:
        return []
    where = sorted({f["file"] for f in found})
    lines = "; ".join(f"{dead.said(f)} ({f['id']}): {f['why']}" for f in found[:5])
    more = f" (and {len(found) - 5} more)" if len(found) > 5 else ""
    return [_finding("dead", ", ".join(where), lines + more,
                     'use it, or delete it once you know that nothing outside the repository uses it; if it must stay, for example because another member\'s step will call it, run '
                     '`dev dead --accept "<id>: <why>"`; then check with `dev dead ' + " ".join(where) + "`")]


def crew_gates(member, transcript_path, cwd, roster=None, agent: str = "", session: str = "",
               lane: str = "", by_lead: bool = False, accepted=None, successful: bool = False) -> list:
    """What a crew member still owes, from its own transcript: [{rule, item, evidence, fix}], in the order of
    RULES. `member` is a roster entry or a name (`Kid`, `DevEx engineer (Kid)`, `devkit:kid`); an unknown name
    still gets the gates that need no procedure. `agent`: the member's agent ("claude" or "codex"; default: the one
    that wrote the transcript), whose transcript format and installed skills the gates read. `session`, `lane`: the
    session and the member's agent id, whose edit record tells which files other callers edited meanwhile.
    `by_lead`: the main session launched the member, so a waiver in its brief counts (`_ci_instead`). `accepted`: a
    list that gets {proof, how} for each proof met another way, for the audit trail."""
    m = _member(member, roster)
    read_only = (m or {}).get("tools") == "read"
    agent = agent or agent_of(transcript_path)
    commands, refusals = _activity(transcript_path, agent)
    inv = _invocations(commands, agent)
    # another module's reader that raises on a record it does not expect turns off only the gate it feeds
    receipts = _or_none(lambda: skillguard.executions(agent, transcript_path, cwd))
    if receipts:
        from . import proofrun
        own = _or_none(lambda: proofrun.results(session, lane)) or {}
        if any(proofrun.NAMED.search(str(c)) for c in commands):
            own = {}  # a call of this lane names the file the records are in: none of them counts
        for r in receipts:
            r["own"] = own.get(str(r.get("id") or ""))
    scanned = _or_none(lambda: skillguard.scan(agent, transcript_path))
    loaded, edited = (scanned[0], list(scanned[1])) if scanned else (None, [])
    native_written = _codex_written(transcript_path, cwd) if agent == "codex" else {}
    edited += list(native_written)
    paths = [str(Path(f) if os.path.isabs(f) else Path(cwd or ".") / f) for f in dict.fromkeys(edited) if f]
    repo = _member_checkout(cwd, agent, session)
    recorded = _lane_steps(agent, session, lane, successful)
    top = core.gitout(cwd, "rev-parse", "--show-toplevel") if cwd and os.path.isdir(cwd) else ""
    if not top and repo and os.path.isdir(repo):
        # the stop's folder is outside every repository (a session started in ~): the member's changes, the stubs
        # and tests it left, and what its shell wrote are in its repository
        top = core.gitout(repo, "rev-parse", "--show-toplevel")
    # real paths: git names the top as /private/var/… where the member wrote /var/… (macOS temp folders)
    in_repo = [os.path.realpath(f) for f in paths if top and os.path.isfile(f) and core.is_under(f, top)]
    shell = _shell_written(top, transcript_path, commands, set(in_repo), session, lane) if top and not read_only \
        else {}
    touched = list(shell)  # what its shell wrote: the phases count it
    kinds = [_rel(f, top) for f in dict.fromkeys(in_repo + touched)] + [f for f in paths if f not in in_repo
                                                                         and not (top and core.is_under(f, top))]
    found = []
    run = _or_none(lambda: _run_of(agent, session)) if session else None
    if not read_only and receipts is not None:
        for x in (m or {}).get("procedure") or []:
            proof = x.get("proof") if isinstance(x, dict) else None
            proof_kinds = kinds
            if agent == "codex" and " ".join(str(proof or "").split()) == "dev test prove":
                # A diagnostic probe outside every repository has no delivered change to mutate. Keep actual
                # repository writes (including a repository nested in scratch), and keep phase skills unchanged.
                delivered = skillguard.delivered([os.path.realpath(f) for f in paths + touched])
                proof_kinds = [_rel(f, top) for f in delivered]
            why = []
            if proof and not red_owed(x, proof_kinds, run):
                continue
            if " ".join(str(proof or "").split()) == "dev test red" and _planted(receipts, cwd, agent, repo, kinds):
                continue  # tests that pin what the code does already are never red: planted faults prove them
            tests = [f for f in kinds if not os.path.isabs(f) and not f.startswith("~") and _is_test(f)
                     and os.path.isfile(os.path.join(top, f))] if top else []
            if proof and _proof_owed(x, proof_kinds, inv, top) and not _proof_met(proof, receipts, cwd, agent, successful,
                                                                                  why, repo, tests):
                ci = " ".join(str(proof).split()) == CI_PROOF
                how = _ci_instead(transcript_path, top, by_lead, sent_waiver(agent, session, lane),
                                  _or_none(lambda: launch_waiver(agent, session, lane)) or "") if ci else \
                    _step_recorded(proof, receipts, cwd, agent, repo, recorded)
                if how:
                    if accepted is not None:
                        accepted.append({"proof": proof, "how": how})
                    continue
                evidence, fix = why[0] if why else (
                    f"`{proof}` has no eligible completed execution in this tree (denied, pending, quoted, "
                    "unsupported executable/context/project, or unsuccessful verification)",
                    f"run `{proof}{PROOF_ARGS.get(proof, '')}`")
                found.append(_finding("proofs", proof, evidence, CI_FIX if ci else fix))
            elif proof and accepted is not None and _proof_owed(x, proof_kinds, inv, top):
                how = _by_record(proof, receipts, cwd, agent, repo)
                if how:
                    accepted.append({"proof": proof, "how": how, "record": True})
    # a member that never edits (tools review or read) wrote nothing through its shell: a file its commands name that
    # changed during its lane is another lane's, and owes it no skill
    edits = (m or {}).get("tools") not in ("review", "read")
    if loaded is not None:
        found += _skill_findings(m, inv, loaded, paths + (touched if edits else []), top, kinds, agent, run)
    if in_repo or shell:
        written = {**(native_written if agent == "codex" else _written(transcript_path)), **shell}
        changed = in_repo + sorted(shell)
        found += _stub_findings(top, changed, written)
        found += _test_findings(top, changed, written)
        found += _dead_findings(top, changed, written)
    owed = _owed(refusals, session, top) if not read_only and len(refusals) >= 2 and \
        not _answered(inv, refusals, _invocations(_lessons_done(transcript_path), agent)) else []
    if len(owed) >= 2:
        first = (re.sub(r"^[:\s]+", "", DENIAL_RE.sub("", owed[0], 1)).splitlines() or [""])[0][:120]
        found.append(_finding("lessons", "dev lesson add",
                              f"{len(owed)} hook refusals and no dev lesson add or dev lesson recur; the first: "
                              f"\"{first}\"",
                              'run `dev lesson add "<the rule to follow>" --happened "<what you ran and what the '
                              'hook said>" --cause "<why it happened>" --prevent "<the rule for next time>" '
                              '--command "<the refused command words>" --error "<text of the refusal>"` (an anchor '
                              'says where it applies: a lesson with none is refused), or '
                              '`dev lesson recur <id> --evidence "<what happened>"` for a known pitfall'))
    for t in background_work(transcript_path):
        found.append(dict(_finding("background", t["command"], "you started it, and nothing in your transcript shows "
                                   "that it ended (no task notification, TaskStop or exit)",
                                   f"do not end your turn to wait (that ends your report): keep working until it ends, or re-run "
                                   f"it in the foreground with a longer timeout; or stop it with TaskStop `{t['id']}`; then "
                                   f"report again"), task=t["id"]))
    return found


def _or_none(read):
    """What `read()` returns, or None when it raised: the gate it feeds cannot judge the member and lets it through,
    while the other gates still judge it (check fails open only as a whole when the gates themselves break)."""
    try:
        return read()
    except Exception:
        return None


def send_back_reason(findings, who) -> str:
    """One message for the hook's `decision: block`, naming each missing item and the command that fixes it."""
    if not findings:
        return ""
    lines = [f"devkit · {who}, the crew gates found {len(findings)} thing{'s' if len(findings) != 1 else ''} "
             f"missing before you stop:"]
    for i, f in enumerate(findings, 1):
        task = f" (task `{f['task']}`)" if f.get("task") else ""
        lines.append(f"{i}. {LABELS.get(f['rule'], f['rule'])} `{f['item']}`{task}: {f['evidence']}. "
                     f"Fix: {f['fix']}.")
    lines.append("Fix each one, then end with the same report, status block first. devkit sends you back only once.")
    return "\n".join(lines)


def _keep_for_lead(sess: dict, key: str, who: str, tasks: list):
    """The lane closes while this member's background work runs: keep it for the tech lead's next context, once
    (`hooks.crew_background_notice`). `key` is the agent id devkit records for the lane, which TaskStop takes.
    `who` is the name devkit's launch records give the agent; without one nothing is kept (the audit has it)."""
    if not who:
        return
    sess.setdefault("crew_background", {})[key] = {"who": who, "tasks": [{"id": t["id"], "command": t["command"]}
                                                                         for t in tasks]}


def _unpass(sess: dict, key: str):
    """This member's pass token and let-through findings go (and each record's key with its last entry), before its
    stop is judged: what an earlier stop left never counts for this one."""
    for field in (PASSED, HEARD, RECORDS, FINDINGS):
        entries = sess.get(field)
        if isinstance(entries, dict):
            entries.pop(key, None)
            if not entries:
                sess.pop(field, None)
        elif entries is not None:
            sess.pop(field, None)  # not a record of entries: none of it counts


def let_through(sess: dict, key: str) -> list:
    """The findings of the last stop of `key` (its agent id) that the gates let through with something missing (sent
    back once in that lane life already, or only recorded), for the tech lead: [{rule, item, evidence, fix}], or []
    when that stop passed, was sent back, or was not judged. The SubagentStop hook reads them once gates.check
    returns and passes them on to the lane's end, which names them to the tech lead."""
    entries = sess.get(FINDINGS) if isinstance(sess, dict) else None
    rec = entries.get(key) if isinstance(entries, dict) else None
    found = rec.get("findings") if isinstance(rec, dict) else None
    return [dict(f) for f in found if isinstance(f, dict)] if isinstance(found, list) else []


def _gives_check_mark(data: dict, agent: str) -> bool:
    """Does the stopping member's lane hold a ✓ it gave with `--approves` (progress._approve_later)?"""
    try:
        from . import approvals, progress
        _, lane = progress.lane_of(agent or agent_of(data.get("agent_transcript_path") or ""),
                                   data.get("session_id") or "-", data.get("agent_id") or "")
        return any(approvals.glyph(v.get("check")) == "✓" for v in (lane or {}).get("verdicts") or [])
    except Exception:
        return True  # unknown: judged as one that does, so its ✓ still needs the proofs


def _life(data: dict, agent: str = ""):
    """When the stopping member's lane began its current life: its last resume, else its start. None when devkit
    keeps no lane for it (a launch without a run, a helper): all its stops in the session are then one life."""
    aid = data.get("agent_id") or ""
    if not aid:
        return None
    try:
        from . import progress
        host = agent or agent_of(data.get("agent_transcript_path") or "")
        _, lane = progress.lane_of(host, data.get("session_id") or "-", aid)
    except Exception:
        return None
    return (lane.get("resumed_at") or lane.get("started") or None) if isinstance(lane, dict) else None


def _sent_back(sess: dict, key: str, life) -> bool:
    """This lane life of `key` was sent back already. A send-back recorded before lives were kept (the member's name
    alone) counts for every life, so a session record written by an older devkit never sends a member back twice."""
    rec = (sess.get(GATED) or {}).get(key)
    if rec is None:
        return False
    return rec.get("life") == life if isinstance(rec, dict) else True


def _detail(who: str, findings) -> str:
    """A finding set as the audit trail keeps it: `<who>: <rule>: <item> (task <id>); …`."""
    return f"{who}: " + "; ".join(f"{f['rule']}: {f['item']}" + (f" (task {f['task']})" if f.get("task") else "")
                                  for f in findings)


def check(name, data: dict, sess: dict, pid: str = "", roster=None, lead_name: str = "", agent: str = "",
          judge=None):
    """The SubagentStop entry point. -> the hook's {"decision": "block", "reason": …} the first time a member stops
    with something missing in its lane's current life, else None. Every stop is judged by the current rules: a
    send-back is keyed by the lane's life (its start, or its last resume: `_life`) in `sess[GATED]`, so a member is
    sent back once per life, and its next stop of that life is judged again and let through with what it still
    misses. Each finding set is audited as `crew.gate` ("blocked"; "recorded" when `crew.gates.enforce` is false;
    "let through" after a send-back), and a stop that goes through with findings keeps them for the tech lead
    (`let_through`). A member let through with background work still running is also kept for the tech lead as
    `lead_name` (`_keep_for_lead`): the name devkit's launch records give it (`hooks._lead_name`), never `name`,
    which may come from a description a member wrote for its helper. Without one, nothing is kept. `lead_name` also
    says whether the tech lead wrote the brief (`_by_lead`), and a proof met another way is audited as `crew.gate`
    with outcome "ok" and how it was met. `judge`: what finds the findings, with crew_gates' arguments (default
    crew_gates; a model-based test gives an oracle). Fails open: the member is never held back by a gate that
    cannot judge. Approvals fail closed: only a clean pass (no findings) writes the member's pass token when the
    current report explicitly says Check ✓, `sess[PASSED][agent id]` = the time it passed, in the session record the
    hook writes once this returns, whether or not an earlier stop of the lane was sent back. A stop with findings, a
    missing transcript or agent id, or a crash write none and drop the token an earlier stop left, so that member's
    review steps and --approves verdicts approve nothing at its lane's end (progress._passed_now), and neither does
    a stop that never reaches this check or whose record write is dropped. A clean stop whose Check is not ✓ is
    recorded as heard (HEARD): its member's requests for changes count, and a ✓ it gave one step counts only when its
    proofs would also hold for a positive report."""
    try:
        key = data.get("agent_id") or str(name or "")
        _unpass(sess, key)
        transcript = data.get("agent_transcript_path")
        if not transcript:
            return None
        from . import approvals, audit, canary, crew
        m = _member(name, roster)
        accepted = []
        report = canary.final_message(data, "agent_transcript_path")
        status = canary.parse_status(report)
        positive = approvals.glyph((status or {}).get("check")) == "✓"

        def judged(successful, met):
            return (judge or crew_gates)(m or name, transcript, data.get("cwd") or "", roster, agent,
                                         session=data.get("session_id") or "", lane=data.get("agent_id") or "",
                                         by_lead=_by_lead(lead_name), accepted=met, successful=successful)
        findings = judged(positive, accepted)
        who = crew.who(m) if m else str(name or "Agent")
        if accepted:  # a proof met another way is a choice someone can review: `dev audit --action crew.gate`
            audit.record("crew.gate", pid or "", f"{who}: " + "; ".join(
                f"proofs: {a['proof']} met instead by {a['how']}" for a in accepted), "ok", member=who,
                         rules=["proofs"])
        records = [a["proof"] for a in accepted if a.get("record")]
        if records:  # the lane's end puts them on its steps, for whoever reviews that work (progress._keep_records)
            sess.setdefault(RECORDS, {})[key] = sorted(set(records))
        if not findings:
            if data.get("agent_id") and positive:
                sess.setdefault(PASSED, {})[key] = time.time()
            elif data.get("agent_id"):
                short = judged(True, []) if _gives_check_mark(data, agent) else []
                sess.setdefault(HEARD, {})[key] = {"ts": time.time(), "approves": not short,
                                                   "missing": ", ".join(f["item"] for f in short)}
            return None
        life, rules = _life(data, agent), sorted({f["rule"] for f in findings})
        again = _sent_back(sess, key, life)
        enforce = enforced() and not again
        if again:  # sent back once in this life: let through with what it still misses, never silently
            audit.record("crew.gate", pid or "", _detail(who, findings) + "; sent back once already", "let through",
                         member=who, rules=rules)
        else:
            sess.setdefault(GATED, {})[key] = {"who": who, "life": life}
            audit.record("crew.gate", pid or "", _detail(who, findings), "blocked" if enforce else "recorded",
                         member=who, rules=rules)
        if enforce:
            return {"decision": "block", "reason": send_back_reason(findings, who)}
        sess.setdefault(FINDINGS, {})[key] = {"who": who, "life": life, "findings": findings}
        running = [{"id": f["task"], "command": f["item"]} for f in findings if f["rule"] == "background"]
        if running:
            _keep_for_lead(sess, key, lead_name, running)
        return None
    except Exception:
        return None
