# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""Step endings, approvals and the reconciler.

progress.py keeps the run. This module decides, from the run's own data, how a crew member's step ends, who approves
each finished step and whether they have, and which lanes, launches and runs ended without telling devkit.

Rules
- A member's step ends `done` only with explicit evidence: Check ✓ in the status block of its report, or else a
  `dev progress step --check` from its lane whose Check starts with ✓. Otherwise it ends `unverified`, and Morpheus
  closes it with evidence or reopens it (`ending`).
- Each finished step is approved by the Accountable member of its kind of work (`approver`). Nobody approves their
  own work, nor a step they ran before a reopen (`doers`): when one who did it is the approver, the Code reviewer
  (Seraph) approves code and configuration and the Tech lead (Morpheus) everything else; when that one did it too,
  Morpheus, then the developer.
- An approval is an explicit verdict on named steps that finished before it: `dev progress step --check "✓ …"
  --approves "<step>"` (`record`), the Check of a review step on the steps it comes after (`from_review`), or the
  developer's answer to a decision that names the steps (`dev crew ask --decision … --approves "<step>"`), which
  waits for the developer in either mode. An earlier step of the approver approves nothing; a step finished again
  after its approval needs a new one; a later "changes" verdict takes it back.
- Morpheus approves by ending the run, so the steps he approves are never owed.
- Only the Responsible member takes a kind of work (`takes`); its Accountable or a Consulted member needs --why.
- The run ends only when no approval is owed and no step is flagged recheck, or with --why (`end_check`).
- The reconciler: `reconcile(run, facts, now)` is pure and lists transitions; `apply` makes them, each a
  compare-and-set on the current state, so two hooks that reconcile at once make each change once. `facts` and
  `sweep` read the files and processes, outside any lock.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
from pathlib import Path

MAIN, REVIEWER, DEVELOPER = "morpheus", "seraph", "developer"

# The kinds of work whose result is code or configuration: when their own approver did the work, the Code reviewer
# approves it. Every other kind goes to the Tech lead. A kind of work may name its own `A_fallback` in crew.json.
CODE_AND_CONFIG = frozenset({
    "frontend", "backend", "database", "feature", "debug", "mobile", "ai", "tooling", "testing", "security", "cicd",
    "release", "infrastructure", "migration", "i18n", "dependencies", "accessibility", "sso", "design-system",
    "backup"})
OTHER_WORK = frozenset({
    "plan", "scope", "requirements", "research", "architecture", "ux", "redteam", "review", "compliance", "incident",
    "performance", "data-analysis", "docs", "lookup", "codebase"})

VERDICTS = ("approved", "changes")
LIVE = ("running", "blocked")
LIMITS = {"finish_grace": 120,      # seconds a finished agent's SubagentStop may lag its meta file
          "stale_minutes": 90,      # a working lane silent this long is lost (progress.stale_agent_minutes)
          "launch_ttl": 15 * 60}    # a launch whose agent never started fails (progress.LAUNCH_TTL)
AGENT_ID = re.compile(r"[A-Za-z0-9_-]{1,80}")


class ApprovalError(ValueError):
    """What is wrong, and what to do instead."""


# --------------------------------------------------------------------------- who does and who approves

def takes(member_id: str, act) -> bool:
    """May this member take this kind of work without --why? Only its Responsible members may."""
    return bool(act) and member_id in (act.get("R") or [])


def approver(act, doer):
    """Who approves a step of this kind of work that `doer` did (a member id or None, or every member who did it:
    doers): its Accountable member, unless that one did it; then `A_fallback` or the Code reviewer for code and
    configuration, the Tech lead for the rest; then the Tech lead; then the developer. Never one who did it. None
    without a kind of work."""
    if not act:
        return None
    did = set(doer) if isinstance(doer, (list, tuple, set, frozenset)) else {doer}
    second = act.get("A_fallback") or (REVIEWER if act.get("id") in CODE_AND_CONFIG else MAIN)
    return next((a for a in (act.get("A"), second, MAIN, DEVELOPER) if a and a not in did), DEVELOPER)


def doer(run: dict, s: dict, roster=None):
    """The member who did a step: its lane's member; for a step the tech lead holds, the member of the last lane that
    ran it (coord.authors: a reopen gives the step back, never its work), and Morpheus for the main session's own
    steps; None when the lane names no member of the roster."""
    from . import coord
    owner = s.get("owner") or "main"
    if owner == "main":
        lanes = coord.authors(s)
        if not lanes:
            return MAIN
        owner = lanes[-1]
    from . import crew
    lane = (run.get("agents") or {}).get(owner) or {}
    m = crew._for_label(lane.get("persona") or lane.get("label") or s.get("label") or "", roster)
    return m["id"] if m else None


def doers(run: dict, s: dict, roster=None) -> list:
    """Every member who did a step, first to last: the member of each lane that ran it (coord.authors, kept across a
    reopen, as doer reads one), so none of them approves it; [Morpheus] for the main session's own steps. A lane
    that names no member of the roster adds None."""
    from . import coord, crew
    lanes = coord.authors(s)
    if not lanes:
        return [MAIN]
    out = []
    for aid in lanes:
        lane = (run.get("agents") or {}).get(aid) or {}
        m = crew._for_label(lane.get("persona") or lane.get("label") or s.get("label") or "", roster)
        if (m["id"] if m else None) not in out:
            out.append(m["id"] if m else None)
    return out


def _did(run: dict, s: dict, doer_of, roster=None) -> set:
    """The members who did step `s`: doers, and the one `doer_of` names."""
    return {doer_of(s), *doers(run, s, roster)}


def _who(aid, roster=None) -> str:
    from . import raci
    return "the developer" if aid == DEVELOPER else raci._name(aid, roster)


def _quoted(names) -> str:
    return ", ".join(f"“{n}”" for n in names)


# --------------------------------------------------------------------------- how a member's step ends

def glyph(check) -> str:
    """A Check's explicit verdict glyph: ✓, ✗, ⚠ or –; unmarked prose is no verdict."""
    t = str(check or "").strip()
    if not t:
        return ""
    if t[0] in "✓✗⚠–":
        return t[0]
    return "–" if t == "-" or t.startswith("- ") else ""


def lane_check_passes(check) -> bool:
    """Does a lane's own `dev progress step --check` close its step done? Only with its explicit ✓: words alone
    ("tests not run", "12 tests pass") are no verdict, so the step ends unverified and `dev progress step` says how to
    mark it. ⚠, ✗, – and an empty check do not either."""
    return glyph(check) == "✓"


def ending(lane: dict, report: str = "") -> tuple:
    """How a member's step ends at its SubagentStop -> (state, why, check): "done" with the evidence's Check, or
    "unverified" with the reason and "". `report`: the member's last message, whose readable status block's Check
    decides; a report without a readable block never borrows an earlier ✓ of its lane. With no report at all, the
    last `dev progress step --check` its lane recorded decides (lane_check_passes)."""
    from . import canary
    status = canary.parse_status(report or "")
    said = (status or {}).get("check") or ""
    g = glyph(said)
    if g == "✓":
        return "done", f"its report's Check: {said[:120]}", said
    if status is not None:
        return "unverified", f"its report has no Check ✓: {said[:120] or 'no Check'}", ""
    if str(report or "").strip():
        return "unverified", "its report has no Check ✓ (no readable status block)", ""
    # the latest step update decides: one recorded without evidence does not complete work an earlier ✓ described
    checks = [str(u.get("check") or "").strip() for u in lane.get("updates") or [] if u.get("kind") == "step"]
    if checks and lane_check_passes(checks[-1]):
        return "done", f"its last dev progress step --check: {checks[-1][:120]}", checks[-1]
    if checks:
        return "unverified", f"its last dev progress step --check is {checks[-1][:120]}", ""
    return "unverified", "no evidence: no Check ✓ in its report and no dev progress step --check from its lane", ""


# --------------------------------------------------------------------------- approvals

def verdict_of(check) -> str:
    """An approval's verdict from its Check: ✓ approves, ✗ or ⚠ asks for changes. A Check that starts with none of
    them (no Check, "–", or words alone such as "tests not run") is no verdict: an approval needs the mark itself."""
    g = glyph(check)
    if g == "✓":
        return "approved"
    if g in ("✗", "⚠"):
        return "changes"
    raise ApprovalError("an approval needs a Check that starts with its mark: --check \"✓ <what you checked>\" "
                        "approves, --check \"✗ <what to change>\" asks for changes")


def split_steps(text) -> list:
    """"api, screens; cli" -> ["api", "screens", "cli"]."""
    items = text if isinstance(text, (list, tuple)) else re.split(r"[,;]", str(text or ""))
    return [str(x).strip() for x in items if str(x or "").strip()]


def _steps(run: dict, names) -> list:
    """The plan steps named (exact name, any case, or 1-based number). ApprovalError for an unknown one."""
    plan = run.get("plan") or []
    out, unknown = [], []
    for n in split_steps(names):
        s = plan[int(n) - 1] if n.isdigit() and 1 <= int(n) <= len(plan) else \
            next((x for x in plan if str(x.get("name") or "").lower() == n.lower()), None)
        if s is None:
            unknown.append(n)
        elif all(s is not x for x in out):
            out.append(s)
    if unknown:
        raise ApprovalError(f"no step {_quoted(unknown)} in the plan: " +
                            "; ".join(f"{i}. {x.get('name')}" for i, x in enumerate(plan, 1)))
    if not out:
        raise ApprovalError("name the steps it approves: --approves \"<step>[, <step>]\"")
    return out


def decision_steps(run: dict, text) -> list:
    """The step names a decision approves (`dev crew ask --decision … --approves "…"`), checked against the plan."""
    return [s["name"] for s in _steps(run, text)]


def _yes(answer) -> bool:
    return str(answer or "").strip().lower().startswith(("approve", "yes"))


def _answer_words(d: dict) -> str:
    """A decision's answer without its option letter: "A" or "A: approve" -> "approve" (options carry letters)."""
    from .progress import option_of
    text = str(option_of(d, d.get("answer")) or d.get("answer") or "")
    head, sep, rest = text.partition(":")
    return rest.strip() if sep and len(head.strip()) == 1 and head.strip().isalpha() else text


def verdicts(run: dict) -> list:
    """Every verdict on the run's steps, oldest first: its approvals, and the decisions that name steps, decided with
    the developer's answer as the tech lead recorded it (an automatic decision approves nothing)."""
    out = [a for a in run.get("approvals") or [] if isinstance(a, dict)]
    for d in run.get("decisions") or []:
        if d.get("approves") and d.get("state") == "decided" and d.get("by") not in ("auto", "", None):
            out.append({"ts": d.get("decided") or d.get("ts") or 0, "by": DEVELOPER, "steps": list(d["approves"]),
                        "verdict": "approved" if _yes(_answer_words(d)) else "changes", "via": "decision",
                        "decision": d.get("id")})
    return sorted(out, key=lambda a: a.get("ts") or 0)


def _approved(entries: list, s: dict, who: str) -> bool:
    """Is `who`'s last verdict on this step, given after it finished, an approval? A step with no finish time is
    never approved: no verdict can be shown to come after its work."""
    if not s.get("finished"):
        return False
    last = None
    for a in entries:
        if a.get("by") == who and s.get("name") in (a.get("steps") or []) and (a.get("ts") or 0) >= s["finished"]:
            last = a.get("verdict")
    return last == "approved"


def owed(run: dict, doer_of=None, roster=None) -> list:
    """[(approver id, [step names])] still to approve the run's finished steps, in plan order. `doer_of(step)`: who
    did it (default `doer`). Morpheus is never listed: he approves by ending the run."""
    from . import raci
    doer_of = doer_of or (lambda s: doer(run, s, roster))
    entries = verdicts(run)
    out = {}
    for s in run.get("plan") or []:
        if s.get("state") != "done":
            continue
        who = approver(raci.step_activity(s, roster), _did(run, s, doer_of, roster))
        if who and who != MAIN and not _approved(entries, s, who):
            out.setdefault(who, []).append(s.get("name") or "?")
    return sorted(out.items())


def mark_unverified(s: dict, now: float, why: str = ""):
    """Step `s` ends unverified now, and keeps when (`unverified_at`, exact; `ended`, when its work last ended, which
    saw reads) and why (`unverified_why`): an approval's ✓ closes it only when given after that (record), so a verdict
    on earlier work never closes work redone since, and its approver hears why it is unverified (unverified_reason)
    before its ✓ counts."""
    s.update(state="unverified", unverified_at=now, ended=now, unverified_why=str(why or "")[:300])


def unverified_reason(s: dict) -> str:
    """“<step>”, unverified: <why it ended unverified>, for the line of an approval that closes it."""
    why = (s or {}).get("unverified_why") or ""
    return f"“{(s or {}).get('name')}”, unverified" + (f": {why}" if why else "")


def record(run: dict, by: str, steps, verdict: str, now: float, via: str = "step", check: str = "",
           doer_of=None, roster=None, unverified: bool = False) -> dict:
    """Record `by`'s verdict ("approved" or "changes") on the named steps, in the run -> the entry. Refused, whole,
    when a step is not done, has no kind of work (so no approver), when `by` did it (self-approval) or is not its
    approver. `unverified`: the caller closes the unverified steps an approval names, as a review step's ✓ closes the
    unverified work it follows, so its approver's ✓ takes them, listed in the entry's `closes`; a ✗ still leaves them
    unverified, refused, and so is a verdict given (`now`) before the step last ended unverified (`unverified_at`,
    mark_unverified): it saw older work. The developer approves through a decision that names the steps (verdicts),
    never here."""
    from . import raci
    if verdict not in VERDICTS:
        raise ApprovalError(f"the verdict is one of {', '.join(VERDICTS)}")
    if by == DEVELOPER:
        raise ApprovalError("the developer approves through a decision: dev crew ask --decision \"Approve …?\" "
                            "--options \"A: approve | B: changes\" --recommend A --approves \"<step>\", then record "
                            "their answer with dev crew decide")
    doer_of = doer_of or (lambda s: doer(run, s, roster))
    targets = _steps(run, steps)
    problems, closes = [], []
    for s in targets:
        if s.get("state") == "unverified" and unverified and verdict != "approved":
            problems.append(f"“{s['name']}” is unverified: only its approver's ✓ closes it; a ✗ leaves it for the "
                            f"tech lead to reopen (dev progress reopen \"{s['name']}\" --why \"…\")")
            continue
        closing = s.get("state") == "unverified" and unverified  # the caller ends it done, at or before this verdict
        if closing and now < (s.get("unverified_at") or 0):
            problems.append(f"“{s['name']}” ended unverified at {_iso(s['unverified_at'])}, after this verdict "
                            f"({_iso(now)}): a verdict covers only the work it saw, so give it again on the new work")
            continue
        if closing:
            closes.append(s["name"])
        elif s.get("state") != "done":
            problems.append(f"“{s['name']}” is {s.get('state') or 'pending'}, not done: Morpheus closes it with "
                            f"evidence first (dev progress step --step \"{s['name']}\" --check \"…\")")
            continue
        if not closing and not s.get("finished"):
            problems.append(f"“{s['name']}” has no finish time, so no approval can be shown to come after its "
                            f"work: dev progress reopen \"{s['name']}\" --why \"…\", then close it with evidence")
            continue
        did = _did(run, s, doer_of, roster)
        should = approver(raci.step_activity(s, roster), did)
        if should is None:  # no kind of work: devkit cannot tell who approves it, so nobody may
            problems.append(f"“{s['name']}” has no kind of work, so devkit cannot tell who approves it: declare one "
                            f"(dev progress assign \"{s['name']}\" --to <member> --activity <id>), then approve it")
        elif by in did:
            problems.append(f"self-approval: {_who(by, roster)} did “{s['name']}”, and {_who(should, roster)} "
                            f"approves it")
        elif should and should != by:
            problems.append(f"{_who(should, roster)} approves “{s['name']}”, not {_who(by, roster)}")
    if problems:
        raise ApprovalError("; ".join(problems))
    # the exact time: rounded, an approval moments after the finish could fall before it
    entry = {"ts": now, "by": by, "steps": [s["name"] for s in targets], "verdict": verdict, "via": via}
    if check:
        entry["check"] = str(check)[:300]
    if closes:
        entry["closes"] = closes
    run["approvals"] = [a for a in run.get("approvals") or []][-399:] + [entry]
    return entry


def is_review(s: dict, roster=None) -> bool:
    """The one rule for a review step, which every caller uses: its kind of work is review, or the member it is
    assigned to works review-only (crew.json `tools`). Such a step starts on the unverified work it
    follows (progress.deps_open), and its Check is its member's verdict on that work (from_review,
    progress._verified_by_review). The architecture gate is one whatever it declares. A RACI or roster that cannot be
    read makes no step a review step."""
    from . import crew, raci
    if s.get("stage") == "gate":
        return True
    try:
        act = raci.step_activity(s, roster)
        if act and act.get("id") == "review":
            return True
        m = crew._for_label(s.get("label") or "", roster) if s.get("label") else None
    except Exception:
        return False
    return bool(m and m.get("tools") == "review")


def began(run: dict, s: dict):
    """When review step `s` began in the lane that holds it: when that lane moved to it. The lane takes it (`taken`)
    when it is assigned or its work ends, even while it still runs an earlier review, since reviews share a lane; it
    moves to it once each step it held open then has let go of the lane (_let_go), so work that ended while the lane
    was still on the earlier step is work this review saw. Until then, a review still open began at nothing yet
    (None); one that ended no later than such a step (one report ends them all) began when the lane took it, since
    when it moved to it is unknown. Without `taken` (a step recorded before steps kept it), the later of the lane's
    start and the step's. A reopened review keeps its first start. None when nothing is known."""
    owner = s.get("owner") or ""
    lane = (run.get("agents") or {}).get(owner) or {}
    took = s.get("taken") or s.get("started")
    times = [t for t in (lane.get("started"), took) if isinstance(t, (int, float))]
    if not times:
        return None
    since = max(times)
    if not isinstance(took, (int, float)):
        return since
    ends = []
    for x in run.get("plan") or []:
        t = x.get("taken") or x.get("started") if isinstance(x, dict) else None
        if x is s or not isinstance(t, (int, float)) or t >= took or x.get("owner") != owner:
            continue  # another lane's, or one the lane took with this review or after it
        end = _let_go(run, x)
        if end is None or end > took:
            ends.append(end)  # the lane still held it when it took this review
    if not ends:
        return since
    mine = _let_go(run, s)
    if None in ends or (mine is not None and max(ends) >= mine):
        return None if mine is None else since
    return max([since] + ends)


def _let_go(run: dict, x: dict):
    """When the lane that owns step `x` was done with it: its first `dev progress step --step <x> --check …` since it
    took it (a review stays running after its member's verdict, until the report), else when the step stopped holding
    the lane: a done or skipped step when it finished, an unverified one when it ended so, a blocked one when it was
    blocked (the run's history). None while it runs with no verdict; 0 when the record does not say: long ago."""
    state = x.get("state")
    if state == "running":
        t = None
    elif state in ("done", "skipped"):
        t = x.get("finished")
    elif state == "unverified":
        t = x.get("ended") or x.get("unverified_at")
    elif state == "blocked":
        t = next((h.get("ts") for h in reversed(run.get("history") or []) if isinstance(h, dict)
                  and h.get("step") == x.get("name") and h.get("to") == "blocked"), None)
    else:
        t = 0
    t = t if isinstance(t, (int, float)) or t is None else 0
    took = x.get("taken") or x.get("started") or 0
    lane = (run.get("agents") or {}).get(x.get("owner") or "") or {}
    said = next((u["ts"] for u in lane.get("updates") or [] if isinstance(u, dict) and u.get("kind") == "step"
                 and u.get("step") == x.get("name") and str(u.get("check") or "").strip()
                 and isinstance(u.get("ts"), (int, float)) and u["ts"] >= took - 1), None)  # updates keep whole seconds
    return said if said is not None and (t is None or said < t) else t


def saw(run: dict, review: dict, x: dict, closed=()) -> bool:
    """Did review step `review` see the work of step `x` it follows? Only when that work last ended (`ended`) before
    the review began (began). A close of unverified work (the tech lead's evidence, an approval's ✓, a review's ✓)
    does not move when that work ended, so it never hides work from a review that saw it; work reopened or taken again
    by a new launch since ends later, so a verdict on the old work neither closes nor approves it. A step saved
    before steps kept `ended`: when it last ended unverified (mark_unverified), for one the review's ✓ has just closed
    (`closed`) too, else when it finished. True when the review cannot be dated."""
    since = began(run, review)
    if since is None:
        return True
    end = x.get("ended")
    if end is None:
        old = x.get("state") == "unverified" or x.get("name") in closed
        end = x.get("unverified_at") if old else x.get("finished")
    return (end or 0) <= since


def from_review(run: dict, s: dict, check: str, now: float, doer_of=None, roster=None, closed=(), unseen=()):
    """A review step (is_review) ended with this Check: its doer's verdict on the steps it comes after that they
    approve and that it saw (saw; `closed`: the unverified ones its ✓ just closed; `unseen`: those that got work
    since it began, which the caller found in the work records) -> the entry, or None when it is not a review, has
    no verdict, or follows none of theirs."""
    from . import raci
    if not is_review(s, roster):
        return None
    doer_of = doer_of or (lambda x: doer(run, x, roster))
    who = doer_of(s)
    try:
        verdict = verdict_of(check)
    except ApprovalError:
        return None
    by_name = {x.get("name"): x for x in run.get("plan") or []}
    mine = [x["name"] for x in (by_name.get(n) for n in s.get("after") or [])
            if x and x.get("state") == "done" and who not in _did(run, x, doer_of, roster) and
            approver(raci.step_activity(x, roster), _did(run, x, doer_of, roster)) == who and saw(run, s, x, closed)
            and x["name"] not in unseen]
    if not who or not mine:
        return None
    return record(run, who, mine, verdict, now, via="review", check=check, doer_of=doer_of, roster=roster)


def recheck_open(run: dict) -> list:
    """[(step name, [reopened steps it used])]: steps flagged recheck (progress._recheck_dependents), not skipped."""
    return [(s["name"], list(s["recheck"])) for s in run.get("plan") or []
            if s.get("recheck") and s.get("state") != "skipped"]


def message(owed_, rechecks=(), roster=None) -> str:
    """Why the run cannot end yet, and how to settle each part."""
    from . import raci
    parts = []
    if owed_:
        parts.append("the work is not approved yet (the crew's RACI): " +
                     "; ".join(f"{_who(a, roster)} approves {_quoted(steps)}" for a, steps in owed_) + ".")
        members = [(a, steps) for a, steps in owed_ if a != DEVELOPER]
        if members:
            a, steps = members[0]
            parts.append(f"A member approves with a review step after the work (dev progress add \"review=20m after "
                         f"{steps[0]}\", then dev progress assign review --to {raci.handle(a, roster)}), or with dev "
                         f"progress step \"…\" --check \"✓ …\" --approves \"<step>\".")
        mine = dict(owed_).get(DEVELOPER)
        if mine:
            parts.append(f"The developer approves through a decision: dev crew ask --decision \"Approve "
                         f"{_quoted(mine)}?\" --options \"A: approve | B: changes\" --recommend A --approves "
                         f"\"{', '.join(mine)}\", then dev crew decide with their answer.")
    if rechecks:
        parts.append("To recheck: " + "; ".join(f"“{n}” used {_quoted(d)}, reopened since" for n, d in rechecks) +
                     f". Reopen and redo it, or confirm it still holds: dev progress confirm \"{rechecks[0][0]}\" "
                     f"--why \"…\".")
    parts.append("Or end with --why \"<reason>\".")
    return " ".join(parts)


def end_check(run: dict, why: str = "", now: float | None = None, doer_of=None, roster=None) -> dict:
    """Before `dev progress done`: ApprovalError naming each approval owed and each step to recheck; with `why`, the
    override to record (run["raci_overrides"]). {} when nothing stands in the way."""
    o, rc = owed(run, doer_of, roster), recheck_open(run)
    if not (o or rc):
        return {}
    if not str(why or "").strip():
        raise ApprovalError(message(o, rc, roster))
    return {"ts": round(now or time.time()), "step": "(end of run)", "why": why, "owed": [[a, s] for a, s in o],
            "recheck": [[n, d] for n, d in rc]}


# --------------------------------------------------------------------------- the reconciler

def limits() -> dict:
    """LIMITS, with `progress.stale_agent_minutes` from devkit's configuration."""
    from . import core
    out = dict(LIMITS)
    try:
        out["stale_minutes"] = float((core.CFG.get("progress") or {}).get("stale_agent_minutes") or
                                     LIMITS["stale_minutes"])
    except (TypeError, ValueError):
        pass
    return out


def _iso(ts) -> str:
    return time.strftime("%H:%M:%S", time.localtime(ts or 0))


def _last_activity(lane: dict, f: dict) -> float:
    seen = [lane.get("started") or 0, lane.get("resumed_at") or 0, f.get("last_seen") or f.get("transcript_mtime") or 0,
            f.get("active") or 0]  # active: its last activity anywhere (progress.agent_facts), when the sweep read it
    return max(seen + [u.get("ts") or 0 for u in lane.get("updates") or []])


def _worked_since(lane: dict, f: dict, s: dict) -> bool:
    """Did the member of `lane` work after its step `s` went back for a new launch (`lost_at`, when it went)? Only
    then does the lane take the step back: a lane its run still lists as running may be one whose member ended or
    went stale. A step lost before `lost_at` was recorded counts any activity."""
    return _last_activity(lane, f) > (s.get("lost_at") or 0)


def _lane_move(aid, frm, to, why, at=None) -> dict:
    return {"kind": "lane", "id": aid, "from": frm, "to": to, "why": why, "at": at}


def _step_move(s, to, owner, why) -> dict:
    return {"kind": "step", "id": s["name"], "from": s.get("state"), "to": to, "owner_from": s.get("owner") or "main",
            "owner": owner, "why": why}


def stop_moves(run: dict, aid: str, why: str, at=None, now: float | None = None) -> list:
    """A lane that stopped before its report (TaskStop, an interruption): the lane ends stopped, which frees its slot,
    and each open step it owns (running, or blocked on a decision) waits for a new launch, back with Morpheus, unless
    a live lane of the same member holds it (progress.live_holder). [] when the lane is not working or lost."""
    from .progress import live_holder
    lane = (run.get("agents") or {}).get(aid) or {}
    if lane.get("state") not in ("running", "lost"):
        return []
    moves = [_lane_move(aid, lane["state"], "stopped", why, at=at)]
    for s in run.get("plan") or []:
        if s.get("owner") == aid and s.get("state") in ("running", "blocked"):
            holder = live_holder(run, aid, s, now)
            moves.append(_step_move(s, "running", holder, f"{why}; a live lane of its member holds it") if holder
                         else _step_move(s, "pending", "main", f"{why}; the step waits for a new launch"))
    return moves


def reconcile(run: dict, facts: dict, now: float, lim: dict | None = None) -> list:
    """The transitions the facts call for, without changing the run. Facts: per lane `meta_finished` (when its
    meta file said finished), `meta_running`, `stopped_at` (when its own transcript ended with its interruption),
    `ended_how` (what saw the end, when it was not the meta file beside the session's own transcript), `last_seen`
    (its last hook), `transcript_mtime` and `active` (its last activity anywhere); the session's `ended` and `alive`;
    the session's `launches`.
    Rules: a working lane whose meta finished `finish_grace` ago with no SubagentStop is unverified, its steps too
    (a step that started after that finish, which nobody worked on, waits for a new launch instead), and frees its
    slot; one whose transcript ends with its interruption stopped (stop_moves); one silent past `stale_minutes`, or
    whose session ended while its meta does not say it runs, is lost, and its steps wait for an owner; a lost lane
    seen again works again and takes back the steps it lost; the run of an ended session is orphaned; a launch
    pending past `launch_ttl` fails."""
    lim = {**LIMITS, **(lim or {})}
    facts = facts or {}
    fl, sess = facts.get("lanes") or {}, facts.get("session") or {}
    from .progress import _label_matches
    ended = sess.get("ended") is not None or sess.get("alive") is False
    plan = run.get("plan") or []
    moves = []
    for aid, lane in sorted((run.get("agents") or {}).items()):
        f, st = fl.get(aid) or {}, lane.get("state")
        mine = [s for s in plan if s.get("owner") == aid and s.get("state") == "running"]
        lost = [s for s in plan if s.get("lost_from") == aid and s.get("state") == "pending"  # and not reassigned
                and (s.get("owner") or "main") == "main" and (not s.get("label") or _label_matches(s["label"], lane))]
        if lane.get("over_limit"):  # a Codex launch over the crew's limits gave its step back: it never takes it again
            lost = []
        if st == "running":
            mf = f.get("meta_finished")
            silent = now - _last_activity(lane, f)
            if mf is not None and now - mf >= lim["finish_grace"]:
                how = f" ({f['ended_how']})" if f.get("ended_how") else ""
                why = f"finished at {_iso(mf)} with no SubagentStop{how}: no report, so no evidence"
                moves.append(_lane_move(aid, st, "unverified", why, at=mf))
                late = f"it started after its member finished at {_iso(mf)}: nobody worked on it, so it waits for a " \
                       f"new launch"  # delegated or assigned into a lane whose member had already ended
                moves += [_step_move(s, "pending", "main", late) if (s.get("started") or 0) > mf
                          else _step_move(s, "unverified", aid, why) for s in mine]
            elif f.get("stopped_at") is not None:
                how = f.get("ended_how") or "its transcript ends with its interruption"
                moves += stop_moves(run, aid, f"interrupted at {_iso(f['stopped_at'])} ({how}), before its report",
                                    at=f["stopped_at"], now=now)
            elif silent > lim["stale_minutes"] * 60 or (ended and not f.get("meta_running")):
                why = (f"silent for {silent / 60:.0f} minutes" if silent > lim["stale_minutes"] * 60 else
                       "its session ended") + "; the step waits for a new owner"
                moves.append(_lane_move(aid, st, "lost", why, at=_last_activity(lane, f)))
                moves += [_step_move(s, "pending", "main", why) for s in mine]
            elif mf is None:  # a member whose meta said finished is inside finish_grace, not back at work
                moves += [_step_move(s, "running", aid, "its member works again") for s in lost
                          if _worked_since(lane, f, s)]
        elif st == "lost" and (f.get("last_seen") or 0) > (lane.get("lost_at") or 0):
            moves.append(_lane_move(aid, st, "running", f"recovered: seen at {_iso(f['last_seen'])}",
                                    at=f["last_seen"]))
            moves += [_step_move(s, "running", aid, "its member works again") for s in lost
                      if _worked_since(lane, f, s)]
    if ended and run.get("state") in LIVE:
        moves.append({"kind": "run", "id": run.get("goal") or "run", "from": run["state"], "to": "orphaned",
                      "why": sess.get("why") or "its session ended"})
    for tid, rec in sorted((facts.get("launches") or {}).items()):
        if rec.get("state") == "pending" and now - (rec.get("ts") or now) > lim["launch_ttl"]:
            moves.append({"kind": "launch", "id": tid, "from": "pending", "to": "failed",
                          "why": f"its agent did not start within {lim['launch_ttl'] // 60:.0f} minutes"})
    return moves


def _interval(run: dict, aid: str, at: float, open_: bool):
    ivs = run.setdefault("intervals", [])
    if open_:
        if not any(iv[1] is None and iv[2] == "agent" and iv[3] == aid for iv in ivs):
            ivs.append([round(at, 1), None, "agent", aid])
        return
    for iv in ivs:
        if iv[1] is None and iv[2] == "agent" and iv[3] == aid:
            iv[1] = round(max(at, iv[0]), 1)


def apply(run: dict, moves: list, now: float) -> list:
    """Make the lane, step and run transitions on this (freshly read) run, each only while its `from` still holds
    -> the transitions made. Launch transitions belong to the session record (`apply_session`)."""
    agents, made = run.get("agents") or {}, []
    steps = {s.get("name"): s for s in run.get("plan") or []}
    for m in moves:
        if m["kind"] == "lane":
            lane = agents.get(m["id"])
            if not lane or lane.get("state") != m["from"]:
                continue
            lane["state"] = m["to"]
            if m["to"] == "running":  # recovered: its silence counts from when it was seen again
                admitted = m.get("at") or now
                # Codex compares this admission with native interruption timestamps.
                # Rounding upward can hide a later stop; Claude keeps its existing precision.
                lane.update(finished=None, recovered=round(now, 1),
                            resumed_at=admitted if run.get("agent") == "codex" else round(admitted, 1))
                _interval(run, m["id"], now, True)
            else:
                lane["finished"] = round(m.get("at") or now, 1)
                _interval(run, m["id"], lane["finished"], False)
                if m["to"] == "lost":
                    lane["lost_at"] = now  # exact: rounded up, a hook moments later would not recover it
            run.setdefault("history", []).append({
                "ts": round(now), "step": f"(lane {lane.get('persona') or lane.get('label') or m['id']})",
                "from": m["from"], "to": m["to"], "by": "devkit", "why": m["why"][:300]})
            run["history"] = run["history"][-200:]
        elif m["kind"] == "step":
            s = steps.get(m["id"])
            if not s or s.get("state") != m["from"] or (s.get("owner") or "main") != m["owner_from"]:
                continue
            s.update(state=m["to"], owner=m["owner"])
            if m["to"] == "unverified":
                mark_unverified(s, now, m["why"])
            if m["to"] == "pending" and m["owner"] == "main":
                s.update(lost_from=m["owner_from"], lost_at=now)  # taken back after new work only (_worked_since)
                s.pop("waiting", None)  # back with Morpheus: no decision blocks it any more
            else:
                s.pop("lost_from", None)
                s.pop("lost_at", None)
            run.setdefault("history", []).append({"ts": round(now), "step": s["name"], "from": m["from"],
                                                  "to": m["to"], "by": "devkit", "why": m["why"][:300]})
            run["history"] = run["history"][-200:]
        elif m["kind"] == "run":
            if run.get("state") != m["from"]:
                continue
            run.update(state=m["to"], orphaned={"ts": round(now), "why": m["why"]})
        else:
            continue
        made.append(m)
    return made


def apply_session(sess: dict, moves: list, now: float) -> list:
    """Make the launch transitions on this (freshly read) session record -> the transitions made."""
    made = []
    for m in moves:
        rec = (sess.get("launches") or {}).get(m["id"]) if m["kind"] == "launch" else None
        if rec and rec.get("state") == m["from"]:
            rec.update(state=m["to"], failed=round(now, 1), why=m["why"])
            made.append(m)
    return made


def audit_moves(run: dict, moves: list):
    """One audit record per transition made (crew.<state>, plan.<state>, run.<state>, crew.launch-<state>), and for
    each lane that stopped, was lost or ended unverified a notice that wakes the run's main session
    (watch.lane_notices): the hooks and the sweep reach here after the run's lock is released."""
    try:
        from . import watch
        watch.lane_notices(run, moves)
    except Exception:
        pass  # a notice never fails a transition
    try:
        from . import audit
    except Exception:
        return
    prefix = {"lane": "crew.", "step": "plan.", "run": "run.", "launch": "crew.launch-"}
    for m in moves:
        audit.record(prefix.get(m["kind"], "crew.") + m["to"], str(m["id"])[:200], m.get("why") or "", m["to"],
                     project=run.get("project") or "", by="devkit", was=m.get("from") or "")


INTERRUPTED = "[Request interrupted by user"  # Claude Code's record when an agent is stopped or interrupted
TAIL_BYTES = 4096  # an interruption record is under 1 KB; a longer last line is something else


def interrupted_at(path):
    """When the agent whose transcript this is was stopped: the time of its last record when that record is Claude
    Code's interruption (TaskStop, Esc), and None when the agent wrote anything after it (it works again), its last
    record is another one, or the file cannot be read."""
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as fh:
            fh.seek(max(0, size - TAIL_BYTES))
            tail = fh.read().decode("utf-8", "replace")
        mtime = os.path.getmtime(path)
    except OSError:
        return None
    lines = [ln for ln in tail.split("\n") if ln.strip()]
    if not lines or (size > TAIL_BYTES and len(lines) < 2):
        return None  # the window starts inside the last record: too long to be an interruption
    from . import core
    try:
        rec = core.load_json(lines[-1])  # written from what the agent's model produced: depth-bounded
    except ValueError:
        return None
    msg = rec.get("message") if isinstance(rec, dict) else None
    if not isinstance(msg, dict) or rec.get("type") != "user":
        return None
    content = msg.get("content")
    texts = [content] if isinstance(content, str) else \
        [c.get("text") for c in content or [] if isinstance(c, dict) and c.get("type") == "text"]
    if len(texts) != 1 or not str(texts[0] or "").startswith(INTERRUPTED):
        return None
    try:
        import datetime as dt
        return dt.datetime.fromisoformat(str(rec["timestamp"]).replace("Z", "+00:00")).timestamp()
    except (KeyError, ValueError):
        return mtime


def meta_reader(transcript_path):
    """`meta(aid)` for `facts`, or None without a main transcript: Claude Code's
    `<main transcript>/subagents/agent-<aid>.meta.json` (its `finished`, and the file's modification time as when),
    the modification time of the agent's own transcript, and when that transcript says it was stopped
    (interrupted_at). {} when the agent has no meta file."""
    t = str(transcript_path or "")
    if not t.endswith(".jsonl"):
        return None
    folder = Path(t[:-len(".jsonl")]) / "subagents"

    def read(aid: str) -> dict:
        if not AGENT_ID.fullmatch(str(aid or "")):
            return {}
        p = folder / f"agent-{aid}.meta.json"
        try:
            mtime, doc = p.stat().st_mtime, json.loads(p.read_text())
        except (OSError, ValueError):
            return {}
        log = folder / f"agent-{aid}.jsonl"
        try:
            tmt = log.stat().st_mtime
        except OSError:
            tmt = None
        finished = isinstance(doc, dict) and doc.get("finished") is True
        return {"finished": finished, "mtime": mtime, "transcript_mtime": tmt,
                "stopped": None if finished or tmt is None else interrupted_at(log)}
    return read


def facts(run: dict, sess, now: float | None = None, meta=None, alive=None, seen=None) -> dict:
    """What the reconciler needs, read outside any lock. `sess`: the session record, None when it is gone (SessionEnd
    deletes it). `meta(aid)`: a lane's meta file (`meta_reader`). `alive(pid, pid_start)`: whether the session's
    process still runs (`pid_alive`); None leaves it unknown, as in the session's own hooks. `seen(aid)`:
    progress.agent_facts, what devkit and Claude Code saw of the agent anywhere on this Mac (its lane in every run,
    its records beside every session transcript devkit knows): a running lane whose member ended there, after its
    last activity, ends as if its own meta file said so (`ended_how` says what saw it), and its last activity
    anywhere (`active`) counts for its silence. After a compaction gives the conversation a new session id, Claude
    Code writes the agent's records beside the new transcript, where the meta file beside the run's own never is."""
    now = now or time.time()
    subs = (sess or {}).get("subagents") or {}
    lanes = {}
    for aid, lane in (run.get("agents") or {}).items():
        if lane.get("state") not in ("running", "lost"):
            continue
        m = (meta(aid) if meta else None) or {}
        lanes[aid] = {"meta_finished": (m.get("mtime") or now) if m.get("finished") else None,
                      "meta_running": bool(m) and not m.get("finished") and m.get("stopped") is None,
                      "stopped_at": m.get("stopped"),
                      "last_seen": lane.get("last_seen") or (subs.get(aid) or {}).get("last_seen"),
                      "transcript_mtime": m.get("transcript_mtime")}
        if seen is None:
            continue
        from .progress import lane_ended
        g = seen(aid)
        lanes[aid]["active"] = g.get("active") or None
        end = lane_ended(run, lane, g) if lane.get("state") == "running" else None
        if end and lanes[aid]["meta_finished"] is None and lanes[aid]["stopped_at"] is None:
            interrupted = "interruption" in end["how"]
            lanes[aid].update(meta_running=False, ended_how=end["how"],
                              **({"stopped_at": end["at"]} if interrupted else {"meta_finished": end["at"]}))
    if sess is None:
        session = {"ended": now, "alive": None, "why": "its session record is gone (the session ended)"}
    elif sess.get("ended"):
        e = sess["ended"]
        session = {"ended": (e.get("ts") if isinstance(e, dict) else e) or now, "alive": None,
                   "why": f"its session ended ({e.get('reason')})" if isinstance(e, dict) and e.get("reason")
                   else "its session ended"}
    else:
        pid = sess.get("pid")
        up = alive(pid, sess.get("pid_start")) if (pid and alive) else None
        session = {"ended": None, "alive": up, "why": "its session's process is gone" if up is False else ""}
    launches = {tid: {"ts": r.get("ts"), "state": r.get("state")}
                for tid, r in ((sess or {}).get("launches") or {}).items() if isinstance(r, dict)}
    return {"lanes": lanes, "session": session, "launches": launches}


def pid_start(pid) -> str:
    """When a process started, as `ps` says it ("Fri Nov  6 10:26:14 2026", spaces folded); "" when it cannot tell.
    Recorded with the pid at SessionStart (`pid_start`), so a reused pid is never taken for the session."""
    try:
        out = subprocess.run(["ps", "-o", "lstart=", "-p", str(int(pid))], capture_output=True, text=True, timeout=2,
                             env={**os.environ, "LC_ALL": "C"}).stdout
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        return ""
    return " ".join(out.split())


def pid_alive(pid, started=None):
    """Does this process still run, and is it the one that started at `started` (pid_start)? None when devkit
    cannot tell."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return None
    if pid <= 0:
        return None
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    except OSError:
        return None
    if not started:
        return True
    now_start = pid_start(pid)
    return (now_start == " ".join(str(started).split())) if now_start else None


def sweep(runs_dir=None, sessions_dir=None, now: float | None = None, alive=pid_alive) -> dict:
    """`dev sync --scheduled`: reconcile every live run on this Mac, each on its freshly read record ->
    {run file name: [transitions made]}. The facts are read before the run's lock is taken, with what devkit and
    Claude Code saw of each agent anywhere on this Mac (facts, `seen`), so a lane whose member ended under the
    conversation's newer session id closes too, with the reason in the run's history."""
    from . import progress, state
    now = now or time.time()
    runs_dir = Path(runs_dir or progress.RUNS)
    sessions_dir = Path(sessions_dir or progress.SESSIONS)
    lim, out = limits(), {}
    stops = sessions_dir == Path(progress.SESSIONS)  # pending stops live beside devkit's own session records
    files = sorted(runs_dir.glob("*.json")) if runs_dir.is_dir() else []
    # what devkit and Claude Code saw of each agent anywhere on this Mac: every run here, and Claude Code's records
    # beside every session transcript devkit knows (the run's own session may no longer be the conversation's)
    seen = progress.agent_facts([r for r in (state.read(f) for f in files) if isinstance(r, dict)],
                                progress._known_transcripts(sessions_dir))
    for f in files:
        run = state.read(f)
        if not isinstance(run, dict) or run.get("state") not in LIVE:
            continue
        if stops and run.get("agent") and run.get("session") and progress.apply_stops(run["agent"], run["session"]):
            run = state.read(f)  # a member's report that found the lock busy, before its lane is judged without it
            if not isinstance(run, dict) or run.get("state") not in LIVE:
                continue
        sess = state.read(sessions_dir / f.name)
        fx = facts(run, sess, now, meta=meta_reader((sess or {}).get("transcript")), alive=alive, seen=seen)
        if not reconcile(run, fx, now, lim):
            continue
        made = []

        def change(doc, fx=fx, made=made):
            made.extend(apply(doc, reconcile(doc, fx, now, lim), now))
            return doc if made else state.SKIP
        try:
            state.update(f, change, create=False, indent=1)
        except state.StateBusy:
            continue  # audited by state; the next sweep tries again
        if made:
            out[f.name] = made
            audit_moves(run, made)
    return out
