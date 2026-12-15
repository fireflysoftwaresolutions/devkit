# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""Now, the dashboard's first screen (UX spec P-fyka51gico5 3.1; data contract P-fyli4qqn0y7), in headless Chromium.

The server ranks, words and times everything (dashnow.py); these tests check that the page draws the contract's documents
as the spec says: the headline, the Needs you queue, the runs with their landing line, the safety and since lines, every
state, the redirects, and an answered decision leaving the page in place. The documents are the server's goldens
(tests/fixtures/dashboard/now-*.json: the example, empty and new-install states, at the contract's clock, 2026-11-06 15:15
UTC, with neutral names only), and every document a test renders keeps the contract (tests/now_contract.py). The last
class serves the page from a real `collect()` snapshot and answers D1 through progress (AC-15, both halves)."""
import contextlib
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)

import dashfixture as fx  # noqa: E402  (the Now fixture's facts the goldens do not carry)
import now_contract  # noqa: E402  (the contract check the server's tests share)
import test_dashboard as T  # noqa: E402  (the browser harness, the fixture and the stand-in server)
from devkit import dashboard, dashserver, progress as pg  # noqa: E402

CLOCK = 1793978100   # 2026-11-06 15:15 UTC, the contract's example clock
MIN = 60
GOLDEN = Path(__file__).resolve().parent / "fixtures" / "dashboard"
DOCS = {n: json.loads((GOLDEN / f"now-{n}.json").read_text(encoding="utf-8")) for n in ("example", "empty", "welcome")}
# a queue row as the server sends it: every key present, absent values null (the contract)
ITEM = lambda **kw: dict({"id": "", "rank": 5, "kind": "work", "tone": "ink", "count": 1, "title": "", "clause": "", "lines": [], "since": None,  # noqa: E731
                          "project": None, "run_id": None, "asker": None, "blocks": None, "options": None,
                          "type_to_answer": None, "copy": None, "open": None, "url": None}, **kw)
# a moot decision as the server sends it on its run (runs[].moot): its asking member ended and no step waits on it
MOOT = lambda did, question, since: {"id": did, "question": question, "asker": "Frontend engineer (Trinity)", "since": since,  # noqa: E731
                                     "text": f"Moot: Frontend engineer (Trinity) ended, and no step waits on {did}."}

# the page's clock is the document's: every `new Date()` and `Date.now()` reads it (relative ages, the date line)
FREEZE = ('<script>(() => { const T = %d * 1000, R = Date; class F extends R { constructor(...a) { super(...(a.length ? a : [T])); } '
          'static now() { return T; } } window.Date = F; })();</script>')


def doc(name: str) -> dict:
    """A copy of one of the server's goldens (Now's five areas)."""
    return json.loads(json.dumps(DOCS[name]))


def areas(data: dict) -> dict:
    """The Now areas the page's data holds: what `now_contract.check` reads."""
    return {k: data[k] for k in now_contract.AREAS if k in data}


def with_doc(data: dict, name: str) -> dict:
    """The page's data with Now's areas from a document: new areas replace, `since` keeps today's fields and gains `line`."""
    d, now = json.loads(json.dumps(data)), doc(name)
    d["since"] = dict(d.get("since") or {}, **now.pop("since"))
    d.update(now, generated=CLOCK)
    if any(r.get("id") == "claude-7f3a" for r in d.get("runs") or []):
        # a run file has no branch: the page takes its session's, which this Mac's registry knows
        next(x for x in d["people"] if x["host"] == d["host"])["sessions"] += fx.this_macs_sessions()
    return d


def frozen(page: str, clock: int = CLOCK) -> str:
    return page.replace("<head>", "<head>" + FREEZE % clock, 1)


@contextlib.contextmanager
def utc():
    """Chrome (a child process) renders clock times in UTC, as the contract's example does."""
    old = os.environ.get("TZ")
    os.environ["TZ"] = "UTC"
    try:
        yield
    finally:
        if old is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = old


@unittest.skipUnless(T.CHROME, T.NO_CHROME)
class NowScreenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.base = T.fixture_data(Path(cls.tmp.name) / "handoff", T.NOW)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def page(self, name="example", change=None):
        d = with_doc(self.base, name)
        if change:
            change(d)
        self.assertEqual(now_contract.check(areas(d)), [])                     # a document the server could send
        return frozen(dashboard.page(d))

    def probe(self, steps, name="example", width=1440, hash_="#/now", change=None):
        with utc():
            out = T.browse(self.page(name, change), steps, width, hash_)
        self.assertIsNone(out.get("probeError"), out.get("probeError"))
        self.assertIsNone(out.get("pageError"), out.get("pageError"))
        return out

    # AC-1: the headline counts ranks 1-4, the line names the paused run and D1, and the first row has the question,
    # the asker role first, what it pauses, the wait, the options with the recommendation, and where to answer with
    # the command its tech lead records the answer with.
    def test_a_decision_leads_with_its_question_options_and_how_the_answer_is_recorded_and_no_copy_button(self):
        out = self.probe("""out.h1 = text($("main h1")); out.line = text($(".now-line")); const r = $(".now-item");
            out.key = r.getAttribute("data-key"); out.you = r.classList.contains("you"); out.row = text(r); out.id = $$(".now-id", r).map(text);
            out.kbd = $$("kbd", r).map(text); out.copies = $$("button", r).map(b => b.getAttribute("aria-label"));
            out.open = $$("a", r).map(text); out.amber = getComputedStyle(r, "::before").backgroundColor;
            out.others = $$(".now-item").slice(1).filter(x => getComputedStyle(x, "::before").backgroundColor === out.amber).length;""")
        self.assertEqual(out["h1"], "2 things need you")
        self.assertEqual(out["line"], "Invoice export is paused until you answer D1@7f3a. CI failed on feat/rules-engine. · a copy from 15:15; it does not update.")
        self.assertEqual((out["key"], out["you"]), ("decision:claude-7f3a:D1", True))
        self.assertEqual(out["id"], ["D1@7f3a"])                                               # the id names its run, in the id's ink
        for part in ("D1@7f3a · Include cancelled invoices in the export?", "9 min", "Backend engineer (Tank) asks · pauses Invoice export, 2 crew members wait",
                     "Options: A Leave them out (recommended) · B Include them",
                     "Answer in the chat with its session; its tech lead records it with: dev crew decide D1@7f3a A or dev crew decide D1@7f3a B"):
            self.assertIn(part, out["row"])
        self.assertNotIn("approve D1", out["row"])
        self.assertEqual(out["kbd"], ["dev crew decide D1@7f3a A", "dev crew decide D1@7f3a B"])  # only its own session takes it
        self.assertEqual(out["copies"], [])                                                     # the answer is the developer's, never pasted
        self.assertEqual(out["open"], ["Open the run"])
        self.assertEqual(out["others"], 0)                                                      # the only amber bar is the first row's

    def test_the_queue_shows_five_rows_in_the_servers_order_then_all(self):
        def more(d):
            items = d["attention"]["items"]
            items[2:2] = [ITEM(id="review_wait:claude-7f3a", rank=3, kind="review_wait", tone="caution", title="3 steps wait for review · oldest 2 h 10 min",
                               lines=["Code reviewer (Seraph) owes 2, Product owner (Councillor Hamann) owes 1.", "Ask the tech lead to start the reviews."],
                               open={"kind": "run", "id": "claude-7f3a", "anchor": "approvals"}),
                          ITEM(id="job_failed:doctor", rank=4, kind="job_failed", tone="alert", title="The doctor job failed at 06:00",
                               lines=["2 checks failed"], since=CLOCK - 555 * MIN, copy="dev jobs show doctor", open={"kind": "job", "id": "doctor", "anchor": None}),
                          ITEM(id="backup:acme/lending-core:fix/rounding-error", rank=4, kind="backup", tone="caution", since=1793970900,
                               title="fix/rounding-error is only on this Mac · lending-core", lines=["3 commits, the oldest 2 h ago"],
                               copy="cd -- /Users/ana/Development/acme/lending-core && dev backup -- fix/rounding-error",
                               open={"kind": "branches", "id": "acme/lending-core", "anchor": None})]
            d["attention"]["total"] = len(items)
            d["attention"]["headline"].update(count=5, text="5 things need you")   # the headline counts the rows of ranks 1-4
        out = self.probe("""out.keys = $$(".now-item").map(r => r.getAttribute("data-key")); out.all = text($(".now-all"));
            out.href = $(".now-all").getAttribute("href"); out.generic = text($('[data-key="review_wait:claude-7f3a"]'));
            out.glyphs = $$(".now-item").map(r => ($(".now-glyph", r) || {getAttribute: () => ""}).getAttribute("aria-label"));
            await go("#/now?all=1"); out.full = $$(".now-item").map(r => r.getAttribute("data-key")); out.allTitle = text($("main h1"));""", change=more)
        self.assertEqual(out["keys"], ["decision:claude-7f3a:D1", "ci_failed:acme/lending-rules:feat/rules-engine", "review_wait:claude-7f3a",
                                       "job_failed:doctor", "backup:acme/lending-core:fix/rounding-error"])
        self.assertEqual((out["all"], out["href"]), ("All 7", "#/now?all=1"))
        self.assertIn("3 steps wait for review · oldest 2 h 10 min", out["generic"])            # a kind this page does not know: a plain row
        self.assertIn("Ask the tech lead to start the reviews.", out["generic"])
        self.assertIn("Open the run", out["generic"])
        self.assertEqual(out["glyphs"], ["Waits for you", "Broken", "At risk", "Broken", "At risk"])
        self.assertEqual(len(out["full"]), 7)
        self.assertEqual(out["allTitle"], "Everything that needs you")

    def test_an_area_that_failed_or_is_stale_says_so_where_its_rows_would_be(self):
        def broken(d):
            d["runs"] = {"error": {"title": "The runs could not be read", "detail": "progress: the run file of claude-7f3a is not JSON"}}
            d["attention"]["degraded"] = [{"source": "prs", "detail": "Pull requests could not be read: gh did not answer (exit 1).", "as_of": CLOCK - 23 * MIN}]
            d["as_of"]["prs"] = {"at": CLOCK - 23 * MIN, "every_s": 300}
        out = self.probe("""out.queue = text($(".now-queue")); out.runs = text($(".now-runs")); out.tag = text($(".now-queue .now-stale"));""", change=broken)
        self.assertIn("Pull requests could not be read: gh did not answer (exit 1). Shown: the results from 14:52.", out["queue"])
        self.assertEqual(out["tag"], "as of 14:52 · 23 min old")
        self.assertIn("The runs could not be read", out["runs"])
        self.assertIn("progress: the run file of claude-7f3a is not JSON", out["runs"])

    # AC-2: the sentence, its line, and the top Now tasks (the server sends at most three) with the command to start each.
    def test_nothing_needs_you_and_nothing_runs_offers_the_next_tasks(self):
        out = self.probe("""out.h1 = text($("main h1")); out.line = text($(".now-line")); out.cols = [!!$(".now-queue"), !!$(".now-runs")];
            out.next = $$(".now-next li").map(text); out.copies = $$(".now-next button").map(b => b.getAttribute("aria-label"));
            out.safety = text($(".now-safety")); out.since = text($(".now-since"));""", name="empty")
        self.assertEqual(out["h1"], "Nothing needs you")
        self.assertTrue(out["line"].startswith("Nothing is running. Next in lending-core: Document the export endpoint."), out["line"])
        self.assertEqual(out["cols"], [False, False])                                          # the two columns become one block
        self.assertEqual(len(out["next"]), 2)
        self.assertIn("Document the export endpoint", out["next"][0])
        self.assertIn("lending-core · T-fz1doc", out["next"][0])
        self.assertEqual(out["copies"], ["Copy: dev task -p acme/lending-core start T-fz1doc", "Copy: dev task -p acme/lending-rules start T-fz2rate"])
        self.assertEqual(out["safety"], "Every branch is on the remote.")
        self.assertEqual(out["since"], "Since yesterday: nothing finished.")

    def test_quiet_and_first_run_states_have_their_copy(self):
        def running(d):
            d["attention"].update(items=[], total=0, headline={"kind": "clear_running", "count": 0, "text": "Nothing needs you",
                                                              "line": "2 runs are going. The first lands about 15:55."})
        out = self.probe("""out.queue = text($(".now-queue")); out.blocks = $$(".now-run").length;""", change=running)
        self.assertEqual(out["queue"], "Needs you Nothing waits for you.")
        self.assertEqual(out["blocks"], 2)
        out = self.probe("""out.h1 = text($("main h1")); out.setup = $$(".now-setup li").map(text); out.safety = text($(".now-safety"));""", name="welcome")
        self.assertEqual(out["h1"], "Welcome to devkit")
        self.assertEqual(out["setup"], ["Done An agent is signed in", "To do Add your first project",
                                        "Done The first sync ran"])
        self.assertEqual(out["safety"], "No projects yet, so no branches to back up.")

    # AC-4 (landing line on Now): the server's words, the page's age prefixes, and the bracket's range.
    def test_each_landing_state_has_its_line_and_its_bracket(self):
        paused, remote = doc("example")["runs"]

        def run(rid, goal, eta, **kw):
            return dict(json.loads(json.dumps(remote)), id=rid, goal=goal, machine=None, who=None, eta=dict({"basis": None, "remaining_s": None,
                        "lands_at": None, "over_estimate": None}, **eta), **kw)

        def five(d):
            d["runs"] = [paused,
                         run("r-blocked", "Ledger ports", {"state": "blocked", "text": "Blocked: the export endpoint fails its contract test. No landing time until it moves."},
                             waiting_on={"kind": "blocked", "ref": None, "since": CLOCK - 600}),
                         run("r-stale", "Fee rules", {"state": "unknown", "text": "The landing time is unknown."}, waiting_on={"kind": "stale", "ref": None, "since": CLOCK - 18 * MIN}),
                         run("r-clock", "Rate tables", {"state": "clock", "basis": "estimate", "remaining_s": {"low": 2400, "high": 3300},
                                                        "lands_at": {"low": CLOCK + 2400, "high": CLOCK + 3300}, "text": "Lands 15:55–16:10"}),
                         run("r-none", "Audit export", {"state": "none", "text": "No estimate, so no landing time."}, plan=[], active_min=48)]

        def two(d):
            d["runs"] = [run("r-over", "Statement batch", {"state": "clock", "basis": "estimate", "remaining_s": {"low": 3900, "high": 5400},
                                                           "lands_at": {"low": CLOCK + 3900, "high": CLOCK + 5400}, "over_estimate": {"estimate_s": 7200, "now_s": 10800},
                                                           "text": "Lands 16:20–16:45, later than planned (estimate 2 h, now about 3 h)."}),
                         run("r-done", "Docs refresh", {"state": "done", "text": "Finished 14:20 in 35 min"}, state="done", finished=CLOCK - 55 * MIN)]
        steps = """out.lands = $$(".now-run").map(b => text($(".now-lands", b))); out.brackets = $$(".now-run").map(b => text($(".now-bracket", b)) || "");
            out.more = text($(".now-more")); out.done = $$(".now-done").map(text); out.labels = $$(".now-run .now-strip").map(s => s.getAttribute("aria-label"));"""
        out = self.probe(steps, change=five)
        self.assertEqual(out["lands"], ["Lands 25–60 min after you answer D1@7f3a", "Blocked: the export endpoint fails its contract test. No landing time until it moves.",
                                        "No update for 18 min. The landing time is unknown.", "Lands 15:55–16:10"])
        self.assertEqual(out["brackets"], ["+25–60 min", "", "", "15:55–16:10"])
        self.assertEqual(out["more"], "1 more run")                                            # at most four blocks
        self.assertEqual(out["labels"][0], "3 of 6 steps done; waiting for your answer to D1@7f3a. Lands 25–60 min after you answer D1@7f3a")
        out = self.probe(steps, change=two)
        self.assertEqual(out["lands"], ["Lands 16:20–16:45, later than planned (estimate 2 h, now about 3 h)."])
        self.assertEqual(out["done"], ["Docs refresh · finished 14:20 in 35 min"])              # done in the last hour: one line
        out = self.probe(steps, change=lambda d: d.update(runs=[run("r-none", "Audit export", {"state": "none", "text": "No estimate, so no landing time."},
                                                                  plan=[], active_min=48)]))
        self.assertEqual(out["lands"], ["48 min so far. No estimate, so no landing time."])

    def test_the_strip_draws_at_most_eight_steps_and_counts_the_rest(self):
        def long(d):
            step = lambda name, state, mins: {"name": name, "state": state, "est": 10, "min": mins, "owner": "main"}  # noqa: E731  (a remote run's plan step)
            plan = [step(f"step {i}", "done", 10) for i in range(90)] + [step("wire", "running", 2)] + [step(f"open {i}", "pending", 0) for i in range(30)]
            d["runs"] = [dict(d["runs"][1], plan=plan, step=90, steps=121)]
        out = self.probe("""const s = $(".now-run .now-strip"); out.glyphs = $$(".now-step", s).map(g => g.getAttribute("data-state")); out.rest = text($(".now-rest", s));""", change=long)
        self.assertEqual(out["glyphs"], ["done", "running", "pending", "pending", "pending", "pending", "pending", "pending"])
        self.assertEqual(out["rest"], "+89 done")

    def test_runs_name_where_they_run_and_open_todays_run_drawer(self):
        def gone(d):   # a run file has no branch: the page takes the session's, which this Mac no longer knows here
            me = next(x for x in d["people"] if x["host"] == d["host"])
            me["sessions"] = [s for s in me["sessions"] if s.get("session") != "7f3a"]
        steps = """out.blocks = $$(".now-run").map(text); out.team = text($(".now-team"));
            $(".now-run a").click(); await tick(200); out.open = $("#modal").open; out.title = text($("#modal-title")); out.hash = location.hash;"""
        self.assertIn("Invoice export · lending-core guided · Claude Code", self.probe(steps, change=gone)["blocks"][0])   # no session known: no branch
        out = self.probe(steps)
        self.assertIn("Invoice export · lending-core", out["blocks"][0])
        self.assertIn("feat/invoice-export · guided · Claude Code", out["blocks"][0])
        self.assertIn("3 of 6 steps · paused on you 9 min", out["blocks"][0])
        self.assertIn("feat/rules-engine · Codex · on studio · last update 2 min ago", out["blocks"][1])   # no mode from another machine
        self.assertIn("2 of 4 steps · 48 min of about 1 h 30", out["blocks"][1])
        self.assertEqual(out["team"], "bob@studio works on widget")
        self.assertEqual((out["open"], out["title"]), (True, "Invoice export"))                 # today's drawer until the run page ships
        self.assertEqual(out["hash"], "#/now?modal=run%3Aclaude-7f3a")

    # Since the machine id, a person's key names the Mac by its id (bob@m-0000beef): the team line reads the hostname
    # the server resolved for it (people[].label)
    def test_the_team_line_names_another_mac_by_its_hostname(self):
        def on_mini(d):
            next(x for x in d["people"] if x["who"] == "bob@studio").update(who="bob@m-0000beef", host="m-0000beef",
                                                                            label="mini")
        self.assertEqual(self.probe("""out.team = text($(".now-team"));""", change=on_mini)["team"],
                         "bob@mini works on widget")

    # The team line is the other machines. Presence names a Mac by its machine id, so another user's sessions on this
    # Mac (ci@<this Mac's id>) are this Mac's, as the page's own `who` names it, and stay off the line; this Mac's
    # record from before the machine id (me@testmac, the page's hostname) stays off it too
    def test_the_team_line_leaves_out_another_user_on_this_mac(self):
        def ci_here(d):
            here = d["who"].split("@")[1]
            bob = next(x for x in d["people"] if x["who"] == "bob@studio")
            d["people"].append(dict(json.loads(json.dumps(bob)), who="ci@" + here, user="ci", host=here, label=d["host"]))
        self.assertEqual(self.probe("""out.team = text($(".now-team"));""", change=ci_here)["team"],
                         "bob@studio works on widget")

    # AC-16 on Now: every crew member's name follows its role.
    def test_crew_members_read_role_first(self):
        out = self.probe("""const m = $("main").innerText, bad = [];
            for (const [n, r] of [["Tank", "Backend engineer"], ["Sati", "UX designer"], ["Trinity", "Frontend engineer"], ["Ghost", "Technical writer"],
                                  ["Seraph", "Code reviewer"], ["Morpheus", "Tech lead"], ["Link", "Release engineer"], ["Sparks", "Lookup scout"]]) {
              const re = new RegExp("\\\\b" + n + "\\\\b", "g"); let x; while ((x = re.exec(m))) if (!m.slice(0, x.index).endsWith(r + " (")) bad.push(m.slice(Math.max(0, x.index - 30), x.index + n.length)); }
            out.bad = bad; out.has = m.includes("Backend engineer (Tank)");""")
        self.assertTrue(out["has"])
        self.assertEqual(out["bad"], [])

    def test_old_links_and_chords_open_now(self):
        out = self.probe("""out.first = location.hash; out.tab = $$("#tabs .tab").map(a => [a.getAttribute("data-view"), text(a)])[0];
            await go("#/actions"); out.actions = location.hash; out.title = text($("main h1"));
            await go("#/tasks"); key(document, "g"); key(document, "o"); await tick(200); out.go = location.hash;
            await go("#/tasks"); key(document, "g"); key(document, "n"); await tick(200); out.gn = location.hash;""", hash_="#/overview")
        self.assertEqual(out["first"], "#/now")
        self.assertEqual(out["tab"], ["now", "Now"])
        self.assertEqual((out["actions"], out["title"]), ("#/now?all=1", "Everything that needs you"))
        self.assertEqual((out["go"], out["gn"]), ("#/now", "#/now"))

    def test_a_consent_line_never_reaches_the_clipboard_and_commands_copy_as_written(self):
        out = self.probe("""const got = []; navigator.clipboard.writeText = t => { got.push(t); return Promise.resolve(); };
            for (const b of $$(".now-item button, .now-item kbd")) b.click(); await tick(100); out.got = got;""")
        self.assertEqual(out["got"], ["cd -- /Users/ana/Development/acme/lending-rules && dev run view 14 --failed", "gh pr view 45 -R acme/lending-core --comments"])
        self.assertFalse(any("approve" in g for g in out["got"]))

    def test_the_safety_and_since_lines_close_the_page(self):
        out = self.probe("""out.safety = text($(".now-safety")); out.href = $(".now-safety a").getAttribute("href"); out.since = text($(".now-since"));
            out.date = text($(".now-date"));""")
        self.assertEqual(out["safety"], "1 branch is only on this Mac: lending-core fix/rounding-error, 3 commits, the oldest 2 h ago. Branches")
        self.assertEqual(out["href"], "#/projects/acme/lending-core?tab=branches")
        self.assertIn("Since yesterday: 4 tasks done · 2 PRs merged · 1 run finished in 1 h 40 (estimate 2 h)", out["since"])
        self.assertEqual(out["date"], "Friday, Nov 6 · 15:15")

    # on a phone the options line wraps between options, never between an option's key and its words
    def test_on_a_phone_an_option_keeps_its_key_and_its_words_together(self):
        out = self.probe("""out.opts = $$(".now-opts > span").map(o => { const r = document.createRange(); r.selectNodeContents(o);
            return [text(o), new Set(Array.from(r.getClientRects()).map(x => Math.round(x.top))).size]; });""", width=390)   # the lines its words sit on
        self.assertEqual(out["opts"], [["A Leave them out (recommended)", 1], ["B Include them", 1]])

    def test_on_a_phone_the_queue_comes_first_and_nothing_scrolls_sideways(self):
        out = self.probe("""out.page = [document.documentElement.scrollWidth, document.documentElement.clientWidth];
            out.order = [$(".now-queue").getBoundingClientRect().top, $(".now-runs").getBoundingClientRect().top];""", width=390)
        self.assertLessEqual(out["page"][0], out["page"][1])
        self.assertLess(out["order"][0], out["order"][1])

    # a decision whose asking member ended and that blocks no step: one quiet line per decision under its run, never a queue row
    def test_a_moot_decision_has_its_own_quiet_line_under_its_run_and_never_a_queue_row(self):
        def moot(d):
            d["runs"][0]["moot"] = [MOOT("D2", "Keep the old export URL?", CLOCK - 1500), MOOT("D3", "Split the CSV by month?", CLOCK - 1200)]
        out = self.probe("""const run = $('[data-key="run:claude-7f3a"]'); out.lines = $$(".now-moot", run).map(text);
            out.queue = $$(".now-item").map(text).filter(t => /D2|D3|[Mm]oot/.test(t)); out.quiet = [getComputedStyle($(".now-moot", run)).color, getComputedStyle($(".now-meta", run)).color];
            out.amber = $$(".now-moot *", run).filter(e => getComputedStyle(e).color === getComputedStyle($(".now-id")).color).length;
            out.after = $(".now-moot", run).previousElementSibling.className;""", change=moot)
        self.assertEqual(out["lines"], ["D2 · Keep the old export URL? Moot: Frontend engineer (Trinity) ended, and no step waits on D2.",
                                        "D3 · Split the CSV by month? Moot: Frontend engineer (Trinity) ended, and no step waits on D3."])
        self.assertEqual(out["queue"], [])
        self.assertEqual(out["quiet"][0], out["quiet"][1])                                     # the meta line's quiet ink
        self.assertEqual(out["amber"], 0)                                                     # amber is only for what waits for you
        self.assertEqual(out["after"], "now-lands")                                           # under the run, after its landing line

    def test_before_the_first_snapshot_now_shows_shapes_and_says_it_loads(self):
        out = self.probe("""out.shapes = $$(".now-loading .now-shape").length; out.sr = text($(".now-loading .sr")); out.spin = $$(".spinner,[role=progressbar]").length;""",
                         change=lambda d: [d.pop(k) for k in ("attention", "safety")])
        self.assertGreaterEqual(out["shapes"], 5)
        self.assertEqual((out["sr"], out["spin"]), ("Loading what needs you.", 0))


@unittest.skipUnless(T.CHROME, T.NO_CHROME)
class NowLiveTests(unittest.TestCase):
    """AC-15, the page's half: a snapshot without D1 redraws Now in place, keeping the scroll position, the focus and an open drawer."""
    serve = T.LivePageTests.serve

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.data = dict(with_doc(T.fixture_data(Path(cls.tmp.name) / "handoff", T.NOW), "example"), live=True, snapshot=1)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def answered(self, steps, hash_, width):
        after = doc("example")
        after["attention"]["items"].pop(0)
        after["attention"].update(total=3, headline={"kind": "urgent", "count": 1, "text": "CI failed on feat/rules-engine",
                                                     "line": "test · Run tests · AssertionError: 10.01 == 10.00"})
        run = after["runs"][0]
        run.update(waiting_on=None, decisions=[dict(run["decisions"][0], state="answered")], eta={"state": "clock", "basis": "critical_path",
                   "remaining_s": {"low": 1500, "high": 3600}, "lands_at": {"low": CLOCK + 1500, "high": CLOCK + 3600}, "over_estimate": None, "text": "Lands 15:40–16:15"})
        run["plan"][3].update(state="running", waiting="")
        self.assertEqual(now_contract.check(areas(self.data)), [])                  # before and after: documents the server could send
        self.assertEqual(now_contract.check(after), [])
        streams = []

        def routes(path):
            if path == "/":
                return 200, "text/html", frozen(dashboard.page(self.data)).replace("</body>", T.PROBE % steps + "</body>").encode()
            if path.startswith("/api/v1/events"):          # the first stream is quiet; the reconnect brings the snapshot without D1
                streams.append(path)
                return 200, "text/event-stream", (b"retry: 1000\n\n" if len(streams) == 1 else
                                                  b'retry: 60000\n\nid: 2\nevent: snapshot\ndata: {"version": 2, "changed": ["attention", "runs"]}\n\n')
            if path.startswith("/api/v1/dashboard?only=attention,runs"):
                return 200, "application/json", json.dumps({"attention": after["attention"], "runs": after["runs"], "snapshot": 2, "live": True}).encode()
            if path == "/api/v1/files":
                return 200, "application/json", b'{"files": [], "meta": {}}'
            if path == "/api/v1/health":
                return 200, "application/json", json.dumps({"ok": True, "version": self.data["version"]}).encode()
            return 404, "application/problem+json", b'{"title": "Not found"}'
        with utc():
            out = T.chrome(self.serve(routes) + "/" + hash_, width, budget=20000)
        self.assertIsNone(out.get("probeError"), out.get("probeError"))
        self.assertIsNone(out.get("pageError"), out.get("pageError"))
        return out

    def test_an_answered_decision_leaves_now_and_the_scroll_and_focus_stay(self):
        out = self.answered("""const b = $('[data-key="ci_failed:acme/lending-rules:feat/rules-engine"] button'); b.focus(); window.scrollTo(0, 240);
            out.before = [$$(".now-item").length, window.scrollY]; await tick(8000);
            out.keys = $$(".now-item").map(r => r.getAttribute("data-key")); out.h1 = text($("main h1")); out.y = window.scrollY;
            out.focus = document.activeElement.getAttribute("aria-label"); out.lands = text($(".now-run .now-lands"));""", "#/now", 390)
        self.assertEqual(out["before"], [4, 240])
        self.assertEqual(out["keys"], ["ci_failed:acme/lending-rules:feat/rules-engine", "pr:acme/lending-core#45", "housekeeping"])
        self.assertEqual(out["h1"], "CI failed on feat/rules-engine")
        self.assertEqual(out["y"], 240)
        self.assertEqual(out["focus"], "Copy: cd -- /Users/ana/Development/acme/lending-rules && dev run view 14 --failed")
        self.assertEqual(out["lands"], "Lands 15:40–16:15")

    def test_an_answered_decision_keeps_an_open_drawer(self):
        out = self.answered("""out.before = [$("#modal").open, $$(".now-item").map(r => r.getAttribute("data-key"))]; await tick(8000);
            out.open = $("#modal").open; out.title = text($("#modal-title")); out.keys = $$(".now-item").map(r => r.getAttribute("data-key"));""",
                            "#/now?modal=since%3Adone", 1440)
        self.assertEqual(out["before"], [True, ["decision:claude-7f3a:D1", "ci_failed:acme/lending-rules:feat/rules-engine", "pr:acme/lending-core#45", "housekeeping"]])
        self.assertEqual((out["open"], out["title"]), (True, "Tasks completed since yesterday"))
        self.assertEqual(out["keys"], ["ci_failed:acme/lending-rules:feat/rules-engine", "pr:acme/lending-core#45", "housekeeping"])


@unittest.skipUnless(T.CHROME, T.NO_CHROME)
class NowSnapshotTests(unittest.TestCase):
    """AC-15, both halves: the page is served from a real `collect()` snapshot over a progress run that waits on D1; while it
    is open, D1 is answered through progress, the snapshot refreshes, and the event names the areas that changed. The
    transport is the stand-in server's (a headless Chrome dump cannot hold a live event stream open); the endpoint's own
    auth, ETag and gzip are tested in tests/test_dashnow.py."""
    serve = T.LivePageTests.serve
    D1 = "decision:claude-s1:D1"

    def setUp(self):
        from test_progress import TempState   # this test's own runs, sessions and audit folders, and the session claude:s1
        self.state = TempState().__enter__()
        self.addCleanup(self.state.__exit__, None, None, None)
        handoff = Path(self.state.tmp.name) / "handoff"
        T.make_handoff(handoff)
        pg.start("Invoice export", plan=["export api", "export screen", "review"])
        pg.crew_decision("Include cancelled invoices in the export?", options="A: Leave them out | B: Include them", recommend="A")
        reg = T.registry()
        self.snap = dashserver.Snapshot(build=lambda: reg, paths=lambda: [pg.RUNS], enrich=lambda r: {},
                                        collect=lambda r, now=None: dashboard.collect(r, handoff=handoff, now=now))
        self.assertTrue(self.snap.refresh(force=True))
        self.assertEqual(now_contract.check(areas(self.snap.view())), [])

    def answered(self, steps, hash_, width, height=900):
        streams, after = [], []

        def routes(path):
            url = urlsplit(path)
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            if url.path == "/":
                return 200, "text/html", dashboard.page(self.snap.view(omit=("files",))).replace("</body>", T.PROBE % steps + "</body>").encode()
            if url.path == "/api/v1/events":         # the first stream is quiet; by the reconnect, the developer has answered D1
                streams.append(q.get("since"))
                if len(streams) == 1:
                    return 200, "text/event-stream", b"retry: 1000\n\n"
                if not after:
                    pg.crew_decide("D1", "A")
                    after.append(self.snap.refresh())
                    after.append(now_contract.check(areas(self.snap.view())))
                seen = int(q.get("since") or 0)
                msg = json.dumps({"version": self.snap.version, "changed": self.snap.changed_since(seen)})
                return 200, "text/event-stream", f"retry: 60000\n\nid: {self.snap.version}\nevent: snapshot\ndata: {msg}\n\n".encode()
            if url.path == "/api/v1/dashboard":       # what dashserver serves: the snapshot's areas by name
                only = q["only"].split(",") if "only" in q else None
                return 200, "application/json", json.dumps(self.snap.view(omit=tuple(q.get("omit", "").split(",")), only=only)).encode()
            if url.path.startswith("/api/v1/runs/"):
                d = dashboard.run_detail(url.path[len("/api/v1/runs/"):])
                return (200, "application/json", json.dumps(d).encode()) if d else (404, "application/problem+json", b'{"title": "Not found"}')
            if url.path == "/api/v1/files":
                return 200, "application/json", b'{"files": [], "meta": {}}'
            if url.path == "/api/v1/health":
                return 200, "application/json", json.dumps({"ok": True, "version": self.snap.view(only=("version",))["version"]}).encode()
            return 404, "application/problem+json", b'{"title": "Not found"}'
        out = T.chrome(self.serve(routes) + "/" + hash_, width, height=height, budget=20000)
        self.assertIsNone(out.get("probeError"), out.get("probeError"))
        self.assertIsNone(out.get("pageError"), out.get("pageError"))
        self.assertEqual(after, [True, []])                    # the answer made a new snapshot, and it keeps the contract
        self.assertEqual(streams[:2], ["1", "1"])               # the page asked from the version it was served
        return out

    def test_answering_d1_through_progress_removes_its_row_and_keeps_scroll_and_focus(self):
        out = self.answered("""out.trace = []; const mark = w => out.trace.push([w, Math.round(performance.now()), scrollY, document.documentElement.scrollHeight]);
            addEventListener("scroll", () => mark("scroll")); new MutationObserver(() => mark("redraw")).observe($("#view"), {childList: true});
            const a = $('[data-key="run:claude-s1"] .now-rt a'); a.focus(); window.scrollTo(0, 200);
            out.before = [$$(".now-item").map(r => r.getAttribute("data-key")), window.scrollY, text($('[data-key="run:claude-s1"] .now-lands'))];
            for (let i = 0; i < 80 && $('[data-key="${D1}"]'); i++) await tick(100); await tick(300);
            out.keys = $$(".now-item").map(r => r.getAttribute("data-key")); out.y = window.scrollY; out.focus = document.activeElement.id;
            out.lands = text($('[data-key="run:claude-s1"] .now-lands')); out.status = text($('[data-key="run:claude-s1"] .now-status'));""".replace("${D1}", self.D1),
                            "#/now", 390, height=600)
        keys, y, lands = out["before"]
        self.assertEqual(keys[0], self.D1)
        self.assertTrue(lands.endswith("after you answer D1@s1"), lands)
        self.assertEqual(y, 200)
        self.assertNotIn(self.D1, out["keys"])
        self.assertEqual(out["keys"][:len(keys) - 1], keys[1:])  # the other rows move up, in the server's order
        # the place is kept: a lost place moves hundreds of pixels; Chrome's scroll anchoring may move it a few to hold the
        # content still when a line above settles after the redraw (seen as 197 in 2 of about 80 runs, with live-clock text)
        self.assertLessEqual(abs(out["y"] - 200), 8, out["trace"])
        self.assertEqual(out["focus"], "now-r-claude-s1")      # the run block was redrawn around the focused link
        self.assertNotIn("answer D1", out["lands"])
        self.assertNotIn("paused on you", out["status"])

    # the drawer stays open, keeps the reader's focus inside it, and shows the run as it is now
    def test_answering_d1_through_progress_keeps_the_open_run_drawer_and_the_focus_in_it(self):
        out = self.answered("""const m = $("#modal"), at = () => [m.contains(document.activeElement), text(document.activeElement)];
            $('[aria-label="Show steps"] button', m).focus(); out.before = [m.open,text($("#modal-title")), $$(".now-item").map(r => r.getAttribute("data-key"))[0], at()];
            for (let i = 0; i < 80 && $('[data-key="${D1}"]'); i++) await tick(100); await tick(500);
            out.open = m.open; out.title = text($("#modal-title")); out.hash = location.hash; out.d1 = !!$('[data-key="${D1}"]'); out.focus = at();""".replace("${D1}", self.D1),
                            "#/now?modal=run%3Aclaude-s1", 1440)
        self.assertEqual(out["before"], [True, "Invoice export", self.D1, [True, "All3"]])
        self.assertFalse(out["d1"])
        self.assertEqual((out["open"], out["title"], out["hash"]), (True, "Invoice export", "#/now?modal=run%3Aclaude-s1"))
        self.assertEqual(out["focus"], [True, "All3"])                   # the same control, though controls above it left


@unittest.skipUnless(T.CHROME, T.NO_CHROME)
class NowRemoteRunTests(unittest.TestCase):
    """A run on another Mac reaches Now as the summary its presence publishes: the step counts, the steps running now
    (its plan holds only those) and how many crew members work. Its block says how far it is from those counts."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.base = T.fixture_data(Path(cls.tmp.name) / "handoff", T.NOW)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def remote(self, change=None) -> dict:
        d = with_doc(self.base, "example")
        if change:
            change(next(r for r in d["runs"] if r["machine"]))
        self.assertEqual(now_contract.check(areas(d)), [])
        with utc():
            out = T.browse(frozen(dashboard.page(d)), """const r = $$(".now-run")[1]; out.row = text(r); out.status = text($(".now-status", r));
                out.current = $(".now-current", r) ? text($(".now-current", r)) : null; out.label = $(".now-strip", r).getAttribute("aria-label");
                out.glyphs = $$(".now-step", r).map(g => g.getAttribute("data-state")); out.rest = $(".now-rest", r) ? text($(".now-rest", r)) : null;""",
                           1440, "#/now")
        self.assertIsNone(out.get("probeError") or out.get("pageError"))
        return out

    def test_the_block_counts_the_steps_and_names_the_current_ones_and_the_crew(self):
        out = self.remote()
        self.assertEqual(out["status"], "2 of 4 steps · 48 min of about 1 h 30 · 2 crew members working")
        self.assertEqual(out["current"], "Current steps: rate tables, parity tests")
        self.assertEqual(out["glyphs"], ["done", "done", "running", "running"])   # its done steps, then the ones running now
        self.assertEqual(out["label"], "2 of 4 steps done. Lands 15:55–16:10")

    def test_a_long_run_counts_its_done_steps_and_more_current_steps(self):
        out = self.remote(lambda r: r.update(steps_done=40, steps_total=60, steps_skipped=2, current_more=2, crew=1,
                                             current=["rate tables", "parity tests", "fees"],
                                             plan=r["plan"] + [dict(r["plan"][0], name="fees", state="blocked")]))
        self.assertTrue(out["status"].startswith("40 of 60 steps · "), out["status"])
        self.assertTrue(out["status"].endswith(" · 1 crew member working"), out["status"])
        self.assertEqual(out["current"], "Current steps: rate tables, parity tests, fees and 2 more")
        self.assertEqual((out["glyphs"][0], out["rest"]), ("done", "+39 done"))
        self.assertEqual(out["glyphs"][1:4], ["running", "running", "blocked"])

    def test_an_unknown_count_shows_a_dash_and_no_crew_says_nothing(self):
        out = self.remote(lambda r: r.update(steps_done=None, crew=0, current=[], plan=[]))
        self.assertTrue(out["status"].startswith("— of 4 steps · "), out["status"])
        self.assertNotIn("crew", out["status"])
        self.assertIsNone(out["current"])


@unittest.skipUnless(T.CHROME, T.NO_CHROME)
class NowHighlightTests(unittest.TestCase):
    """The first row of Needs you carries the screen's only amber bar (UX spec, Now): with two decisions waiting, the
    second keeps its waiting glyph and word but no bar."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.base = T.fixture_data(Path(cls.tmp.name) / "handoff", T.NOW)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_only_the_first_of_two_waiting_decisions_has_the_amber_bar(self):
        d = with_doc(self.base, "example")
        items = d["attention"]["items"]
        second = dict(json.loads(json.dumps(items[0])), id="decision:claude-7f3a:D3", title="D3@7f3a · Ship the CSV with a header row?",
                      type_to_answer=["dev crew decide D3@7f3a A", "dev crew decide D3@7f3a B"])
        items.insert(1, second)
        d["attention"]["total"] = len(items)
        d["attention"]["headline"].update(count=3, text="3 things need you")
        self.assertEqual(now_contract.check(areas(d)), [])
        with utc():
            out = T.browse(frozen(dashboard.page(d)), """out.rows = $$(".now-item").map(r => [r.getAttribute("data-key"), r.classList.contains("you"),
                getComputedStyle(r, "::before").content !== "none" && getComputedStyle(r, "::before").width !== "auto",
                $(".now-glyph", r) ? $(".now-glyph", r).getAttribute("aria-label") : null]);""", 1440, "#/now")
        self.assertIsNone(out.get("probeError") or out.get("pageError"))
        self.assertEqual([r[:3] for r in out["rows"][:3]], [["decision:claude-7f3a:D1", True, True], ["decision:claude-7f3a:D3", True, False],
                                                           [out["rows"][2][0], False, False]])
        self.assertEqual([r[3] for r in out["rows"][:2]], ["Waits for you", "Waits for you"])   # the word stays on both


@unittest.skipUnless(T.CHROME, T.NO_CHROME)
class NowOneBarTests(unittest.TestCase):
    """The amber bar is the screen's, not a list's: an escalation between sessions, drawn above Needs you, is the first
    thing that waits for the developer, so it alone has the bar; the decision that heads Needs you keeps its glyph and
    word."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.base = T.fixture_data(Path(cls.tmp.name) / "handoff", T.NOW)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_an_escalation_above_needs_you_takes_the_only_amber_bar(self):
        d = with_doc(self.base, "example")
        d["peers"] = {"groups": [], "claims": [], "overlaps": [], "live": 0, "idle": 0, "escalations": [
            {"id": "E-7k2m", "question": "Which session ships the release?", "since": CLOCK - 600, "recommend": "A",
             "from": {"agent_name": "Claude Code", "prefix": "@4d1cffc7", "project": "acme/api", "branch": "main"}, "parties": [],
             "options": ["A: This session", "B: The other one"], "type": "settle E-7k2m: A"}]}
        with utc():
            out = T.browse(frozen(dashboard.page(d)), """out.rows = $$(".now-item").map(r => [r.getAttribute("data-key"),
                getComputedStyle(r, "::before").content !== "none" && getComputedStyle(r, "::before").width !== "auto",
                $(".now-glyph", r) ? $(".now-glyph", r).getAttribute("aria-label") : null]);""", 1440, "#/now")
        self.assertIsNone(out.get("probeError") or out.get("pageError"))
        self.assertEqual(out["rows"][:2], [["escalation:E-7k2m", True, "Waits for you"], ["decision:claude-7f3a:D1", False, "Waits for you"]])
        self.assertEqual([r[0] for r in out["rows"] if r[1]], ["escalation:E-7k2m"])


@unittest.skipUnless(T.CHROME, T.NO_CHROME)
class NowPolishTests(unittest.TestCase):
    """The shared copy toast says what to do with a command, the first-run screen names each section once, a command pill
    shows its whole command on a phone, and the live footer reads the 24-hour clock the rest of the page uses."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.base = T.fixture_data(Path(cls.tmp.name) / "handoff", T.NOW)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def probe(self, steps, name="example", width=1440, hash_="#/now"):
        with utc():
            out = T.browse(frozen(dashboard.page(with_doc(self.base, name))), steps, width, hash_)
        self.assertIsNone(out.get("probeError") or out.get("pageError"))
        return out

    def test_the_copy_toast_says_to_run_a_command_and_names_a_copied_path(self):
        out = self.probe("""navigator.clipboard.writeText = t => Promise.resolve();
            $('[data-key^="ci_failed:"] button').click(); await tick(100); out.cmd = text($("#toast"));
            await go("#/explorer?f=projects/acme/old.md"); $$("main button").find(b => text(b) === "Copy path").click(); await tick(100);
            out.path = text($("#toast"));""")
        self.assertEqual(out["cmd"], "Copied. Run it in your terminal.")
        self.assertEqual(out["path"], "Copied the path.")

    def test_the_first_run_screen_labels_each_section_by_its_own_heading(self):
        out = self.probe("""const ids = $$("main [id]").map(e => e.id); out.dup = ids.filter((x, i) => ids.indexOf(x) !== i);
            out.labels = $$("main section[aria-labelledby]").map(s => text(document.getElementById(s.getAttribute("aria-labelledby"))));""", name="welcome")
        self.assertEqual(out["dup"], [])
        self.assertIn("Get started", out["labels"])
        self.assertIn("Sessions on this Mac", out["labels"])

    def test_a_command_pill_shows_its_whole_command_on_a_phone(self):
        out = self.probe("""out.pills = $$(".now-item .now-cmd").map(b => { const c = $("code", b), r = b.getBoundingClientRect();
            return [text(c), c.scrollWidth <= c.clientWidth + 1, r.right <= document.documentElement.clientWidth]; });""", width=390)
        self.assertEqual(out["pills"], [["cd -- /Users/ana/Development/acme/lending-rules && dev run view 14 --failed", True, True],
                                        ["gh pr view 45 -R acme/lending-core --comments", True, True]])

    def test_the_live_footer_reads_the_24_hour_clock(self):
        data = dict(with_doc(self.base, "example"), live=True, snapshot=1)

        def routes(path):
            if path == "/":
                return 200, "text/html", frozen(dashboard.page(data)).replace(
                    "</body>", T.PROBE % 'await tick(1500); out.ticker = text($("#ticker"));' + "</body>").encode()
            if path.startswith("/api/v1/events"):
                return 200, "text/event-stream", b"retry: 60000\n\n"
            if path == "/api/v1/files":
                return 200, "application/json", b'{"files": [], "meta": {}}'
            if path == "/api/v1/health":
                return 200, "application/json", json.dumps({"ok": True, "version": data["version"]}).encode()
            return 404, "application/problem+json", b'{"title": "Not found"}'
        with utc():
            out = T.chrome(T.LivePageTests.serve(self, routes) + "/#/now", 1440, budget=8000)
        self.assertIsNone(out.get("probeError") or out.get("pageError"))
        self.assertRegex(out["ticker"], r"^Data from ([01]\d|2[0-3]):[0-5]\d:[0-5]\d$")   # 24-hour, no AM or PM


@unittest.skipUnless(T.CHROME, T.NO_CHROME)
class TimeFormatTests(unittest.TestCase):
    """A date with its time (fmt: the task drawer's Created line, a lock's end, a run's start and about twenty more) reads
    the 24-hour clock the rest of the page uses, also in a browser whose language writes 12-hour times (US English)."""
    US_ENGLISH = ('<script>(() => { const L = Date.prototype.toLocaleString; '
                  'Date.prototype.toLocaleString = function (loc, o) { return L.call(this, loc || "en-US", o); }; })();</script>')

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.base = T.fixture_data(Path(cls.tmp.name) / "handoff", T.NOW)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_a_date_and_time_reads_the_24_hour_clock_in_a_us_english_browser(self):
        page = dashboard.page(self.base).replace("<head>", "<head>" + self.US_ENGLISH, 1)
        out = T.browse(page, """await go("#/tasks?task=T-a1"); out.created = text($$("#modal dt").find(dt => text(dt) === "Created").nextElementSibling);""",
                       1440, "#/now")
        self.assertIsNone(out.get("probeError") or out.get("pageError"))
        self.assertRegex(out["created"], r"^[A-Z][a-z]{2} \d{1,2}, ([01]\d|2[0-3]):[0-5]\d by me@testmac$")   # no AM or PM


@unittest.skipUnless(T.CHROME, T.NO_CHROME)
class CopyToastPlaceholderTests(unittest.TestCase):
    """The copy toast names three or more placeholders as a list, with "and" before the last one only, and a value the
    command quotes as data (shlex.quote wraps it in single quotes) is never a placeholder, even a branch named feat/<x>."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.base = T.fixture_data(Path(cls.tmp.name) / "handoff", T.NOW)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def said(self, command):
        d = with_doc(self.base, "example")
        next(i for i in d["attention"]["items"] if i["kind"] == "ci_failed")["copy"] = command
        with utc():
            out = T.browse(frozen(dashboard.page(d)), """out.copied = []; navigator.clipboard.writeText = t => { out.copied.push(t); return Promise.resolve(); };
                $('[data-key^="ci_failed:"] button').click(); await tick(100); out.said = text($("#toast"));""", 1440, "#/now")
        self.assertIsNone(out.get("probeError") or out.get("pageError"))
        self.assertEqual(out["copied"], [command])
        return out["said"]

    def test_three_placeholders_read_as_a_list_with_and_before_the_last_one_only(self):
        self.assertEqual(self.said("git remote add <name> <url> && git push -u <name> <branch>"),
                         "Copied. Replace <name>, <url>, and <branch>, then run it.")
        self.assertEqual(self.said("git remote add <name> <url>"), "Copied. Replace <name> and <url>, then run it.")

    # an apostrophe in the data is quoted as '"'"' (shq, shlex.quote): the value stays one piece of data around it
    def test_a_single_quoted_value_is_data_and_never_a_placeholder(self):
        self.assertEqual(self.said("dev wt rm 'feat/<x>'"), "Copied. Run it in your terminal.")
        self.assertEqual(self.said("""dev wt rm 'it'"'"'s <x>'"""), "Copied. Run it in your terminal.")
        self.assertEqual(self.said("""dev task add 'parse <y> as it'"'"'s "…"' --why <why>"""), "Copied. Replace <why>, then run it.")

    # quotes are read by kind, as the shell reads them: an apostrophe inside double quotes opens no value, so the
    # <why> after it is still to be replaced; a double quote inside a single-quoted value is data, and so is a value
    # around the '\'' that POSIX shells write for an apostrophe
    def test_quotes_are_read_by_kind_so_an_apostrophe_in_double_quotes_hides_no_placeholder(self):
        self.assertEqual(self.said("""dev task add "don't" --why <why> && echo 'x'"""), "Copied. Replace <why>, then run it.")
        self.assertEqual(self.said("""dev wt rm 'say "<x>"' && git push <remote>"""), "Copied. Replace <remote>, then run it.")
        self.assertEqual(self.said("""dev wt rm 'it'\\''s <x>'"""), "Copied. Run it in your terminal.")


@unittest.skipUnless(T.CHROME, T.NO_CHROME)
class DollarQuoteCopyToastTests(unittest.TestCase):
    # bash and zsh read $'…' as one quoted value in which a backslash escapes the next character: $'it\'s <x>' is one
    # value of data, so its <x> is no placeholder, and the quote after an escaped backslash ($'a\\') ends the value. Inside
    # double quotes, $' is two letters
    setUpClass = CopyToastPlaceholderTests.__dict__["setUpClass"]
    tearDownClass = CopyToastPlaceholderTests.__dict__["tearDownClass"]
    said = CopyToastPlaceholderTests.said

    def test_a_dollar_quoted_value_is_one_value_in_which_a_backslash_escapes(self):
        self.assertEqual(self.said("dev x $'it\\'s <x>'"), "Copied. Run it in your terminal.")
        self.assertEqual(self.said("dev x $'a\\\\' <b>"), "Copied. Replace <b>, then run it.")
        self.assertEqual(self.said('dev x "$\'<a>\'" <b>'), "Copied. Replace <a> and <b>, then run it.")


@unittest.skipUnless(T.CHROME, T.NO_CHROME)
class CopyToastTests(unittest.TestCase):
    """The copy toast says what was copied when it is no command to run as it is: a path says it is a path, and a command
    with a placeholder says what to put in its place first."""
    CLIPBOARD = "out.copied = []; navigator.clipboard.writeText = t => { out.copied.push(t); return Promise.resolve(); };"

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.base = T.fixture_data(Path(cls.tmp.name) / "handoff", T.NOW)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_a_task_path_and_the_commands_with_a_placeholder_say_what_was_copied(self):
        d = json.loads(json.dumps(self.base))
        next(p for p in d["projects"] if p["id"] == "acme/widget").update(
            remote="", github=None, branches=[T.branch_row("main", "no_remote", "no remote is configured", default=True, current=True, where="local only", upstream=None)])
        out = T.browse(dashboard.page(d), self.CLIPBOARD + """const said = async (hs, label) => { await go(hs);
                $$("button").find(b => (b.getAttribute("aria-label") || "").startsWith(label)).click(); await tick(100); return text($("#toast")); };
            out.path = await said("#/tasks?task=T-a1", "Copy path:");
            out.remote = await said("#/projects/acme/widget?tab=branches", "Copy the command that adds a remote:");
            out.clone = await said("#/initiatives/lending?tab=projects", "dev clone <owner/repo> (copy command)");
            out.member = await said("#/initiatives/lending", "Copy command to add a member project:");
            out.task = await said("#/initiatives/lending", "Copy command to add a task:");""", 1440, "#/now", now=T.NOW)
        self.assertIsNone(out.get("probeError") or out.get("pageError"))
        self.assertEqual(out["copied"], [d["handoff"] + "/items/acme/widget/T-a1.md", "git remote add origin <url>", "dev clone <owner/repo>",
                                         "dev initiative add lending <owner/repo>", 'dev task -i lending add "…" --now'])
        self.assertEqual(out["path"], "Copied the path.")
        self.assertEqual(out["remote"], "Copied. Replace <url> with the remote's address, then run it.")
        self.assertEqual(out["clone"], "Copied. Replace <owner/repo> with the project, then run it.")
        # any other command with a placeholder names what to replace, whichever button copied it
        self.assertEqual(out["member"], "Copied. Replace <owner/repo>, then run it.")
        self.assertEqual(out["task"], 'Copied. Replace "…", then run it.')

    def test_a_jobs_log_path_says_it_is_a_path(self):
        data = dict(self.base, live=True, snapshot=1)
        job = dict(next(j for j in data["jobs"] if j["name"] == "doctor"), history=[], log=["2 checks failed"], log_path="/Users/t/Library/Logs/devkit/doctor.log")
        probe = self.CLIPBOARD + """await tick(1500); $$("#modal button").find(b => (b.getAttribute("aria-label") || "").startsWith("Copy the log path:")).click();
            await tick(100); out.said = text($("#toast"));"""

        def routes(path):
            if path == "/":
                return 200, "text/html", dashboard.page(data).replace("</body>", T.PROBE % probe + "</body>").encode()
            if path.startswith("/api/v1/events"):
                return 200, "text/event-stream", b"retry: 60000\n\n"
            return {"/api/v1/jobs/doctor": (200, "application/json", json.dumps(job).encode()),
                    "/api/v1/jobs": (200, "application/json", b'{"jobs": []}'), "/api/v1/files": (200, "application/json", b'{"files": [], "meta": {}}'),
                    "/api/v1/health": (200, "application/json", json.dumps({"ok": True, "version": data["version"]}).encode())}.get(
                path, (404, "application/problem+json", b'{"title": "Not found"}'))
        out = T.chrome(T.LivePageTests.serve(self, routes) + "/#/background?modal=job%3Adoctor", 1440, budget=8000)
        self.assertIsNone(out.get("probeError") or out.get("pageError"))
        self.assertEqual((out["copied"], out["said"]), (["/Users/t/Library/Logs/devkit/doctor.log"], "Copied the path."))


class NowJobRowTests(unittest.TestCase):
    # a run skipped after the failure is the job's last run; the queue row still names the failure: its time and its summary
    def test_a_job_row_names_the_failure_that_stands_not_the_skipped_run_after_it(self):
        import dashfixture as fx
        from devkit import dashnow
        skip = {"start": fx.at(7, 0), "end": fx.at(7, 0), "rc": None, "duration": 0, "summary": "skipped: the previous run is still going"}
        fail = {"start": fx.at(6, 0), "end": fx.at(6, 1), "rc": 2, "duration": 41, "summary": "2 checks failed"}
        with fx.utc():
            kw = fx.example()
            kw["jobs"] = [dict(kw["jobs"][0], state="failed", last=skip, failure=fail, failed=1)]
            d = dashnow.areas(**kw, memo=dashnow.LandingMemo(clock=lambda: fx.NOW))
        row = next(it for it in d["attention"]["items"] if it["id"] == "job_failed:doctor")
        self.assertEqual((row["title"], row["lines"], row["since"]), ("The doctor job failed at 06:00", ["2 checks failed"], fx.at(6, 0)))


class NowMootContractTests(unittest.TestCase):
    """The contract's rules for runs[].moot: every run carries the list, each entry whole, and a moot decision never waits
    in the queue."""

    def test_every_run_carries_a_moot_list_of_whole_entries(self):
        d = doc("example")
        d["runs"][0]["moot"] = [dict(MOOT("D2", "Keep the old export URL?", CLOCK - 1500), text="Moot:\nsplit"), {"id": "D3"}]
        d["runs"][1].pop("moot")
        errs = "\n".join(now_contract.check(d))
        self.assertIn("runs[0].moot[0].text: holds a newline", errs)
        self.assertIn("runs[0].moot[1]: misses question, asker, since, text", errs)
        self.assertIn("runs[1]: misses moot", errs)

    def test_a_moot_decision_never_waits_in_the_queue(self):
        d = doc("example")
        d["runs"][0]["moot"] = [MOOT("D1", "Include cancelled invoices in the export?", CLOCK - 540)]
        errs = "\n".join(now_contract.check(d))
        self.assertIn("runs[0].moot[0]: D1 is moot, but the queue holds decision:claude-7f3a:D1", errs)


class NowSectionTests(unittest.TestCase):
    """The section file rule (contract, module layout): a fragment inside the app's block scope, names that start with its section,
    one registration line, styles on .now- classes, placed between the app and boot()."""
    WEB = Path(dashboard.__file__).resolve().parent / "web" / "sections"

    def test_the_section_keeps_to_its_names_its_classes_and_its_place(self):
        js = (self.WEB / "now.js").read_text(encoding="utf-8")
        css = (self.WEB / "now.css").read_text(encoding="utf-8")
        names = re.findall(r"^(?:async\s+)?(?:function\s*\*?\s*|const\s+|let\s+|var\s+|class\s+)([A-Za-z_$][\w$]*)", js, re.M)
        self.assertGreater(len(names), 5)
        self.assertEqual([n for n in names if not re.match(r"^(?:viewNow\w*|now[A-Z]\w*|NOW_[A-Z0-9_]+)$", n)], [])
        self.assertEqual(re.findall(r"^VIEWFN\.\w+ = \w+;$", js, re.M), ["VIEWFN.now = viewNow;"])
        selectors = [s.strip() for sel, _b in T.css_rules(css) for s in sel.split(",") if not sel.startswith("@")]
        self.assertGreater(len(selectors), 10)
        self.assertEqual([s for s in selectors if ".now-" not in s], [])
        self.assertLess(dashboard.JS.index("const VIEWFN = {"), dashboard.JS.index(js))
        self.assertLess(dashboard.JS.index(js), dashboard.JS.index("(function boot() {"))
        self.assertIn(css, dashboard.CSS)


if __name__ == "__main__":
    unittest.main()
