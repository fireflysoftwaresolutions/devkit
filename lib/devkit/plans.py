# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""Versioned plans and specs: plans/<scope>/<slug>.md with frontmatter, a body hash and a Changelog.

Any edit to a plan's body without `dev plan revise --why` is detected (`needs_revision`), and the Stop hook
asks the agent to record the reason before finishing. Raw plans (for example written by Superpowers) are
adopted into this format on their first revision.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from . import core, work
from .core import HANDOFF

PLANS = HANDOFF / "plans"
STATUSES = ("draft", "approved", "superseded")
FIELDS = ("id", "title", "kind", "scope", "status", "version", "body_sha", "created", "created_by", "updated", "updated_by",
          "supersedes")


# A value YAML reads bare (a plain scalar): no indicator character or blank first, no ":" or "#" next to a blank (a
# space or a tab) inside, no ":" or blank at the end. Vale and GitHub read a plan's front matter as YAML, and stop on a
# title such as "Release 26.11: the bugs".
_PLAIN = re.compile(r"""(?![-?:,\[\]{}#&*!|>'"%@`\s])(?!.*(?::[ \t]|[ \t]#|:$|\s$)).+""")
# A character YAML or devkit's reader takes as a line break (str.splitlines breaks on \r, \x0b, \x0c, \x1c-\x1e, U+0085,
# U+2028 and U+2029 as well as \n), or one YAML does not print (U+FFFE and U+FFFF, which libyaml refuses even inside
# quotes, and the byte order mark U+FEFF, which YAML 1.2 keeps out of a scalar): never written bare, and an escape
# inside quotes.
_CONTROL = re.compile("[\x00-\x1f\x7f-\x9f\u2028\u2029\ufeff\ufffe\uffff]")


def _yaml(value) -> str:
    """A front-matter value as YAML reads it: bare when it can be, else a JSON string (a YAML double-quoted scalar)
    with its control characters and line breaks as escapes, so the value stays on its one line. Other text, accents
    included, stays as written."""
    v = str(value)
    if not v or (_PLAIN.fullmatch(v) and not _CONTROL.search(v)):
        return v
    return _CONTROL.sub(lambda m: f"\\u{ord(m.group()):04x}", json.dumps(v, ensure_ascii=False))


def _utf8(text: str, what: str) -> str:
    """`text`, which a plan file can hold: a shell argument byte that is not UTF-8 reaches Python as a lone surrogate
    (U+DC80-U+DCFF), which no UTF-8 file holds, so it is refused with what to do before anything is written."""
    bad = next((i for i, c in enumerate(text) if "\ud800" <= c <= "\udfff"), None)
    if bad is not None:
        raise ValueError(f"the {what} holds a byte that is not UTF-8 (U+{ord(text[bad]):04X} at character {bad + 1}): "
                         "retype it in a terminal set to UTF-8 (LANG=en_US.UTF-8, or your language's .UTF-8 locale)")
    return text


def _unquote(value: str) -> str:
    """A front-matter value as written: a double- or single-quoted YAML scalar is read back to its text."""
    if len(value) >= 2 and value[0] == value[-1] == '"':
        try:
            out = json.loads(value)
            return out if isinstance(out, str) else value
        except ValueError:
            return value
    if len(value) >= 2 and value[0] == value[-1] == "'":
        return value[1:-1].replace("''", "'")
    return value


def _read(text: str):
    """-> (frontmatter fields, the frontmatter's other lines as they are, body, changelog entries). Only the record's
    own changelog at the end is taken out of the body (work.split_changelog), so a `## Changelog` in a code example or
    a section stays in the body."""
    front, body = work.split_frontmatter(text)
    meta, extra = work.read_frontmatter(front, FIELDS, ())
    meta = {k: _unquote(v) if isinstance(v, str) else v for k, v in meta.items()}
    body, changelog = work.split_changelog(body)
    return meta, extra, body.strip("\n"), changelog


def _split(text: str):
    """-> (frontmatter fields, body, changelog entries)."""
    meta, _, body, changelog = _read(text)
    return meta, body, changelog


def title_of(text: str, fallback: str) -> str:
    """A plan's title: its front-matter title (`dev plan new` writes it there only, as the document's one title),
    else its first `# ` heading (a plan another tool wrote), else `fallback` (the file name)."""
    meta, body, _ = _split(text)
    return meta.get("title") or next((ln[2:].strip() for ln in body.splitlines() if ln.startswith("# ")), fallback)


def _sha(body: str) -> str:
    return hashlib.sha256(re.sub(r"\s+", " ", body).strip().encode()).hexdigest()[:16]


def _render(meta: dict, body: str, changelog: list, extra=()) -> str:
    head = "---\n" + "\n".join([f"{k}: {_yaml(meta.get(k, ''))}".rstrip() for k in FIELDS] + list(extra)) + "\n---\n"
    # an entry's later lines are indented, as a Markdown list item's, so work.split_changelog reads it back whole
    return head + body.rstrip() + "\n\n## Changelog\n\n" + "".join("- " + str(c).replace("\n", "\n  ") + "\n"
                                                                    for c in changelog)


def needs_revision(path: Path) -> bool:
    try:
        meta, body, _ = _split(Path(path).read_text())
    except OSError:
        return False
    return not meta.get("body_sha") or meta["body_sha"] != _sha(body)


def mark(path) -> str:
    """The text a plan file holds now, as a short hash ("" when it cannot be read): what a session's tool call left in
    it, kept by the Stop hook's plan check (hooks._note_plan_writes)."""
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:16]
    except OSError:
        return ""


def unrevised_change_of(path, left) -> bool:
    """Does the plan still hold, without a revision, the text a session's tool call left in it (`left`, its `mark`)?
    A plan that changed since, by a pull of the handoff repository or another session, is no longer that session's
    to revise: the change is someone else's. A `left` that is no mark (a session record an older devkit wrote) is
    judged by needs_revision alone."""
    if not needs_revision(path):
        return False
    return not isinstance(left, str) or mark(path) == left


def scope_of(path: Path) -> str:
    rel = Path(path).resolve().relative_to(PLANS.resolve())
    return str(rel.parent)


KINDS = ("plan", "spec", "spike", "bugfix", "adr", "architecture", "decisions", "differences", "alignment", "gate")


def template(kind: str, title: str) -> str:
    f = core.DEVKIT_HOME / "templates" / "plans" / f"{kind}.md"
    if not f.exists():
        raise ValueError(f"unknown plan kind “{kind}”: {', '.join(KINDS)}")
    return f.read_text().replace("{{title}}", title).replace("{{date}}", __import__("time").strftime("%Y-%m-%d")).strip()


def new(scope: str, title: str, a=None, kind: str = "plan") -> Path:
    _utf8(title, "plan title")
    a = a or work.actor()
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:60]
    path = PLANS / scope / f"{__import__('time').strftime('%Y-%m-%d')}-{slug}.md"
    if path.exists():
        raise ValueError(f"{path.name} already exists — `dev plan revise` it, or choose another title")
    path.parent.mkdir(parents=True, exist_ok=True)
    body = template(kind, title)
    meta = {"id": "P-" + work.new_id("task")[2:], "title": title, "kind": kind, "scope": scope, "status": "draft", "version": 1,
            "body_sha": _sha(body), "created": work.now_iso(), "created_by": f"{a['user']}@{a['host']}",
            "updated": work.now_iso(), "updated_by": f"{a['user']}@{a['host']}"}
    log = [f"v1 · {work.now_iso()} · {work.actor_str(a)} · created from the {kind} template"]
    work.write_record(path, _render(meta, body, log))
    work._commit([path], f"{meta['id']}: plan “{title[:60]}” created ({work.actor_str(a)})")
    return path


def revise(path: Path, why: str, a=None, status: str = None) -> dict:
    """Record a change of the plan: bump the version, log who/when/why and the size of the change, commit. An
    approval covers the text approved: an approved plan whose text changed goes back to draft when it is revised
    without a `status`, and the changelog line names the version the approval covered."""
    path = Path(path)
    if path.suffix != ".md":  # a script or data file kept beside the plans: front matter would break it
        raise ValueError(f"{path.name} is not a Markdown plan: only .md files in the plans folder get front matter "
                         "and versions, and devkit leaves other files as they are")
    if not why.strip():
        raise ValueError("a plan revision needs the reason: --why \"…\"")
    _utf8(why, "revision reason")
    a = a or work.actor()
    # another session revising this plan waits, then reads what this one wrote; as long as this one may hold the lock:
    # its own write, then its commit's turn with the repository
    with work.record_lock(path, wait=work.RECORD_WAIT + work.REPO_WAIT):
        meta = _revise_locked(path, why, a, status)
        # committed before the lock is released (the plan's lock, then the repository's, as for items): a revision
        # that follows at once waits, so each commit holds its own revision's text under its own message
        work._commit([path], f"{meta['id']}: {meta['_change']} v{meta['version']} ({work.actor_str(a)}) — {why}")
    meta.pop("_change", None)
    return meta


def _revise_locked(path: Path, why: str, a: dict, status) -> dict:
    """revise's read through write, under the plan's record lock. -> the new frontmatter, with `_change` for the
    commit message."""
    text = path.read_text()
    meta, extra, body, log = _read(text)
    adopted = not meta.get("id")
    if adopted:  # not devkit's frontmatter: another tool's, or a first `---` rule, stays at the top of the body
        body, log = work.split_changelog(text)
        body, extra = body.strip("\n"), []
        title = next((ln[2:].strip() for ln in body.splitlines() if ln.startswith("# ")), path.stem)
        meta = {"id": "P-" + work.new_id("task")[2:], "title": title, "scope": scope_of(path), "status": "draft",
                "version": 0, "created": work.now_iso(), "created_by": f"{a['user']}@{a['host']}"}
    unapproved = ""
    if status:
        if status not in STATUSES:
            raise ValueError(f"status must be one of {', '.join(STATUSES)}")
        meta["status"] = status
    elif meta.get("status") == "approved" and meta.get("body_sha") != _sha(body):
        unapproved = f"; back to draft: the approval covered v{int(meta.get('version') or 0)}"
        meta["status"] = "draft"
    rel = str(path.relative_to(HANDOFF))
    stat = core.gitout(HANDOFF, "diff", "--shortstat", "HEAD", "--", rel) if not adopted else ""
    meta["version"] = int(meta.get("version") or 0) + 1
    meta["body_sha"] = _sha(body)
    meta["updated"], meta["updated_by"] = work.now_iso(), f"{a['user']}@{a['host']}"
    change = "adopted into devkit format" if adopted else (status or "revised") + unapproved
    detail = f" ({stat.strip()})" if stat.strip() else ""
    # a closed em dash: the docs check's prose rules (Google.EmDash) refuse spaces around it in a plan's changelog
    log.insert(0, f"v{meta['version']} · {work.now_iso()} · {work.actor_str(a)} · {change}{detail}—why: {why}")
    work.write_record(path, _render(meta, body, log, extra))
    return dict(meta, _change=change)


def list_plans(scope: str = None) -> list:
    base = PLANS / scope if scope else PLANS
    out = []
    for f in sorted(base.rglob("*.md")) if base.exists() else []:
        meta, body, log = _split(f.read_text())
        out.append({"path": f, "id": meta.get("id", "—"), "title": meta.get("title") or f.stem,
                    "status": meta.get("status", "unversioned"), "version": meta.get("version", "-"),
                    "updated": meta.get("updated", ""), "needs_revision": needs_revision(f), "changelog": log})
    return out
