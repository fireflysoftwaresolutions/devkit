# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""The crew's coordination rules, in one place, as pure functions over a run record: no files, no hooks, and no
clock but the `now` a caller passes. progress.py calls them inside its own transaction, and so do the hooks through
progress.py, so every path that gives, takes, blocks or closes a step reads the same definitions.

- A lane *holds* the steps it owns in state running, and only those: a blocked, unverified, done, skipped or pending
  step holds no lane. Its write scope is the union of the globs of the steps it holds (`scope`), never a stored copy.
- A lane is *busy* while it holds a step that is not a review; review steps share a lane.
- A review is *independent* of its author: no lane of a member that ran a step the review follows, directly or
  through other work, takes it (`independent`), so nobody reviews, and approves, their own work. Members are
  compared as the member each lane works as (`lane_member`: its persona, else its launch description, else, for an
  author, the label of the step it ran), named by the caller's `who` (progress passes the roster's ids); a reviewer
  devkit cannot name by its own persona or description is independent of nobody. A step keeps the lanes that ran it
  (`authors`), so a reopen that gives it back to the tech lead never makes its author independent of it.
- An *intent* says who the tech lead gave a pending step to: a member (any of its lanes may take it) or one lane.
  It lives on the step, so a lane's end, stop or resume never loses it, and only a claim, a new assignment, the step
  leaving pending or the run's end removes it.
- A free lane *claims* the step its launch names first, then an answered blocked step put back at the front, then
  the steps bound to it, then its member's, each oldest first (`claimable`). A step a lane yielded (`yielded`: it
  joined that lane by the queue, and the lane closed a step of its brief instead) never goes back to it by its
  member's queue.
- A step given to a member, and not to one lane, joins a working lane by itself only when that is the member's one
  lane (`joins_by_role`): with two, only the lane whose launch or record names it takes it, since the others know
  nothing of it. A step a brief was just written for waits for that launch (`hold`), and a lane whose launch named
  no single step (`unnamed`) waits for the tech lead to say which it does.
- `check` returns the invariants a run record breaks, by id (I-owner, I-one-step, I-scope, I-separate, I-intent,
  I-claim, I-history, I-independent), so a test can check every action.

The scope glob rules live here too (`segments`, `globs_overlap`), since the overlap check that keeps two working
lanes apart is part of the same contract."""
from __future__ import annotations

import fnmatch

from . import flow

OPEN = ("running",)  # the only state that holds a lane and gives it scope
DONE = ("done", "skipped")
UNCLAIMABLE_BINDING = ("conflict", "unbound", "pending")  # a lane not bound to a launch of its own takes no step


def _plain_review(s: dict) -> bool:
    return s.get("activity") == "review" or s.get("stage") == "gate"


def _rv(review):
    return review or _plain_review


# --------------------------------------------------------------------------- lanes and members

def member_of(label: str) -> str:
    """The member a step's label names: "Tank" for "Tank" and for the launch description "Tank: the API"."""
    return (label or "").split(":", 1)[0].strip()


def label_matches(label: str, lane: dict) -> bool:
    """A step assigned to "Neo" belongs to the lane launched as "Neo: build the parser", or as devkit:neo."""
    lab = (label or "").strip().lower()
    if not lab or not isinstance(lane, dict):
        return False
    names = [(lane.get("label") or "").lower(), (lane.get("persona") or "").lower(), (lane.get("type") or "").lower()]
    return any(n and (n == lab or n.startswith(lab + ":") or n.startswith(lab + " ") or n.endswith(":" + lab)
                      or lab in n.split(":")[0]) for n in names)


def can_claim(lane: dict) -> bool:
    """May this lane take a step now? A member's own lane (not a helper's), running, bound to its launch, and not
    over the crew's limits or waiting for a slot."""
    return isinstance(lane, dict) and lane.get("state") == "running" and (lane.get("parent") or "main") == "main" \
        and lane.get("binding") not in UNCLAIMABLE_BINDING and not lane.get("over_limit") \
        and not lane.get("waits_slot")


def held(run: dict, aid: str) -> list:
    """The steps lane `aid` owns in state running, in plan order."""
    return [s for s in (run or {}).get("plan") or [] if s.get("owner") == aid and s.get("state") in OPEN]


def busy(run: dict, aid: str, step: dict | None = None, review=None) -> bool:
    """Does lane `aid` hold a step that keeps it from taking `step`? Any other step it holds, except that reviews
    share a lane: for a review `step`, the lane's other reviews do not count. Without `step`: whether it holds a
    step that is not a review."""
    rv = _rv(review)
    for x in held(run, aid):
        if x is step:
            continue
        if rv(x) and (step is None or rv(step)):
            continue
        return True
    return False


def _plain(name) -> str | None:
    """The member a persona or a label names, as written and without case: "Tank: the API" -> "tank"; None for none.
    The rule `who` defaults to; progress passes the roster's (progress.member_id), which also knows aliases."""
    return member_of(name).lower() or None


def lane_member(lane, label: str = "", who=None):
    """The member lane `lane` works as -> `who` of its persona, else of its launch description, else of `label` (the
    step an author ran, as approvals.doer reads it; a reviewer passes none); None when that names no member."""
    lane = lane if isinstance(lane, dict) else {}
    return (who or _plain)(lane.get("persona") or lane.get("label") or label or "")


def authors(step: dict) -> list:
    """The lanes that ran `step`, first to last: those it keeps (`authors`, so a reopen that gives it back to the
    tech lead never erases who did its work), then the lane that holds it now."""
    out = [a for a in step.get("authors") or [] if a and a != "main"]
    owner = step.get("owner") or "main"
    return out + ([owner] if owner != "main" and owner not in out else [])


def add_author(step: dict, aid: str):
    """Keep lane `aid` among the lanes that ran `step` (authors)."""
    if aid and aid != "main" and aid not in (step.get("authors") or []):
        step["authors"] = list(step.get("authors") or []) + [aid]


def _reviewer(step: dict, reviewer, who):
    """The member `reviewer` is: a lane, by its own persona or launch description (lane_member), never by the label of
    the review it would take, which says whom the review is for, not who the lane is; or a member's name."""
    if isinstance(reviewer, dict):
        return lane_member(reviewer, "", who)
    return who(str(reviewer or ""))


def own_work(run: dict, step: dict, reviewer, who=None, review=None) -> list:
    """The names of the steps review `step` follows, directly or through the steps those follow, that a lane of
    `reviewer`'s member ran (authors, kept across a reopen): a review after an integration of Tank's API reviews
    Tank's work too. A review on the way counts no author (its member reviewed that work, it did not build it), and
    the chain goes on through it to the work it reviewed. `reviewer`: the lane that would review it, or a member's
    name; `who`: the member a persona or label names (default `_plain`); `review`: which steps are reviews. [] when
    `reviewer` names no member."""
    who, rv = who or _plain, _rv(review)
    me = _reviewer(step, reviewer, who)
    if not me:
        return []
    agents = (run or {}).get("agents") or {}
    steps = {x.get("name"): x for x in (run or {}).get("plan") or []}
    out, seen, todo = [], {step.get("name")}, list(step.get("after") or [])
    while todo:
        name = todo.pop(0)
        if name in seen or name not in steps:
            continue
        seen.add(name)
        x = steps[name]
        todo += x.get("after") or []
        if not rv(x) and any(lane_member(agents.get(a), x.get("label") or "", who) == me for a in authors(x)):
            out.append(name)
    return out


def independent(run: dict, step: dict, reviewer, who=None, review=None) -> bool:
    """May `reviewer` (the lane that would review, or a member's name) review `step`? Not when a lane of its member
    ran a step `step` comes after, directly or through other work (own_work): a review never goes to its author,
    whichever of the author's lanes asks. Nor when devkit cannot tell which member `reviewer` is (`who` names none):
    it could be the author."""
    who = who or _plain
    return bool(_reviewer(step, reviewer, who)) and not own_work(run, step, reviewer, who, review)


def scope(run: dict, aid: str) -> list:
    """The globs lane `aid` may write: the union of the scopes of the steps it holds, sorted. [] when it holds no
    step, or only steps without a scope; progress.lane_scope tells those two apart for the edit check. An exclusion
    of one step counts for all of them here, so a lane never writes more than its steps say; what a lane keeps from
    others is read step by step (scopes_overlap, progress._scoped_steps)."""
    return sorted({g for s in held(run, aid) for g in s.get("scope") or [] if isinstance(g, str) and g})


def deps_open(run: dict, s: dict, review=None) -> list:
    """The steps `s` waits for that are not done or skipped, in the order of its `after`. A review does not wait for
    an unverified step: its Check is the verdict on that work. A review that ended with changes requested
    (`verdict` "changes", its ✗) is finished work: the step after it, the fix, does not wait for it, while the work
    it reviewed stays unapproved. In a product run, a step of product code also waits for the architecture gate
    (flow.waits): flow.GATE comes last, and is no step's name."""
    steps = {x.get("name"): x for x in (run or {}).get("plan") or []}
    out = [a for a in s.get("after") or [] if a in steps and steps[a].get("state") not in DONE
           and not (steps[a].get("state") == "unverified" and steps[a].get("verdict") == "changes")]
    if any(steps[a].get("state") == "unverified" for a in out) and _rv(review)(s):
        out = [a for a in out if steps[a].get("state") != "unverified"]
    return out + flow.waits(run, s)


# --------------------------------------------------------------------------- intents

def intent(step: dict) -> dict | None:
    """Who the tech lead gave pending step `step` to -> {"member", "lane", "rev", "ts", "by", "front", "hold"}, or
    None. `hold`: when a brief was written for it, so a new launch takes it; 0 without one.
    From `step["intent"]`; else from a queue entry of a run written before intents (`waits_lane`: one lane, or the
    exact form, bind to that lane; several lanes become the member's); else, for a pending step assigned by role
    that waits for a launch, the member, from the time it was assigned."""
    if not isinstance(step, dict):
        return None
    it = step.get("intent")
    if isinstance(it, dict):
        return {"member": it.get("member") or member_of(step.get("label")), "lane": it.get("lane") or None,
                "rev": it.get("rev") or 0, "ts": it.get("ts") or 0, "by": it.get("by") or "main",
                "front": bool(it.get("front")), "hold": it.get("hold") or 0}
    w = step.get("waits_lane")
    member = member_of(step.get("label"))
    if isinstance(w, dict) and (w.get("lane") or w.get("lanes")):
        lanes = [str(x) for x in (w.get("lanes") or [w.get("lane")]) if x]
        return {"member": member, "lane": lanes[0] if len(lanes) == 1 and not w.get("lanes") else None,
                "rev": w.get("revision") or step.get("assignment_revision") or 0, "ts": w.get("ts") or 0,
                "by": "main", "front": False, "hold": 0}
    if step.get("state") == "pending" and member and (step.get("owner") or "main") == "main":
        return {"member": member, "lane": None, "rev": step.get("assignment_revision") or 0,
                "ts": step.get("assigned_at") or step.get("added") or 0, "by": "main", "front": False, "hold": 0}
    return None


def joins_by_role(run: dict, aid: str, step: dict) -> bool:
    """May lane `aid` take pending step `step`, given to its member by role, without anything that names it? Only as
    the member's one working lane (with two, neither knows it is meant), never a step it yielded, nor as a follow-up
    of finished work or a launch that named no single step (`follow_up`, `unnamed`), nor a step held for a launch
    (`hold`: a brief was written for it) by a lane that was there before."""
    agents = (run or {}).get("agents") or {}
    lane, it = agents.get(aid) or {}, intent(step)
    if not it or it["lane"] or not label_matches(it["member"], lane) or aid in (step.get("yielded") or []) \
            or lane.get("follow_up") or lane.get("unnamed"):
        return False
    if it["hold"] and (lane.get("started") or 0) <= it["hold"]:
        return False
    return not any(k != aid and isinstance(v, dict) and v.get("state") == "running"
                   and (v.get("parent") or "main") == "main" and label_matches(it["member"], v)
                   for k, v in agents.items())


def set_intent(run: dict, step: dict, member: str, lane: str | None, now: float, front: bool = False) -> dict:
    """Record that `step` goes to `member`, to its lane `lane` when one is named. It replaces any earlier intent and
    any legacy queue entry; `front` puts it ahead of the lane's other intents (an answered blocked step)."""
    step.pop("waits_lane", None)
    step["intent"] = {"member": member, "lane": lane or None, "rev": step.get("assignment_revision") or 0,
                      "ts": round(now, 3), "by": "main", "front": bool(front)}
    return step["intent"]


def drop_intent(step: dict):
    step.pop("intent", None)
    step.pop("waits_lane", None)


def queued_lanes(step: dict) -> list:
    """The lanes a pending step is bound to by its intent ([] for a member-wide one or none). A legacy entry for
    several lanes lists them all."""
    w = step.get("waits_lane") if "intent" not in step else None
    if isinstance(w, dict) and w.get("lanes"):
        return [str(x) for x in w["lanes"] if x]
    it = intent(step) if step.get("state", "pending") == "pending" else None
    return [it["lane"]] if it and it.get("lane") else []


def claimable(run: dict, aid: str, launch_named=None, member_wide: bool = True, review=None,
              who=None) -> dict | None:
    """The step lane `aid` takes now, or None: of the pending steps whose dependencies are done and whose intent
    names this lane, or its member with no lane when its launch names the step or it is the member's one lane
    (joins_by_role; not when `member_wide` is False: a resume whose member has a new launch on its way leaves those to
    that launch), and that the lane is free for (busy), never a review of its member's own work (independent), the
    step its launch names
    (`launch_named`: a step or its name), then a front intent, then a lane-bound one, then a member-wide one, each
    oldest first, then in plan order. `who`: the member a persona or label names (independent)."""
    lane = ((run or {}).get("agents") or {}).get(aid)
    if not can_claim(lane):
        return None
    agents = run.get("agents") or {}
    named = launch_named.get("name") if isinstance(launch_named, dict) else launch_named
    found = []
    for i, s in enumerate(run.get("plan") or []):
        if s.get("state") != "pending":
            continue
        it = intent(s)
        if not it:
            continue
        if it["lane"]:
            other = agents.get(it["lane"]) or {}
            # a step bound to another lane goes to this one only when its launch names it and that lane ended
            if it["lane"] != aid and not (named and s.get("name") == named and other.get("state") != "running"
                                          and label_matches(it["member"], lane)):
                continue
        elif not member_wide or not (joins_by_role(run, aid, s) or (
                named and s.get("name") == named and label_matches(it["member"], lane) and not lane.get("follow_up")
                and aid not in (s.get("yielded") or []))):
            continue
        if deps_open(run, s, review) or busy(run, aid, s, review):
            continue
        if _rv(review)(s) and not independent(run, s, lane, who, review):
            continue  # the author's own work, or a lane devkit cannot name: another member reviews it
        rank = 0 if named and s.get("name") == named else 1 if it["front"] else 2 if it["lane"] else 3
        found.append((rank, it["ts"] or 0, i, s))
    return min(found, key=lambda t: t[:3])[3] if found else None


def claim(run: dict, aid: str, now: float, why: str, launch_named=None, member_wide: bool = True,
          review=None, who=None) -> dict | None:
    """Lane `aid` takes the step `claimable` chooses: pending -> running in that lane, its intent removed, with a
    history entry, and when it took it (`taken`: a review saw only the work that ended before). -> the step, or
    None."""
    s = claimable(run, aid, launch_named, member_wide, review, who)
    if s is None:
        return None
    s.update(owner=aid, state="running", started=s.get("started") or now, taken=now)
    add_author(s, aid)
    drop_intent(s)
    _history(run, s, "pending", "running", "devkit", why, now)
    return s


# --------------------------------------------------------------------------- blocking

def block(run: dict, step: dict, decision_id: str, now: float, why: str = "", by: str = "main"):
    """A running step waits for a decision (or the tech lead's `dev progress block`): blocked, its owner kept (the
    lane the answer returns it to), and it no longer holds that lane or gives it scope."""
    old = step.get("state")
    step["state"] = "blocked"
    if decision_id:
        step["waiting"] = decision_id
    _history(run, step, old, "blocked", by, why or (f"waiting for {decision_id}" if decision_id else "blocked"), now)


def unblock(run: dict, step: dict, lane_live: bool, now: float, why: str = "", review=None) -> str:
    """The decision a blocked step waited for is answered or withdrawn. Its lane still works and is free: it runs
    there again. Its lane works on another step: it waits first in that lane's intents. Its lane is gone: it waits
    first in its member's intents, for that member's next lane (never back to the tech lead). The tech lead's own
    blocked step runs again. -> "running" | "pending"."""
    step.pop("waiting", None)
    owner = step.get("owner") or "main"
    why = why or "the decision it waited for is answered"
    if not step.get("started") and flow.waits(run, step):  # it never began: the answer starts no code before the gate
        step.update(state="pending", owner="main")
        set_intent(run, step, member_of(step.get("label")), None, now, front=True) if step.get("label") else None
        _history(run, step, "blocked", "pending", "main", f"{why}; it waits for {flow.GATE}", now)
        return "pending"
    if owner == "main" or (lane_live and not busy(run, owner, step, review)):
        step["state"] = "running"
        _history(run, step, "blocked", "running", "main", why, now)
        return "running"
    step.update(state="pending", owner="main", started=None)
    if lane_live:
        set_intent(run, step, member_of(step.get("label")), owner, now, front=True)
        _history(run, step, "blocked", "pending", "main", f"{why}; its lane works on another step: it joins that "
                 f"lane first once that step closes", now)
    else:
        set_intent(run, step, member_of(step.get("label")), None, now, front=True)
        _history(run, step, "blocked", "pending", "main", f"{why}; its lane ended: it goes first to its member's "
                 f"next lane", now)
    return "pending"


# --------------------------------------------------------------------------- outcomes and invariants

def states(run: dict) -> dict:
    """{step name: state}, taken before a change for `changes`."""
    return {s.get("name"): s.get("state") for s in (run or {}).get("plan") or []}


def changes(before: dict, run: dict) -> list:
    """The steps whose state differs from `before` -> [(name, from, to)] in plan order (from None for a new step)."""
    return [(s.get("name"), before.get(s.get("name")), s.get("state")) for s in (run or {}).get("plan") or []
            if before.get(s.get("name")) != s.get("state")]


HISTORY_MARKS: dict = {}  # {how, tid} of the call this process runs for, set once (progress.mark_calls)


def _history(run: dict, s: dict, old, new, by: str, why: str, now: float):
    run.setdefault("history", []).append({"ts": round(now), "step": s.get("name"), "from": old, "to": new,
                                          "by": by or "main", "why": (why or "")[:300], **HISTORY_MARKS})
    run["history"] = run["history"][-200:]


def check(run: dict, now: float, review=None, who=None) -> list:
    """The invariants run record `run` breaks -> ["I-owner: …", …], [] when it is sound. `review`: which steps are
    reviews; `who`: the member a persona or label names (independent)."""
    out = []
    plan, agents = (run or {}).get("plan") or [], (run or {}).get("agents") or {}
    live = {k for k, v in agents.items() if isinstance(v, dict) and v.get("state") == "running"}
    rv = _rv(review)
    for s in plan:
        owner = s.get("owner") or "main"
        if s.get("state") in OPEN and owner != "main" and owner not in live:
            out.append(f"I-owner: “{s.get('name')}” runs in lane {owner}, which is "
                       f"{(agents.get(owner) or {}).get('state') or 'unknown'}")
        if s.get("state") != "pending" and "intent" in s:
            out.append(f"I-intent: {s.get('state')} “{s.get('name')}” still carries an intent")
    for aid in sorted(agents):
        lane = agents[aid]
        builds = [s.get("name") for s in held(run, aid) if not rv(s)]
        if len(builds) > 1:
            out.append(f"I-one-step: lane {aid} runs {', '.join(builds)}")
        for s in held(run, aid):
            if rv(s) and isinstance(lane, dict) and not independent(run, s, lane, who, rv):
                out.append(f"I-independent: lane {aid} reviews “{s.get('name')}”, which follows work its member did, "
                           f"or devkit cannot tell which member it is")
        if isinstance(lane, dict) and plan and ("handed_over" in lane or
                                                ("scope" in lane and sorted(lane["scope"] or []) != scope(run, aid))):
            out.append(f"I-scope: lane {aid} keeps a stored scope or hand-over that its running steps do not give")
        if aid in live:
            s = claimable(run, aid, review=review, who=who)
            if s is not None:
                out.append(f"I-claim: lane {aid} is free while “{s.get('name')}” waits for it")
    ids = sorted(live)
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            ga, gb = _scoped(run, a), _scoped(run, b)
            clash = [pair for x, ca in ga for y, cb in gb if not ca or not cb or ca == cb
                     for pair in scopes_overlap([g for g in x if not bare(g).startswith(("/", "~"))], y)]
            if clash:
                out.append(f"I-separate: lanes {a} and {b} both hold {clash[0][0]} / {clash[0][1]}")
    count = sum(1 for s in plan if s.get("state") in DONE)
    if (run or {}).get("step", count) != count:
        out.append(f"I-history: the run counts {run.get('step')} closed steps, the plan has {count}")
    last = {}
    for h in (run or {}).get("history") or []:
        last[h.get("step")] = h
    for s in plan:
        h = last.get(s.get("name"))
        if h and h.get("to") != s.get("state") and h.get("to") != h.get("from"):
            out.append(f"I-history: “{s.get('name')}” is {s.get('state')}, its last history entry says {h.get('to')}")
    return out


def _scoped(run: dict, aid: str) -> list:
    """[(scope, checkout)], one per step the lane holds: a step's exclusions count for its own globs only."""
    return [([g for g in s["scope"] if isinstance(g, str)], s.get("checkout") or "") for s in held(run, aid)
            if s.get("scope")]


# --------------------------------------------------------------------------- scope globs
# A glob is matched segment by segment: `*`, `?` and `[…]` match inside one segment and never cross `/`, and `**`
# as a whole segment matches any number of segments, none included. A glob that names a folder holds everything
# under it: one that ends with `/` or `**`, one whose last segment has a wildcard (`src/*` matches the folder
# src/studio), and a literal name that is a folder. A literal name that is a file (`docs/crew.md`) holds only
# itself, so no other glob can reach a path under it. A glob that starts with `!` is an exclusion: a path it matches
# is not the scope's, wherever it stands in the list.

EXCLUDES = "!"


def bare(glob: str) -> str:
    """A scope entry without the `!` that makes it an exclusion."""
    return str(glob)[1:] if str(glob).startswith(EXCLUDES) else str(glob)


def split_scope(globs) -> tuple:
    """A scope's (globs it holds, globs it excludes, without their `!`)."""
    entries = [g for g in globs or [] if isinstance(g, str) and g]
    return [g for g in entries if not g.startswith(EXCLUDES)], [g[1:] for g in entries if g.startswith(EXCLUDES)]


def scope_has(globs, hit, out=None) -> bool:
    """Does a scope hold a path? `hit(glob)` says whether one glob matches it; `out(glob)`, the same for an exclusion
    (default `hit`). The one rule every reader of a scope uses: some glob matches it, and no exclusion does."""
    holds, excludes = split_scope(globs)
    return any(hit(g) for g in holds) and not any((out or hit)(g) for g in excludes)


def _covers(e: str, g: str) -> bool:
    """Does glob `e` match every path glob `g` does? True only when that is certain, so a doubt reads as an overlap."""
    e, g = str(e).casefold(), str(g).casefold()
    if e == g:
        return True
    pat, segs = segments(e)[:-1], [s for s in g.split("/") if s not in ("", ".")]  # without the "**" for what lies under
    if not any(_wild(s) for s in segs):
        return any(segments_match(segs[:k], pat) for k in range(len(segs) + 1))
    return "**" not in pat and len(pat) <= len(segs) and all(
        s != "**" and (p in ("*", s) or not _wild(s) and fnmatch.fnmatchcase(s, p)) for p, s in zip(pat, segs))


def scopes_overlap(a, b, overlap=None) -> list:
    """The pairs of globs (one of scope `a`, one of `b`) that could hold one file, [] when the two scopes share none:
    globs that overlap (`overlap(x, y)`, default globs_overlap), unless an exclusion of either scope covers all of one
    of them. A pair whose shared files are excluded only in part, or in a way devkit cannot show, still counts."""
    (held_a, out_a), (held_b, out_b) = split_scope(a), split_scope(b)
    gone = out_a + out_b
    return [(x, y) for x in held_a for y in held_b if (overlap or globs_overlap)(x, y)
            and not any(_covers(e, x) or _covers(e, y) for e in gone)]


def _wild(seg: str) -> bool:
    return any(c in seg for c in "*?[")


def segments(glob: str, folder: bool = True) -> list:
    """A glob as its segments, ending with the "**" that holds what lies under a folder it names; `folder` False for
    a glob whose literal last segment is a file."""
    segs = [s for s in str(glob or "").split("/") if s not in ("", ".")]
    if segs and segs[-1] == "**":
        return segs
    return segs + ["**"] if folder or str(glob or "").endswith("/") or (segs and _wild(segs[-1])) else segs


def names_folder(glob: str, kind=None) -> bool:
    """Can glob `glob` name a folder? Yes when it ends with `/` or `**`, or its last segment has a wildcard. A
    literal last segment is a folder when `kind(glob)` says "dir", a file when it says "file"; with no answer (no
    checkout at hand, or nothing there yet), a name with a suffix (`crew.md`) is a file, one without a folder."""
    g = str(glob or "")
    segs = [s for s in g.split("/") if s not in ("", ".")]
    if not segs or g.endswith("/") or segs[-1] == "**" or _wild(segs[-1]):
        return True
    k = kind(g.rstrip("/")) if kind else None
    if k in ("dir", "file"):
        return k == "dir"
    return "." not in segs[-1][1:]


def segments_match(segs: list, pat: list) -> bool:
    memo = {}

    def go(i, j):
        if (i, j) not in memo:
            if j == len(pat):
                memo[(i, j)] = i == len(segs)
            elif pat[j] == "**":
                memo[(i, j)] = go(i, j + 1) or (i < len(segs) and go(i + 1, j))
            else:
                memo[(i, j)] = i < len(segs) and fnmatch.fnmatchcase(segs[i], pat[j]) and go(i + 1, j + 1)
        return memo[(i, j)]
    return go(0, 0)


def _glob_tokens(seg: str) -> list:
    """One segment of a glob as fnmatch reads it: "*", "?", ("set", "[…]") or ("lit", <one character>)."""
    out, i, n = [], 0, len(seg)
    while i < n:
        c = seg[i]
        if c in "*?":
            if not (c == "*" and out and out[-1] == "*"):
                out.append(c)
            i += 1
            continue
        if c == "[":
            j = i + 1 + (seg[i + 1:i + 2] == "!")
            j += seg[j:j + 1] == "]"  # a ] first in the set is one of its characters
            end = seg.find("]", j)
            if end >= 0:
                out.append(("set", seg[i:end + 1]))
                i = end + 1
                continue
        out.append(("lit", c))  # an unclosed [ is a literal, as fnmatch reads it
        i += 1
    return out


def _one_char_both(x, y) -> bool:
    """Can one character match glob tokens x and y (neither "*")? Two sets count as sharing one: an overlap is the
    answer that keeps two lanes apart."""
    if "?" in (x, y):
        return True
    if x[0] == "lit" and y[0] == "lit":
        return x[1] == y[1]
    if x[0] == "lit" or y[0] == "lit":
        lit, other = (x, y) if x[0] == "lit" else (y, x)
        return fnmatch.fnmatchcase(lit[1], other[1])
    return True


def _segment_overlap(p: str, q: str) -> bool:
    """Can one path segment match both segment patterns p and q?"""
    a, b, memo = _glob_tokens(p), _glob_tokens(q), {}

    def go(i, j):
        if (i, j) not in memo:
            r = i == len(a) and j == len(b)
            if not r and i < len(a) and a[i] == "*":  # it matches nothing, or one more character of q's
                r = go(i + 1, j) or (j < len(b) and b[j] != "*" and go(i, j + 1))
            if not r and j < len(b) and b[j] == "*":
                r = go(i, j + 1) or (i < len(a) and a[i] != "*" and go(i + 1, j))
            if not r and i < len(a) and j < len(b) and "*" not in (a[i], b[j]):
                r = _one_char_both(a[i], b[j]) and go(i + 1, j + 1)
            memo[(i, j)] = r
        return memo[(i, j)]
    return go(0, 0)


def segments_overlap(a: list, b: list) -> bool:
    """Can one path match both glob segment lists?"""
    memo = {}

    def go(i, j):
        if (i, j) not in memo:
            r = i == len(a) and j == len(b)
            if not r and i < len(a) and a[i] == "**":  # it spans nothing, or one more segment of b's
                r = go(i + 1, j) or (j < len(b) and go(i, j + 1))
            if not r and j < len(b) and b[j] == "**":
                r = go(i, j + 1) or (i < len(a) and go(i + 1, j))
            if not r and i < len(a) and j < len(b) and "**" not in (a[i], b[j]):
                r = _segment_overlap(a[i], b[j]) and go(i + 1, j + 1)
            memo[(i, j)] = r
        return memo[(i, j)]
    return go(0, 0)


def globs_overlap(a: str, b: str, kind=None) -> bool:
    """Could two scope globs hold the same file? True when one path matches both, compared without case. `kind`:
    the checkout's answer for a literal name ("dir", "file" or None), so a file such as `docs/crew.md` is no folder
    another glob could reach into (names_folder)."""
    a, b = str(a or ""), str(b or "")
    if not a or not b:
        return False
    return segments_overlap(segments(a.casefold(), names_folder(a, kind)),
                            segments(b.casefold(), names_folder(b, kind)))
