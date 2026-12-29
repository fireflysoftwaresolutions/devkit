# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""Work items, locks, history and presence — the multi-user, multi-machine layer of the handoff repo.

Layout (all inside the handoff repository, shared by every developer and machine):

  items/<scope>/<ID>.md          one file per task / feature / bug / spike — no merge conflicts between items
                                 scope = project id (owner/repo) or initiatives/<slug>
  sessions/<scope>/<YYYY-MM>.md  append-only session log (git merge=union)
  presence/<user>@<host>.json    who is working on what, written only by that machine
  plans/<scope>/<slug>.md        versioned plans and specs (frontmatter version + Changelog)

Every change records the actor (GitHub user @ machine, agent, session), a version bump and — for
changes of scope — the reason, both in the item's Changelog and in a git commit of its own.
"""
from __future__ import annotations

import calendar
import contextlib
import hashlib
import json
import os
import re
import shutil
import time
import unicodedata
from collections import Counter
from pathlib import Path

from . import core, identity
from .core import HANDOFF

ITEMS = HANDOFF / "items"
SESSIONS = HANDOFF / "sessions"
PRESENCE = HANDOFF / "presence"
PLANS = HANDOFF / "plans"
TYPES = ("task", "feature", "bug", "spike")
STATUSES = ("todo", "doing", "blocked", "done", "cancelled")
PRIORITIES = ("high", "normal", "low")
NEEDS_WHY = {"edit", "cancel", "priority", "move", "reopen", "scope", "block", "link"}
OPEN_ONLY = {"move", "block", "cancel"}  # what changes an open item's place or state; a closed one is reopened first
# git runs its automatic maintenance (gc --auto, maintenance run --auto) after a commit, a fetch, a merge and a rebase;
# devkit's git commands on the handoff repository turn it off, so the scheduled sync alone packs it
NO_AUTO_GC = ("-c", "gc.auto=0", "-c", "maintenance.auto=false")
FIELDS = ("id", "type", "title", "scope", "status", "bucket", "priority", "assignee", "claimed_by", "claimed_at",
          "lock_expires", "due", "links", "version", "created", "created_by", "updated", "updated_by")
LIST_FIELDS = ("links",)  # written as `[a, b]`; every other value is text, even one in brackets (a title like "[API] …")


# --------------------------------------------------------------------------- identity

def actor(agent: str = None, session: str = None, user: str = None) -> dict:
    """Who acts: the GitHub user, this Mac (`host`: its machine id, the same whatever the hostname), the agent and its
    session. No hostname: what reads the actor (locks, presence, records) lands in the shared handoff, and a hostname
    often names the person. Every hostname devkit runs under is recorded as one this Mac carried (identity.machine),
    so records that name the Mac by a former hostname stay its own (mine)."""
    user = user or core.github_user() or os.environ.get("USER", "unknown")
    m = identity.machine()
    host = m.id
    agent = agent or os.environ.get("DEVKIT_AGENT") or ("claude" if os.environ.get("CLAUDECODE") else
                                                        "codex" if os.environ.get("CODEX_SANDBOX") or
                                                        os.environ.get("CODEX_THREAD_ID") else "human")
    sid = session or os.environ.get("DEVKIT_SESSION", "")
    sid = sid.split(":", 1)[1] if ":" in sid else sid  # DEVKIT_SESSION is "<agent>:<session id>"
    return {"user": user, "host": host, "agent": agent, "session": sid[:12]}


def mine(who: str, a: dict = None, at: float = None) -> bool:
    """Is `who` this actor? `who` is a `user@machine` text or a lock holder (`user@machine (agent:session)`), and
    `at` the time it was written (seconds; now when None). Yes for the same user on the same machine: the actor's
    own `host`, this Mac's machine id, or a hostname this Mac carried at `at` (records from before the machine id,
    identity.was_this_mac). An actor of another machine (or a test's) matches exactly. Another person, another
    machine id, or a hostname this Mac did not carry at that time is never this actor."""
    a = a or actor()
    user, _, host = str(who or "").split(" ")[0].partition("@")
    if not host or user != a.get("user"):
        return False
    if host == a.get("host"):
        return True
    m = identity.machine()
    if a.get("host") not in (m.id, m.label):
        return False
    return host == m.id or identity.was_this_mac(host, at, m)


def display(who: str, team: list = None) -> str:
    """`who` as a person reads it: as it is written, `user@<machine id>` (or a lock holder `user@<id> (agent:session)`),
    never `user@<hostname>`. What devkit shows lands in the handoff note, in screenshots and in logs shared with the
    team, and a hostname often names the person, so no reader turns the id into a hostname: presence no longer
    publishes one (write_presence), and this Mac's own is not shown either. A record from before the machine id
    names its host already and stays as it is. `team` is accepted for the callers that pass the team they read."""
    return str(who or "")


def actor_str(a: dict) -> str:
    return f"{a['user']}@{a['host']} ({a['agent']}{':' + a['session'] if a.get('session') else ''})"


def now_iso(ts=None) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts or time.time()))


def parse_iso(s: str) -> float:
    """A `now_iso` text (UTC) -> seconds since the epoch, the same on any Mac in any season; 0.0 when unreadable."""
    try:
        return float(calendar.timegm(time.strptime(s, "%Y-%m-%dT%H:%M:%SZ")))
    except (TypeError, ValueError):
        return 0.0


EPOCH = 1767225600  # 2026-01-01T00:00:00Z
_B36 = "0123456789abcdefghijklmnopqrstuvwxyz"
# An id's time part is 6 base36 characters: TIME_BASE plus the seconds since EPOCH. Ids used to write the seconds
# alone, 5 characters starting with 0 to h until 2026-12-16, which would grow to 6 on 2027-12-01 and sort before
# the older ones. TIME_BASE ("i00000") puts every 6-character id after every 5-character one, and keeps the width
# until 2060. Old ids stay as they are: every reader matches an id body of any length.
TIME_BASE = 18 * 36 ** 5


def _b36(n: int) -> str:
    out = ""
    while True:
        n, r = divmod(n, 36)
        out = _B36[r] + out
        if not n:
            return out


def new_id(kind: str = "task", scope: str = None) -> str:
    """T-<TIME_BASE + seconds since 2026, 6 base36><6 random base36>: sortable, short, collision-free across
    machines."""
    import secrets
    p = {"task": "T", "feature": "F", "bug": "B", "spike": "S"}.get(kind, "T")
    while True:
        iid = f"{p}-{_b36(TIME_BASE + max(0, int(time.time()) - EPOCH))}" \
              f"{''.join(secrets.choice(_B36) for _ in range(6))}"
        if not scope or not item_path(scope, iid).exists():
            return iid


# --------------------------------------------------------------------------- item files

def scope_dir(scope: str) -> Path:
    return ITEMS / scope


def item_path(scope: str, iid: str) -> Path:
    return scope_dir(scope) / f"{iid}.md"


# --------------------------------------------------------------------------- record files (items, plans)
# A record is frontmatter, a body, and the record's own changelog: a `## Changelog` heading at the end with one
# `- ` line per entry. Bodies are free Markdown, so the same heading can appear in them (a code example, a section
# about a product's changelog): only the last one outside fenced code, followed by nothing but entries, is the
# record's. The frontmatter keeps the lines devkit does not know (another tool's keys, a person's notes) after its
# own fields. A write never drops text of the record on disk that it does not edit (`write_record`).

CHANGELOG = "## Changelog"
_FENCE = re.compile(r"^[ \t]*(`{3,}|~{3,})(.*)$")
_HEADING = re.compile(r"^ {0,3}#{1,6}(\s|$)")
_KEY = re.compile(r"^([A-Za-z_][\w.-]*)[ \t]*:(.*)$")


class RecordLossError(core.Refusal, ValueError):
    """A write would drop text of the record on disk that it does not edit. `path`: the file; `lost`: those lines.

    Two causes look the same here: the file changed after the caller read it (running the command again reads it
    anew), or devkit misread the record, a defect. A refusal files no crash report, so the fix names `dev bug report`
    for the second; its title holds no file name or line, which can be private."""

    def __init__(self, path, lost):
        self.path, self.lost = Path(path), list(lost)
        super().__init__(
            f"refused to write {path}: it would drop {len(self.lost)} line(s) of the record that this change does not "
            f"edit, first “{self.lost[0][:100]}”. Nothing was written. If the file changed after devkit read it, run "
            f"the command again; otherwise devkit misread the record: leave the file as it is.",
            fix="run the command again; if it refuses the same way, leave the file as it is and run dev bug report "
                "--title \"a write of a work item or plan would drop lines it does not edit\"")


def split_frontmatter(text: str):
    """-> (frontmatter text, the rest). Frontmatter runs from a first line `---` to the next `---` line. A byte order
    mark and Windows line ends, which an editor may add to a record, are read past."""
    text = text[1:] if text.startswith("\ufeff") else text
    text = text.replace("\r\n", "\n") if "\r\n" in text else text
    if text.startswith("---\n"):
        end = text.find("\n---\n", 3)
        if end != -1:
            return text[4:end], text[end + 5:]
    return "", text


def _key(line: str):
    m = _KEY.match(line)
    return m.group(1) if m else None


def read_frontmatter(front: str, fields=FIELDS, lists=LIST_FIELDS):
    """-> (meta, extra). `meta`: the value of each `key: value` line, as a list for the `lists` fields written as
    `[a, b]`; `extra`: every line that is not one of devkit's `fields`, as it is, for the render to put back."""
    meta, extra = {}, []
    for ln in front.splitlines():
        m = _KEY.match(ln)
        if m:
            k, v = m.group(1), m.group(2).strip()
            meta[k] = [x.strip() for x in v[1:-1].split(",") if x.strip()] \
                if k in lists and v.startswith("[") and v.endswith("]") else v
        if not m or m.group(1) not in fields:
            extra.append(ln)
    return meta, extra


def _closes(line: str, mark: str) -> bool:
    m = _FENCE.match(line)
    return bool(m) and m.group(1)[0] == mark[0] and len(m.group(1)) >= len(mark) and not m.group(2).strip()


def _fenced(lines: list) -> set:
    """Indexes of the lines in fenced code blocks (``` or ~~~, fence lines included). A fence closes on a line of the
    same character, at least as long, with nothing after it; a fence that never closes hides nothing."""
    inside, i = set(), 0
    while i < len(lines):
        m = _FENCE.match(lines[i])
        if m and not (m.group(1)[0] == "`" and "`" in m.group(2)):
            end = next((j for j in range(i + 1, len(lines)) if _closes(lines[j], m.group(1))), None)
            if end is not None:
                inside.update(range(i, end + 1))
                i = end + 1
                continue
        i += 1
    return inside


def split_changelog(body: str):
    """-> (the body without the record's changelog, its entries). The record's changelog is the last `## Changelog`
    heading outside fenced code, when only entries follow it: `- ` lines, each with the lines under it that are not
    headings. A line indented two spaces continues its entry whatever it holds (render writes an entry's later lines
    so, as a Markdown list item's, so a reason with a `- ` or `## ` line stays one entry). Otherwise the record has no
    changelog yet and the whole body is text."""
    lines = body.split("\n")
    fenced = _fenced(lines)
    head = next((i for i in range(len(lines) - 1, -1, -1) if lines[i].rstrip() == CHANGELOG and i not in fenced), None)
    if head is None:
        return body, []
    entries = []
    for ln in lines[head + 1:]:
        if entries and ln.startswith("  "):  # a blank line of a reason is kept: render writes it as two spaces
            entries[-1] += "\n" + ln[2:].rstrip()
        elif ln.startswith("- "):
            entries.append(ln[2:].strip())
        elif entries and ln.strip() and not _HEADING.match(ln):
            entries[-1] += "\n" + ln.rstrip()
        elif ln.strip():
            return body, []
    return "\n".join(lines[:head]), entries


def _missing(old, new) -> list:
    """The non-blank lines of `old` that `new` does not have, spacing aside; each line of `new` counts once."""
    have = Counter(" ".join(ln.split()) for ln in new if ln.strip())
    lost = []
    for ln in old:
        n = " ".join(ln.split())
        if not n:
            continue
        if have[n] > 0:
            have[n] -= 1
        else:
            lost.append(n)
    return lost


def lost_lines(before: str, after: str, edited=()) -> list:
    """The lines of `before` that `after` no longer has, apart from the `edited` lines (the old text a change
    replaces). Spacing and line order are not compared. When `before` is a devkit record (its frontmatter has `id:`),
    its body is compared with the new body, and in its frontmatter the values are the record's to change: a `key:` line
    counts as kept while the new frontmatter has that key, and any other line must stay in the frontmatter. Any other
    file is compared whole, so another tool's frontmatter, or a first `---` rule and what follows it, cannot be lost."""
    fb, bb = split_frontmatter(before)
    if "id" not in {_key(ln) for ln in fb.splitlines()}:
        return _missing(before.splitlines(), after.splitlines() + list(edited))
    fa, ba = split_frontmatter(after)
    keys = {_key(ln) for ln in fa.splitlines()} - {None}
    return _missing([ln for ln in fb.splitlines() if _key(ln) not in keys], fa.splitlines()) + \
        _missing(bb.splitlines(), ba.splitlines() + list(edited))


def _replace(path: Path, text: str) -> None:
    """Write `text` to a new file in the same folder, then swap it in (core.replace_text): a reader sees the old
    record or the new one, never part of one."""
    core.replace_text(path, text)


RECORD_WAIT = 30  # seconds a write waits for another process's write of the same file on this Mac


class RecordBusyError(core.Busy, RecordLossError):
    """Another devkit process held the record's lock for RECORD_WAIT seconds: nothing was written. Exit 75: running the
    command again can work."""

    def __init__(self, path, wait):
        self.path, self.lost = Path(path), []
        ValueError.__init__(self, f"refused to write {path}: another devkit process on this Mac kept it locked for "
                                  f"{wait:.0f} s. Nothing was written; run the command again.")


@contextlib.contextmanager
def record_lock(path, wait: float = RECORD_WAIT):
    """Hold this Mac's lock on a shared file (a record, the month's session log) across a read-modify-write: another
    devkit process that writes the same file waits, then reads what this one wrote. Reentrant; write_record and the
    session log writers take it themselves. Raises RecordBusyError after `wait` seconds."""
    with core.file_lock(path, wait) as got:
        if not got:
            raise RecordBusyError(path, wait)
        yield


def write_record(path: Path, text: str, edited=()) -> None:
    """Write a record file, but refuse (RecordLossError, the file unchanged) when the text would drop lines of the
    version on disk that this change does not edit: a misread record must stop the command, never shrink. The read,
    the check and the rename hold the record's lock (record_lock), so a write that another process made after this
    one's caller read the record is seen by the check and refused, never overwritten: a caller is never told a write
    succeeded that the record then lost. A caller that holds record_lock from its own read takes turns instead."""
    path = Path(path)
    with record_lock(path):
        try:
            before = path.read_text()
        except FileNotFoundError:
            before = ""
        lost = lost_lines(before, text, edited)
        if lost:
            raise RecordLossError(path, lost)
        _mark_writing(path)
        _replace(path, text)


# A record its writer has written and not committed yet: the writer commits it on its own (_commit), with its own
# message and audit record, so a sync's commit of everything that changed (cli._commit_handoff) leaves it out. One
# marker per file and writing process (two writers of one file each keep theirs), written whole (core.replace_text),
# in this Mac's state folder; a marker counts while its process runs, for WRITING_S at most.
WRITING_S = 120


def _writing_dir() -> Path:
    return core.STATE / "handoff-writing"


def _writing_marker(path) -> Path:
    return _writing_dir() / f"{hashlib.sha256(str(Path(path).resolve()).encode()).hexdigest()[:32]}-{os.getpid()}"


def _mark_writing(path) -> None:
    try:
        _writing_dir().mkdir(parents=True, exist_ok=True)
        core.replace_text(_writing_marker(path), json.dumps({"pid": os.getpid(), "ts": time.time(),
                                                             "path": str(Path(path).resolve())}))
    except OSError:
        pass  # without its marker, a sync may commit the record first: its writer's commit then has nothing to add


def _unmark_writing(paths) -> None:
    for p in paths:
        try:
            _writing_marker(p).unlink(missing_ok=True)
        except OSError:
            pass


def writing(root: Path) -> set:
    """The files under `root`, relative to it, that a running devkit process has written and not committed yet. A
    marker whose process ended, or older than WRITING_S, is removed: its file is an ordinary change again."""
    out, now, top = set(), time.time(), Path(root).resolve()
    try:
        markers = [f for f in _writing_dir().iterdir() if not f.name.startswith(".")]  # never a marker half written
    except OSError:
        return out
    for f in markers:
        try:
            doc = json.loads(f.read_text())
            pid, ts, path = int(doc["pid"]), float(doc["ts"]), Path(doc["path"])
            os.kill(pid, 0)
            live = now - ts < WRITING_S
        except PermissionError:
            live = now - ts < WRITING_S
        except (OSError, ValueError, KeyError, TypeError):
            live = False
        if not live:
            f.unlink(missing_ok=True)
            continue
        if path.is_relative_to(top):
            out.add(str(path.relative_to(top)))
    return out


def parse(text: str) -> dict:
    front, body = split_frontmatter(text)
    meta, extra = read_frontmatter(front)
    title_m = re.search(r"^# (.+)$", body, re.M)
    desc, changelog = split_changelog(body)
    desc = re.sub(r"^# .+\n?", "", desc.strip(), count=1).strip()
    meta["version"] = int(meta.get("version") or 1)
    return {"meta": meta, "extra": extra, "title": meta.get("title") or (title_m.group(1) if title_m else ""),
            "body": desc, "changelog": changelog}


def render(item: dict) -> str:
    m = item["meta"]
    lines = ["---"]
    for k in FIELDS:
        v = m.get(k, "")
        if isinstance(v, list):
            v = "[" + ", ".join(v) + "]"
        lines.append(f"{k}: {v}".rstrip())
    lines += list(item.get("extra") or [])
    lines += ["---", f"# {m.get('title') or item.get('title')}", ""]
    if item.get("body"):
        lines += [item["body"].rstrip(), ""]
    lines += ["## Changelog"] + ["- " + str(c).replace("\n", "\n  ") for c in item["changelog"]]
    return "\n".join(lines) + "\n"


_VERSION = re.compile(r"^v\d+ ")
_BY_RULE = ("version", "updated", "updated_by")


def _either(base, remote, mine):
    """(True, the value) when at most one side changed it, or both the same way; (False, None) otherwise."""
    if mine == base or mine == remote:
        return True, remote
    return (True, mine) if remote == base else (False, None)


def _as_list(v) -> list:
    return list(v) if isinstance(v, list) else [x.strip() for x in str(v or "").strip("[]").split(",") if x.strip()]


def merge_item(base: str, remote: str, mine: str):
    """This Mac's change to an item applied again to the remote's version, for a pull whose rebase stopped on the
    item: `base` is the version both sides started from, `remote` the one pushed first, `mine` this Mac's. A field,
    the title, the body and the frontmatter lines devkit does not know take the side that changed them; `links` keep
    what either side added and lose what either removed; this Mac's changelog entries go on top of the remote's,
    numbered after them, and the version counts both. -> the item's text, or None when both sides changed the same
    thing differently (a lock taken on both Macs, the body edited on both), when the changelogs do not both start
    from the base's, or when the result would drop a line either side added (`lost_lines`)."""
    b, r, m = parse(base), parse(remote), parse(mine)
    out = parse(remote)
    if not _merge_fields(b, r, m, out, FIELDS, LIST_FIELDS, _BY_RULE):
        return None
    for part in ("body", "extra"):
        ok, out[part] = _either(b[part], r[part], m[part])
        if not ok:
            return None
    added = _merge_history(b, r, m, out)
    return None if added is None else _kept(base, remote, mine, render(out), added)


def merge_lesson(base: str, remote: str, mine: str):
    """This Mac's change to a lesson applied again to the remote's version, for a pull whose rebase stopped on the
    lesson (the arguments as for merge_item). Two Macs that each recorded a repeat (`dev lesson recur`) both count:
    the occurrences add up, the Evidence keeps both sides' lines (the remote's first), `last_seen` is the later day,
    and the changelog and version merge as merge_item's do. Any other field, section, list or front-matter line takes
    the side that changed it, as in merge_item. -> the lesson's text, or None when both sides changed the same thing
    differently (the status, a section other than Evidence), when the changelogs do not both start from the base's,
    or when the result would drop a line either side added."""
    return _merge_lesson(base, remote, mine)


def _merge_lesson(base: str, remote: str, mine: str, contested: list = None):
    """merge_lesson's work. With `contested` (a list), a field or section both sides changed differently takes the
    remote's value instead of failing, and its name is added to the list: the repeats, the Evidence and the changelogs
    of both sides still add up, and the caller keeps this Mac's whole version elsewhere, since the result drops its
    contested lines. -> the lesson's text, or None."""
    from . import lessons  # it imports this module
    b, r, m = lessons.parse(base), lessons.parse(remote), lessons.parse(mine)
    out = lessons.parse(remote)
    if not _merge_fields(b, r, m, out, lessons.FIELDS, lessons.LISTS, _BY_RULE + ("occurrences", "last_seen"),
                         contested):
        return None
    ok, extra = _either(b["extra"], r["extra"], m["extra"])
    if not ok and contested is None:
        return None
    out["extra"] = extra if ok else r["extra"]
    if not ok:
        contested.append("front matter")
    for s in dict.fromkeys([*r["sections"], *m["sections"]]):
        texts = [x["sections"].get(s, "") for x in (b, r, m)]
        if s == "Evidence":
            merged = _merge_text(*(t + "\n" if t else "" for t in texts), union=True)
            if merged is None:
                return None
            out["sections"][s] = merged.strip()
            continue
        ok, text = _either(*texts)
        if not ok and contested is None:
            return None
        out["sections"][s] = text if ok else texts[1]
        if not ok:
            contested.append(s)
    out["meta"]["occurrences"] = r["meta"]["occurrences"] + m["meta"]["occurrences"] - b["meta"]["occurrences"]
    out["meta"]["last_seen"] = max(r["meta"].get("last_seen") or "", m["meta"].get("last_seen") or "")
    added = _merge_history(b, r, m, out, same=_without_repeat)
    if added is None:
        return None
    shift = r["meta"]["occurrences"] - b["meta"]["occurrences"]
    if shift > 0:  # this Mac's repeats come after the remote's: each entry names its repeat by the merged count
        out["changelog"][:len(added)] = [
            _REPEAT.sub(lambda x: f"{x.group(1)}(#{int(x.group(2)) + shift})", e, count=1)
            for e in out["changelog"][:len(added)]]
    text = lessons.render(out)
    if contested:  # this Mac's contested lines are dropped on purpose: only the remote's must all be there
        return None if lost_lines(remote, text, base.splitlines()) else text
    return _kept(base, remote, mine, text, added)


def _merge_fields(b, r, m, out, fields, lists, by_rule, contested: list = None) -> bool:
    """A record's front-matter fields merged into `out` (the remote's): a list keeps what either side added and loses
    what either removed; any other field takes the side that changed it. The caller sets the fields in `by_rule`.
    -> False when both sides changed one field differently, unless `contested` (a list) takes the field's name: the
    field then keeps the remote's value."""
    for k in fields:
        if k in by_rule:
            continue
        if k in lists:
            bl, rl, ml = (_as_list(x["meta"].get(k)) for x in (b, r, m))
            out["meta"][k] = [x for x in rl if x in ml or x not in bl] + [x for x in ml if x not in bl + rl]
            continue
        ok, value = _either(*(x["meta"].get(k, "") for x in (b, r, m)))
        if not ok and contested is None:
            return False
        if ok:
            out["meta"][k] = value
        else:
            contested.append(k)
    return True


def _without_repeat(entry: str) -> str:
    """A lesson's changelog entry without its version and repeat numbers, which a merge numbers again (_merge_lesson)."""
    return _REPEAT.sub(lambda x: x.group(1), _VERSION.sub("", entry, count=1), count=1)


_REPEAT = re.compile(r"(\b(?:happened again|opened to automate it) )\(#(\d+)\)")  # lessons.recur and lessons.automate


def _merge_history(b, r, m, out, same=None):
    """A record's changelog in `out`: this Mac's entries on top of the remote's, numbered after them, and a version
    that counts both; `updated` and `updated_by` from the side changed last. Entries are compared without their
    version number (and as `same` reads them, when given): a pull replays this Mac's commits one at a time, and the
    first one settled numbers this Mac's entry again, on top of the remote's, before the next one is settled. -> this
    Mac's added entries as it wrote them, or None when this Mac's changelog does not start from the base's, or the
    remote's lacks one of the base's entries or has them in another order."""
    same = same or (lambda e: _VERSION.sub("", e, count=1))
    n = len(b["changelog"])
    base = [same(e) for e in b["changelog"]]
    if n and [same(e) for e in m["changelog"][len(m["changelog"]) - n:]] != base:
        return None
    theirs = iter(same(e) for e in r["changelog"])
    if not all(e in theirs for e in base):  # the base's entries in the remote's, in order (`in` consumes the iterator)
        return None
    added = m["changelog"][:len(m["changelog"]) - n]
    version = r["meta"]["version"] + m["meta"]["version"] - b["meta"]["version"]
    out["changelog"] = [_VERSION.sub(f"v{version - i} ", e, count=1) for i, e in enumerate(added)] + r["changelog"]
    out["meta"]["version"] = version
    later = max((r, m), key=lambda x: x["meta"].get("updated") or "")
    out["meta"]["updated"], out["meta"]["updated_by"] = later["meta"].get("updated", ""), later["meta"].get("updated_by", "")
    return added


def _kept(base: str, remote: str, mine: str, text: str, added) -> str | None:
    """`text`, or None when it would drop a line either side added (`lost_lines`); this Mac's `added` changelog
    entries may change, since they are numbered again."""
    renumbered = [ln for e in added for ln in f"- {e}".split("\n")]
    if lost_lines(remote, text, base.splitlines()) or lost_lines(mine, text, base.splitlines() + renumbered):
        return None
    return text


def load(path: Path) -> dict:
    recover_rebase("a read")  # a rebase left stopped leaves conflict markers in the items it stopped on
    it = parse(path.read_text())
    it["path"] = path
    return it


def all_items(scope: str = None) -> list:
    recover_rebase("a read")
    base = scope_dir(scope) if scope else ITEMS
    if not base.exists():
        return []
    out = []
    for f in sorted(base.rglob("*.md")):
        try:
            it = load(f)
        except OSError:
            continue
        it["scope"] = it["meta"].get("scope") or str(f.parent.relative_to(ITEMS))
        out.append(it)
    return out


class TitleMatch(ValueError):
    """A part of a title that names several items, for a read: `items` are the items it names, for the caller to
    list with the command for each."""

    def __init__(self, selector: str, items: list):
        self.selector, self.items = selector, items
        super().__init__(f"“{selector}” names {len(items)} items")


def find(selector: str, scope: str = None, titles: bool = False) -> dict:
    """By id (exact or unique prefix), by number in the list `dev task` showed (`by_number`), or by a part of the
    title that names one open item. A read (`titles`) also finds a closed item by a part of its title when no open
    one has it, and a part that names several items raises TitleMatch, which lists them."""
    everything = all_items(scope)
    items = [i for i in everything if i["meta"].get("status") not in ("done", "cancelled")] if not \
        selector.upper().startswith(("T-", "F-", "B-", "S-")) else everything
    sel = selector.strip()
    exact = [i for i in items if i["meta"]["id"].lower() == sel.lower()]
    if exact:
        return exact[0]
    by_id = [i for i in items if i["meta"]["id"].lower().startswith(sel.lower())]
    if by_id and sel.upper()[:2] in ("T-", "F-", "B-", "S-"):
        if len(by_id) == 1:
            return by_id[0]
        raise ValueError(f"“{sel}” matches {len(by_id)} items")
    if sel.isdigit():
        return by_number(int(sel), scope, items)
    hits = [i for i in items if sel.lower() in i["meta"].get("title", "").lower()]
    if titles and not hits:
        searched = {i["meta"]["id"] for i in items}
        hits = [i for i in everything if i["meta"]["id"] not in searched and
                sel.lower() in i["meta"].get("title", "").lower()]
    if len(hits) == 1:
        return hits[0]
    if titles and hits:
        raise TitleMatch(sel, hits)
    raise ValueError(f"“{sel}” matches {len(hits)} items; use the id from `dev task`" if hits else f"no item matches “{sel}”")


def ordered_open(items: list) -> list:
    order = {"now": 0, "next": 1, "later": 2}
    pr = {"high": 0, "normal": 1, "low": 2}
    open_ = [i for i in items if i["meta"].get("status") not in ("done", "cancelled")]
    # `created` has one-second steps: the id breaks a tie, so the order never depends on how the caller listed them
    return sorted(open_, key=lambda i: (order.get(i["meta"].get("bucket"), 3), pr.get(i["meta"].get("priority"), 1),
                                        i["meta"].get("created", ""), str(i["meta"].get("id") or "")))


# --------------------------------------------------------------------------- numbers and the Now limit
# `dev task` numbers the open items, and `dev task <verb> <n>` takes such a number. The list moves under it: a close,
# an add or a move renumbers every item after it, so `done 9` and then `done 40` once closed the item that had moved up
# to #40. A number therefore means the item at that place in the list `dev task` last showed this viewer (_viewer: the
# Codex thread, else the agent session and the crew lane in it, else the shell that ran `dev`; a command the call
# ledger cannot tie to one caller gets no numbers), and it is refused once the open items are no longer that list in
# that order, or the list is more than LIST_TTL old. The refusal names the id #n had, and has now, so the caller acts
# by id. Ids always work. Each viewer's lists live in STATE/task-lists/<viewer>-<hash>.json (_lists_file): {viewer,
# lists: {scope: {ids, shown_at}}}, on this Mac only.

LIST_TTL = 30 * 60  # seconds a shown list numbers items
NOW_LIMIT = 5  # open items in a project's Now above which devkit warns


def _viewer() -> tuple:
    """Who reads the numbers -> (the key of their record, '') or ('', why the command has none):
    codex:<thread>             a Codex thread (CODEX_THREAD_ID), also one started from a Claude Code shell, whose
                               DEVKIT_SESSION it inherits
    <agent>:<session>[:<lane>] the agent session that runs the command (progress.resolve_session) and who runs it:
                               the crew lane DEVKIT_FROM_AGENT names, else the caller whose open call the ledger
                               matches to this command (no lane: the tech lead). Every shell of a Claude Code
                               session, its lanes' too, has one DEVKIT_SESSION, so only the ledger tells them apart.
    shell-<parent pid>         no session of its own: a developer's shell (a recent session of the folder is a guess)
    no key                     the ledger cannot say whose command this is: more than one open call of the session
                               names it, or none does (a loop over a variable, a script, a call open past its time
                               limit, a lost ledger write, the developer's own `! dev task`). Taking the tech lead's
                               list then would let a lane close the item at the tech lead's #n, so: no numbers"""
    from . import progress
    thread = os.environ.get("CODEX_THREAD_ID", "")
    if thread:
        return f"codex:{thread}", ""
    lane = os.environ.get("DEVKIT_FROM_AGENT") or ""
    if lane:
        agent, sid, how = progress.resolve_session()
        calls, unmatched = [], False
    else:
        who = progress.caller()
        agent, sid, how, calls = who["agent"], who["session"], who["how"], who["calls"]
        unmatched = who["caller"] == "unknown"
        lane = "" if who["caller"] in progress.NOT_A_LANE else who["caller"]
    if how in ("recency", "shell"):
        return f"shell-{os.getppid()}", ""
    if len(calls) > 1:
        return "", "another open call of this session runs the same command"
    if unmatched:
        return "", ("no open call of this session holds this command as typed (a loop over a variable, a script, a "
                    "call open past its time limit)")
    return f"{agent}:{sid}" + (f":{lane}" if lane else ""), ""


def _lists_file(viewer: str) -> Path:
    """The record of `viewer`'s lists: the key written for a file name and cut to 63 characters, then a hash of the
    whole key, so two viewers never share one, also when their keys differ only in characters a name cannot hold
    (`a:b` and `a_b` both read a_b). A record named before every name had the hash (claude_<session>.json) is not
    read: the first `dev task` after the update records the list afresh, and _record_shown removes the old file once
    it is a day old."""
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", viewer).strip("._")[:63] or "shell"
    return core.STATE / "task-lists" / f"{name}-{hashlib.sha256(viewer.encode()).hexdigest()[:16]}.json"


def _fresh(shown_at: float, now: float) -> bool:
    """A list shown less than LIST_TTL ago numbers items. One shown at a time still to come (this Mac's clock was set
    back, or the record was edited) does not: it would never expire."""
    return 0 <= now - shown_at < LIST_TTL


def _when(shown_at: float) -> str:
    """When a list was shown, by this Mac's clock: the time, with the day when that was not today."""
    at = time.localtime(shown_at)
    same_day = time.strftime("%Y-%m-%d", at) == time.strftime("%Y-%m-%d", time.localtime(time.time()))
    return time.strftime("%H:%M" if same_day else "%Y-%m-%d %H:%M", at)


def _shown_lists(viewer: str) -> dict:
    try:
        data = json.loads(_lists_file(viewer).read_text())
    except (OSError, ValueError):
        return {}
    lists = data.get("lists") if isinstance(data, dict) else None
    return lists if isinstance(lists, dict) else {}


def _record_shown(viewer: str, scope: str, ids: list, now: float) -> bool:
    """Record `ids` as the list of `scope` this viewer was shown; drop the viewer's expired lists and the files of
    viewers gone for a day. -> whether it was recorded (unrecorded numbers are refused, so print none)."""
    if not viewer:
        return False
    f = _lists_file(viewer)
    lists = {s: x for s, x in _shown_lists(viewer).items()
             if isinstance(x, dict) and _fresh(parse_iso(x.get("shown_at", "")), now)}
    lists[scope or ""] = {"ids": ids, "shown_at": now_iso(now)}
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        _replace(f, json.dumps({"viewer": viewer, "lists": lists}, indent=1, ensure_ascii=False) + "\n")
    except OSError:
        return False
    for old in f.parent.glob("*.json"):
        with contextlib.suppress(OSError):
            if old != f and now - old.stat().st_mtime > 86400:
                old.unlink()
    return True


def show(scope: str, items: list = None, rebind: bool = True) -> tuple:
    """-> (the open items of `scope` in `dev task` order, whether to print their numbers). rebind (the `dev task`
    list): this list is the one this viewer's numbers point into from now on. rebind=False (the list printed after a
    write): numbers keep pointing into the list shown before, so this one is numbered only while it is still that list
    (which then counts as shown again); after a close, an add or a move it is printed without numbers."""
    ordered = ordered_open(all_items(scope) if items is None else items)
    ids = [i["meta"]["id"] for i in ordered]
    now, (viewer, _) = time.time(), _viewer()
    if not rebind:
        shown = _shown_lists(viewer).get(scope or "") if viewer else None
        if not isinstance(shown, dict) or shown.get("ids") != ids or \
                not _fresh(parse_iso(shown.get("shown_at", "")), now):
            return ordered, False
    return ordered, _record_shown(viewer, scope, ids, now)


def by_number(n: int, scope: str, items: list = None) -> dict:
    """The open item at #n of the list `dev task` showed this viewer, while the open items are still that list in that
    order and it was shown less than LIST_TTL ago. Otherwise a ValueError that names the id #n had, and has now."""
    current = ordered_open(all_items(scope) if items is None else items)
    ids = [i["meta"]["id"] for i in current]
    where = scope or "all projects"
    viewer, why = _viewer()
    if not viewer:
        raise ValueError(f"#{n}: {why}, so devkit cannot tell whose list the number points into: use the item's id "
                         f"(T-…, F-…, B-…, S-…)")
    shown = _shown_lists(viewer).get(scope or "")
    then = shown.get("ids") if isinstance(shown, dict) else None
    if not isinstance(then, list) or not all(isinstance(x, str) for x in then):  # none, or a damaged record
        raise ValueError(f"#{n}: no list of {where} was shown here, so the number points at nothing: run dev task and "
                         f"use its numbers, or use the item's id (T-…, F-…, B-…, S-…)")
    shown_at, now = parse_iso(shown.get("shown_at", "")), time.time()
    at = _when(shown_at)
    if not 1 <= n <= len(then):
        raise ValueError(f"no #{n} in the list of {where} shown at {at} ({len(then)} open items): run dev task to "
                         f"number the list again, or use an id")
    was = then[n - 1]
    if _fresh(shown_at, now) and then == ids:
        return current[n - 1]
    titles = {i["meta"]["id"]: i["meta"].get("title", "") for i in all_items(scope)}
    name = lambda iid: f"{iid} “{titles.get(iid, '')}”"  # noqa: E731
    if not _fresh(shown_at, now):
        age = f"more than {LIST_TTL // 60} minutes ago" if now >= shown_at else "a time the clock has not reached"
        raise ValueError(f"#{n} was {name(was)} in the list of {where} shown at {at}, {age}: use its id, or run "
                         f"dev task to number the list again")
    closed, added = len(set(then) - set(ids)), len(set(ids) - set(then))
    change = ", ".join(x for x in (f"{closed} closed" if closed else "", f"{added} added" if added else "") if x) \
        or "the order changed"
    now_is = "" if n > len(ids) else " and still is" if ids[n - 1] == was else f" and is {name(ids[n - 1])} now"
    raise ValueError(f"the open items of {where} changed since the list was shown at {at} ({change}): #{n} was "
                     f"{name(was)} then{now_is}. Use the id you mean, or run dev task to number the list again")


def acted(verb: str, it: dict) -> str:
    """The line a write prints: what it did to which item, by id and title (`done B-… “Fix login”`)."""
    return f"{verb} {it['meta']['id']} “{it['meta'].get('title', '')}”"


def now_warning(scope: str, items: list = None) -> str:
    """'' while the open items in `scope`'s Now are at most NOW_LIMIT, otherwise one line that says how many and how
    many are being worked on. Only a warning: nothing is refused for it."""
    items = all_items(scope) if items is None else items
    now = [i for i in items if i["meta"].get("bucket") == "now" and i["meta"].get("status") in OPEN]
    if len(now) <= NOW_LIMIT:
        return ""
    doing = sum(1 for i in now if i["meta"].get("status") == "doing")
    return (f"{len(now)} items in Now in {scope}, {doing} being worked on: more than {NOW_LIMIT} hides what comes "
            f"first; move what waits with dev task move <id> --to next --why \"…\"")


# --------------------------------------------------------------------------- git (audit trail)
# Every Mac pulls the handoff repository by rebasing its own commits on the remote's. The rebase runs in a private
# checkout (`_rebase`), never in the repository's own: a rebase there took this Mac's newer files away while it ran,
# stashed the files writers had not committed yet, and when it stopped, a commit made on its detached HEAD was lost.
# Every conflict is settled (`_settle`): an item item by item (`merge_item`), a lesson field by field
# (`merge_lesson`), a note file by file (`_settle_note`), an append-only log line by line, and what cannot be merged
# keeps the remote's version with this Mac's saved aside (`_set_aside`), so a conflict never keeps this Mac's commits
# from the remote. A rebase that still cannot finish falls back to a merge; then this checkout moves to the result
# with `git reset --keep`, which changes nothing while a file it would change has a change not committed yet. devkit's
# git writes to the repository run one at a time on a Mac (`_repo_lock`), and a rebase found stopped in the
# repository's own checkout (an older devkit's, or one run by hand) is aborted before the next read, pull or commit:
# an audit record, kept at every audit level, and handoff-push-failed.json, which `dev status` and the dashboard show
# until a push succeeds. A pull rewrites notes in the working tree, so it also holds the notes lock that every note
# writer takes, before _repo_lock as every process takes them (`_rebase_locks`); the fetch and the push, which can take
# a minute, hold _repo_lock alone, so a note writer never waits for the network.

_REBASE_DIRS = ("rebase-merge", "rebase-apply")
_BUSY = "another devkit process kept the handoff repository busy"
_held = [0]
REPO_WAIT = 90  # seconds a pull, commit or push waits for another devkit process's turn with the handoff repository


@contextlib.contextmanager
def _repo_lock(wait: float = REPO_WAIT):
    """Run devkit's pulls, rebases, commits and pushes of the handoff repository one at a time on this Mac. Nested
    uses share the outer one. -> whether it is held (False after `wait` seconds: another devkit process is busy)."""
    if _held[0]:
        _held[0] += 1
        try:
            yield True
        finally:
            _held[0] -= 1
        return
    with core.Lock("handoff-git", wait=wait) as got:
        _held[0] += 1 if got else 0
        try:
            yield got
        finally:
            _held[0] -= 1 if got else 0


@contextlib.contextmanager
def _rebase_locks(wait: float = 90):
    """The locks a rebase of the handoff repository holds: the notes lock (registry.notes_lock), then _repo_lock, the
    order every devkit process takes them in. While git and the settling of conflicts rewrite notes, some with
    conflict markers, a note writer (dev note set, an embargo, dev sync's own) waits: it never reads a note mid-rebase,
    nor writes one between the settling and its `git add`. Only local git work runs under them. Never enter it while
    holding _repo_lock. -> whether both are held."""
    from . import registry
    with registry.notes_lock(wait) as notes:
        if not notes:
            yield False
            return
        with _repo_lock(wait) as got:
            yield got


def push_failed_file() -> Path:
    return core.STATE / "handoff-push-failed.json"


# --------------------------------------------------------------------------- team policy files this Mac cannot load
#
# A team policy file (policy/<name>.json in the handoff repository) that no Mac could load must never be pushed: a
# broken policy/audit.json makes every Mac withhold all audit text, refuse crew messages and hold every lesson. Left
# in the repository uncommitted, it stopped this Mac's syncing instead: once a teammate changed the same file, every
# pull's git reset --keep refused to move the checkout. So the text is moved out of the repository, under devkit's
# state (HELD_POLICIES), with the time and the reason; the repository keeps the version it last pulled (origin's),
# the hold is recorded (a critical, blocked handoff.push), and devkit says so at every sync and session start until
# the developer drops the held copy (deletes it), after putting the repaired change back if they want it.

_POLICY_FILE = re.compile(r"policy/[^/]+\.json")
# The policy folder under any letter case: macOS opens policy/audit.json from Policy/audit.json or policy/AUDIT.json,
# so a file git tracks under another spelling is the team policy on every case-insensitive Mac. git's icase magic
# folds ASCII letters, which is every letter of "policy".
_POLICY_DIR = ":(icase)policy"


def _folded(rel: str) -> str:
    """`rel` as a case-insensitive Mac compares it: composed, then case-folded (str.casefold)."""
    return unicodedata.normalize("NFC", rel).casefold()


def _is_policy(rel: str) -> bool:
    """Is `rel` a team policy file (policy/<name>.json) under any letter case?"""
    return bool(_POLICY_FILE.fullmatch(_folded(rel)))


def _policy_name(rel: str) -> str:
    """The name a Mac loads the team policy file `rel` as (audit.json for policy/AUDIT.json): what
    audit.publishable_text checks it as."""
    return Path(_folded(rel)).name


def _policy_problem(root: Path, rel: str) -> str:
    """audit.publishable_policy for the team policy file `rel` at `root`, checked as the name a Mac loads it as."""
    from . import audit
    src = root / rel
    if Path(rel).name == _policy_name(rel):
        return audit.publishable_policy(src)
    try:
        if not src.exists():
            return ""
        data = src.read_bytes()
    except OSError:
        return "cannot be read"
    return audit.publishable_text(_policy_name(rel), data)


def held_policy_dir() -> Path:
    return core.STATE / "policy-held"


def _changed_policies(root: Path) -> list:
    """The team policy files (policy/<name>.json, under any letter case) changed in the repository at `root` and not
    committed yet."""
    parts = core.gitout(root, "status", "--porcelain", "-z", "--untracked-files=all", "--", _POLICY_DIR).split("\0")
    out, i = [], 0
    while i < len(parts):
        entry, i = parts[i], i + 1
        if len(entry) < 4:
            continue
        if "R" in entry[:2] or "C" in entry[:2]:  # a rename or copy names its source next
            i += 1
        if _is_policy(entry[3:]):
            out.append(entry[3:])
    return out


def _held_copy(rel: str) -> Path:
    """A new file for this Mac's text of `rel`: STATE/policy-held/<rel without .json>.<time>[-n].json."""
    stem = f"{rel[:-len('.json')]}.{time.strftime('%Y%m%d-%H%M%S')}"
    saved, n = held_policy_dir() / f"{stem}.json", 1
    while saved.exists() or saved.with_suffix(".why").exists():
        n += 1
        saved = held_policy_dir() / f"{stem}-{n}.json"
    saved.parent.mkdir(parents=True, exist_ok=True)
    return saved


def policy_records_file() -> Path:
    return core.STATE / "policy-recorded.json"


def _not_recorded(kind: str, root: Path, now: dict) -> dict:
    """Of `now` ({path: reason}), what the last check of `kind` ("refused" a push, "stuck" a hold that could not move
    the file) in the repository at `root` has not recorded with the same reason; `now` becomes what is recorded, so a
    file the check no longer finds is recorded again when it comes back. Every sync says each one; the audit trail and
    the sessions hear of it once per file and reason. When the state cannot be written, each is recorded again."""
    f = policy_records_file()
    state = core.read_json(f, {})
    state = state if isinstance(state, dict) and state.get("repo") == str(root) else {"repo": str(root)}
    known = state.get(kind) if isinstance(state.get(kind), dict) else {}
    if known == now:
        return {}
    state[kind] = now
    with contextlib.suppress(OSError):
        f.parent.mkdir(parents=True, exist_ok=True)
        core.replace_text(f, json.dumps(state, sort_keys=True) + "\n")
    return {rel: why for rel, why in now.items() if known.get(rel) != why}


def _write_private(path: Path, data: bytes) -> None:
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)  # the text may hold a secret
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)


def _blob(root: Path, spec: str):
    """The bytes git holds for `spec` (HEAD:<path>, :<path> for the staged version) in the repository at `root`, or
    None when it holds none."""
    import subprocess
    try:
        p = subprocess.run(["git", "-C", str(root), "cat-file", "blob", spec], capture_output=True, timeout=30,
                           env=core.GIT_ENV)
    except (subprocess.TimeoutExpired, OSError):
        return None
    return p.stdout if p.returncode == 0 else None


def _write_why(saved: Path, rel: str, why: str) -> None:
    """The time and reason of a held copy, beside it (.why)."""
    with contextlib.suppress(OSError):  # without it, held_policies reads the path and time from the copy's name
        _write_private(saved.with_suffix(".why"), json.dumps(
            {"path": rel, "time": time.strftime("%Y-%m-%d %H:%M"), "why": why}).encode())


def _hold_text(rel: str, data: bytes, why: str) -> None:
    """Write `data`, a staged text of `rel` no Mac could load either, to a new private held copy and its reason."""
    saved = _held_copy(rel)
    _write_private(saved, data)
    _write_why(saved, rel, why)


def hold_broken_policies(root: Path, paths=None) -> list:
    """Move each changed team policy file at `root` that no Mac could load (audit.publishable_policy) out of the
    repository: this Mac's text to a private file under held_policy_dir(), its time and reason beside it (.why), and
    the repository's file back to its last commit (deleted when it has none), so a pull and a commit find nothing
    to keep. A good version staged before the file broke stays staged, and the file goes back to it; a staged
    deletion stays staged, and the file goes; a staged version no Mac could load either is held too. Each hold is
    recorded (a critical, blocked handoff.push) and told to the live sessions. A file that cannot be moved (the state
    folder cannot be written, the disk is full, git cannot put the repository's version back) stays as it is and is
    returned with no held copy: the caller leaves it out of every commit, a staged version of it no Mac could load is
    unstaged, and it is recorded once per file and reason (_not_recorded). `paths`: the changed files, when the
    caller listed them. Under _repo_lock.
    -> [(path, reason, held copy, or None when it could not be moved)]."""
    from . import audit
    out, stuck, problems = [], {}, {}
    for rel in [p for p in paths if _is_policy(p)] if paths is not None else _changed_policies(root):
        src, name = root / rel, _policy_name(rel)
        why = _policy_problem(root, rel)
        if not why:
            continue
        literal = f":(literal){rel}"
        staged = core.git(root, "diff", "--cached", "--quiet", "--", literal)[0] == 1
        staged_text = _blob(root, f":{rel}") if staged else None  # None too for a staged deletion
        deleted = staged and bool(core.gitout(root, "diff", "--cached", "--name-only", "--no-renames",
                                              "--diff-filter=D", "--", literal))
        keep_index = staged_text is not None and not audit.publishable_text(name, staged_text)
        saved = problem = None
        try:
            saved = _held_copy(rel)
            try:
                _write_private(saved, src.read_bytes())
            except OSError:  # a file this Mac cannot read moves as it is
                os.replace(src, saved)
        except OSError as e:
            problem = e.strerror or type(e).__name__
            if saved is not None and src.exists():  # a copy cut short holds nothing the repository lost
                with contextlib.suppress(OSError):
                    saved.unlink()
        theirs = ""  # why the repository's own version no Mac could load either
        if problem is None:
            if staged_text is not None and not keep_index:  # staged and broken too: held as well, once
                with contextlib.suppress(OSError):
                    if saved.read_bytes() != staged_text:
                        _hold_text(rel, staged_text, audit.publishable_text(name, staged_text))
            if deleted:  # the deletion the developer staged stays staged, and the file goes
                rc, drop = 0, True
            elif keep_index:  # the working copy back to the staged version
                rc, drop = core.git(root, "checkout", "-q", "--", literal)[0], False
            elif core.git(root, "cat-file", "-e", f"HEAD:{rel}")[0] == 0:
                rc, drop = core.git(root, "checkout", "-q", "HEAD", "--", literal)[0], False
            else:  # new since the last commit: out of the index, and gone
                rc, drop = core.git(root, "rm", "-q", "--cached", "--ignore-unmatch", "--", literal)[0], True
            if rc == 0 and drop:
                try:
                    src.unlink()
                except FileNotFoundError:
                    pass
                except OSError:  # a folder this Mac cannot write: the file stays, as a restore that failed
                    rc = 1
            if rc == 0 and not drop and src.exists():  # git put the repository's version back: broken too?
                theirs = _policy_problem(root, rel)
            if rc != 0 or drop and src.exists():  # git could not put the file back
                problem = "git could not restore the repository's version"
                with contextlib.suppress(OSError):
                    if not src.exists():  # moved, and nothing came back: a git add -A would commit a deletion
                        os.replace(saved, src)
                    elif src.read_bytes() == saved.read_bytes():  # nothing moved: the copy is not a hold
                        saved.unlink()
                    saved.with_suffix(".why").unlink(missing_ok=True)
        if problem is not None:
            unstaged = _blob(root, f":{rel}")
            if unstaged is not None and audit.publishable_text(name, unstaged) and \
                    core.git(root, "diff", "--cached", "--quiet", "--", literal)[0] == 1:
                core.git(root, "reset", "-q", "--", literal)  # never committed from the index either
            stuck[rel], problems[rel] = why, problem
            out.append((rel, why, None))
            continue
        _write_why(saved, rel, why)
        text = (f"held: it {why}, so no Mac could load it; this Mac's text was moved to {core.tilde(saved)} and the "
                "handoff repository keeps " + ("the deletion staged before it" if deleted else
                                               "the version staged before it" if keep_index else
                                               "the version it last pulled"))
        if theirs:  # pushed by an older Mac, a raw commit, or an import: this Mac's commits leave it as it is
            text += f", but the handoff repository's version cannot be loaded either: it {theirs}"
        audit.record("handoff.push", rel, text, "blocked", severity="critical")
        try:  # each live session hears of it once, with its next wake or hook
            from . import watch
            watch.notice_all("notice", f"policy-held:{saved.name}", f"{rel} {text}. {_REPAIR}")
        except Exception:
            pass
        out.append((rel, why, saved))
    for rel, why in _not_recorded("stuck", root, stuck).items():
        audit.record("handoff.push", rel, f"held: it {why}, and it could not be moved out of the repository "
                     f"({problems[rel]}), so it stays on this Mac, never committed or pushed", "blocked",
                     severity="critical")
    return out


_REPAIR = ("To keep the change, repair it (dev audit config shows what is wrong) and put it back into the handoff "
           "repository; then delete the held copy, or delete it to drop the change")


_HELD_NAME = re.compile(r"(.+)\.(\d{4})(\d\d)(\d\d)-(\d\d)(\d\d)\d\d(?:-\d+)?\.json")


def held_policies() -> list:
    """This Mac's held team policy texts (hold_broken_policies) that the developer has not dropped yet, oldest first:
    [{"path", "why", "time", "saved"}], from the note beside each copy, or from the copy's own name when there is
    none. The note beside a copy the developer deleted goes with it."""
    folder = held_policy_dir()
    out = []
    for why_file in sorted(folder.rglob("*.why")) if folder.is_dir() else []:
        if not why_file.with_suffix(".json").exists():
            with contextlib.suppress(OSError):
                why_file.unlink()
    for saved in sorted(folder.rglob("*.json")) if folder.is_dir() else []:
        m = _HELD_NAME.fullmatch(saved.relative_to(folder).as_posix())
        if not m:
            continue
        meta = core.read_json(saved.with_suffix(".why"), {}) or {}
        meta = meta if isinstance(meta, dict) else {}
        out.append({"path": str(meta.get("path") or m.group(1) + ".json"), "why": str(meta.get("why") or ""),
                    "time": str(meta.get("time") or "{}-{}-{} {}:{}".format(*m.groups()[1:])), "saved": str(saved)})
    return sorted(out, key=lambda h: (h["time"], h["saved"]))


def held_policy_line() -> str:
    """What a sync and a session start tell the developer while a held team policy text waits: each file, why no Mac
    could load it, when it was held and where its text is, and how to repair or drop it. "" when none waits."""
    from . import audit
    held = held_policies()
    if not held:
        return ""

    def theirs(rel: str) -> str:  # the repository's own version is broken too (an older Mac pushed it)
        f = HANDOFF / rel
        why = _policy_problem(HANDOFF, rel) if _is_policy(rel) and f.is_file() else ""
        return f", and the handoff repository's version cannot be loaded either: it {why}" if why else ""
    each = "; ".join(f"{h['path']}{' ' + h['why'] if h['why'] else ''} (held {h['time']}: {core.tilde(h['saved'])})"
                     f"{theirs(h['path'])}" for h in held[:5])
    more = f"; and {len(held) - 5} more in {core.tilde(held_policy_dir())}" if len(held) > 5 else ""
    return (f"devkit moved this Mac's copy of {len(held)} team policy file{'s' if len(held) != 1 else ''} that no "
            f"Mac could load out of the handoff repository, which keeps the version it last pulled, so syncing goes "
            f"on: {each}{more}. {_REPAIR}.")


def sync_problem(problem: str, action: str = "handoff.push", target: str = "") -> None:
    """Record a sync of the handoff repository that did not reach the remote: an audit record that every audit level
    keeps (`target`: the files involved), and handoff-push-failed.json, shown as a problem until a push succeeds."""
    from . import audit
    audit.record(action, target or core.handoff_repo() or "handoff", problem[:300], outcome="blocked")
    try:
        f = push_failed_file()
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"ts": int(time.time()), "error": problem[:300]}))
    except OSError:
        pass


def _stopped(root: Path = None) -> bool:
    """Is a rebase stopped in the handoff repository's checkout, or in `root` (the private one a pull rebases in)?"""
    git_dir = HANDOFF / ".git"
    if root is not None:
        found = core.gitout(root, "rev-parse", "--absolute-git-dir")
        git_dir = Path(found) if found else root / ".git"
    return any((git_dir / d).exists() for d in _REBASE_DIRS)


def _conflicted(root: Path = None) -> list:
    return core.gitout(root or HANDOFF, "diff", "--name-only", "--diff-filter=U").splitlines()


def _abort(reason: str, files=(), keep=()) -> bool:
    """Abort the rebase and record why. `keep`: files this process wrote after the rebase stopped, written back
    after the abort (it restores the files of the commits it puts back). -> whether git aborted it."""
    saved = {}
    for p in keep:
        try:
            saved[Path(p)] = Path(p).read_text()
        except OSError:
            pass
    rc, _, err = core.git(HANDOFF, "rebase", "--abort", timeout=60)
    for p, text in saved.items():
        try:
            _replace(p, text)
        except OSError:
            pass
    problem = reason + (f"; git rebase --abort failed: {err.strip()[:120]}" if rc != 0 else "")
    sync_problem(problem, "handoff.rebase-aborted", ", ".join(files)[:300])
    from . import ui
    ui.warn(f"handoff repository: {problem}. See “The handoff repository stopped syncing” in docs/teams.md.")
    return rc == 0


STALE_INDEX_LOCK = 10  # seconds an index lock that no git works on stands still before it counts as a killed git's


def _held_open(path: Path):
    """Does any process have `path` open (lsof)? -> True, False, or None when lsof could not tell."""
    rc, out, _ = core.sh(["lsof", "-t", "--", str(path)], timeout=20)
    if rc == 0 and out.strip():
        return True
    return False if rc == 1 and not out.strip() else None


def _git_works_in(root: Path):
    """Does a git process run with its working folder in `root` (lsof)? git moves to the top of the repository it
    works on, `git -C` too, and holds the index lock for as long as it runs, even with the file closed (`git commit`
    while its editor is open). -> True, False, or None when lsof could not tell."""
    rc, out, _ = core.sh(["lsof", "-a", "-c", "git", "-d", "cwd", "-Fn"], timeout=20)
    if rc not in (0, 1):
        return None
    top = core.real(root)
    return any(ln[1:] == top or ln[1:].startswith(top + os.sep) for ln in out.splitlines() if ln.startswith("n"))


def recover_index_lock(where: str) -> bool:
    """The index lock (.git/index.lock) a git killed while it wrote the index left in the handoff repository: devkit's
    own timeout kills one, and so do a full disk and a Mac that loses power. While it stays, every `git add`, commit,
    pull and `git reset` of this checkout fails, and a sync finds nothing to commit. Remove it under _repo_lock (no
    devkit git works on the checkout meanwhile), only when no process has it open, no git process works in the
    repository (a person's included) and it has not changed for STALE_INDEX_LOCK seconds, and record it. When lsof
    cannot tell, it stays. The lsof checks take time, and a git that starts meanwhile removes the old lock and makes
    its own, or writes the one there: right before the unlink, the lock must still be the same file (inode) with the
    same time, or it stays. `where`: what found it. -> whether it removed one."""
    lock = HANDOFF / ".git" / "index.lock"
    if not lock.is_file():
        return False
    with _repo_lock(wait=0) as got:  # busy: a devkit git may be writing the index right now
        try:
            seen = lock.stat()
        except OSError:
            return False
        age = time.time() - seen.st_mtime
        if not got or age < STALE_INDEX_LOCK or _held_open(lock) is not False or _git_works_in(HANDOFF) is not False:
            return False
        try:
            now = lock.stat()
            if (now.st_ino, now.st_mtime_ns) != (seen.st_ino, seen.st_mtime_ns):
                return False  # another git's lock now: it is at work
            lock.unlink()
        except OSError:
            return False
    from . import audit, ui
    why = (f"removed .git/index.lock, which a git process that was stopped left in the handoff repository (last "
           f"written {core.ago(time.time() - age)}); until then no commit or pull of it could run ({where} found it)")
    audit.record("handoff.index-lock", core.handoff_repo() or "handoff", why)
    ui.warn(f"handoff repository: {why}.")
    return True


def recover_rebase(where: str, keep=()) -> bool:
    """What a stopped devkit process left in the handoff repository, with no devkit process working on it: the index
    lock of a git that was killed (recover_index_lock), and a rebase left stopped, which it aborts (its commits come
    back as they were) and records as a sync problem. `where`: what found it (`dev sync`, a commit). Runs before
    every pull and commit. -> True when it aborted a rebase."""
    recover_index_lock(where)
    if not _stopped():
        return False
    with _repo_lock(wait=0) as got:  # busy: another devkit process is rebasing right now, so it is not stopped
        if not got or not _stopped():
            return False
        files = _conflicted()
        return _abort(f"a rebase of the handoff repository was left stopped"
                      + (f" on a conflict in {', '.join(files)}" if files else "") + f"; {where} aborted it",
                      files, keep)


def _stage(rel: str, n: int, root: Path = None):
    rc, out, _ = core.git(root or HANDOFF, "show", f":{n}:{rel}")
    return out + "\n" if rc == 0 else None


def _versions(rel: str, root: Path, merging: bool) -> tuple:
    """A file in conflict in `root` -> (the version both sides started from, the remote's, this Mac's), None for a
    side that has no such file. Git's stage 2 is the side being built on: the remote's in a rebase, this Mac's in a
    merge."""
    base, built_on, applied = (_stage(rel, n, root) for n in (1, 2, 3))
    return (base, applied, built_on) if merging else (base, built_on, applied)


# The append-only logs: the month's activity log (log/) and the session logs (sessions/). Every Mac only adds lines at
# the end, so a conflict in one keeps both sides' lines, as their merge=union rule in .gitattributes does. Git applies
# that rule only from the commit it rebases onto: a Mac whose own unpushed commit brings the rule would stop on every
# pull until another Mac pushed it.
_APPEND_ONLY = re.compile(r"^(log/[^/]+\.md|sessions/.+)$")
_LESSON_FILE = re.compile(r"^lessons/(.+/)?L-[^/]+\.md$")  # active and archived lessons


def _one_automation(base: str, remote: str, mine: str, duplicates: list = None) -> str:
    """Two Macs that each recorded a lesson's third repeat each opened a work item to automate it (lessons.automate),
    and their lessons name different items (task_ref). The lesson keeps the remote's item, which every Mac already
    has, and this Mac's goes on `duplicates` as (its id, the remote's, the lesson's id), for _close_duplicates after
    the pull. -> this Mac's lesson, naming the remote's item (`mine` as it is in any other case)."""
    from . import lessons  # it imports this module
    try:
        b, r, m = (lessons.parse(x) for x in (base, remote, mine))
    except ValueError:
        return mine
    was, theirs, ours = (x["meta"].get("task_ref") or "" for x in (b, r, m))
    if not (theirs and ours and theirs != ours and was not in (theirs, ours)):
        return mine
    if duplicates is not None:
        duplicates.append((ours, theirs, m["meta"].get("id") or ""))
    m["meta"]["task_ref"] = theirs
    return lessons.render(m)


def _close_duplicates(found: list) -> None:
    """After a pull that settled a lesson both Macs had opened an automation item for (_one_automation): this Mac's
    item, which the lesson no longer names, is cancelled as the remote's duplicate, in one commit the sync's push
    carries. An item already closed, or gone, stays as it is, and so does one someone started (doing, or claimed):
    work in progress is never cancelled; a notice names both items, for a person to cancel one. Runs within the
    rebase, as _rewrite_tasks does."""
    from . import ui
    a, written = actor(), []
    for ours, theirs, lid in dict.fromkeys(found):
        files = sorted(ITEMS.rglob(f"{ours}.md")) if ours and ITEMS.is_dir() else []
        try:
            it = load(files[0]) if files else None
        except (OSError, ValueError):
            it = None
        if not it or it["meta"].get("status") not in OPEN:
            continue
        if it["meta"].get("status") == "doing" or it["meta"].get("claimed_by"):
            ui.warn(f"handoff repository: {ours} and {theirs} both automate lesson {lid}: another Mac opened {theirs} for "
                    f"the same repeat, and the lesson now names it. {ours} is started here, so the sync kept it open; "
                    f"finish one and cancel the other with `dev task cancel <id> --why \"a duplicate of <the other>\"`")
            continue
        it["meta"].update(UNLOCK, status="cancelled")
        _touch(it, a, "cancel", detail=f"a duplicate of {theirs}, which another Mac opened for the same repeat of "
                                        f"lesson {lid}")
        try:
            write_record(it["path"], render(it))
        except RecordLossError:
            continue
        written.append(it["path"])
    if written:
        _commit(written, f"sync: cancel {len(written)} duplicate automation item(s) after the pull ({actor_str(a)})",
                push=False)


def _settle(rel: str, retake: bool, base, remote, mine, set_aside: dict, duplicates: list = None) -> tuple:
    """A file in conflict during a pull, from its three versions (_versions) -> (the text to keep, the problem when
    this Mac's version was set aside, else ""). It always settles, so a pull never stops on a conflict and never keeps
    this Mac's commits from the remote:
    - one side removed (or moved) the file: the text the other side has, so no change is lost;
    - a note: _settle_note; an append-only log: both sides' lines, the remote's first;
    - a lesson: both sides' changes (`merge_lesson`); when both opened an item to automate it, the remote's item, and
      this Mac's on `duplicates` (_one_automation); when both changed one field or section differently, the remote's
      value there, with the repeats, the Evidence and the changelogs of both, and this Mac's version set aside;
    - an item: this Mac's change applied again to the remote's version (`merge_item`); when both changed the same
      thing, the remote's version, and this Mac's set aside unless `retake` (the caller applies its change again);
    - anything else both changed: the remote's version, and this Mac's set aside (`_set_aside`, with the command that
      brings it back)."""
    if remote is None or mine is None:
        return remote if mine is None else mine, ""
    if _NOTE_FILE.match(rel):
        return _settle_note(rel, base, remote, mine, set_aside)
    merged, what = None, "it changed on this Mac and on another one at the same place"
    if _APPEND_ONLY.match(rel):
        merged = _merge_text(base or "", remote, mine, union=True)
    elif _LESSON_FILE.match(rel) and base:
        mine = _one_automation(base, remote, mine, duplicates)
        merged = merge_lesson(base, remote, mine)
        if merged is None:
            contested = []
            merged = _merge_lesson(base, remote, mine, contested)
            if merged is not None:
                fields = ", ".join(dict.fromkeys(contested))
                return merged, _set_aside(rel, base, mine, set_aside, f"this Mac and another one changed its {fields} "
                                          f"differently, so devkit kept the remote's {fields} with both sides' other "
                                          f"changes")
    elif rel.startswith("items/") and base:
        merged = merge_item(base, remote, mine)
        if merged is None and retake:
            return remote, ""
    if merged is not None:
        return merged, ""
    return remote, _set_aside(rel, base or "", mine, set_aside, what + ", so devkit kept the remote's version")


# A project's note (projects/<id>.md) and an initiative's README hold blocks devkit writes again on every sync (the
# auto block: this Mac's checkout, branches and PRs; the tasks block: the work items) around text people write. Two
# Macs' blocks always differ, so a conflict in them is never merged line by line: the hand-written text is merged
# (three-way, with the blocks emptied), the blocks are taken whole from this Mac, and after the pull the tasks block
# is written again from the work items both Macs now have (`_rewrite_tasks`); the next `dev sync` writes the auto
# block from this Mac's checkout. A conflict in the hand-written text keeps the remote's note, so the rest of the
# pull goes on, and saves this Mac's version with the command that brings it back (`_save_note_conflict`).
_NOTE_FILE = re.compile(r"^(projects/.+\.md|initiatives/[^/]+/README\.md)$")


def _generated_blocks() -> tuple:
    from .registry import AUTO_END, AUTO_START, TASKS_END, TASKS_START
    return (AUTO_START, AUTO_END), (TASKS_START, TASKS_END)


def _hollow(text: str) -> tuple:
    """-> (the note with each generated block emptied to its two marker lines, {start marker: the whole block})."""
    blocks = {}
    for start, end in _generated_blocks():
        i = text.find(start)
        j = text.find(end, i + len(start)) if i != -1 else -1
        if j == -1:
            continue
        blocks[start] = text[i:j + len(end)]
        text = text[:i] + start + "\n" + end + text[j + len(end):]
    return text, blocks


def _merge_text(base: str, remote: str, mine: str, union: bool = False):
    """Three-way merge of two versions of a text with the one both started from (git merge-file). -> the merged text,
    or None when both changed the same lines; with `union`, both sides' lines there instead (the remote's first)."""
    import tempfile
    with tempfile.TemporaryDirectory(prefix="devkit-merge-") as d:
        paths = []
        for name, text in (("remote", remote), ("base", base), ("mine", mine)):
            p = Path(d) / name
            p.write_text(text)
            paths.append(str(p))
        rc, out, _ = core.sh(["git", "merge-file", "-p", "-q", *(["--union"] if union else []), *paths])
    return out + "\n" if rc == 0 else None


def _settle_note(rel: str, base, remote, mine, set_aside: dict = None) -> tuple:
    """A note in conflict during a pull, from its three versions (_versions; neither side removed it) -> (the text to
    keep, the problem when this Mac's hand-written change could not be merged and was saved aside, else ""). See
    _NOTE_FILE; `set_aside`: see _set_aside."""
    (hb, _), (hr, remote_blocks), (hm, my_blocks) = _hollow(base or ""), _hollow(remote), _hollow(mine)
    merged = _merge_text(hb, hr, hm)
    if merged is None:
        return remote, _save_note_conflict(rel, base or "", mine, set_aside)
    for start, end in _generated_blocks():
        block = my_blocks.get(start) or remote_blocks.get(start)
        if block:
            merged = merged.replace(start + "\n" + end, block, 1)
    return merged, ""


def _save_note_conflict(rel: str, base: str, mine: str, set_aside: dict = None) -> str:
    """_set_aside for a note whose hand-written text conflicts."""
    return _set_aside(rel, base, mine, set_aside, "its hand-written text changed on this Mac and on another one at "
                      "the same place, so devkit kept the remote's version", "handoff.note-conflict")


def _set_aside(rel: str, base: str, mine: str, set_aside: dict = None, what: str = "",
               action: str = "handoff.conflict") -> str:
    """Save this Mac's version of a file a pull could not merge (`what` says why and what the pull kept), and the
    version both sides started from, in STATE/handoff-conflicts/; record it (audit `action`, kept at every level) and
    say how to bring it back. -> the problem.
    `set_aside`: the files this pull saved already ({rel: (the saved copy, the problem)}). When a later commit of this
    Mac conflicts on the same file in the same pull, only the saved copy changes, to this Mac's latest version: the
    copy then holds every local commit's change against the version the first one started from, so the command the
    first warning printed brings them all back. A copy never replaces another pull's: a second one saved in the same
    second takes a counter after the time."""
    import shlex
    set_aside = {} if set_aside is None else set_aside
    if rel in set_aside:
        saved, problem = set_aside[rel]
        core.replace_text(saved, mine)
        return problem
    stem = f"{rel[:-len('.md')] if rel.endswith('.md') else rel}.{time.strftime('%Y%m%d-%H%M%S')}"
    saved, n = core.STATE / "handoff-conflicts" / f"{stem}.mine.md", 1
    while saved.exists():
        n += 1
        saved = saved.with_name(f"{Path(stem).name}-{n}.mine.md")
    started = saved.with_name(saved.name[:-len(".mine.md")] + ".base.md")
    saved.parent.mkdir(parents=True, exist_ok=True)
    core.replace_text(saved, mine)
    core.replace_text(started, base)
    cmd = " ".join(shlex.quote(str(w)) for w in ("git", "-C", HANDOFF, "merge-file", rel, started, saved))
    problem = (f"{rel}: {what} and saved this Mac's at {saved}; to bring your changes back, run `{cmd}`, keep "
               f"the lines both sides need between the conflict markers, then run `dev sync`")
    from . import audit, ui
    audit.record(action, rel, problem[:300], outcome="blocked")
    ui.warn(f"handoff repository: {problem}")
    set_aside[rel] = (saved, problem)
    return problem


def _rewrite_tasks(rels) -> None:
    """After a pull that settled the generated blocks of these notes, write each one's tasks block again from the work
    items as they are now, and commit what changed: the note lists the items both Macs added. It runs within the
    rebase, under the notes lock that every note writer takes (_rebase_locks), so no writer changes a note between
    this read and this write."""
    if not rels:
        return
    from .registry import TASKS_END, TASKS_START, render_tasks_block
    changed = []
    for rel in dict.fromkeys(rels):
        f = HANDOFF / rel
        try:
            text = f.read_text()
        except OSError:
            continue
        if TASKS_START not in text or TASKS_END not in text.split(TASKS_START, 1)[1]:
            continue
        scope = rel[len("projects/"):-len(".md")] if rel.startswith("projects/") else rel.rsplit("/", 1)[0]
        pre, rest = text.split(TASKS_START, 1)
        new = pre + render_tasks_block(scope) + rest.split(TASKS_END, 1)[1]
        if new != text:
            _replace(f, new)
            changed.append(f)
    if changed:
        _commit(changed, f"sync: the tasks block of {len(changed)} note(s) again after the pull", push=False)


def fetch_handoff() -> tuple:
    """Fetch the remote's commits of the handoff repository (the network), under _repo_lock alone.
    -> (ok, the problem when not ok)."""
    with _repo_lock() as got:
        if not got:
            return False, _BUSY
        rc, out, err = core.git(HANDOFF, *NO_AUTO_GC, "fetch", "-q", timeout=60)
        return rc == 0, ("" if rc == 0 else (err or out).strip()[:300] or "git fetch failed")


def pull_rebase(retake=()) -> tuple:
    """Pull the handoff repository: fetch, then rebase this Mac's commits on the remote's (rebase_fetched). Never call
    it while holding _repo_lock (the rebase takes the notes lock first). -> (ok, the problem when not ok)."""
    ok, problem = fetch_handoff()
    return rebase_fetched(retake) if ok else (False, problem)


def rebase_fetched(retake=()) -> tuple:
    """Bring this Mac's branch onto the remote's commits as last fetched: local git work only, under _rebase_locks, and
    nothing to do (no lock taken) when the remote has no new commit or the branch follows none. This Mac's commits are
    rebased on the remote's in a private checkout (`_rebase`), so the handoff repository's own checkout never goes
    through a rebase: other devkit processes keep reading every file this Mac has, and a file a writer changed but has
    not committed is never stashed, removed or rewritten. Every conflict is settled (`_settle`); a rebase that cannot
    finish falls back to a merge.
    `retake`: item paths (relative) whose change the caller applies again itself. Never call it while holding
    _repo_lock. -> (ok, the problem when not ok)."""
    if core.gitout(HANDOFF, "rev-list", "--count", "HEAD..@{u}") in ("", "0"):
        return True, ""
    with _rebase_locks() as got:
        if not got:
            return False, "another devkit process kept the handoff notes or repository busy"
        recover_rebase("a pull")
        hold_broken_policies(HANDOFF)  # git reset --keep refuses while such a file has a change not committed yet
        return _rebase(retake)


def _private_checkout() -> Path:
    """Where a pull rebases this Mac's commits: a linked worktree of the handoff repository that only the pull uses."""
    return core.STATE / "handoff-sync"


def _drop_private_checkout(tree: Path) -> None:
    """Remove the private checkout, and one a pull left behind when it was killed."""
    core.git(HANDOFF, "worktree", "remove", "--force", "--force", str(tree), timeout=60)
    if tree.exists():
        shutil.rmtree(tree, ignore_errors=True)
    core.git(HANDOFF, "worktree", "prune")


def _rebase(retake) -> tuple:
    """rebase_fetched's work, under _rebase_locks: this Mac's commits rebased on the remote's in the private checkout
    (`_replay`), or merged with them when the rebase cannot finish (`_merge`), then this checkout moved to the result
    (`_move_to`). -> (ok, the problem when not ok)."""
    head, upstream = core.gitout(HANDOFF, "rev-parse", "HEAD"), core.gitout(HANDOFF, "rev-parse", "@{u}")
    if not (head and upstream):
        return False, "the handoff repository has no commit or follows no remote branch"
    if core.gitout(HANDOFF, "rev-list", "--count", f"{upstream}..{head}") == "0":  # nothing of this Mac's to replay
        return _move_to(head, upstream)
    tree = _private_checkout()
    _drop_private_checkout(tree)
    tree.parent.mkdir(parents=True, exist_ok=True)
    rc, out, err = core.git(HANDOFF, "worktree", "add", "-q", "--detach", str(tree), head, timeout=120)
    if rc != 0:
        problem = "a pull of the handoff repository could not prepare its private checkout: " + \
                  ((err or out).strip()[:200] or "git worktree add failed")
        sync_problem(problem, "handoff.pull")
        return False, problem
    try:
        settled_notes, set_aside, duplicates = [], {}, []
        new = _replay(tree, upstream, retake, settled_notes, set_aside, duplicates) or \
            _merge(tree, head, upstream, retake, settled_notes, set_aside, duplicates)
        if not new:
            problem = "a pull of the handoff repository could neither rebase this Mac's commits on the remote's nor " \
                      "merge them; nothing changed here"
            sync_problem(problem, "handoff.pull")
            return False, problem
        ok, problem = _move_to(head, new)
    finally:
        _drop_private_checkout(tree)
    if ok:
        _rewrite_tasks(settled_notes)
        _close_duplicates(duplicates)
    return ok, problem


def _settle_all(tree: Path, retake, merging: bool, settled_notes: list, set_aside: dict,
                duplicates: list = None) -> bool:
    """Settle and stage every file in conflict in the private checkout (`_settle`). `settled_notes` gets the notes
    whose generated blocks were taken whole (_rewrite_tasks writes their tasks block again). -> False when a settled
    file could not be written (a folder in its place): the rebase or merge cannot go on."""
    for rel in _conflicted(tree):
        base, remote, mine = _versions(rel, tree, merging)
        text, problem = _settle(rel, rel in retake, base, remote, mine, set_aside, duplicates)
        if _NOTE_FILE.match(rel) and remote is not None and mine is not None and not problem:
            settled_notes.append(rel)
        if text is None:  # neither side has the file any more
            core.git(tree, "rm", "-q", "--cached", "--ignore-unmatch", "--", rel)
            continue
        try:
            (tree / rel).parent.mkdir(parents=True, exist_ok=True)
            _replace(tree / rel, text)
        except OSError:
            return False
        core.git(tree, "add", "--", rel)
    return True


def _replay(tree: Path, upstream: str, retake, settled_notes: list, set_aside: dict, duplicates: list = None) -> str:
    """Rebase the private checkout's commits (this Mac's) on `upstream`, settling each conflict. -> the rebased
    commit, or "" when the rebase did not finish (it is aborted)."""
    rc, _, _ = core.git(tree, *NO_AUTO_GC, "rebase", "-q", upstream, timeout=60)
    for _ in range(200):  # one round per commit of this Mac that conflicts
        if rc == 0 or not _stopped(tree) or not _conflicted(tree):
            break
        if not _settle_all(tree, retake, False, settled_notes, set_aside, duplicates):
            break
        nothing = core.git(tree, "diff", "--cached", "--quiet")[0] == 0
        rc = core.git(tree, *NO_AUTO_GC, "-c", "core.editor=true", "rebase", "--skip" if nothing else "--continue",
                      timeout=60)[0]
    if _stopped(tree):
        core.git(tree, "rebase", "--abort", timeout=60)
        return ""
    new = core.gitout(tree, "rev-parse", "HEAD")
    finished = rc == 0 and core.git(tree, "merge-base", "--is-ancestor", upstream, new)[0] == 0
    return new if finished else ""


def _merge(tree: Path, head: str, upstream: str, retake, settled_notes: list, set_aside: dict,
           duplicates: list = None) -> str:
    """Merge `upstream` into this Mac's commits in the private checkout, settling each conflict, when the rebase could
    not finish. -> the merge commit, or "" when the merge did not finish either."""
    core.git(tree, "reset", "-q", "--hard", head)
    message = "sync: merge the remote's commits (the rebase of this Mac's could not finish)"
    rc, _, _ = core.git(tree, *NO_AUTO_GC, "merge", "-q", "--no-edit", "-m", message, upstream, timeout=60)
    if rc != 0 and _conflicted(tree) and _settle_all(tree, retake, True, settled_notes, set_aside, duplicates):
        rc = core.git(tree, *NO_AUTO_GC, "commit", "-q", "-m", message, timeout=60)[0]
    new = core.gitout(tree, "rev-parse", "HEAD")
    if rc != 0 or new == head:
        core.git(tree, "merge", "--abort", timeout=60)
        return ""
    return new


def _move_to(head: str, new: str) -> tuple:
    """Move this Mac's branch and checkout from `head` to `new` (git reset --keep): only the files that differ between
    them change, and git changes nothing at all when one of those has a change not committed yet (a writer is at
    work), so a writer's file is never removed or rewritten. -> (ok, the problem when not ok)."""
    if core.gitout(HANDOFF, "rev-parse", "HEAD") != head:
        return False, "the handoff repository got a new commit during the pull; the next sync pulls again"
    rc, out, err = core.git(HANDOFF, "reset", "-q", "--keep", new, timeout=60)
    if rc != 0:
        return False, "a pull of the handoff repository left this Mac's files as they were, since a file it would " \
                      f"change has a change not committed yet; the next sync pulls again ({(err or out).strip()[:160]})"
    return True, ""


def _pushes() -> bool:
    """Does this Mac push the handoff repository (a git repository with a remote, and sync.push on)?"""
    return (HANDOFF / ".git").exists() and bool(core.gitout(HANDOFF, "remote")) and \
        core.CFG.get("sync", {}).get("push", True)


def push_now(retake=()) -> tuple:
    """Pull (rebase), then push, now: the fetch and the push under _repo_lock alone, the rebase under the notes lock
    too (pull_rebase). What a background sync left waiting is committed first (_commit_waiting), so the push carries
    it. -> (ok, the problem when not ok)."""
    with _repo_lock() as got:
        if not got:
            return False, _BUSY
        recover_rebase("a push")
        _commit_waiting()
    ok, problem = pull_rebase(retake)
    return push_handoff() if ok else (False, problem)


POLICY_REFUSED = "refused to push: "


def unpublishable_commits(root: Path) -> list:
    """The team policy files (policy/<name>.json, under any letter case: _is_policy) that a commit of this Mac not
    pushed yet (@{u}..HEAD; every commit when there is no upstream) changes to a version no Mac could load
    (audit.publishable_text, for the name a Mac loads it as): committed by a raw git commit, an import, or an older
    devkit whose push failed, they never went through hold_broken_policies. Every such
    commit counts, not only HEAD's version: a repair on top still publishes the broken text in the history. A merge
    counts for what it changes itself (git's combined diff), so a broken file the remote already has publishes
    nothing new. A deletion publishes nothing broken. One git log reads the policy paths each commit changed, then
    one read per change. When the commits cannot be read (git log fails or gives output that is no commit id and no
    policy file, a policy file the commit holds cannot be read), the push is refused too, with no commit:
    [("policy", the cause, "")], which _refuse_policy_push says in its own words.
    -> [(path, reason, short commit)], oldest first."""
    from . import audit
    has_upstream = core.git(root, "rev-parse", "-q", "--verify", "@{u}")[0] == 0
    rc, log, _ = core.git(root, "log", "-z", "--reverse", "--format=%x01%h", "--name-only", "--no-renames",
                          "--full-history", "--diff-merges=combined", "@{u}..HEAD" if has_upstream else "HEAD",
                          "--", _POLICY_DIR, timeout=120)
    if rc != 0 and core.git(root, "rev-parse", "-q", "--verify", "HEAD")[0] == 0:
        return [("policy", "git log failed", "")]
    out, sha, seen = [], "", set()
    # -z ends every commit id and every name with NUL, which no path can hold. A field is a commit when it begins with
    # \x01 and a name when it begins with "policy" under any letter case (git names only the paths under the
    # pathspec, which folds the case as macOS does), so a name that holds \x01 or copies a commit id stays a name; any
    # other field is output this check cannot read.
    for field in log.split("\0"):
        field = field.lstrip("\n")
        if not field:
            continue
        if field.startswith("\x01"):
            sha = field[1:]
            if not _SHORT_SHA.fullmatch(sha):
                return [("policy", "git log gave a commit id that cannot be read", "")]
            continue
        if not sha or not (_folded(field) == "policy" or _folded(field).startswith("policy/")):
            return [("policy", "git log gave a line that is no commit and no policy file", "")]
        if not _is_policy(field) or (sha, field) in seen:
            continue
        seen.add((sha, field))
        data = _blob(root, f"{sha}:{field}")
        if data is None and core.git(root, "cat-file", "-e", f"{sha}:{field}")[0] == 0:
            return [("policy", f"{field} at commit {sha} could not be read", "")]  # there, but not read
        why = audit.publishable_text(_policy_name(field), data) if data is not None else ""
        if why:
            out.append((field, why, sha))
    return out


_SHORT_SHA = re.compile(r"[0-9a-f]{4,64}")


_AMEND = ("and a repair on top still publishes it, secrets too. Undo the unpushed commits (git reset --soft @{u}); "
          "dev sync recommits the rest and holds the file for repair (dev audit config)")
# what a refusal says before its files: every short copy of it (the saved failure, 300 characters; the session notice,
# 200; dev status, 120) keeps the repair
_REFUSAL_REPAIR = ("a team policy no Mac could load is in an unpushed commit; run git reset --soft @{u}, then dev sync, "
                   "which holds it for repair (dev audit config), as a repair on top still publishes it")
REFUSAL_FILES_SHOWN = 3  # files a refusal names; the rest are counted


def _named(rel: str, sha: str) -> str:
    return f"{rel} (commit {sha})" if sha else rel


def _refuse_policy_push(root: Path, refused) -> str:
    """Record each committed team policy file no Mac could load (a critical, blocked handoff.push), once per file,
    commit and reason (_not_recorded) -> the problem, said at every refusal. The broken text may hold a pasted secret,
    and a repair committed on top would still publish it in the history, so the repair undoes the commits."""
    from . import audit
    unchecked = [why for _, why, sha in refused if not sha]
    if unchecked:  # the check could not run: no file is known broken, so no repair applies
        problem = f"could not check the unpushed commits ({unchecked[0]}); run dev sync again"
        for _ in _not_recorded("refused", root, {"policy": unchecked[0]}):
            audit.record("handoff.push", "policy", f"refused: {problem}", "blocked", severity="warning")
        return POLICY_REFUSED + problem
    now = {_named(rel, sha): (rel, sha, why) for rel, why, sha in refused}
    for key in _not_recorded("refused", root, {k: v[2] for k, v in now.items()}):
        rel, sha, why = now[key]
        text = f"refused: commit {sha} not pushed yet changes it to a version that {why}, so no Mac could load it, " \
               f"{_AMEND}"
        audit.record("handoff.push", rel, text, "blocked", severity="critical")
    named = [f"{_named(rel, sha)} {why}" for rel, why, sha in refused]
    more = len(named) - REFUSAL_FILES_SHOWN
    return f"{POLICY_REFUSED}{_REFUSAL_REPAIR}; {len(named)} file(s): " + "; ".join(named[:REFUSAL_FILES_SHOWN]) + \
        (f"; and {more} more" if more > 0 else "")


def refusal_pairs(root: Path) -> list:
    """What a refused push is about, to tell one refusal from another (cli._refused_again): [[file (commit), reason],
    …], sorted. The refusal's text is cut short where it is saved, so a new file past the cut would read as the same
    refusal."""
    return sorted([_named(rel, sha), why] for rel, why, sha in unpublishable_commits(root))


def push_handoff(timeout: int = 60) -> tuple:
    """Push the handoff repository's commits (the network), under _repo_lock alone. Refused, and recorded, while a
    commit not pushed yet leaves a team policy file that no Mac could load (unpublishable_commits): pushed, it would
    make every Mac withhold text. -> (ok, the problem when not ok; POLICY_REFUSED starts a refusal)."""
    with _repo_lock() as got:
        if not got:
            return False, _BUSY
        refused = unpublishable_commits(HANDOFF)
        if refused:
            return False, _refuse_policy_push(HANDOFF, refused)
        _not_recorded("refused", HANDOFF, {})  # the same refusal later is recorded again
        rc, _, err = core.git(HANDOFF, "push", "-q", timeout=timeout)
        return rc == 0, (err.strip()[:300] if rc else "")


def _commit(paths, message: str, push: bool = True, wait: bool = False):
    """One commit per change (the audit trail); push in the background unless `wait` (push now)."""
    if not (HANDOFF / ".git").exists():
        _unmark_writing(paths)
        return True
    rel = [str(Path(p).relative_to(HANDOFF)) for p in paths]
    with _repo_lock() as got:
        try:
            if got:
                recover_rebase("a commit", keep=paths)
            core.git(HANDOFF, "add", "--", *rel)
            rc, _, _ = core.git(HANDOFF, "diff", "--cached", "--quiet")
            if rc != 0:
                core.git(HANDOFF, *NO_AUTO_GC, "commit", "-q", "-m", message, "--", *rel)
                from . import audit
                audit.record("handoff." + (rel[0].split("/")[0] if rel else "write"), ", ".join(rel)[:300], message)
        finally:
            _unmark_writing(paths)
    if not push or not _pushes():
        return True
    if os.environ.get("DEVKIT_NO_AUTOSYNC") and not wait:  # bulk operations push once at the end
        return True
    if wait:
        return push_now()[0]
    request_sync(message[:80], delay=10)
    return True


SYNC_PENDING = core.STATE / "sync.pending"


def request_sync(reason: str = "", delay: int = 15):
    """Near-real-time handoff sync: one queued background run; events inside the delay share it."""
    if os.environ.get("DEVKIT_NO_AUTOSYNC") or os.environ.get("DEVKIT_JOB") == "sync":
        return False
    now = time.time()
    try:
        SYNC_PENDING.parent.mkdir(parents=True, exist_ok=True)
        if SYNC_PENDING.exists() and now - SYNC_PENDING.stat().st_mtime < 120:
            with SYNC_PENDING.open("a") as fh:  # a run is already queued: it will carry this change too
                fh.write(reason[:120] + "\n")
            return False
        SYNC_PENDING.write_text(reason[:120] + "\n")
    except OSError:
        pass
    import subprocess
    import sys
    log = core.STATE / "logs" / "sync.log"
    try:
        out = open(log, "a")
    except OSError:
        out = subprocess.DEVNULL
    try:
        from . import identity
        subprocess.Popen([sys.executable, "-I", "-S", str(core.release_home() / "bin" / "dev"), "sync", "--quiet",
                          "--offline", "--delay", str(delay)], stdin=subprocess.DEVNULL, stdout=out, stderr=out,
                         start_new_session=True, close_fds=True,  # isolated, as its shebang runs it
                         env=identity.detached_env())  # a detached worker acts for no call
    finally:
        if out is not subprocess.DEVNULL:
            out.close()  # the child holds its own copy of the log
    return True


def _commit_waiting() -> None:
    """Commit what a background sync left waiting in the handoff repository (cli.commit_waiting), before a pull that
    cannot wait: the pull's `git reset --keep` changes nothing while a file it would change has a change not
    committed yet. Under _repo_lock."""
    from . import cli
    cli.commit_waiting(HANDOFF)


def pull(retake=()) -> bool:
    """Bring the remote's changes to this Mac (`pull_rebase`), after aborting a rebase left stopped and committing
    what a background sync left waiting (_commit_waiting). -> whether the repository is now up to date with the
    remote (True when it has none)."""
    if not (HANDOFF / ".git").exists():
        return True
    with _repo_lock() as got:
        if not got:
            return False
        recover_rebase("a pull")
        if not core.gitout(HANDOFF, "remote"):
            return True
        _commit_waiting()
    return pull_rebase(retake)[0]  # after _repo_lock is released: the rebase takes the notes lock first


# --------------------------------------------------------------------------- operations

def _touch(it: dict, a: dict, op: str, why: str = "", detail: str = ""):
    m = it["meta"]
    m["version"] = int(m.get("version") or 1) + (0 if op == "create" else 1)
    m["updated"], m["updated_by"] = now_iso(), f"{a['user']}@{a['host']}"
    entry = f"v{m['version']} · {now_iso()} · {actor_str(a)} · {op}" + (f": {detail}" if detail else "") + \
        (f" — why: {why}" if why else "")
    it["changelog"].insert(0, entry)


def task_body(kind: str, why: str = "", done=None) -> str:
    """A structured body for a new work item: the type's template with the reason and acceptance criteria filled in,
    and only the sections that hold text (an unfilled one reads as an empty template on the board)."""
    f = core.DEVKIT_HOME / "templates" / "tasks" / f"{kind}.md"
    text = f.read_text().strip() if f.exists() else _BARE_TEMPLATE
    if why:
        text = re.sub(r"(## (Why|Context|Question|Symptom)\n\n?)_[^\n]*_", lambda m: m.group(1) + why, text, count=1)
    if done:
        crit = "\n".join(f"- [ ] {d}" for d in done)
        text = re.sub(r"(## Done when\n\n?)(- \[ \] [^\n]*\n?)+", lambda m: m.group(1) + crit + "\n", text, count=1)
    return shown_body(text)


_BARE_TEMPLATE = "## Done when\n- [ ] _Acceptance criterion, testable._"  # when the type has no template file
# How the task templates (templates/tasks/*.md) mark text to fill in: a whole line in italics, after a list marker or
# an empty box and a `Label:`: `_What happens, where, since when._`, `1. _…_`, `- [ ] _Acceptance criterion._`,
# `- Expected: _…_`. It picks the placeholder lines out of the templates only; a body is matched against those lines.
_TEMPLATE_PLACEHOLDER = re.compile(r"^\s*(?:[-*]\s+(?:\[ \]\s+)?|\d+\.\s+)?(?:[A-Za-z][\w /.-]{0,30}:\s+)?_[^\n]*_\s*$")
_PLACEHOLDERS: dict = {}  # templates folder -> its placeholder lines


def _placeholders() -> frozenset:
    """The task templates' placeholder lines, stripped, exactly as the templates write them."""
    folder = core.DEVKIT_HOME / "templates" / "tasks"
    if str(folder) not in _PLACEHOLDERS:
        lines = _BARE_TEMPLATE.splitlines()
        for f in sorted(folder.glob("*.md")):
            try:
                lines += f.read_text().splitlines()
            except (OSError, UnicodeDecodeError):
                continue
        _PLACEHOLDERS[str(folder)] = frozenset(ln.strip() for ln in lines if _TEMPLATE_PLACEHOLDER.match(ln))
    return _PLACEHOLDERS[str(folder)]


def shown_body(body: str) -> str:
    """An item's body without the sections that hold only template placeholders (and the blank lines they leave).
    A placeholder is a template's line exactly as the template writes it: a line a person wrote in italics, or a box
    they checked, is the item's text. For reading: the item's file keeps its body as written."""
    placeholders = _placeholders()

    def filled(part: str) -> bool:
        text = part.partition("\n")[2] if part.startswith("## ") else part  # a section's text, under its heading
        return any(ln.strip() and ln.strip() not in placeholders for ln in text.splitlines())
    kept = [p.strip() for p in re.split(r"(?m)^(?=## )", body or "") if filled(p)]
    return re.sub(r"\n{3,}", "\n\n", "\n\n".join(kept)).strip()


def create(scope: str, title: str, kind="task", bucket="next", priority="normal", body="", why="", a=None,
           links=None, due="") -> dict:
    a = a or actor()
    if kind not in TYPES:
        raise ValueError(f"type must be one of {', '.join(TYPES)}")
    iid = new_id(kind, scope)
    it = {"meta": {"id": iid, "type": kind, "title": title.strip(), "scope": scope, "status": "todo",
                   "bucket": bucket, "priority": priority, "assignee": "", "claimed_by": "", "claimed_at": "",
                   "lock_expires": "", "due": due, "links": links or [], "version": 1, "created": now_iso(),
                   "created_by": f"{a['user']}@{a['host']}"}, "body": body, "changelog": []}
    _touch(it, a, "create", why, f"{kind} “{title.strip()}” in {bucket}")
    p = item_path(scope, iid)
    p.parent.mkdir(parents=True, exist_ok=True)
    write_record(p, render(it))
    it["path"] = p
    _commit([p], f"{iid}: create {kind} “{title.strip()[:60]}” ({actor_str(a)})" + (f" — {why}" if why else ""))
    return it


def lock_holder(it: dict):
    """-> (holder string, expired?) or (None, False)."""
    m = it["meta"]
    if not m.get("claimed_by"):
        return None, False
    return m["claimed_by"], parse_iso(m.get("lock_expires")) < time.time()


def _owned_by(it: dict, a: dict) -> bool:
    holder, expired = lock_holder(it)
    return not holder or expired or mine(holder, a, _claimed_at(it))


def _claimed_at(it: dict):
    """When the item's lock was taken (seconds), or None when the item does not say."""
    return parse_iso(it["meta"].get("claimed_at")) or None


def check(it: dict, op: str, why: str = "", a=None, status: str = None) -> None:
    """Refuse (ValueError) what a write refuses on item `it` as it stands: a missing reason, a closed item for a write
    that applies to open ones (a closed item keeps the state it was closed in), an open one for reopen, and a lock
    someone else holds. `op`: claim; release (to `status`, when given); reopen; or an update op. Each write runs it on
    the item it changes (claim and release on the item as the remote has it: _push_change), and dev task on every
    item it names before it changes the first one."""
    a = a or actor()
    iid, state = it["meta"].get("id"), it["meta"].get("status") or "todo"
    holder, _ = lock_holder(it)
    if op == "claim":
        _refuse_closed(it, "start")
        if not _owned_by(it, a):
            raise ValueError(f"{iid} is already claimed by {holder} (until {it['meta'].get('lock_expires')})")
        return
    if op == "release":
        if status:  # without a status it only frees a lock, which a closed item may still hold
            _refuse_closed(it, status)
        if not _owned_by(it, a):
            raise ValueError(f"{iid} is claimed by {holder}; only they (or an expired lock) can release it")
        return
    if op == "reopen":
        if not (why or "").strip():
            raise ValueError("reopening a finished item needs its reason: --why \"…\"")
        if it["meta"].get("status") not in ("done", "cancelled"):
            raise ValueError(f"{iid} is {it['meta'].get('status')}, not finished: there is nothing to reopen")
    if op in NEEDS_WHY and not why.strip():
        raise ValueError(f"`{op}` changes the scope or plan: give the reason with --why \"…\" (recorded in the "
                         f"item's changelog and the commit)")
    if op in OPEN_ONLY:
        _refuse_closed(it, op)
    if op == "unblock" and state != "blocked":
        raise ValueError(f"{iid} is {state}, not blocked: there is nothing to unblock")
    if op != "comment" and not _owned_by(it, a):
        raise ValueError(f"{iid} is claimed by {holder} until {it['meta'].get('lock_expires')}; "
                         f"coordinate with them or wait for the lock to expire")


def update(it: dict, op: str, why: str = "", a=None, **changes) -> dict:
    a = a or actor()
    check(it, op, why, a)
    detail = ", ".join(f"{k}={v}" for k, v in changes.items() if k not in ("body",)) + \
        (" (body edited)" if "body" in changes else "")
    edited = (it.get("body") or "").splitlines() if "body" in changes else []
    if "title" in changes:
        edited.append(f"# {it['meta'].get('title') or it.get('title')}")
    for k, v in changes.items():
        if k == "body":
            it["body"] = v
        elif k == "title":
            it["meta"]["title"] = v
        else:
            it["meta"][k] = v
    _touch(it, a, op, why, detail)
    write_record(it["path"], render(it), edited)
    _commit([it["path"]], f"{it['meta']['id']}: {op}{(' ' + detail) if detail else ''} ({actor_str(a)})"
            + (f" — {why}" if why else ""))
    return it


def _has_entry(it: dict, entry: str) -> bool:
    """Does the item's changelog have `entry`, whatever its version number (a merge renumbers it)?"""
    want = _VERSION.sub("", entry, count=1)
    return any(_VERSION.sub("", e, count=1) == want for e in it.get("changelog") or [])


def _on_remote(path: Path):
    """The item as this Mac last pushed or fetched it from the remote, or None."""
    rc, out, _ = core.git(HANDOFF, "show", f"@{{u}}:{Path(path).relative_to(HANDOFF)}")
    return parse(out + "\n") if rc == 0 else None


def _gone(iid: str) -> ValueError:
    return ValueError(f"{iid} is no longer in the handoff repository: another Mac removed it, or a sync took it away. "
                      f"Nothing was written: `dev sync`, then `dev task show {iid}` says where it went")


def _where_now(path: Path, iid: str) -> Path:
    """An item's file now: where it was, else where a pull moved it (another folder of items/). ValueError (_gone)
    when it is in none."""
    if path.is_file():
        return path
    moved = sorted(ITEMS.rglob(f"{iid}.md")) if ITEMS.is_dir() else []
    if not moved:
        raise _gone(iid)
    return moved[0]


def _push_change(path: Path, change, what: str, must_reach: bool) -> dict:
    """Apply `change` to the item at `path`, commit it and push it now. `change(item)` checks the item as it is and
    changes it (ValueError when it may not) -> the commit message. When another Mac pushed a change to the item
    first and the two cannot be merged, the item is read again as the remote has it and `change` applied again, so
    its checks run on the remote's version: a lock taken there first refuses this one. On this Mac the read, the
    change and the commit hold the item's lock (record_lock), so two sessions changing it at once take turns and the
    second one's checks see the first one's change. `must_reach`: raise when the
    change is not on the remote after three tries (it stays committed here, and `dev sync` pushes it later); without
    a remote the commit is the whole change. -> the item."""
    path, iid = Path(path), Path(path).stem
    remote, rel = _pushes(), str(path.relative_to(HANDOFF))
    entry, problem = None, ""
    for attempt in range(3):
        if remote and attempt == 0:
            pull(retake=[rel])
        # a pull may have moved the item to another folder, or taken it away: the first one above, or the one each
        # push_now below makes before the next try
        path = _where_now(path, iid)
        rel = str(path.relative_to(HANDOFF))
        with record_lock(path):  # another session of this Mac changing the item waits, then checks this change
            try:
                it = load(path)
            except FileNotFoundError:
                raise _gone(iid) from None
            if entry is None or not _has_entry(it, entry):
                message = change(it)
                entry = it["changelog"][0]
                write_record(path, render(it))
                _commit([path], message, push=False)
        if not remote:
            return it
        ok, problem = push_now(retake=[rel])
        there = _on_remote(path) if ok else None
        if there is not None and _has_entry(there, entry):
            return load(path)
    if must_reach:
        raise ValueError(f"{it['meta']['id']}: {what} did not reach the remote ({problem or 'the push did not take it'}),"
                         f" so other Macs do not see it. It is committed on this Mac and `dev sync` pushes it when the "
                         f"remote answers; run the command again to confirm it.")
    return load(path)


def _refuse_closed(it: dict, what: str) -> None:
    """A closed item keeps the state it was closed in: starting it, releasing it to todo or closing it again needs
    dev task reopen first (ValueError)."""
    iid, status = it["meta"].get("id"), it["meta"].get("status") or "todo"
    if status not in OPEN:
        raise ValueError(f"{iid} is {status}: `{what}` applies to open items; if work is left, reopen it first: "
                         f"dev task reopen {iid} --why \"<what is left>\"")


def claim(it: dict, a=None, hours: float = None, why: str = "", branch: str = "") -> dict:
    """Take the lock: pull first, then push at once so other Macs see it; it reports success only when the lock is on
    the remote (a handoff repository without a remote: when it is committed). `branch`: the branch the work happens
    on, kept as `branch:<name>` in the item's links (the private handoff), so task ids never go into branch names
    and the branch map still finds the task."""
    a = a or actor()
    hours = hours or float(core.CFG.get("work", {}).get("lock_hours", 8))

    def take(it):
        check(it, "claim", a=a)
        m = it["meta"]
        m["claimed_by"] = actor_str(a)
        m["claimed_at"] = now_iso()
        m["lock_expires"] = now_iso(time.time() + hours * 3600)
        if m.get("status") == "todo":
            m["status"], m["bucket"] = "doing", "now"
        m["assignee"] = m.get("assignee") or a["user"]
        links = [x for x in (m.get("links") or []) if x]
        if branch and f"branch:{branch}" not in links:
            m["links"] = links + [f"branch:{branch}"]
        _touch(it, a, "claim", why, f"lock until {m['lock_expires']}" + (f", on {branch}" if branch else ""))
        return f"{m['id']}: claim by {actor_str(a)}"

    return _push_change(it["path"], take, "the lock", must_reach=True)


def reopen(it: dict, why: str, a=None) -> dict:
    """A finished or cancelled item goes back to work (todo), with its reason in the changelog and the commit (update
    refuses an item that is not finished, or no reason: check)."""
    return update(it, "reopen", why=why or "", a=a, status="todo")


def release(it: dict, a=None, why: str = "", status: str = None) -> dict:
    """Give the lock back (and set `status`, such as done), pushed at once. When the push cannot reach the remote the
    change stays committed here for `dev sync`: finishing work does not need the network."""
    a = a or actor()

    def give_back(it):
        check(it, "release", a=a, status=status)
        m = it["meta"]
        m["claimed_by"] = m["claimed_at"] = m["lock_expires"] = ""
        if status:
            m["status"] = status
        _touch(it, a, "release" if not status else status, why)
        return f"{m['id']}: {'release' if not status else status} ({actor_str(a)})" + (f" — {why}" if why else "")

    return _push_change(it["path"], give_back, f"the {status or 'release'}", must_reach=False)


def _report_skipped(job: str, op: str, skipped: list) -> None:
    """A lock job leaves an item it cannot rewrite (RecordLossError) as it is. Say so where someone will see it: a
    warning on stderr, which is the sync's log when the job runs in the background, and an audit record kept at every
    audit level (`dev audit --action handoff.record-skipped`): the file, and `<item id>: <op>`. Neither quotes the
    item: the background sync keeps its last log line as the job's audit detail, so the warning names the file and
    the number of lines, and `dev task show` shows them."""
    if not skipped:
        return
    from . import audit, ui
    for err in skipped:
        try:
            target = str(err.path.relative_to(HANDOFF))
        except ValueError:
            target = str(err.path)
        ui.warn(f"{job}: left {core.tilde(err.path)} as it is: it would drop {len(err.lost)} line(s) that the job does "
                f"not change; `dev task show {err.path.stem}` shows the item. See “devkit refused to write a task or "
                f"plan file” in docs/troubleshooting.md.")
        audit.record("handoff.record-skipped", target, f"{err.path.stem}: {op}", outcome="blocked")


def _links(it: dict) -> list:
    links = it["meta"].get("links") or []
    return [x.strip() for x in links.strip("[]").split(",")] if isinstance(links, str) else list(links)


def _live_branches(sessions) -> set:
    """(project, branch) of each live session: the branches someone is working on now."""
    return {(s.get("project"), s.get("branch")) for s in sessions or []
            if s.get("active") and s.get("project") and s.get("branch")}


def _renewal_due(it: dict, a: dict, live: set, hours: float) -> bool:
    """Whether renew_locks extends this item's lock now: open (a done or cancelled item needs no lock kept alive),
    locked by `a` and not expired, on a branch a live session works on, with less than half of `hours` left."""
    if (it["meta"].get("status") or "todo") not in OPEN:
        return False
    holder, expired = lock_holder(it)
    working = any((it["scope"], ln[len("branch:"):]) in live for ln in _links(it) if ln.startswith("branch:"))
    return bool(holder and not expired and working and mine(holder, a, _claimed_at(it))
                and parse_iso(it["meta"]["lock_expires"]) - time.time() < hours * 1800)


def renew_locks(a=None, hours: float = None, sessions=None) -> int:
    """Extend the locks this actor holds on open items (OPEN) linked to a branch (`branch:<name>`, set by `claim`)
    that one of the live sessions on this machine is on now; a done or cancelled item's lock is never renewed.
    `sessions`: `registry.live_sessions()` (read when None). Any other lock is left to run out after
    `work.lock_hours`, and `expire_locks` then sends its item back to todo."""
    a = a or actor()
    hours = hours or float(core.CFG.get("work", {}).get("lock_hours", 8))
    if sessions is None:
        from .registry import live_sessions
        sessions = live_sessions()
    live = _live_branches(sessions)
    me = f"{a['user']}@{a['host']}"
    changed, skipped = [], []
    for it in all_items():
        if not _renewal_due(it, a, live, hours):
            continue
        # read again under the item's lock, then write: a change another session made since the listing stays, and
        # a writer from an older read never puts its values back over this one
        try:
            with record_lock(it["path"]):
                cur = dict(load(it["path"]), scope=it["scope"])
                if not _renewal_due(cur, a, live, hours):
                    continue
                # only the expiry: a holder under a former name stays as written, so an older devkit session still
                # running on this Mac keeps its own lock (the rename waits for the contract step)
                cur["meta"]["lock_expires"] = now_iso(time.time() + hours * 3600)
                write_record(cur["path"], render(cur))
        except FileNotFoundError:
            continue
        except RecordLossError as e:
            skipped.append(e)
            continue
        changed.append(it["path"])
    if changed:
        _commit(changed, f"renew {len(changed)} lock(s) held by {me}")
    _report_skipped("lock renewal", "lock-renewal-skipped", skipped)
    return len(changed)


def expire_locks() -> list:
    """Release expired locks (run by the hourly sync on any machine). A doing item goes back to todo, so nobody's
    board shows work in progress that nobody holds; a blocked item stays blocked. One commit for all."""
    out, skipped, back = [], [], 0
    for it in all_items():
        holder, expired = lock_holder(it)
        if holder and expired:
            m = it["meta"]
            doing = m.get("status") == "doing"
            it["changelog"].insert(0, f"v{m['version'] + 1} · {now_iso()} · devkit · lock of {holder} expired at "
                                      f"{m.get('lock_expires')}" + (": back to todo" if doing else ""))
            m["version"] += 1
            m["claimed_by"] = m["claimed_at"] = m["lock_expires"] = ""
            if doing:
                m["status"] = "todo"
            try:
                write_record(it["path"], render(it))
            except RecordLossError as e:
                skipped.append(e)
                continue
            out.append(it["path"])
            back += 1 if doing else 0
    if out:
        _commit(out, f"release {len(out)} expired lock(s)" + (f", {back} item(s) back to todo" if back else ""),
                push=False)
    _report_skipped("expired-lock release", "lock-release-skipped", skipped)
    return out


# --------------------------------------------------------------------------- items of merged branches

OPEN = ("todo", "doing", "blocked")


def _linked_at(it: dict, branch: str) -> float:
    """When the item was tied to `branch`: the oldest changelog entry that links it (a claim `on <branch>`, a
    `branch:<branch>` link), else its claim, else its creation. Seconds since the epoch."""
    names = re.compile(r"(?:, on |branch:)" + re.escape(branch) + r"(?![\w./-])")
    for entry in reversed(it.get("changelog") or []):
        parts = entry.split(" · ")
        if len(parts) > 1 and names.search(entry):
            return parse_iso(parts[1])
    m = it["meta"]
    return parse_iso(m.get("claimed_at") or m.get("created") or "")


def linked_open(scope: str, branches) -> list:
    """The open items of `scope` linked to one of `branches` (`branch:<name>`, set by `claim`): [(item, branch)].
    `branches` may map each name to its merge ({"at": seconds since the epoch, …}): a merge older than the item's link
    to the branch was an earlier use of the same name, and does not count for the item."""
    want = branches if isinstance(branches, dict) else dict.fromkeys(branches or (), None)
    out = []
    for it in all_items(scope):
        if it["meta"].get("status") not in OPEN:
            continue
        for ln in _links(it):
            name = ln[len("branch:"):]
            if not ln.startswith("branch:") or name not in want:
                continue
            at = (want[name] or {}).get("at")
            if at and at < _linked_at(it, name):
                continue
            out.append((it, name))
            break
    return out


def linked_branches(scope: str) -> list:
    """The branches the open items of `scope` are linked to."""
    return sorted({ln[len("branch:"):] for it in all_items(scope) if it["meta"].get("status") in OPEN
                   for ln in _links(it) if ln.startswith("branch:")})


def link_new_branch(scope: str, branch: str, a=None) -> str:
    """A branch was just created in `scope`'s repository: when the person holds a live lock on exactly one open item
    of `scope` that no branch is linked to (claimed on the default branch, or before the branch existed), link it
    (`branch:<branch>`), so its lock renews while they work there and the merge closes it. -> the line to print:
    what was linked, how to choose when several items qualify, or "" when none does."""
    a = a or actor()
    held = [it for it in all_items(scope) if it["meta"].get("status") in OPEN
            and (lock_holder(it)[0] or "").split("@")[0] == a["user"] and not lock_holder(it)[1]
            and not any(ln.startswith("branch:") for ln in _links(it))]
    if len(held) > 1:
        return (f"{len(held)} items you hold have no branch ({', '.join(it['meta']['id'] for it in held[:5])}): run "
                f"`dev task start <id>` on {branch} for the one it is for")
    if not held:
        return ""
    it = held[0]
    done = _apply([(it, "link", f"branch:{branch}, created while it was claimed",
                    {"links": _links(it) + [f"branch:{branch}"]})], a, "branch link", "branch-link-skipped",
                  lambda n: f"{it['meta']['id']}: link branch:{branch}")
    if not done:
        return ""
    return (f"linked {it['meta']['id']} “{it['meta'].get('title')}” to {branch}: its lock renews while you work there, "
            f"and the merge closes it")


def _apply(changes, a: dict, job: str, op: str, message) -> list:
    """Write each (item, op, detail, meta changes) through `write_record`, then one commit whose message is
    `message(<items written>)`. An item the write would shrink is left as it is and reported (`_report_skipped`).
    -> the written items."""
    done, skipped = [], []
    for it, verb, detail, meta in changes:
        it["meta"].update(meta)
        _touch(it, a, verb, detail=detail)
        try:
            write_record(it["path"], render(it))
        except RecordLossError as e:
            skipped.append(e)
            continue
        done.append(it)
    if done:
        _commit([it["path"] for it in done], message(len(done)) + f" ({actor_str(a)})")
    _report_skipped(job, op, skipped)
    return done


UNLOCK = {"claimed_by": "", "claimed_at": "", "lock_expires": ""}


def close_merged(scope: str, branch: str, detail: str, a=None) -> list:
    """After `branch` is merged, every open item of `scope` linked to it is done and its lock cleared, whoever holds
    it: the work landed. `detail` says where (`merged in PR #7 (abc1234)`) and goes in each changelog line. One
    commit. -> the closed items."""
    a = a or actor()
    changes = [(it, "done", detail, dict(UNLOCK, status="done")) for it, _ in linked_open(scope, [branch])]
    return _apply(changes, a, "merge", "merge-close-skipped", lambda n: f"close {n} item(s) of {branch}: {detail}")


def normal_title(title: str) -> str:
    """A title for comparison: lower case, words only (`Add the CSV export.` and `add the  csv export` match)."""
    return " ".join(re.sub(r"[^\w]+", " ", (title or "").lower()).split())


def _brief(it: dict, **extra) -> dict:
    m = it["meta"]
    return dict({"id": m.get("id"), "title": m.get("title") or it.get("title"), "status": m.get("status")}, **extra)


def reconcile(scope: str, merged: dict, apply: bool = False, a=None) -> dict:
    """What is stale in `scope`'s items: doing items without a live lock, open items linked to a branch in `merged`
    (branch -> {"sha", "pr"}: the merges into the default branch, `gitx.merged_into_default`), and items that share a
    normalized title (open ones, with any done one of the same title). `apply` closes the merged ones (done, with
    the merge commit as evidence) and sends the lockless doing ones back to todo, each with a changelog line, in one
    commit; the same titles are only reported. Without `apply` nothing is written.
    -> {"scope", "lockless_doing", "merged", "duplicates", "changed": the ids written}"""
    items = all_items(scope)
    shipped = linked_open(scope, merged)
    closing = {it["meta"]["id"] for it, _ in shipped}
    lockless = [it for it in items if it["meta"].get("status") == "doing" and it["meta"]["id"] not in closing
                and (not lock_holder(it)[0] or lock_holder(it)[1])]
    groups = {}
    for it in items:
        if it["meta"].get("status") != "cancelled" and normal_title(it["meta"].get("title")):
            groups.setdefault(normal_title(it["meta"].get("title")), []).append(it)
    dups = [g for g in groups.values() if len(g) > 1 and any(i["meta"].get("status") in OPEN for i in g)]
    report = {"scope": scope, "lockless_doing": [_brief(it) for it in lockless],
              "merged": [_brief(it, branch=b, commit=merged[b]["sha"], pr=merged[b].get("pr")) for it, b in shipped],
              "duplicates": [[_brief(it) for it in g] for g in dups], "changed": []}
    if not apply:
        return report
    a = a or actor()
    changes = [(it, "done", f"{b} merged in {merged[b]['sha'][:7]}" +
                (f" (PR #{merged[b]['pr']})" if merged[b].get("pr") else ""), dict(UNLOCK, status="done"))
               for it, b in shipped]
    changes += [(it, "todo", "doing without a lock: back to todo", dict(UNLOCK, status="todo")) for it in lockless]
    written = _apply(changes, a, "reconcile", "reconcile-skipped",
                     lambda n: f"reconcile {n} item(s): {len(shipped)} merged, {len(lockless)} back to todo")
    report["changed"] = [it["meta"]["id"] for it in written]
    return report


# --------------------------------------------------------------------------- sessions log and presence

def _append_session(f: Path, scope: str, month: str, line: str) -> None:
    """Append one line to the month's log, starting the file with its heading; the caller holds its record_lock."""
    if not f.exists():
        core.replace_text(f, f"# Sessions · {scope} · {month}\n\n")
    with f.open("a") as fh:
        fh.write(f"- {line}\n")


def log_session(scope: str, line: str):
    """Append-only, one file per scope and month (merge=union): concurrent machines never conflict. On this Mac the
    append holds the month file's lock (record_lock), so a session that rewrites its own line at the same moment
    (replace_session_line) never writes over this one. -> the month's file."""
    month = time.strftime("%Y-%m")
    f = SESSIONS / scope / f"{month}.md"
    f.parent.mkdir(parents=True, exist_ok=True)
    with record_lock(f):
        _append_session(f, scope, month, line)
    return f


def replace_session_line(scope: str, key: str, line: str):
    """One session's line in the month's log, which the Stop hook rewrites on every turn: the lines that carry `key`
    (the session's marker, such as `<!-- s:<id> -->`) become `- <line>`, in place; with none, the line is appended
    (log_session). The read and the rewrite hold the same lock as log_session's appends, and the rewrite replaces the
    file in one step, so lines other sessions append meanwhile are never lost. -> the month's file."""
    month = time.strftime("%Y-%m")
    f = SESSIONS / scope / f"{month}.md"
    f.parent.mkdir(parents=True, exist_ok=True)
    with record_lock(f):
        text = f.read_text() if f.exists() else ""
        if key not in text:
            _append_session(f, scope, month, line)
            return f
        new = "\n".join(f"- {line}" if key in ln else ln for ln in text.splitlines()) + "\n"
        if new != text:
            core.replace_text(f, new)
    return f


def recent_sessions(scope: str, limit: int = 12) -> list:
    d = SESSIONS / scope
    out = []
    if d.exists():
        for f in sorted(d.glob("*.md"), reverse=True):
            lines = [ln[2:] for ln in f.read_text().splitlines() if ln.startswith("- ")]
            out += list(reversed(lines))
            if len(out) >= limit:
                break
    return out[:limit]


RUN_TEXT = ("goal", "state", "headline", "last", "next")  # what run_summary keeps of a run brief, as it is
RUN_NUMBERS = ("step", "steps", "estimate", "started", "updated", "eta_min", "eta_lo", "eta_hi", "active_min",
               "wall_min", "pace")
CURRENT_SHOWN = 3  # steps running now that presence names


def run_summary(brief):
    """What presence publishes of a session's run (progress.brief): its goal and state, the step counts (done, that
    count, skipped), the steps running or blocked now (at most CURRENT_SHOWN, by name; `current_more` counts the
    rest), how many crew lanes work (`crew`), and the ETA. Never the whole plan or the lanes: a run of 60 steps made
    one Mac's presence 49 KB, and above 256 KB another Mac's dashboard hides it. `plan` keeps only the current steps,
    in the shape older dashboards read. None when the session has no run."""
    if not isinstance(brief, dict):
        return None
    plan = [s for s in brief.get("plan") or [] if isinstance(s, dict)]
    states = Counter(s.get("state") for s in plan)
    now = [s for s in plan if s.get("state") in ("running", "blocked")]
    out = {k: brief[k][:200] if isinstance(brief[k], str) else brief[k] for k in RUN_TEXT if k in brief}
    out.update({k: brief[k] for k in RUN_NUMBERS if k in brief})
    out.update(steps_done=states["done"], steps_total=len(plan) - states["skipped"], steps_skipped=states["skipped"],
               current=[str(s.get("name") or "")[:120] for s in now[:CURRENT_SHOWN]],
               current_more=max(0, len(now) - CURRENT_SHOWN),
               crew=sum(1 for g in brief.get("agents") or [] if isinstance(g, dict) and g.get("state") == "running"),
               plan=[dict({k: s.get(k) for k in ("state", "est", "min", "owner")}, name=str(s.get("name") or "")[:120])
                     for s in now[:CURRENT_SHOWN]])
    return out


PRESENCE_HEARTBEAT = 600  # seconds: presence whose sessions and locks stand still is written again after this
_PRESENCE_SESSION = ("agent", "started", "project", "branch", "active")  # what the team sees change at once


def _presence_now(d: dict) -> tuple:
    """The part of a presence record another Mac must see at once: who and where, each session by the fields of
    _PRESENCE_SESSION, and the locks. A session's status line, last seen time, turn, subagents and run summary are
    left out: they change on most syncs and wait for the heartbeat."""
    sessions = sorted(json.dumps({k: s.get(k) for k in _PRESENCE_SESSION}, sort_keys=True, default=str)
                      for s in d.get("sessions") or [] if isinstance(s, dict))
    return {k: d.get(k) for k in ("user", "host", "label", "locks", "devkit")}, sessions


def installed_devkit() -> str:
    """The devkit this Mac runs: the release its hooks run, else (nothing pinned) this copy's version."""
    return str(core.pinned_release().get("version") or core.VERSION)


def older_devkits(team_: list) -> dict:
    """{id(record): the version it runs, or "" when it names none} of the Macs in `team_` (team()) on an older devkit
    than this one. Presence names its version since the release that added this, so a record without one comes from
    an older devkit. What another Mac wrote as its version counts only when it is one."""
    mine_ = core.version_key(installed_devkit())
    out = {}
    for d in team_:
        said = d.get("devkit")
        key = core.version_key(said) if isinstance(said, str) and len(said) <= 40 else None
        if mine_ and (key is None or key < mine_):
            out[id(d)] = ".".join(map(str, key)) if key else ""
    return out


def write_presence(sessions: list, a=None):
    """presence/<user>@<host>.json: this machine's tracked sessions, each with its `active` flag (a session still
    tracked a while after its agent stopped is not active) and a summary of its run (run_summary), and held locks
    (written only by this machine). `host` is the machine id; the hostname is never published (the handoff is
    shared and keeps its history, and a hostname often names the person), so another Mac shows this one as
    `user@<machine id>`. `devkit` is the version this Mac runs (older_devkits reads it). This Mac's presence files from before the machine id go (_drop_former_presence).
    Written when a session starts or ends, or changes project, branch or `active`, or a lock changes; any other change
    (status line, last seen, run summary) only once the file is PRESENCE_HEARTBEAT seconds old. -> whether a file was
    written or removed (the sync commits it)."""
    a = a or actor("human")
    me = f"{a['user']}@{a['host']}"
    dropped = _drop_former_presence(a)
    held = [{"id": i["meta"]["id"], "title": i["meta"]["title"], "scope": i["scope"],
             "until": i["meta"]["lock_expires"]} for i in all_items()
            if mine(i["meta"].get("claimed_by"), a, _claimed_at(i)) and not lock_holder(i)[1]]
    data = {"user": a["user"], "host": a["host"], "devkit": installed_devkit(), "updated": now_iso(),
            "sessions": [dict({k: s.get(k) for k in ("agent", "project", "branch", "started", "status", "last_seen",
                                                     "subagents", "turn_started", "active")},
                              progress=run_summary(s.get("progress")))
                         for s in sessions], "locks": held}
    f = PRESENCE / f"{me}.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    old = core.read_json(f, {})
    old = old if isinstance(old, dict) else {}
    if {k: v for k, v in old.items() if k != "updated"} == {k: v for k, v in data.items() if k != "updated"}:
        return dropped
    if _presence_now(old) == _presence_now(data) and time.time() - parse_iso(old.get("updated")) < PRESENCE_HEARTBEAT:
        return dropped
    f.write_text(json.dumps(data, indent=1) + "\n")
    return True


FORMER_PRESENCE_IDLE = 1800  # seconds without an update before this Mac's presence file under a hostname goes


def _former_presence(d, user: str, m) -> bool:
    """Is `d` a presence record of `user` that this Mac wrote under a hostname (before the machine id, or by an older
    devkit session still running here)? Its `host` is a name this Mac carried when the record was last written."""
    if not isinstance(d, dict) or d.get("user") != user:
        return False
    host = str(d.get("host") or "")
    return host != m.id and identity.was_this_mac(host, parse_iso(d.get("updated")) or None, m)


def _drop_former_presence(a: dict) -> bool:
    """Remove this Mac's presence files from before the machine id: presence/<user>@<hostname>.json for a hostname
    this Mac carried when the file was last written (its `updated`), once nothing has written it for
    FORMER_PRESENCE_IDLE. While an older devkit session on this Mac still rewrites it, it stays (deleting it on every
    write made every sync commit), and team() hides it. A file of another person, or one written under a name this
    Mac did not carry then (another Mac's), stays. Only for this Mac's own actor. -> whether a file went (the sync
    commits the removal)."""
    m = identity.machine()
    if a.get("host") != m.id:
        return False
    gone = False
    for name in m.aliases:
        f = PRESENCE / f"{a['user']}@{name}.json"
        if name == m.id or not f.is_file():
            continue
        d = core.read_json(f, None)
        if _former_presence(d, a["user"], m) and \
                time.time() - parse_iso(d.get("updated")) >= FORMER_PRESENCE_IDLE:
            f.unlink()
            gone = True
    return gone


def team(max_age_h: float = 24, skipped: list = None) -> list:
    """The machines that published presence in the last `max_age_h` hours, each with its live sessions only: a
    session marked not active has ended (presence from an older devkit has no flag, and its sessions stay). This
    Mac's own presence files under a former hostname are left out when it publishes under its machine id, so it shows
    once (another Mac cannot tell them apart and lists both until the old file goes).
    A presence file is another Mac's text, read as devkit writes it: a file that holds no JSON object, or a recent
    record without a user or a host, is left out, its file name and why appended to `skipped` when given; sessions
    and locks are lists of objects, anything else in them is left out."""
    out = []
    files = sorted(PRESENCE.glob("*.json")) if PRESENCE.exists() else []
    m = identity.machine() if files else None
    for f in files:
        d = core.read_json(f, None)
        if not isinstance(d, dict):
            if skipped is not None:
                skipped.append(f"{f.name} (no JSON object)")
            continue
        user, host = d.get("user"), d.get("host")
        named = isinstance(user, str) and bool(user) and isinstance(host, str) and bool(host)
        if named and (PRESENCE / f"{user}@{m.id}.json").is_file() and _former_presence(d, user, m):
            continue
        if time.time() - parse_iso(d.get("updated")) >= max_age_h * 3600:
            continue
        if not named:
            if skipped is not None:
                skipped.append(f"{f.name} (no user or host)")
            continue
        d["sessions"] = [s for s in _objects(d.get("sessions")) if s.get("active") is not False]
        d["locks"] = _objects(d.get("locks"))
        out.append(d)
    return out


def _objects(value) -> list:
    """The objects of a list another Mac wrote; [] when it is no list."""
    return [x for x in value if isinstance(x, dict)] if isinstance(value, list) else []


# --------------------------------------------------------------------------- summaries

def initiative_items(slug: str, members: list) -> list:
    """Initiative-scope items plus member-project items linked to the initiative (links: initiative:<slug>)."""
    tag = f"initiative:{slug}"
    items = all_items(f"initiatives/{slug}")
    for m in members or []:
        items += [i for i in all_items(m) if tag in (i["meta"].get("links") or [])]
    return items


def summary(scope: str, items: list = None) -> dict:
    items = all_items(scope) if items is None else items
    open_ = ordered_open(items)
    done = [i for i in items if i["meta"].get("status") == "done"]

    def brief(i):
        holder, expired = lock_holder(i)
        return {"id": i["meta"]["id"], "title": i["meta"]["title"], "type": i["meta"].get("type"), "scope": i["scope"],
                "status": i["meta"].get("status"), "bucket": i["meta"].get("bucket"),
                "priority": i["meta"].get("priority"), "claimed_by": holder if holder and not expired else "",
                "version": i["meta"].get("version"), "updated": i["meta"].get("updated"), "due": i["meta"].get("due")}

    done_sorted = sorted(done, key=lambda i: i["meta"].get("updated", ""), reverse=True)
    return {"open": [brief(i) for i in open_], "done_recent": [brief(i) for i in done_sorted[:10]],
            "counts": {"open": len(open_), "done": len(done),
                       "cancelled": len([i for i in items if i["meta"].get("status") == "cancelled"]),
                       "doing": len([i for i in open_ if i["meta"].get("status") == "doing"]),
                       "blocked": len([i for i in open_ if i["meta"].get("status") == "blocked"])}}


def progress(scope: str, items: list = None):
    s = summary(scope, items)["counts"]
    total = s["open"] + s["done"]
    return (round(100 * s["done"] / total), "tasks") if total else (None, "none")
