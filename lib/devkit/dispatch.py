# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""Who does what: routing work to the right crew member, delegation between members, and dispatch of ready work.

Subagents can launch agents of their own (Claude Code's meta files carry spawnDepth), but such a helper only extends
its member: it gets the member's tool level and scope, takes a crew slot, takes no plan step, and stops at
progress.max_depth. So the crew coordinates through the run's plan, and Morpheus (the main session) is the
only dispatcher:

  route      a task description (and the files it touches) -> crew members ranked by fit, with the reasons
  delegate   anyone adds a step for another member; it joins the plan with who asked. If that member is working,
             the step goes to its lane and the member gets a message (its launch does not name the step, so only the
             lane's evidence naming it closes it: progress._steps_about); otherwise Morpheus is told to launch it
  decline    a member hands a delegated step back to Morpheus, with the reason
  ready      steps whose dependencies are done (progress.deps_open: a review step also takes unverified work), assigned
             to a member who is not working, within the parallel limit:
             Morpheus is told once per step, with the exact launch command

Everything is deterministic: routing scores come from the roster's words and file patterns, not from a model.
"""
from __future__ import annotations

import fnmatch
import json
import os
import re
import time
import unicodedata

from . import coord, core, messaging, progress
from .progress import StepError, _find_step, _lane, _log_change, _new_step, load_run, normalize, current_session

# files that say who should do the work (globs on the repo-relative path)
FILE_HINTS = [
    (("*.tsx", "*.jsx", "*.vue", "*.svelte", "*.css", "*.scss", "*.html", "web/**", "frontend/**", "ui/**",
      "src/app/**", "*.component.ts"), "trinity"),
    # Kotlin by where it lives: Android keeps it under src/main/java, Spring and Ktor under src/main/kotlin (tank)
    (("*.swift", "ios/**", "android/**", "*.dart", "src/main/java/**/*.kt", "*/src/main/java/**/*.kt",
      "*AndroidManifest.xml"), "switch"),
    (("*migration*", "migrations/**", "db/**", "*.sql", "schema*", "prisma/**", "flyway/**", "liquibase/**",
      "alembic/**"), "dozer"),
    ((".github/workflows/**", ".gitlab-ci.yml", "bitbucket-pipelines.yml", "azure-pipelines*.yml", ".gitlab/ci/**"),
     "link"),
    (("Dockerfile*", "docker-compose*", "*.tf", "terraform/**", "k8s/**", "helm/**", "charts/**", "infra/**",
      "deploy/**"), "niobe"),
    (("test_*.py", "*_test.py", "tests/**", "*.spec.*", "*.test.*", "*Test.java", "*IT.java", "*_test.go"), "mouse"),
    # the Markdown of the docs skill rule (config/skill-rules.json, rule docs): what the writer edits needs that skill
    (("docs/**", "README.md", "docs/*.md", "docs/**/*.md", "*.mdx", "CHANGELOG.md", "CONTRIBUTING.md",
      "plugin/skills/**", "**/SKILL.md", "plugin/agents/*.md", "plugin/commands/*.md", "agents/AGENTS.md"), "ghost"),
    (("*.java", "*.py", "*.go", "*.php", "*.rb", "*.cs", "src/main/kotlin/**", "*/src/main/kotlin/**", "api/**",
      "services/**", "server/**"), "tank"),
    (("Makefile", "scripts/**", "bin/**", "tools/**", ".devcontainer/**"), "kid"),
]
STOP = set("the a an and or of to in on for with by from at as is are be it this that into add make do fix update "
           "change new use using our we you el la los las de del y o en con por para un una que".split())


def _roster() -> list:
    """The crew without Morpheus: devkit's roster with the team's changes from the handoff repository."""
    from . import crew
    return crew.members(include_main=False)


def _terms(text: str) -> set:
    out = set()
    for w in re.findall(r"[a-záéíóúñü0-9+#.-]{2,}", (text or "").lower()):
        w = w.strip(".-")
        if w and w not in STOP:
            out.add(w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w)
    return out


def route(task: str, files=None, limit: int = 3) -> list:
    """-> [(member, score, [reasons])], best first. The crew's RACI decides first: when the task is clearly one kind
    of work, its Responsible members lead. Then the member scores: keywords (x5), words shared with its role and
    use_when (x3), summary and skills (x1), and the files the task touches (x4 per matching file kind)."""
    from . import crew, raci
    lead = []
    top = raci.best(task)
    if top:
        act, score, hits = top
        everyone = crew.members(include_main=True)  # planning is Morpheus's own kind of work
        for mid in act.get("R") or []:
            m = next((x for x in everyone if x["id"] == mid), None)
            if m:
                lead.append((m, float(10 + score), [f"RACI R: {act['name']}",
                                                    f"approves: {raci.names([act.get('A')])}",
                                                    "signals: " + ", ".join(hits[:4])]))
    words, said = _terms(task), raci.norm(task)
    scored = []
    for m in _roster():
        score, why = 0.0, []
        kws = [str(k) for k in m.get("keywords") or []]
        single = [k for k in kws if not re.search(r"[\s-]", k.strip())]
        keys = _terms(" ".join(single)) | {k.lower() for k in single}
        # a hyphenated or multi-word keyword hits only as the whole phrase ("app-store" or "app store"), never
        # through its parts: "upgrade the app" is not app-store work
        phrases = sorted({k.lower() for k in kws if k not in single and any(
            raci._pattern(v).search(said) for v in (k, k.replace("-", " ")))})
        hit_k = sorted(words & keys) + phrases
        if hit_k:
            score += 5 * len(hit_k)
            why.append("keywords: " + ", ".join(hit_k[:4]))
        strong = _terms(m.get("role", "") + " " + " ".join(m.get("use_when") or [])) - set(hit_k)
        weak = _terms(m.get("summary", "") + " " + " ".join(m.get("skills") or []))
        hit_s = sorted(words & strong)
        hit_w = sorted((words & weak) - set(hit_s))
        if hit_s:
            score += 3 * len(hit_s)
            why.append("role: " + ", ".join(hit_s[:4]))
        if hit_w:
            score += len(hit_w)
            why.append("also: " + ", ".join(hit_w[:4]))
        for f in files or []:
            for globs, who in FILE_HINTS:
                if who == m["id"] and any(fnmatch.fnmatch(f, g) or fnmatch.fnmatch(f.split("/")[-1], g) for g in globs):
                    score += 4
                    why.append(f"file {f}")
                    break
        nots = _terms(" ".join(m.get("not_for") or []))
        if words & nots:
            score -= 2 * len(words & nots)
            why.append("not for: " + ", ".join(sorted(words & nots)[:3]))
        if score >= 3:  # at least one keyword, role or file hit: a loose summary word alone does not route
            scored.append((m, round(score, 1), why))
    scored.sort(key=lambda x: (-x[1], x[0]["id"] != "neo"))  # ties: Neo, the generalist, first
    if lead:
        ids = {m["id"] for m, _, _ in lead}
        own = {m["id"]: why for m, _, why in scored}
        lead = [(m, s, why[:1] + [w for w in own.get(m["id"], []) if w.startswith("file ")] + why[1:])
                for m, s, why in lead]  # the files the task touches stay visible next to the RACI reason
        return (lead + [x for x in scored if x[0]["id"] not in ids])[:limit]
    if not scored:  # nothing specific: the senior engineer
        neo = next((m for m in _roster() if m["id"] == "neo"), None)
        return [(neo, 0.0, ["no specialist matched: the generalist"])] if neo else []
    return scored[:limit]


def _member_name(ref: str):
    """'Tank', 'tank', 'devkit:tank', 'The Oracle', 'oracle' -> the member dict, or None."""
    r = (ref or "").strip().lower().split(":")[-1]
    for m in _roster():
        names = {m["id"], m["name"].lower(), m["name"].lower().replace("the ", ""), m["name"].lower().split()[-1]}
        if r in names:
            return m
    return None


SCOPE_HELP = ("--scope takes repository-relative paths or globs, such as lib/** or tests/test_x.py, separated by "
              "commas")


# Characters no path in the repository holds that a scope could hide: controls, format characters (U+202E turns
# the text around where it is shown, U+200B shows nothing), surrogates, private-use characters, line and paragraph
# separators, and every space but the plain one (U+0020): a no-break, thin or ideographic space shows as a plain one.
# Code points with no character assigned (Cn) are not among them, and which those are depends on the Unicode version
# of the Python that reads the scope: a format character a newer version added (U+0890, in Unicode 14) is Cn, and so
# kept, on a Python whose Unicode is older.
_INVISIBLE = ("Cc", "Cf", "Cs", "Co", "Zl", "Zp")
# Letters, symbols and marks that show as nothing or as a space: the Hangul fillers (U+115F, U+1160, U+3164, U+FFA0),
# the blank Braille pattern (U+2800), and the nonspacing marks that draw nothing: the combining grapheme joiner
# (U+034F), the Khmer inherent vowels (U+17B4, U+17B5), the Mongolian free variation selectors (U+180B to U+180D,
# U+180F) and the variation selectors (U+FE00 to U+FE0F, U+E0100 to U+E01EF). Their categories (Lo, So, Mn) hold real
# path characters, such as the combining acute accent (U+0301) of a name macOS stores decomposed, so they are named
# one by one, which also refuses them on a Python whose Unicode is older than one (U+180F came in Unicode 14).
_BLANK = frozenset("\u115f\u1160\u3164\uffa0\u2800\u034f\u17b4\u17b5\u180b\u180c\u180d\u180f").union(
    map(chr, range(0xFE00, 0xFE10)), map(chr, range(0xE0100, 0xE01F0)))


def _lookalike(c: str) -> bool:
    """A space separator (Zs) other than the plain space, or a blank letter, symbol or mark (_BLANK): it shows as a
    plain space, or as nothing, while the path holds another character."""
    return c in _BLANK or (c != " " and unicodedata.category(c) == "Zs")


def _scope_entries(scope: str) -> list:
    """The paths or globs of a step's --scope (delegate, dev progress assign), each one repository-relative or an
    absolute path that _repository_globs turns into one. Raises StepError, quoting none of the text, for a scope that
    holds a secret or an entry that cannot be a path in the repository: a URL or a remote (any ":"), a ".." segment,
    or a control, invisible or look-alike character (_INVISIBLE, _lookalike). The step keeps its scope, so text that
    is not a path would be saved in the run unchecked."""
    if messaging.secret_shaped(scope):
        raise StepError(f"{SCOPE_HELP}; this one holds a secret, so devkit saved nothing")
    entries = [x.strip() for x in scope.split(",") if x.strip()]
    for x in entries:
        if not coord.bare(x).strip() or coord.bare(x).startswith((coord.EXCLUDES, " ")):
            raise StepError(f"{SCOPE_HELP}; an exclusion is ! and the path or glob it leaves out, such as "
                            f"!lib/generated/**, so devkit saved nothing")
        if ":" in x or ".." in coord.bare(x).split("/") or any(unicodedata.category(c) in _INVISIBLE or _lookalike(c)
                                                   for c in x):
            raise StepError(f"{SCOPE_HELP}; one entry is a URL, a remote, a path outside the repository or text "
                            f"with a control, invisible or look-alike character, so devkit saved nothing")
    return entries


def _plans_folder(project: str) -> str:
    """This project's plans folder in the handoff repository, the real path of plans/ joined with the project id;
    '' for no project or an id with an empty, . or .. part."""
    if not project or any(p in ("", ".", "..") for p in project.split("/")):
        return ""
    return os.path.join(core.real(core.HANDOFF / "plans"), project)


def _outside_folders(project: str, member: str, session: tuple, step: str = "") -> list:
    """The only folders outside the repository a step's scope may name: this project's plans folder (_plans_folder),
    where the Software architect and the Technical writer write specs, and the scratch folders of the member the
    step goes to in the session scratchpad (progress.session_scratchpad): the lane folder of step `step`,
    scratchpad/<member id>-<step>/, and the member's plain scratchpad/<member id>/ (progress.scratch_names, the
    folders its lane writes in). Each is the real path of its parent joined with its own name, unresolved: a link in
    place of the folder leads out of it, so the real path of no entry is under it."""
    out = [_plans_folder(project)]
    names = progress.scratch_names(member, step)
    pad = progress.session_scratchpad(*session) if names else ""
    out += [os.path.join(core.real(pad), name) for name in names] if pad else []
    return [f for f in out if f]


def _in_outside_folder(glob: str, folders: list) -> str:
    """The absolute or ~ glob in the form a step keeps when its fixed folder (the part before the first wildcard),
    links and .. resolved, lies in one of `folders` (_outside_folders): that real folder with the rest of the glob,
    the very path the rule judged. '' when it lies in none: a link out of the folder, a wildcard that reaches past
    it (plans/acme/ap*/**), its parent."""
    ga = os.path.expanduser(glob)
    parts = ga.rstrip("/").split("/")
    k = next((i for i, p in enumerate(parts) if re.search(r"[*?\[]", p)), len(parts))
    fixed, rest = core.real("/".join(parts[:k]) or "/"), "/".join(parts[k:])
    if not any(fixed == f or fixed.startswith(f + "/") for f in folders):
        return ""
    return "/".join(x for x in (fixed, rest) if x) + ("/" if ga.endswith("/") and not rest else "")


def _repository_globs(entries: list, project: str, cwd: str | None, member: str = "",
                      session: tuple = ("", ""), step: str = "") -> tuple:
    """The globs a step keeps for the checked entries of its --scope (_scope_entries): an absolute or ~ path inside
    one checkout of the run's repository in its repository-relative form (progress._scope_globs), and one in this
    project's plans folder or in a scratch folder of `member` (the id of the member the step goes to) for step `step`
    (its name) in the scratchpad of `session` ((agent, session id)) by its real path (_outside_folders) -> (globs,
    rewrites). Raises StepError, quoting none of the text, for an entry that names any other files outside every
    checkout of the repository; delegate and dev progress assign refuse a scope by this one rule. An exclusion
    (`!path`) is judged and kept as its path is, with its `!`, after the globs the scope holds."""
    holds, excludes = coord.split_scope(entries)
    if excludes:
        kept, rewrites = _repository_globs(holds, project, cwd, member, session, step) if holds else ([], [])
        out, more = _repository_globs(excludes, project, cwd, member, session, step)
        from . import lanescope
        top = lanescope.scope_base(project, cwd or os.getcwd())
        for g in out:
            real = progress._through_link(g, top)
            if real:
                where = f"name the folder or file itself: !{real}" if not real.startswith("/") else \
                    "that leads outside the repository, where the scope holds nothing: drop the exclusion"
                raise StepError(f"the exclusion !{g} goes through a link, so the same files stay in the scope under "
                                f"their own name; {where}")
        return kept + [coord.EXCLUDES + g for g in out], rewrites + [f"!{x.replace(' → ', ' → !')}" for x in more]
    globs, rewrites = progress._scope_globs(entries, project, cwd)
    if not any(g.startswith(("/", "~")) for g in globs):
        return globs, rewrites
    folders, kept = _outside_folders(project, member, session, step), []
    for g in globs:
        if g.startswith(("/", "~")):
            g = _in_outside_folder(g, folders)
            if not g:
                plans = _plans_folder(project)
                where = f"{core.tilde(plans)}/ (this project's plans)" if plans else "this project's plans folder"
                raise StepError(f"{SCOPE_HELP}; one entry names files outside the repository, where a scope may name "
                                f"only {where} or a scratch folder of the member the step goes to "
                                f"(scratchpad/<member id>-<step>/ or scratchpad/<member id>/ in the session "
                                f"scratchpad), so devkit saved nothing")
        kept.append(g)
    return list(dict.fromkeys(kept)), rewrites


def delegate(task: str, to: str = "auto", files=None, scope: str = "", after: str = "", est: str = "",
             from_agent: str | None = None, cwd: str | None = None, now: float | None = None) -> dict:
    """Add a step for another crew member, and tell the lane that takes it, or the tech lead, in the same save: a
    notice that cannot be sent (progress._ask_in) refuses the whole command, nothing saved. Its scope is
    repository-relative paths or globs (_scope_entries), or paths in this project's plans folder or the member's own
    scratch folders for the step (_repository_globs). -> {"step", "member", "routed", "lane"} (lane: the
    working lane it joined, or None when Morpheus has to launch the member)."""
    now = now or time.time()
    if not (task or "").strip():
        raise StepError("say what to do: dev crew delegate \"<task>\" --to <member>")
    messaging.validate_body(task)  # the whole task the step keeps, whoever is told: its notice quotes only part
    entries = _scope_entries(scope or "")
    from_agent = progress._as_lane(from_agent, cwd)  # a member's call names the member, whatever the variables say
    agent, sid = current_session(cwd)
    call, notice = progress._request_call(cwd), None
    with progress._audits_held(), progress._tx(agent, sid):  # a refused notice leaves no record of the claim
        run = load_run(agent, sid)
        if not run:
            raise StepError("no progress run in this session: the tech lead starts one with dev progress start")
        run = normalize(run)
        routed = None
        if not to or to.lower() == "auto":
            ranked = route(task, files)
            if not ranked:
                raise StepError("no crew member fits; name one with --to")
            m, routed = ranked[0][0], ranked
        else:
            m = _member_name(to)
            if not m:
                raise StepError(f"no crew member “{to}”: dev crew lists them")
        name = re.sub(r"\s+", " ", task.strip())[:60]
        base, i = name, 2
        while any(s["name"].lower() == name.lower() for s in run["plan"]) or progress.folder_twin(run["plan"], name):
            name, i = f"{base} ({i})", i + 1
        s = _new_step(name, progress.parse_minutes(est) or None)
        s.update(label=m["name"], requested_by=from_agent or "main", task=task.strip()[:1500], added=round(now, 1))
        if progress.flow.product(run):  # its member's kind of work says whether it waits for the architecture gate
            from . import raci
            kind = raci.member_activity(m["id"], task)
            kind = kind["id"] if isinstance(kind, dict) else kind
            codes = [x["id"] for x in raci.roles_of(m["id"])["R"] if x["id"] in progress.flow.BUILDS]
            if kind in ("debug", "codebase") and codes:
                kind = codes[0]  # its words chose a kind that waits for nothing, for a member who writes code
            if kind:
                s["activity"], s["activity_from"] = kind, "member"
        if entries:  # as dev progress assign keeps it: repository-relative, the form the edit advice matches, or the
            # real path in this project's plans folder or the member's own scratch folders for this step
            globs, rewrites = _repository_globs(entries, run.get("project") or "", cwd, member=m["id"],
                                                session=(agent, sid), step=name)
            progress._refuse_exclusions_alone(globs)
            s["scope"] = globs
            progress._tell_rewrites(run, name, rewrites, now)
        if after:
            dep = _find_step(run, after)
            if not dep:
                raise StepError(f"no step “{after}” to wait for")
            s["after"] = [dep["name"]]
        run["plan"].append(s)
        progress._allocate(run)
        run["steps"] = len(run["plan"])
        by = progress._name_of(run, from_agent or "main")
        _log_change(run, s, None, "pending", from_agent or "main", f"delegated by {by} to {m['name']}", now)
        # only a lane whose member still works takes it (progress.working_agents, in the caller's own run): one that
        # ended or went stale would hold a step nobody starts, so the step waits for a new launch, with Morpheus
        lane_id = next((k for k, v in progress.working_agents(run, now, own=True)
                        if progress._label_matches(m["name"], v)), None)
        before = []  # the steps that close before it joins a busy lane
        if lane_id and lane_id != from_agent and not progress.deps_open(run, s):  # a step that waits does not start
            # an intent for that lane: the claim rule starts it there now when the lane is free, else once the lane's
            # step closes, with its own scope then (coord.claim, with its history entry); the notice below tells the
            # lane, so the claim sends none of its own
            coord.set_intent(run, s, m["name"], lane_id, now)
            progress._claim_free_lanes(run, now, told=(name,))
            if s.get("owner") == lane_id:
                held = coord.scope(run, lane_id)  # the readers' mirror of its running steps' scope, as normalize keeps
                if held:
                    run["agents"][lane_id]["scope"] = held
            else:
                before = progress._closes_before(run, lane_id, s)
        from . import crew
        text = f"{crew.who(by)} delegates “{task.strip()[:200]}” to {crew.who(m)} (step “{name}”)"
        recipient = ""
        if lane_id and s.get("owner") == lane_id:
            recipient = lane_id
            text += (f". It is in your lane now: record it with dev progress step \"…\" --step \"{name}\" --check "
                     f"\"…\", or your report's ✓ does not close it; if you cannot take it: dev crew decline "
                     f"\"{name}\" --why \"…\"")
        elif before:
            recipient = lane_id
            text += (f". It joins your lane once {progress._quoted_and(before)} close{'s' if len(before) == 1 else ''} "
                     f"(dev progress step \"…\" --step \"{before[0]}\" --check \"…\"), and its files become your "
                     f"scope then; if you cannot take it: dev crew decline \"{name}\" --why \"…\"")
        elif from_agent:
            recipient = "main"
            text += f". Launch {crew.who(m)} when it is ready: dev crew next"
        if recipient:  # saved with the step, or neither: a notice that cannot be sent refuses the delegation
            key = progress._message_request_key("", cwd, ("crew ask", "notice", recipient, False, text), call)
            sent, new = progress._ask_in(run, text, recipient, from_agent or "main", now, "notice", key)
            notice = sent if new else None
        progress._save(run, touch_session=False)
    progress._audit("crew.delegate", f"{by} → {m['name']}", task.strip()[:300], project=run.get("project") or "",
                    step=name, routed="yes" if routed else "no")
    if notice:
        progress._asked(agent, sid, run, notice, "notice")
    return {"step": s, "member": m, "routed": routed, "lane": lane_id if s.get("owner") == lane_id else None}


def decline(which: str, why: str, from_agent: str | None = None, cwd: str | None = None, now: float | None = None):
    """A member hands a delegated step back: unassigned, pending, and Morpheus is told why in the same save: a notice
    that cannot be sent (progress._ask_in) refuses the decline, and the step stays the member's."""
    now = now or time.time()
    if not (why or "").strip():
        raise StepError("say why: --why \"…\"")
    from_agent = progress._as_lane(from_agent, cwd)  # a lane variable counts only for a member whose call is open
    agent, sid = current_session(cwd)
    call = progress._request_call(cwd)
    with progress._tx(agent, sid):
        run = normalize(load_run(agent, sid) or {})
        s = _find_step(run, which)
        if not s:
            raise StepError(f"no step “{which}” in the plan")
        if from_agent and s.get("owner") not in (from_agent, "main", None):
            raise StepError(f"step “{s['name']}” is not yours")
        old = s.get("state")
        who = s.get("label") or "the member"
        from . import crew
        text = f"{crew.who(who)} declined “{s['name']}”: {why}. Route it again: dev crew route \"{s['name']}\""
        sent, new = progress._ask_in(run, text, "main", from_agent or "main", now, "notice",
                                     progress._message_request_key("", cwd, ("crew ask", "notice", "main", False, text),
                                                                   call))
        s.update(state="pending", owner="main", label="", started=None)
        _log_change(run, s, old, "pending", from_agent or "main", f"declined by {who}: {why}", now)
        progress._save(run, touch_session=False)
    progress._audit("crew.decline", who, why[:300], project=run.get("project") or "", step=s["name"])
    if new:
        progress._asked(agent, sid, run, sent, "notice")
    return s


def _sorted(run, now: float | None = None):
    """The plan's steps for the crew, sorted: (launchable [steps], waiting [(step, why)]). A member is busy while it
    works (progress.working_agents): one that ended or went stale is not."""
    busy = progress.working_agents(run, now)
    launch, waiting = [], []
    for s in run.get("plan") or []:
        if s.get("state") not in ("pending", "blocked") or not s.get("label") or (s.get("owner") or "main") != "main":
            continue
        deps = progress.deps_open(run, s)  # the plan's one dependency rule: done or skipped, or unverified for a review
        if s.get("waiting"):
            waiting.append((s, f"decision {s['waiting']}"))
        elif deps:
            waiting.append((s, "after " + ", ".join(deps)))
        elif (coord.intent(s) or {}).get("hold"):  # its brief is written: the new launch takes it, no working lane
            launch.append(s)
        elif any(progress._label_matches(s["label"], v) for _, v in busy):
            waiting.append((s, progress.lane_wait(run, s, busy)))  # the advice progress follows
        else:
            launch.append(s)
    return launch, waiting


def critical_path(run) -> dict:
    """{step name: (minutes, steps)}: the longest chain of open work from each step through the steps that wait for
    it, by their estimates (the step itself included)."""
    plan = (run or {}).get("plan") or []
    by = {s["name"]: s for s in plan}
    waits = {n: [] for n in by}
    for s in plan:
        for d in s.get("after") or []:
            if d in waits:
                waits[d].append(s["name"])
    memo = {}

    def walk(n):
        if n not in memo:
            memo[n] = (0.0, 0)  # a cycle stops here (the plan is validated acyclic)
            rest = max((walk(t) for t in waits[n] if by[t].get("state") not in progress.DONE), default=(0.0, 0))
            memo[n] = (float(by[n].get("est") or 0) + rest[0], 1 + rest[1])
        return memo[n]
    return {n: walk(n) for n in by}


def order(run, now: float | None = None, sess: dict | None = None) -> list:
    """The steps Morpheus can launch now, in the order he launches them -> [(step, why)]: the longest
    critical path first (the step and what waits for it), then the developer's latest request (a step added in the
    current turn), then the oldest (no step starves), then the plan's order."""
    run = normalize(run)
    cands, _ = _sorted(run, now)
    if not cands:
        return []
    if sess is None:
        sess = core.read_json(progress.session_path(run.get("agent") or "", run.get("session") or ""), {}) or {}
    turn = (sess or {}).get("turn_started")
    chain, index = critical_path(run), {s["name"]: i for i, s in enumerate(run.get("plan") or [])}
    latest = {s["name"]: bool(turn) and progress.is_latest_request(run, sess, s) for s in cands}
    cands.sort(key=lambda s: (-round(chain[s["name"]][0]), not latest[s["name"]], progress._step_added(run, s),
                              index[s["name"]]))
    out = []
    for s in cands:
        mins, n = chain[s["name"]]
        why = [f"critical path: {n} steps, ~{progress.fmt_about(mins)}" if n > 1 else
               f"~{progress.fmt_about(mins)}, no step waits for it"]
        if latest[s["name"]]:
            why.append("the developer's latest request")
        added = progress._step_added(run, s)
        if added:
            why.append(f"waiting since {time.strftime('%H:%M', time.localtime(added))}")
        out.append((s, " · ".join(why)))
    return out


def ready(run, now: float | None = None) -> dict:
    """{"launch": [steps ready to launch, in order], "queued": [steps that wait for a slot], "waiting": [(step,
    why)], "busy": [lanes whose member still works], "free": slots, "limit": n, "slots": progress.slot_budget,
    "why": {step: its place in the order}}: the ready steps in dispatch order, launched while their cost fits the
    limit less the developer's reserve; a step the developer asked for in this turn may take the reserve, and goes
    ahead of queued plan work."""
    run = normalize(run)
    busy = progress.working_agents(run, now)
    sess = core.read_json(progress.session_path(run.get("agent") or "", run.get("session") or ""), {}) or {}
    b = progress.slot_budget(run.get("agent") or "claude", run, sess, now)  # launches count before they start
    free = max(0.0, b["limit"] - b["reserve"] - b["used"])
    _, waiting = _sorted(run, now)
    launch, queued, room, reasons = [], [], free, {}
    for s, why in order(run, now, sess):
        reasons[s["name"]] = why
        cost = progress.step_cost(run, s)
        mine = bool(sess.get("turn_started")) and progress.is_latest_request(run, sess, s)
        if mine and cost <= room + b["reserve"] + 1e-9:
            launch.append(s)
            room -= cost  # below 0 once it took the reserve: nothing else fits
        elif not queued and cost <= room + 1e-9:
            launch.append(s)
            room -= cost
        else:
            queued.append(s)  # in order: a later, smaller step does not pass a queued one
    return {"launch": launch, "queued": queued, "waiting": waiting, "busy": busy,
            "free": int(free) if float(free).is_integer() else round(free, 2), "limit": b["limit"], "slots": b,
            "why": reasons}


def _responsible(s: dict):
    """The crew member who takes step `s`: the member its label names, else the first member the crew's RACI makes
    Responsible for the kind of work it declares (progress.declared_responsible, the rule the tech lead's own steps
    follow); None when nothing says, or when the tech lead is Responsible: the step is his own."""
    from . import approvals, crew
    try:
        if s.get("label"):
            return crew._for_label(s["label"])
        ids = progress.declared_responsible(s)
        return crew.member(ids[0]) if ids and approvals.MAIN not in ids else None
    except Exception:
        return None  # a roster that cannot be read: no hint


def parallel_hint(run, now: float | None = None) -> list:
    """What `dev progress start` and `dev progress add` print when more than one step is ready for the crew and crew
    slots are free: a line that says to launch them in parallel, in one message, then each ready step with the member
    the RACI makes Responsible for it and the command that gives it to them (its `dev crew brief` line once it is
    assigned). Only steps still waiting are listed: not one that runs, one for the tech lead (it declares no kind of
    work, or one he is Responsible for, as _responsible reads it), one whose dependencies are open, nor one whose
    member already works (it joins that lane). [] when fewer than two steps are ready or no slot is free, and when
    anything fails: both commands print it after the run is saved, so a failure prints nothing and fails neither."""
    try:
        return _parallel_hint(run, now)
    except Exception:
        return []


def _parallel_hint(run, now: float | None = None) -> list:
    import shlex
    from . import approvals, crew
    run = normalize(run)
    sess = core.read_json(progress.session_path(run.get("agent") or "", run.get("session") or ""), {}) or {}
    b = progress.slot_budget(run.get("agent") or "claude", run, sess, now)
    free = int(max(0.0, b["limit"] - b["reserve"] - b["used"]))
    if free < 1:
        return []
    busy = progress.working_agents(run, now)
    rows = []
    for s in run.get("plan") or []:
        if s.get("state") != "pending" or (s.get("owner") or "main") != "main" or progress.deps_open(run, s):
            continue
        mem = _responsible(s)
        if not mem or mem["id"] == approvals.MAIN or any(progress._label_matches(mem["name"], v) for _, v in busy):
            continue
        rows.append((s, mem))
    if len(rows) < 2:
        return []
    some = "" if free >= len(rows) else f" (the first {free}; the rest wait for a slot)"
    lines = [f"  {len(rows)} steps are ready and {free} crew slot{'s are' if free != 1 else ' is'} free: launch them in "
             f"parallel, in one message{some}"]
    for s, mem in rows:
        cmd = launch_line(s) if s.get("label") else \
            f"dev progress assign {shlex.quote(s['name'])} --to {mem['id']}" + \
            (f" --activity {s['activity']}" if s.get("activity") else "")
        lines.append(f"    {s['name']} · {crew.who(mem)} · {cmd}")
    if any(not s.get("label") for s, _ in rows):
        lines.append("  then brief each with dev crew brief <member> \"<task>\" --step <step> and launch them together "
                     "(dev crew next lists them)")
    return lines


def order_why(which: str, why: str, from_agent: str | None = None, cwd: str | None = None,
              now: float | None = None) -> dict:
    """Morpheus launches a step ahead of the recorded order (dev crew next --first <step> --why "…"): the reason is
    kept on the run and audited, and the launch for that step is no longer held back. -> the step"""
    now = now or time.time()
    progress._main_only(from_agent, "changes the dispatch order", cwd)
    if not (why or "").strip():
        raise StepError("say why this step goes first: --why \"…\"")
    agent, sid = current_session(cwd)
    with progress._tx(agent, sid):
        run = normalize(load_run(agent, sid) or {})
        s = _find_step(run, which)
        if not s:
            raise StepError(f"no step “{which}” in the plan")
        ahead = [x["name"] for x, _ in order(run, now)]
        run.setdefault("order_why", {})[s["name"]] = {"why": why.strip()[:300], "ts": round(now),
                                                       "order": ahead[:8]}
        progress._save(run, touch_session=False)
    progress._audit("crew.order-override", s["name"], why.strip()[:300], project=run.get("project") or "",
                    step=s["name"])
    return s


def record_order(run, now: float | None = None, cwd: str | None = None) -> list:
    """`dev crew next` records the order it shows: kept on the run and audited when it changed. -> order"""
    ranked = order(run, now)
    names = [s["name"] for s, _ in ranked]
    if names and names != ((run or {}).get("order") or {}).get("steps"):
        agent, sid = run.get("agent") or "", run.get("session") or ""
        try:
            with progress._tx(agent, sid):
                doc = load_run(agent, sid)
                if isinstance(doc, dict) and doc.get("state") != "done":
                    doc["order"] = {"steps": names, "ts": round(now or time.time())}
                    progress._save(doc, touch_session=False)
        except Exception:
            return ranked
        progress._audit("crew.order", names[0], " → ".join(names)[:600], project=run.get("project") or "")
    return ranked


def launch_line(s: dict) -> str:
    """The exact `dev crew brief …` command for a step, safely quoted for the shell."""
    import shlex
    m = None
    try:
        from . import crew
        m = crew.member(s.get("label") or "")
    except Exception:
        m = None
    m = m or _member_name(s.get("label") or "")
    mid = m["id"] if m else (s.get("label") or "").lower()
    parts = ["dev", "crew", "brief", mid, s.get("task") or s["name"]]
    if s.get("scope"):
        parts += ["--scope", ",".join(s["scope"])]
    parts += ["--step", s["name"]]
    return " ".join(shlex.quote(p) for p in parts)


def take_ready(agent: str, sid: str, mark: bool = True) -> tuple:
    """The steps that became ready to launch and were not told yet -> (ready(run), [step], mode); with mark, each is
    marked `ready_told` in the same locked write (a step that leaves pending is told again once it is ready again)."""
    run = load_run(agent, sid)
    if not run or run.get("state") == "done":
        return {}, [], ""
    r = ready(run)
    if all(s.get("ready_told") for s in r["launch"]):
        return r, [], ""  # the usual case, without the lock
    # the mode is read before the locked write that marks them told: a mode that cannot be read never loses a step
    mode = progress.mode_shown(run)[0]
    if not mark:
        return r, [dict(s) for s in r["launch"] if not s.get("ready_told")], mode
    with progress._tx(agent, sid):
        run = normalize(load_run(agent, sid) or {})
        r = ready(run)
        new = [s for s in r["launch"] if not s.get("ready_told")]
        if not new:
            return r, [], ""
        for s in new:
            s["ready_told"] = True
        progress._save(run, touch_session=False)
    return r, [dict(s) for s in new], mode


def ready_context(agent: str, sid: str) -> str:
    """For Morpheus's next action: steps that just became ready to launch (once per step)."""
    r, new, mode = take_ready(agent, sid)
    return ready_text(r, new, mode) if new else ""


def ready_text(r: dict, new: list, mode: str) -> str:
    """The main session's context for steps ready to launch: the order, each step's `dev crew brief` line, and the
    steps queued for a slot."""
    lines = [f"devkit · ready to launch, in this order ({progress.slots_text(r['slots'])}, {progress.mode_words(mode)}"
             f"{': launch them now, in one message' if mode == 'auto' else ''}):"]
    from . import crew
    lines += [f"- {crew._who_label(s['label'])}: {s['name']} → {launch_line(s)}" for s in new]
    if r["queued"]:
        lines.append(f"- queued until a slot frees: {', '.join(s['name'] for s in r['queued'])}")
    return "\n".join(lines)


def assign_plan(apply: bool = False, cwd: str | None = None, now: float | None = None) -> list:
    """Route every plan step nobody owns: -> [(step, member, score, reasons)]; with apply, assign them (Morpheus
    only, like dev progress assign)."""
    now = now or time.time()
    if apply:
        progress._main_only(None, "assigns the plan's steps", cwd)
    agent, sid = current_session(cwd)
    with progress._tx(agent, sid):
        run = load_run(agent, sid)
        if not run:
            raise StepError("no progress run in this session")
        run = normalize(run)
        out = []
        for s in run.get("plan") or []:
            if s.get("state") in ("done", "skipped") or s.get("label") or (s.get("owner") or "main") != "main":
                continue
            ranked = route(s.get("task") or s["name"])
            if ranked and ranked[0][1] > 0:
                m, score, why = ranked[0]
                out.append((s, m, score, why))
                if apply:
                    s["label"] = m["name"]
                    if s.get("state") == "running":
                        s["state"] = "pending"
                    _log_change(run, s, None, "pending", "main", f"routed to {m['name']} ({'; '.join(why)[:120]})", now)
        if apply and out:
            progress._advance_main(run, now)
            progress._save(run)
    return out


def to_json(x) -> str:
    return json.dumps(x, ensure_ascii=False, default=str)
