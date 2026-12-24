# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""The size of a run, its stages, and the architecture gate, as pure functions over a run record: no files, no
hooks, no clock.

- A run's `size` is fix, feature or product. A run without one, and a fix, have no stage and no gate.
- A step belongs to a stage: the one its plan tag names (`stage`), else the one of its kind of work (STAGE_OF).
- In a product run, a step that builds product code (BUILDS), or that declares no kind of work, waits for the gate.
  The gate opens when each stage before it has its steps done and a review step tagged [gate] passed, closed by a
  crew member who wrote none of that work. A reason (`gate_waived`) starts one step before that.
- `waits` answers with GATE, words that are no step's name. coord.deps_open adds it to what a step waits for, so
  every path that starts a step asks. The gate holds starts only: a step that already began may close.
"""
from __future__ import annotations

SIZES = ("fix", "feature", "product")
RISKS = ("money", "permissions", "personal-data", "legal", "deletion", "public-contract")
GATE = "the architecture gate"
DONE = ("done", "skipped")

# id, name, the kind of work a step tagged with the stage gets when it declares none
STAGES = (("frame", "Frame", "requirements"), ("research", "Research", "research"), ("decide", "Decide", "plan"),
          ("architecture", "Architecture", "architecture"), ("direction", "Direction", "ux"),
          ("detail", "Detail", "architecture"), ("align", "Align", "architecture"), ("gate", "Gate", "review"),
          ("skeleton", "Skeleton", "feature"), ("slices", "Slices", "feature"), ("release", "Release", "release"))
IDS = tuple(s[0] for s in STAGES)
NAMES = {s[0]: s[1] for s in STAGES}
TAGS = {s[0]: s[2] for s in STAGES if s[0] != s[2]}  # tags that are a stage and no kind of work
BEFORE = IDS[:IDS.index("gate")]

LATER = ("research", "direction", "detail")  # design a later slice may add once the gate passed

BUILDS = frozenset({"frontend", "backend", "database", "feature", "mobile", "ai", "tooling", "migration", "i18n",
                    "accessibility", "sso", "infrastructure", "cicd"})
STAGE_OF = {"scope": "frame", "requirements": "frame", "research": "research", "plan": "decide",
            "architecture": "architecture", "ux": "direction", "design-system": "direction", "release": "release",
            **{k: "slices" for k in BUILDS}}
# Kinds that belong to no stage and never wait for the gate: they check, explain, operate or repair what exists.
FREE = frozenset({"debug", "testing", "security", "redteam", "review", "compliance", "incident", "performance",
                  "data-analysis", "docs", "lookup", "dependencies", "codebase", "backup"})
SEEN = frozenset({"frontend", "mobile", "ux", "design-system"})  # work a person looks at: it needs a direction

# The plan of a product run that starts without one: the stages up to the gate.
PLAN = ("frame the product=30m [frame]", "research=1h [research]", "decide=30m after frame the product, research "
        "[decide]", "architecture=1h30m after decide [architecture]", "direction=1h after decide [direction]",
        "detail=2h after architecture [detail]", "align=40m after detail, direction [align]",
        "gate review=30m after align [gate]")


# The same for a project that already has code: first the map of what exists, then the design of what changes.
PLAN_EXISTING = ("map what exists=40m [research]",) + tuple(
    x.replace("after frame the product, research", "after frame the product, research, map what exists")
    .replace("after decide [architecture]", "after decide, map what exists [architecture]") for x in PLAN)


def sized(size: str, risks="") -> tuple:
    """(the size, the risks): any risk raises a fix to a feature and a feature to a product, once. ValueError names
    what is allowed."""
    size = str(size or "").strip().lower()
    if size not in SIZES:
        raise ValueError(f"unknown size “{size}”: it is {', '.join(SIZES[:-1])} or {SIZES[-1]}")
    given = risks if isinstance(risks, (list, tuple, set)) else str(risks or "").split(",")
    given = sorted({str(r).strip().lower() for r in given if str(r).strip()})
    bad = [r for r in given if r not in RISKS]
    if bad:
        raise ValueError(f"unknown risk “{bad[0]}”: one of {', '.join(RISKS)}")
    return (SIZES[min(SIZES.index(size) + 1, len(SIZES) - 1)] if given else size), given


def split_stage(spec: str) -> tuple:
    """("tables=20m [detail] [database]") -> ("tables=20m [database]", "detail"): the stage tag taken off, the kind
    of work it stands for put in its place when the spec declares none. A tag that is no stage is left alone."""
    import re
    spec = str(spec or "")
    # tags close the spec, or stand before its `after`; one inside a name is the name's
    end = re.search(r"((?:\s*\[[A-Za-z0-9_-]+\])+)\s*(?:\safter\s[^\[\]]+)?$", spec, re.I)
    tags = [m for m in re.finditer(r"\[([A-Za-z0-9_-]+)\]", spec) if end and end.start(1) <= m.start() < end.end(1)]
    m = next((t for t in tags if t.group(1).lower() in TAGS), None)
    if m is None:
        return spec, ""
    stage = m.group(1).lower()
    put = "" if len(tags) > 1 else f"[{TAGS[stage]}]"
    return (spec[:m.start()] + put + spec[m.end():]).strip(), stage


def product(run) -> bool:
    return (run or {}).get("size") == "product"


def judged(run) -> bool:
    """A run whose size turns on the rules a tiny fix never meets: decision classes, red runs, growth."""
    return (run or {}).get("size") in ("feature", "product")


def _kind(s: dict) -> str:
    """The kind of work a step declares, or that its member does; '' when only its files or its words suggest one."""
    return (s.get("activity") or "") if s.get("activity_from") in (None, "explicit", "member") else ""


def declared(s: dict) -> bool:
    return bool(_kind(s))


def stage_of(s: dict) -> str:
    return s.get("stage") or STAGE_OF.get(_kind(s), "")


def builds(s: dict) -> bool:
    """Does the step write product code? By its kind of work, unless a stage before the gate is declared for it (the
    design of the tables is database work, and no code). A step with no declared kind counts as code."""
    if s.get("stage") in IDS:
        return s["stage"] in ("skeleton", "slices")
    kind = _kind(s)
    return not kind or kind in BUILDS or kind not in FREE and kind not in STAGE_OF


def _steps(run, stage: str) -> list:
    return [s for s in (run or {}).get("plan") or [] if stage_of(s) == stage]


def _needed(run) -> list:
    """The stages this product must have a step for: all of them, but a direction only when a person looks at it."""
    looks = any(_kind(s) in SEEN for s in (run or {}).get("plan") or [])
    return [s for s in BEFORE if s != "direction" or looks]


def _for_later(run) -> list:
    """The names of the steps of a later slice's design: research, direction and detail added once the gate had passed
    for the first time. They hold no gate, before or after they are done, whoever does them."""
    passed = min([s.get("first_finished") or s.get("finished") or 0 for s in _steps(run, "gate")
                  if s.get("state") == "done"] or [0])
    return [s["name"] for st in LATER for s in _steps(run, st) if passed and (s.get("added") or 0) > passed]


def _open_in(run, stage: str) -> list:
    """The stage's steps that hold the gate: those not done or skipped, but none of a later slice (_for_later)."""
    later = _for_later(run)
    return [s for s in _steps(run, stage) if s.get("state") not in DONE and s["name"] not in later]


def _gate_problem(run) -> str:
    """Why the gate's own review does not open it, or ''."""
    from . import coord
    if run.get("existing") and not run.get("map"):
        return "this project has code and no map of it: dev flow map writes one"
    if not (run.get("ground") or {}).get("file"):
        return "the run has no decisions document, the last word: dev flow decisions <file>"
    steps = _steps(run, "gate")
    if not steps:
        return "no review step: dev progress add \"gate review=30m after <the alignment> [gate]\""
    agents = run.get("agents") or {}
    # the last review is the one that counts; skipping one takes back no request for changes
    s = ([x for x in steps if x.get("state") != "skipped" or x.get("verdict") == "changes"] or steps)[-1]
    name = f"“{s.get('name')}”"
    if s.get("verdict") == "changes" and s.get("state") != "done":
        return f"{name} asked for changes"
    if s.get("state") == "skipped":
        return f"{name} was skipped, and a skipped review opens nothing"
    if s.get("state") != "done":
        return f"{name} is {s.get('state') or 'pending'}"
    if s.get("recheck"):
        return f"{name} read an older version: {', '.join(s['recheck'])} was reopened"
    by = s.get("closed_by") or "main"
    me = coord.lane_member(agents.get(by), s.get("label") or "") if by != "main" else None
    if not me:
        return f"nobody but the tech lead read {name}: give it to a member who wrote none of the design"
    later = _for_later(run)
    design = [x for st in BEFORE for x in _steps(run, st) if x["name"] not in later]
    wrote = [x["name"] for x in design
             if any(coord.lane_member(agents.get(a), x.get("label") or "") == me for a in coord.authors(x))]
    if wrote:
        return f"{name} was closed by the author of “{wrote[0]}”: another member reviews it"
    began = s.get("taken") or s.get("started") or 0
    # when its work ended, not when it was closed: the review itself may close work that ended unverified before it
    late = [x["name"] for x in design if x.get("state") == "done"
            and (x.get("ended") or x.get("finished") or 0) > began]
    if late:
        return f"{name} began before “{late[0]}” was finished: review it again (dev progress reopen, or a new [gate] step)"
    return ""


def missing(run) -> list:
    """What a product run still needs before product code may start, one line per stage; [] when the gate is open,
    and for a run of another size."""
    if not product(run):
        return []
    out = []
    for stage in _needed(run):
        if not _steps(run, stage):
            out.append(f"{NAMES[stage]}: no step in the plan (tag one [{stage}])")
            continue
        left = _open_in(run, stage)
        if left:
            out.append(f"{NAMES[stage]}: " + ", ".join(f"“{s['name']}” is {s.get('state') or 'pending'}" for s in left))
    why = _gate_problem(run)
    return out + ([f"Gate: {why}"] if why else [])


def waits(run, s: dict) -> list:
    """[GATE] while step `s` may not start because of the gate, else []."""
    if not product(run) or not isinstance(s, dict) or s.get("gate_waived") or not builds(s) or not missing(run):
        return []
    return [GATE]


def stage(run) -> str:
    """The id of the stage a product run is in: the first one with something left, or '' for any other run."""
    if not product(run):
        return ""
    for st in _needed(run):
        if not _steps(run, st) or _open_in(run, st):
            return st
    if _gate_problem(run):
        return "gate"
    return next((st for st in ("skeleton", "slices", "release") if any(s.get("state") not in DONE
                                                                       for s in _steps(run, st))), "release")


def early(run) -> list:
    """The steps of product code that began before the gate opened, with a reason or before the run grew."""
    return [s for s in (run or {}).get("plan") or [] if builds(s) and s.get("started")] if missing(run) else []


def line(run) -> str:
    """The stage in plain words for the Progress line, '' without one: it answers "are we building yet?"."""
    st = stage(run)
    if not st:
        return ""
    said = f"stage {IDS.index(st) + 1} of {len(IDS)}: {NAMES[st]}"
    if not missing(run):
        return said
    n = len(early(run))
    return said + (f", {n} step{'s' if n > 1 else ''} of code started before the gate" if n else ", no product code yet")
