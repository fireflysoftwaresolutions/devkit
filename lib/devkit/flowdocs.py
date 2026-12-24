# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""`dev flow check`: what a document of the staged flow still lacks, read from the fields and tables of devkit's own
templates (templates/plans/), never from its prose, so it works whatever language the text is in. The front matter's
`kind` says which rules apply; a document of another kind is left alone."""
from __future__ import annotations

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


def check(file, run=None) -> list:
    """What the document lacks, one line each; [] when nothing does. The rules of a kind hold for KINDS; what it says
    of its own state (`- State:`) is checked in every document."""
    f = Path(file).expanduser()
    try:
        kind, body = _parts(f.read_text())
    except (OSError, UnicodeDecodeError) as e:
        return [f"cannot be read: {getattr(e, 'strerror', None) or 'it is no text'}"]
    return _claims(body, run or {}) + _lacks(kind, body, f)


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
