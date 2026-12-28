# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""`dev flow check`: what a document of the staged flow still lacks, read from the fields and tables of devkit's own
templates (templates/plans/), never from its prose, so it works whatever language the text is in. The front matter's
`kind` says which rules apply; a document of another kind is left alone."""
from __future__ import annotations

import os
import re
from pathlib import Path

from . import flow

KINDS = ("decisions", "differences", "alignment", "gate", "architecture", "map")
OPEN = ("", "open", "tbd", "todo", "?", "-", "–")
# how people say that something is not settled, in the words a cell opens with; for the columns that say who settled it
_UNSETTLED = re.compile(r"(?i)((still|aún|todavía|sigue)\s+)?(open|abiert[oa]s?|pendientes?|pending|tbd|todo(?=\s*([:(]|$))|"
                        r"to do|por (definir|decidir|resolver)|sin (resolver|decidir|definir)|unresolved|undecided|"
                        r"not( yet)? (decided|settled|resolved)|no (decidido|resuelto))\b")
# "Open API wins (A3)" opens with such a word and is settled: it goes on with other words and names its decision
_GOES_ON = re.compile(r"(?i)(open|abiert[oa]s?)\s+(?!(waits?|waiting|until|till|see|pending|for now|hasta|espera|ver)\b)\w"
                      r".*\b[ADU]\d+\b")


def unsettled(cell: str) -> bool:
    """Does the cell say that its question is still open: empty, a blank of the template, or a word for it?"""
    bare = re.sub(r"[*_`~]", "", cell).strip()
    return not _filled(cell) or not _filled(bare) or bool(_UNSETTLED.match(bare)) and not _GOES_ON.match(bare)


STYLES = ("script", "modular monolith", "modular monolith with process roles", "microservices", "functions", "other")
_PLACEHOLDER = re.compile(r"^_[^_].*_$|_…_|_\"…\"_")
_RULE = re.compile(r"^\|?\s*\**(R\d+|[A-Z]+-R\d+)\**\s*\|", re.M)


def _parts(text: str) -> tuple:
    """(kind, body) of a document: the front matter's kind, and the text without front matter and changelog."""
    text = text.lstrip("\ufeff").replace("\r\n", "\n")
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    kind = re.search(r"^kind:\s*[\"']?([\w-]+)", m.group(1), re.M) if m else None
    body = text[m.end():] if m else text
    return (kind.group(1) if kind else ""), re.split(r"^## Changelog\s*$", body, flags=re.M)[0]


def _section(body: str, title: str) -> str:
    m = re.search(rf"^## {re.escape(title)}\b[^\n]*$(.*?)(?=^## |\Z)", body, re.M | re.S)
    return m.group(1) if m else ""


def _rows(text: str) -> list:
    """The data rows of the Markdown tables in `text`, each a list of cells, without headings and rules."""
    out, head = [], False
    for ln in text.splitlines():
        if not ln.strip().startswith("|"):
            head = False
            continue
        inner = re.sub(r"^\||(?<!\\)\|$", "", ln.strip())  # one outer pipe on each side: an empty last cell stays a cell
        cells = [c.strip() for c in re.split(r"(?<!\\)\|", inner)]
        if not head:
            head = True  # the first row of a table is its heading
        elif not all(re.fullmatch(r":?-+:?", c) for c in cells):
            out.append(cells)
    return out


def _field(body: str, name: str) -> str:
    m = re.search(rf"^- {name}:[ \t]*(.*)$", body, re.M)
    value = m.group(1).strip() if m else ""
    return "" if _PLACEHOLDER.search(value) else value


def _filled(cell: str) -> bool:
    return cell.strip().lower() not in OPEN and not _PLACEHOLDER.search(cell.strip())


def _settled(body: str, what: str) -> list:
    out = []
    for r in _rows(body):
        if len(r) >= 2 and unsettled(r[-1]):
            out.append(f"{r[0]} is open: {r[1][:60]}" if not _PLACEHOLDER.search(r[1]) else f"{what} {r[0]} is a blank row")
    return out


def _absent(body: str, *titles) -> list:
    """The template's sections a document lacks: a translated or renamed heading would hide what is under it."""
    return [f"the section “{t}” is missing (keep the template's headings; the text may be in any language)" for t in titles
            if not re.search(rf"^## {re.escape(t)}\b", body, re.M)]


def _decisions(body: str) -> list:
    out = _absent(body, "Decided by the developer", "Taken automatically")
    for r in _rows(_section(body, "Decided by the developer")):
        if len(r) < 3 or not _filled(r[2]) or not re.search(r"[\"“«]", r[2]):
            out.append(f"{r[0]} has no words of the developer beside it")
    for r in _rows(_section(body, "Taken automatically")):
        if len(r) < 4 or not _filled(r[3]):
            out.append(f"{r[0]} has no reason")
    return out


def _architecture(body: str) -> list:
    out = []
    style = _field(body, "Style").lower()
    if style not in STYLES:
        out.append(f"Style: name one of {', '.join(STYLES)}" + (f", not “{style}”" if style else ""))
    forces = [r for r in _rows(_section(body, "Forces")) if _filled(r[0])]
    if not forces:
        out.append("Forces: none")
    out += [f"Forces: “{r[0]}” has no number" for r in forces if len(r) < 2 or not re.search(r"\d", r[1])]
    options = [r for r in _rows(_section(body, "Options")) if _filled(r[0])]
    if len(options) < 2:
        out.append("Options: at least two that somebody would defend")
    for r in options:
        for i, what in ((3, "cost to run"), (4, "cost to undo")):
            if len(r) <= i or not _filled(r[i]):
                out.append(f"Options: “{r[0]}” has no {what}")
    reasons = [r for r in _rows(_section(body, "Why this style")) if len(r) > 1 and _filled(r[0])
               and _filled(r[1]) and re.search(r"\d", r[1])]
    if style == "microservices" and len(reasons) < 2:
        out.append(f"Why this style: microservices need two reasons with a measurement, and {len(reasons)} "
                   f"{'has' if len(reasons) == 1 else 'have'} one. With one team or boundaries still moving, a modular "
                   f"monolith costs less to run and to undo")
    signs = [r for r in _rows(_section(body, "Signs that would justify a split")) if _filled(r[0])]
    if not any(len(r) > 1 and re.search(r"\d", r[1]) for r in signs):
        out.append("Signs that would justify a split: none with a number")
    for title in ("Boundaries and contracts", "Threats", "What each part can never do", "Left out on purpose",
                  "Proven, read, assumed"):
        text = _section(body, title)
        left = [x for x in text.splitlines() if x.strip() and not x.strip().startswith("| ---")
                and not re.fullmatch(r"_[^_]+_", " ".join(text.split()))]
        if not left or _PLACEHOLDER.search(re.sub(r"^[-\s|]*", "", left[-1]).strip(" |")):
            out.append(f"{title}: empty")
    return out


def _alignment(body: str, folder: Path) -> list:
    rows = {r[0]: r for r in _rows(_section(body, "Trace")) if _filled(r[0])}
    out = []
    spec = _field(body, "Spec")
    names = []
    if not spec:
        out.append("Spec: name the file of the rules, from this folder")
    else:
        try:
            names = list(dict.fromkeys(_RULE.findall((folder / spec).read_text())))
        except OSError:
            out.append(f"Spec: {spec} is not in {folder}")
        except UnicodeDecodeError:
            out.append(f"Spec: {spec} is no UTF-8 text")
        else:
            if not names:
                out.append(f"Spec: {spec} has no table of rules (R1, R2, …)")
    out += [f"{n} of the spec is not in the trace" for n in names if n not in rows]
    out += [f"{n} is in the trace and not in the spec" for n in rows if names and n not in names]
    for n, r in rows.items():
        for what, cell in zip(("module", "contract", "screen", "test"), r[1:] + [""] * 4):
            if not _filled(cell) or re.fullmatch(r"(none|n/a|no)[\s:,.]*", cell, re.I):
                out.append(f"{n} has no {what}, and no reason")
    return out


def _claims(body: str, run) -> list:
    """No document is final, aligned or approved while a stage of its product is open."""
    state = _field(body, "State").lower()
    if state in ("final", "aligned", "approved") and flow.missing(run):
        return [f"State: it says {state}, and the {flow.NAMES[flow.stage(run)]} stage is open"]
    return []


def check(file, run=None, tests=None, specs=None) -> list:
    """What the document lacks, one line each; [] when nothing does. The rules of a kind hold for KINDS; what it says
    of its own state (`- State:`) is checked in every document; a spec is traced to its tests when `tests` is given."""
    return report(file, run, tests, specs)["findings"]


def report(file, run=None, tests=None, specs=None) -> dict:
    """check()'s findings, with the warnings and, for a spec traced to the tests below `tests`, its trace:
    {"findings": [...], "warnings": [...], "trace": [{"criterion", "tests": [{"path", "line"}], "state"}], "key"}.
    `specs` is the folder of the project's specs (default: the spec's own folder)."""
    f = Path(file).expanduser()
    try:
        text = f.read_text()
        kind, body = _parts(text)
    except (OSError, UnicodeDecodeError) as e:
        return {"findings": [f"cannot be read: {getattr(e, 'strerror', None) or 'it is no text'}"], "warnings": [],
                "trace": [], "key": ""}
    out = {"findings": _claims(body, run or {}) + _lacks(kind, body, f), "warnings": [], "trace": [], "key": ""}
    if kind == "spec" and tests is not None:
        t = trace(f, tests, specs)
        out["findings"] += t["findings"]
        out.update(warnings=t["warnings"], trace=t["trace"], key=t["key"])
    return out


# The criteria-to-test trace. A criterion's id is <KEY>-AC-<n>: KEY is 2 to 12 upper-case letters and digits, a letter
# first, unique among the project's specs; n a positive number, with one lower-case letter after it when a criterion
# was split (SHOP-AC-43b). A test names it in its name, docstring or a comment: SHOP-AC-43b, or shop_ac_43b in a name
# with underscores. Only ids are read, never prose, so the trace works whatever language the spec is written in.
KEY = re.compile(r"[A-Z][A-Z0-9]{1,11}")
_NUM = r"([1-9][0-9]*[a-z]?)(?![A-Za-z0-9])"
_HYPHEN = re.compile(rf"(?<![A-Za-z0-9-])([A-Z][A-Z0-9]{{1,11}})-AC-{_NUM}")
_UNDERSCORE = re.compile(r"(?<![A-Za-z0-9])(?:([A-Za-z][A-Za-z0-9]{1,11})_)?ac(_?)([1-9][0-9]*[a-z]?)(?![A-Za-z0-9])",
                         re.I)
_BARE = re.compile(rf"(?<![A-Za-z0-9_-])AC-{_NUM}")
# a criterion is defined where a line opens with its id: after a list marker, a checkbox, a table's pipe, a heading's
# hashes, bold or a backtick ("- [ ] SHOP-AC-1 Given …", "- **SHOP-AC-1 (R2)** …", "SHOP-AC-1 (R2) Opens")
_DEFINED = re.compile(r"(?m)^[ \t]*(?:[-*+][ \t]+|[0-9]+[.)][ \t]+|\|[ \t]*|#{1,6}[ \t]+)?(?:\[[ xX]\][ \t]+)?[*`]*"
                      rf"([A-Z][A-Z0-9]{{1,11}})-AC-{_NUM}")
# a criterion of a later release than the one being built: listed as deferred, never as untraced
_LATER = re.compile(r"(?i)\((second|third|fourth|fifth|a later|later|next) release\b[^)\n]*\)")
_STATED = (re.compile(r"(?m)^- Key:[ \t]*(.*)$"), re.compile(r"(?m)^#{1,6} [^\n]*\(key ([^)\s]+)\)"))


def named_ids(text: str) -> list:
    """The criterion ids a test file names, in the order they appear: [(id, line)]. A name with underscores is read
    as KEY_ac_n; test_ac_n and ac_n carry no key and are bare_ids()'s."""
    found = [(m.start(), f"{m.group(1)}-AC-{m.group(2)}") for m in _HYPHEN.finditer(text)]
    found += [(m.start(), f"{m.group(1).upper()}-AC-{m.group(3).lower()}") for m in _UNDERSCORE.finditer(text)
              if m.group(1) and m.group(1).lower() != "test" and m.group(2)]
    return [(i, _line(text, at)) for at, i in sorted(found)]


def bare_ids(text: str) -> list:
    """The ids a test file names without a key: [(AC-n, line)], from AC-3 in text and test_ac3 or ac_3 in a name."""
    found = [(m.start(), f"AC-{m.group(1)}") for m in _BARE.finditer(text)]
    found += [(m.start(), f"AC-{m.group(3).lower()}") for m in _UNDERSCORE.finditer(text)
              if (m.group(1) or "").lower() == "test" or not m.group(1) and m.group(2)]
    return [(i, _line(text, at)) for at, i in sorted(found)]


def _line(text: str, at: int) -> int:
    return text.count("\n", 0, at) + 1


def _front_key(text: str) -> str:
    m = re.match(r"\ufeff?---\r?\n(.*?)\r?\n---\r?\n", text, re.S)
    k = re.search(r"(?m)^key:[ \t]*[\"']?([^\"'\s]*)", m.group(1)) if m else None
    return k.group(1) if k else ""


def stated_key(text: str) -> str:
    """The key a spec states: its front matter's `key:`, its `- Key:` field, or "(key X)" in a heading; "" for none."""
    if _front_key(text):
        return _front_key(text)
    body = _parts(text)[1]
    for rx in _STATED:
        m = rx.search(body)
        if m and m.group(1).strip() and not _PLACEHOLDER.search(m.group(1).strip()):
            return m.group(1).strip().strip("`*")
    return ""


def _criteria(body: str) -> list:
    """[(id, key, text)] of the criteria a spec defines, the text being the defining line and the lines that go on
    with it, up to a blank line or the next definition. The first definition of an id wins."""
    lines, out, seen = body.splitlines(), [], set()
    for i, ln in enumerate(lines):
        m = _DEFINED.match(ln)
        if not m:
            continue
        cid = f"{m.group(1)}-AC-{m.group(2)}"
        text = [ln]
        for nxt in lines[i + 1:]:
            if not nxt.strip() or _DEFINED.match(nxt) or nxt.startswith("#"):
                break
            text.append(nxt)
        if cid not in seen:
            seen.add(cid)
            out.append((cid, m.group(1), "\n".join(text)))
    return out


def _test_files(root: Path):
    from .testaudit import SKIP_DIRS, is_test_file
    for d, subdirs, names in os.walk(root):
        subdirs[:] = sorted(s for s in subdirs if s not in SKIP_DIRS and not s.startswith("."))
        for name in sorted(names):
            p = Path(d) / name
            rel = p.relative_to(root).as_posix()
            if is_test_file(rel):
                yield p, rel


def trace(spec, tests, specs=None) -> dict:
    """Each criterion of `spec` with the tests below `tests` that name it, each id the tests name that no spec in
    `specs` (default: the spec's folder, read with its subfolders) defines, and each bare id. It reads the spec, the
    project's specs and the test files only. {"key", "trace", "findings", "warnings"}."""
    spec, root = Path(spec).expanduser(), Path(tests).expanduser()
    folder = Path(specs).expanduser() if specs else spec.parent
    text = spec.read_text()
    body = _parts(text)[1]
    findings, warnings = [], []
    criteria = _criteria(body)
    key = stated_key(text)
    if key and not KEY.fullmatch(key):
        findings.append(f"Key: “{key}” is not a key: 2 to 12 upper-case letters and digits, a letter first")
        key = ""
    elif not key:
        keys = list(dict.fromkeys(k for _, k, _ in criteria))
        if len(keys) == 1:
            key = keys[0]
        else:
            findings.append("Key: state the spec's key in its “- Key:” field (the KEY of KEY-AC-<n>, such as SHOP)")
    defined = set()
    for other in sorted(folder.rglob("*.md")):
        try:
            words = other.read_text()
        except (OSError, UnicodeDecodeError):
            continue
        defined.update(i for i, _, _ in _criteria(_parts(words)[1]))
        if key and other.resolve() != spec.resolve() and stated_key(words) == key:
            findings.append(f"Key: {key} is also the key of {other.relative_to(folder).as_posix()}")
    mine = [(i, t) for i, k, t in criteria if k == key] if key else []
    if key and not mine:
        findings.append(f"Acceptance criteria: no criterion has an id {key}-AC-<n>")
    named, bare = {}, []
    for p, rel in _test_files(root):
        try:
            words = p.read_text()
        except (OSError, UnicodeDecodeError):
            continue
        for i, n in named_ids(words):
            named.setdefault(i, []).append({"path": rel, "line": n})
        bare += [(i, rel, n) for i, n in bare_ids(words)]
    out = []
    for i, t in mine:
        where = named.get(i, [])
        state = "traced" if where else "deferred" if _LATER.search(t) else "untraced"
        out.append({"criterion": i, "tests": where, "state": state})
        if state == "untraced":
            findings.append(f"{i} has no test that names it")
    for i, where in named.items():
        if i not in defined:
            out.append({"criterion": i, "tests": where, "state": "unknown"})
            findings.append(f"{i} ({where[0]['path']}:{where[0]['line']}) is defined by no spec of the project")
    for i, rel, n in bare:
        out.append({"criterion": i, "tests": [{"path": rel, "line": n}], "state": "bare"})
        warnings.append(f"{rel}:{n} names a bare {i}: write it with the key of the spec it proves (<KEY>-{i})")
    return {"key": key, "trace": out, "findings": findings, "warnings": warnings}


def _lacks(kind: str, body: str, f: Path) -> list:
    if kind == "decisions":
        return _decisions(body)
    if kind in ("differences", "gate"):
        return _settled(body, "row")
    if kind == "architecture":
        return _architecture(body)
    if kind == "alignment":
        return _alignment(body, f.parent)
    if kind == "map":
        from . import asfound
        return _absent(body, "What the code cannot say") + asfound.unanswered(body)
    return []


def beside(decisions_file: str, run=None) -> list:
    """What the documents in the folder of the run's decisions document still lack: "<file>: <what>"."""
    if not decisions_file:
        return []
    main = Path(decisions_file)
    try:
        said = _parts(main.read_text())[0]
    except (OSError, UnicodeDecodeError):
        return [f"{main.name}: the decisions document cannot be read"]
    if said != "decisions":
        return [f"{main.name}: it is no decisions document (its front matter needs kind: decisions)"]
    out = []
    if (run or {}).get("map"):  # the project's map lives outside the folder of this work
        out += [f"{Path(run['map']).name}: {x}" for x in check(run["map"])]
    for f in sorted(Path(decisions_file).parent.glob("*.md")):
        try:
            kind = _parts(f.read_text())[0]
        except (OSError, UnicodeDecodeError):
            out.append(f"{f.name}: cannot be read as text")
            continue
        if kind in KINDS:
            shut = {"ground": (run or {}).get("ground")}  # its stage is judged by the gate itself, not by a field
            out += [f"{f.name}: {x}" for x in check(f, shut)]
    return out


def test_root(cwd: Path) -> Path:
    """Where `dev flow check` reads a spec's tests: the repository holding `cwd` (the nearest folder with a .git), or
    `cwd` itself outside one. No git is run."""
    cwd = Path(cwd).resolve()
    return next((d for d in (cwd, *cwd.parents) if (d / ".git").exists()), cwd)


def trace_line(doc: dict) -> str:
    """One line on a spec's trace: "SHOP: 3 of 4 criteria traced · 1 untraced · 1 deferred · 2 unknown · 1 bare"."""
    n = {}
    for e in doc["trace"]:
        n[e["state"]] = n.get(e["state"], 0) + 1
    mine = n.get("traced", 0) + n.get("untraced", 0) + n.get("deferred", 0)
    traced = sum(1 for e in doc["trace"] if e["state"] == "traced")
    return " · ".join([f"{doc['key']}: {traced} of {mine} criteria traced"]
                      + [f"{n[s]} {s}" for s in ("untraced", "deferred", "unknown", "bare") if n.get(s)])
