# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
#
# What a replay of a recipe reads and what a reviewer can do with its result (lib/devkit/visual/store.py): the sign-in
# file of a capture and of a journey walk, the address and sign-in a journey is walked again with, an app that is
# down, a fix that a reviewer sends back or accepts on another capture, a capture taken into the wrong audit, a
# journey walk whose capture fails at a later step, and a finding whose screen moved to another route.
# The app is a server of the test's own on 127.0.0.1, whose /console page shows its parcels only to a browser that
# carries the cookie of the sign-in file. Records, store, and configuration are temporary (test_visual_store's
# StoreCase); without node, gitleaks, or the pinned Playwright the tests that capture skip and say which is missing.
# Tests carry comments, not docstrings: `dev test prove` leaves out tests with a docstring.
# Run: python3 -m unittest tests.test_visual_replay
import json
import os
import socket
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import _hermetic  # noqa: E402

_hermetic.activate()
sys.path.insert(0, str(ROOT / "lib"))

from devkit.visual import map as vmap  # noqa: E402
from devkit.visual import report  # noqa: E402
from devkit.visual import store  # noqa: E402
import test_visual_store as base  # noqa: E402
import test_visual_verify as verify  # noqa: E402

P = base.P
PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{title}</title>
<style>body {{ margin: 0; font: 16px Arial, sans-serif; }} h1 {{ margin: 16px; }} a, button {{ font-size: 16px; }}
</style></head><body><h1>{title}</h1>{body}</body></html>"""


class Lockers(BaseHTTPRequestHandler):
    # /console: the parcels, or "Sign in" without the session cookie; / links to it; asked: every path it was sent
    def do_GET(self):
        self.server.asked.append(self.path)
        signed_in = "session=clerk" in (self.headers.get("Cookie") or "")
        if self.path == "/console":
            title, body = ("Parcels", "<p>Locker 12</p>") if signed_in else ("Sign in", "<p>No session</p>")
        else:
            title, body = "Home", '<p><a href="/console">Console</a></p>' if signed_in else "<p>No session</p>"
        data = PAGE.format(title=title, body=body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class SignedInCase(verify.VerifyCase):
    # a project (a git checkout, the current folder) with the sign-in file e2e/clerk.json, and the app it signs in to
    def setUp(self):
        super().setUp()
        self.app = ThreadingHTTPServer(("127.0.0.1", 0), Lockers)
        self.app.asked = []
        threading.Thread(target=self.app.serve_forever, daemon=True).start()
        self.addCleanup(self.app.server_close)
        self.addCleanup(self.app.shutdown)
        self.base = f"http://127.0.0.1:{self.app.server_address[1]}"
        self.repo = base.project_repo(self.tmp / "app")
        (self.repo / "e2e").mkdir()
        (self.repo / "e2e" / "clerk.json").write_text(json.dumps({"origins": [], "cookies": [{
            "name": "session", "value": "clerk", "domain": "127.0.0.1", "path": "/", "expires": -1, "httpOnly": False,
            "secure": False, "sameSite": "Lax"}]}))
        was = os.getcwd()
        self.addCleanup(os.chdir, was)
        os.chdir(self.repo)

    def heading(self, capture):
        return next(e["name"] for e in self.description(capture)["elements"] if e["role"] == "heading")

    def journey(self, base_url=None):
        vmap.add_node(P, "home", "Home", route="/", by="sati", why="the start")
        vmap.add_node(P, "console", "Console", route="/console", by="sati", why="declared")
        vmap.add_edge(P, "home", "console", trigger='link "Console"', by="sati", why="declared")
        vmap.add_journey(P, "J:open-console", actor="clerk", task="open the console", path=["home", "console"],
                         do=["click text=Console"], budget=1, by="sati", why="the task")
        return store.start(P, "product", "Can a clerk open the console?", viewports=["390x844"])


class SignInFileTest(SignedInCase):
    def test_a_relative_sign_in_file_signs_the_journey_walk_in(self):
        audit = self.journey()
        rc, out, err = self.dev("journey", "walk", "J:open-console", "--base", self.base, "--no-check",
                                "--storage-state", "e2e/clerk.json")
        self.assertEqual(rc, 0, err)
        last = max(store.captures_of(P, audit["id"]), key=lambda c: c["map"]["step"])
        self.assertEqual(self.heading(last), "Parcels")

    def test_a_sign_in_file_is_recorded_by_its_path_in_the_project_from_any_folder(self):
        os.chdir(self.repo / "e2e")
        store.start(P, "screen", "Is the console readable?", viewports=["390x844"])
        for given in ("clerk.json", "e2e/clerk.json", str(self.repo / "e2e" / "clerk.json")):
            with self.subTest(given=given):
                [c] = store.capture(P, f"{self.base}/console", storage_state=given, check=False)
                self.assertEqual((c["recipe"]["storage_state"], self.heading(c)), ("e2e/clerk.json", "Parcels"))

    def test_a_sign_in_file_that_is_not_there_is_named_before_any_browser_starts(self):
        self.journey()
        rc, out, err = self.dev("journey", "walk", "J:open-console", "--base", self.base, "--storage-state",
                                "e2e/courier.json")
        self.assertEqual(rc, 1)
        self.assertIn("The storage state e2e/courier.json is not a file", err)
        self.assertNotIn("dev install", err)
        self.assertEqual(self.app.asked, [])

    def test_a_recipe_recorded_with_the_full_path_of_its_sign_in_file_is_still_one_recipe_when_replayed(self):
        # earlier captures hold the path as it was typed, or in full
        store.start(P, "screen", "Is the console readable?", viewports=["390x844"])
        [c] = store.capture(P, f"{self.base}/console", storage_state="e2e/clerk.json", check=False)
        for held in (str(self.repo / "e2e" / "clerk.json"), "./e2e/clerk.json"):
            store._update(P, c["id"], lambda doc: doc["recipe"].__setitem__("storage_state", held))
            [again] = store.capture_again(P, c["id"], check=False)
            with self.subTest(held=held):
                self.assertEqual(store.vcompare.recipe_difference(self.record(c["id"]), again), [])


class WalkAgainTest(SignedInCase):
    def test_a_journey_finding_is_walked_again_at_the_address_and_with_the_sign_in_of_its_walk(self):
        # the map came from no crawl, so only the walk knows the app's address
        audit = self.journey()
        rc, out, err = self.dev("journey", "walk", "J:open-console", "--base", self.base, "--no-check",
                                "--storage-state", "e2e/clerk.json", "--locale", "es-ES", "--css", "p { color: red }")
        self.assertEqual(rc, 0, err)
        rc, out, err = self.dev("map", "check")
        self.assertEqual(rc, 0, err)
        over = next(s for s in self.record(audit["id"])["signals"] if s["check"] == "journey-steps")
        walked = store.captures_of(P, audit["id"])
        f = self.fixed(store.add_finding(P, from_signal=f"{audit['id']}#{over['n']}", pass_="S1", severity="P2",
                                         evidence_captures=[walked[0]["id"]], title="Opening the console takes long",
                                         impact="A clerk loses time.", fix="Allow two steps."))
        vmap.add_journey(P, "J:open-console", actor="clerk", task="open the console", path=["home", "console"],
                         do=["click text=Console"], budget=2, by="sati", why="the fix")
        [out] = store.verify(P, f["id"])
        self.assertEqual((out["result"], self.record(f["id"])["status"]), ("pass", "verified"), out["message"])
        self.assertIn("walked J:open-console again", out["message"])
        old = {w["id"] for w in walked}
        again = {c["map"]["step"]: c for c in store.captures_of(P, audit["id"]) if c["id"] not in old}
        self.assertEqual(self.heading(again[2]), "Parcels")
        self.assertEqual((again[2]["recipe"]["storage_state"], again[2]["recipe"]["locale"], again[2]["recipe"]["css"]),
                         ("e2e/clerk.json", "es-ES", None))

    def test_a_map_finding_is_crawled_again_with_the_sign_in_and_the_exclusions_of_its_crawl(self):
        audit = store.start(P, "product", "Can a clerk get back?", viewports=["390x844"])
        rc, out, err = self.dev("map", "crawl", f"{self.base}/", "--storage-state", "e2e/clerk.json",
                                "--exclude", "/audit*")
        self.assertEqual(rc, 0, err)
        rc, out, err = self.dev("map", "check")
        dead = next(s for s in self.record(audit["id"])["signals"] if s["check"] == "dead-end")
        c = store.capture(P, f"{self.base}/console", check=False)[0]
        f = self.fixed(store.add_finding(P, from_signal=f"{audit['id']}#{dead['n']}", evidence_captures=[c["id"]],
                                         pass_="S2", severity="P2", title="The console has no way on",
                                         impact="A clerk is stuck.", fix="Link back."))
        with mock.patch.object(vmap, "crawl", wraps=vmap.crawl) as crawl:
            store.verify(P, f["id"])
        self.assertEqual(list(crawl.call_args.kwargs["exclude"]), ["/audit*"])
        # crawled signed out, the home page links to nothing and the console is lost
        self.assertEqual([n["route"] for n in vmap.load(P)["nodes"] if n.get("missing_since")], [])


class AppDownTest(verify.VerifyCase):
    def test_an_app_that_never_answers_is_asked_once_for_all_the_findings_of_an_audit(self):
        before = self.shot()
        amount, export = (self.element_of(before, s)["id"] for s in ("#amount", '[data-testid="export"]'))
        fs = [self.fixed(self.from_signal(before, "overlap")),
              self.fixed(self.from_signal(before, "tap-target", amount, pass_="accessibility", severity="P3")),
              self.fixed(self.from_signal(before, "tap-target", export, pass_="accessibility", severity="P3"))]
        port = self.server.server_address[1]
        self.server_stop()
        hung = socket.socket()  # takes connections and never answers
        self.addCleanup(hung.close)
        hung.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        hung.bind(("127.0.0.1", port))
        hung.listen(20)
        self.patched(store, "ANSWER_WAIT", new=1)
        started = time.monotonic()
        with mock.patch.object(store, "_run_capture", side_effect=AssertionError("no browser starts")):
            outs = store.verify(P, before["audit"])
        self.assertLess(time.monotonic() - started, 10)
        self.assertEqual({o["finding"] for o in outs}, {f["id"] for f in fs})
        for o in outs:
            self.assertEqual((o["result"], o["status"]), ("error", "fixed"))
            self.assertIn(f"http://127.0.0.1:{port} did not answer in 1 s. Start the app, then verify again",
                          o["verification"]["error"])


class SyncedAddressTest(verify.VerifyCase):
    def test_a_synced_recipe_of_another_host_sends_nothing_there_without_remote(self):
        # the record says it is local; its address does not
        before = self.shot()
        f = self.fixed(self.from_signal(before, "overlap"))
        store._update(P, before["id"], lambda doc: doc["source"].__setitem__("url", "http://lockers.example/invoices"))
        with mock.patch.object(socket, "create_connection", side_effect=AssertionError("nothing is sent")):
            [out] = store.verify(P, f["id"])
        self.assertEqual((out["result"], out["status"]), ("error", "fixed"))
        self.assertIn("lockers.example is not on this Mac", out["message"])


class SendBackTest(verify.VerifyCase):
    def judged(self, capture):
        return store.add_finding(P, capture["id"], region=[16, 80, 300, 60], pass_="hierarchy", rules=["nielsen:8"],
                                 severity="P2", title="The bar reads before the title", impact="The task is lost.",
                                 evidence="The bar pulls the eye first.", fix="Quieter bar.")

    def test_a_fixed_and_a_verified_finding_can_be_sent_back_and_need_new_evidence_to_be_accepted(self):
        f = self.fixed(self.judged(self.shot()))
        store.verify(P, f["id"])
        rc, out, err = self.dev("finding", "set", f["id"], "--status", "open", "--why", "the bar is still louder")
        self.assertEqual((rc, self.record(f["id"])["status"]), (0, "reopened"), err)
        self.fixed(f)
        with self.assertRaises(store.VisualError) as e:  # the pictures of the fix that was sent back prove nothing
            store.verify(P, f["id"], accept=True, why="quieter now")
        self.assertIn("no before and after", str(e.exception))
        store.verify(P, f["id"])
        store.verify(P, f["id"], accept=True, why="quieter now")
        self.assertEqual(self.record(f["id"])["status"], "verified")
        store.set_finding(P, f["id"], status="open", why="the bar is loud again since the new theme")
        doc = self.record(f["id"])
        self.assertEqual((doc["status"], doc["history"][-1]["why"]),
                         ("reopened", "the bar is loud again since the new theme"))


# the same page with Export gone, and the one that took its place
GONE = base.PAGE.replace('<button id="export" data-testid="export">', '<button id="share" data-testid="share">')


class AcceptOnAnotherCaptureTest(verify.VerifyCase):
    def stuck(self):
        # an overlap found after a step whose control the fix removed: the recipe can no longer run
        store.start(P, "screen", "Is the list usable?", viewports=["390x844"])
        before = store.capture(P, self.url, steps=["click #export"])[0]
        f = self.from_signal(before, "overlap")
        old = store.capture(P, self.url)[0]
        store._update(P, old["id"], lambda doc: doc.__setitem__("taken", "2026-01-01T00:00:00Z"))
        self.fixed(f)
        return before, f, old

    def test_a_reviewer_accepts_a_fix_on_another_capture_once_its_recipe_can_no_longer_run(self):
        before, f, old = self.stuck()
        with self.assertRaises(store.VisualError) as e:  # the recipe has not been tried yet
            store.verify(P, f["id"], accept=True, on=old["id"], why="moved")
        self.assertIn(f"dev visual verify {f['id']}", str(e.exception))
        self.page.write_text(GONE)
        [out] = store.verify(P, f["id"])
        self.assertEqual(out["result"], "error")
        self.assertIn("--accept --on VC-", out["message"])
        still = store.capture(P, self.url)[0]
        with self.assertRaises(store.VisualError) as e:  # taken before the fix
            store.verify(P, f["id"], accept=True, on=old["id"], why="moved")
        self.assertIn("before the fix", str(e.exception))
        bare = store.capture(P, self.url, check=False)[0]
        with self.assertRaises(store.VisualError) as e:
            store.verify(P, f["id"], accept=True, on=bare["id"], why="moved")
        self.assertIn("overlap check did not run", str(e.exception))
        rc, out, err = self.dev("verify", f["id"], "--accept", "--on", still["id"], "--why", "Export moved to the menu")
        doc = self.record(f["id"])
        self.assertEqual((rc, doc["status"], doc["verification"]["capture"], doc["verification"]["error"]),
                         (0, "verified", still["id"], None), err)
        self.assertEqual((doc["verification"]["accepted_by"], doc["history"][-1]["capture"]), ("devuser", still["id"]))
        self.assertNotIn("Verified on the same recipe", self.dev("report", before["audit"], "--md")[1])

    def test_a_capture_of_another_route_accepts_a_fix_only_when_the_reviewer_names_it(self):
        before, f, _old = self.stuck()
        self.page.write_text(GONE)
        store.verify(P, f["id"])
        (self.page.parent / "about.html").write_text(PAGE.format(title="About", body="<p>Nothing to see</p>"))
        about = store.capture(P, self.url.replace("invoices.html", "about.html"))[0]
        for route in (None, "/members.html"):
            with self.assertRaises(store.VisualError) as e:
                store.verify(P, f["id"], accept=True, on=about["id"], route=route, why="moved")
            self.assertIn("/about.html", str(e.exception))
        self.assertEqual(self.record(f["id"])["status"], "fixed")
        rc, out, err = self.dev("verify", f["id"], "--accept", "--on", about["id"], "--route", "/about.html", "--why",
                                "the list moved to About")
        doc = self.record(f["id"])
        self.assertEqual((rc, doc["status"]), (0, "verified"), err)
        self.assertEqual(doc["history"][-1]["why"], f"on {about['id']}, which shows /about.html, not /invoices.html: the list "
                                                    "moved to About")
        records, local = store.records_dir(P), store.store_dir(P)
        shown = report.write(records, local, before["audit"]).read_text()
        self.assertIn("/about.html, not /invoices.html", shown)

    def test_a_capture_where_the_check_still_fires_on_the_element_accepts_nothing(self):
        before, f, _old = self.stuck()
        # the button keeps its name and its place over Amount; only the id and test id the step used are gone
        self.page.write_text(GONE)
        store.verify(P, f["id"])
        self.page.write_text(base.PAGE)
        still = store.capture(P, self.url)[0]
        with self.assertRaises(store.VisualError) as e:
            store.verify(P, f["id"], accept=True, on=still["id"], why="looks fine")
        self.assertIn("still fires", str(e.exception))
        self.assertEqual(self.record(f["id"])["status"], "fixed")

    def test_an_app_that_is_down_opens_no_way_to_accept_on_another_capture(self):
        before, f, _old = self.stuck()
        still = store.capture(P, self.url)[0]
        self.server_stop()
        store.verify(P, f["id"])
        with self.assertRaises(store.VisualError) as e:
            store.verify(P, f["id"], accept=True, on=still["id"], why="looks fine")
        self.assertIn("can still run", str(e.exception))


@unittest.skipUnless(base.NODE and base.GITLEAKS, "node and gitleaks redact the text a record holds")
class StrayCaptureTest(base.RecordsCase):
    dev = verify.VerifyCase.dev

    def setUp(self):
        super().setUp()
        self.patched(verify.commands, "_project", new=lambda a: P)
        self.right = store.start(P, "screen", "The parcel list")["id"]
        self.wrong = store.start(P, "screen", "The locker map")["id"]

    def stray(self, **fields):
        doc = {"id": store.new_id("VC"), "audit": self.wrong, "kind": "web", "state": None, "taken": store._now(),
               "source": {"url": "http://127.0.0.1:9/parcels", "origin": "local", "route": "/parcels"},
               "recipe": {"viewport": [390, 844], "theme": "light"}, "passes": {},
               "image": {"sha256": "0" * 64, "width": 390, "height": 844},
               "checks": {"ran": ["devkit"], "skipped": {}, "signals": [
                   {"n": 1, "check": "overlap", "rule": ["nielsen:8"], "anchor": {"region": [0, 0, 9, 9]},
                    "triage": None}]},
               **fields}
        store.save(P, doc)
        return doc

    def finding(self, capture, **fields):
        doc = {"id": store.new_id("VF"), "audit": self.wrong, "capture": capture, "status": "open", "severity": "P2",
               "pass": "layout", "title": "Two labels touch", "history": [], "verification": None, **fields}
        store.save(P, doc)
        return doc

    def test_a_stray_capture_is_removed_and_its_audit_says_who_took_it_out_and_why(self):
        c = self.stray()
        rc, out, err = self.dev("capture", c["id"], "--remove", "--why", "taken of the wrong page")
        self.assertEqual(rc, 0, err)
        self.assertEqual(store.captures_of(P, self.wrong), [])
        last = self.record(self.wrong)["history"][-1]
        self.assertEqual((last["by"], last["why"]), ("devuser", "taken of the wrong page"))
        self.assertIn(c["id"], last["change"])
        self.assertIn("1 untriaged signal", last["change"])

    def test_a_capture_somebody_reviewed_is_not_removed(self):
        triaged = {"ran": ["devkit"], "skipped": {}, "signals": [{"n": 1, "check": "overlap", "rule": [], "anchor": {},
                                                                "triage": {"as": "dismissed", "why": "known"}}]}
        for fields, says in (({"judgment": [{"pass": "hierarchy", "note": "reads well"}]}, "1 judgment"),
                             ({"passes": {"layout": {"result": "clean", "note": "checked"}}}, "the layout pass"),
                             ({"checks": triaged}, "1 triaged signal")):
            c = self.stray(**fields)
            rc, out, err = self.dev("capture", c["id"], "--remove", "--why", "stray")
            self.assertEqual((rc, self.record(c["id"])["id"]), (1, c["id"]))
            self.assertIn(says, err)
        self.assertFalse(self.record(self.wrong).get("history"))

    def test_a_move_that_stops_halfway_is_finished_by_running_it_again(self):
        for stop in ("finding", "audit"):
            c = self.stray()
            fs = [self.finding(c["id"])["id"] for _ in range(2)]
            blocked = {"finding": fs[1], "audit": self.right}[stop]
            real = store._update

            def busy(project, rid, fn):
                if rid == blocked:
                    raise store.VisualError(f"Another devkit command is changing {rid}.")
                return real(project, rid, fn)
            with self.subTest(stop=stop):
                with mock.patch.object(store, "_update", busy):
                    self.assertEqual(self.dev("capture", c["id"], "--move", "--audit", self.right, "--why", "x")[0], 1)
                self.assertEqual(self.dev("capture", c["id"], "--move", "--audit", self.right, "--why", "x")[0], 0)
                self.assertEqual({self.record(r)["audit"] for r in (c["id"], *fs)}, {self.right})
                for audit in (self.wrong, self.right):
                    said = [h for h in self.record(audit)["history"] if c["id"] in h["change"]]
                    self.assertEqual(len(said), 1)

    def test_a_capture_a_finding_a_walk_or_a_later_capture_rests_on_is_not_removed(self):
        used = [self.stray() for _ in range(5)]
        self.finding(used[0]["id"])
        self.finding(None, evidence_captures=[used[1]["id"]])
        self.finding(None, verification={"capture": used[2]["id"]}, status="verified")
        self.stray(again_of=used[3]["id"])
        from devkit.visual import walk
        walk.save(P, self.wrong, {"journey": "J:collect", "steps": [{"step": 1, "captures": [used[4]["id"]]}]})
        for c in used:
            with self.subTest(c=used.index(c)):
                rc, out, err = self.dev("capture", c["id"], "--remove", "--why", "stray")
                self.assertEqual(rc, 1)
                self.assertIn("rests on it", err)
                self.assertEqual(self.record(c["id"])["id"], c["id"])

    def test_a_capture_moves_to_another_audit_with_its_findings_and_signals(self):
        c = self.stray()
        f = self.finding(c["id"])
        rc, out, err = self.dev("capture", c["id"], "--move", "--audit", self.right, "--why", "the parcel list")
        self.assertEqual(rc, 0, err)
        self.assertEqual((self.record(c["id"])["audit"], self.record(f["id"])["audit"]), (self.right, self.right))
        self.assertEqual(self.record(c["id"])["checks"], c["checks"])
        for audit in (self.wrong, self.right):
            self.assertIn(c["id"], self.record(audit)["history"][-1]["change"])

    def test_a_capture_whose_pass_rests_on_a_finding_of_its_audit_does_not_move(self):
        cover = self.finding(self.stray()["id"])
        c = self.stray(passes={"layout": {"result": "findings", "covered_by": cover["id"]}})
        for cid in (c["id"], cover["capture"]):
            rc, out, err = self.dev("capture", cid, "--move", "--audit", self.right, "--why", "stray")
            self.assertEqual((rc, self.record(cid)["audit"]), (1, self.wrong))
            self.assertIn("covered", err)
        for more in ([], ["--why", "stray"], ["--audit", self.right]):
            self.assertEqual(self.dev("capture", c["id"], "--move", *more)[0], 1, more)


class HiddenOnPhones(BaseHTTPRequestHandler):
    # / links to /console, and hides the link under 768 px wide: a walk on a laptop reaches the console, and the
    # capture of that step on a phone finds no link to click
    def do_GET(self):
        if self.path == "/console":
            title, body = "Console", "<p>Locker 12</p>"
        else:
            title, body = "Home", ('<style>@media (max-width: 767px) { a { display: none; } }</style>'
                                   '<p><a href="/console">Console</a></p>')
        data = PAGE.format(title=title, body=body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class FailedWalkTest(verify.VerifyCase):
    def setUp(self):
        super().setUp()
        app = ThreadingHTTPServer(("127.0.0.1", 0), HiddenOnPhones)
        threading.Thread(target=app.serve_forever, daemon=True).start()
        self.addCleanup(app.server_close)
        self.addCleanup(app.shutdown)
        self.base = f"http://127.0.0.1:{app.server_address[1]}"

    def test_a_walk_whose_capture_fails_at_a_later_step_records_none_of_its_captures(self):
        from devkit.visual import walk
        vmap.add_node(P, "home", "Home", route="/", by="sati", why="the start")
        vmap.add_node(P, "console", "Console", route="/console", by="sati", why="declared")
        vmap.add_edge(P, "home", "console", trigger='link "Console"', by="sati", why="declared")
        vmap.add_journey(P, "J:open-console", actor="clerk", task="open the console", path=["home", "console"],
                         do=["click text=Console"], budget=1, by="sati", why="the task")
        audit = store.start(P, "journey", "Can a clerk open the console?", viewports=["1440x900", "390x844"])
        rc, out, err = self.dev("journey", "walk", "J:open-console", "--base", self.base, "--no-check")
        self.assertEqual(rc, 1, out)
        self.assertIn("found nothing in 10 s. Nothing was recorded", err)
        self.assertEqual((store.captures_of(P, audit["id"]), walk.load(P, audit["id"])), ([], []))


class FailedWalkAgainTest(verify.VerifyCase):
    def test_a_walk_again_whose_capture_fails_at_a_later_step_adds_none_of_its_captures_to_the_audit(self):
        # verify walks a journey finding's journey again; on the second walk the list's link is hidden on a phone
        site = self.page.parent
        link = '<p><a href="list.html">List</a></p>'
        (site / "list.html").write_text(PAGE.format(title="List", body="<p>Locker 12</p>"))
        (site / "index.html").write_text(PAGE.format(title="Home", body=link))
        vmap.add_node(P, "home", "Home", route="/index.html", by="sati", why="the start")
        vmap.add_node(P, "list", "List", route="/list.html", by="sati", why="declared")
        vmap.add_edge(P, "home", "list", trigger='link "List"', by="sati", why="declared")
        vmap.add_journey(P, "J:open-list", actor="clerk", task="open the list", path=["home", "list"],
                         do=["click text=List"], by="sati", why="the task")
        audit = store.start(P, "journey", "Can a clerk open the list?", viewports=["1440x900", "390x844"])
        rc, out, err = self.dev("journey", "walk", "J:open-list", "--base", self.url.rsplit("/", 1)[0], "--no-check")
        self.assertEqual(rc, 0, err)
        walked = store.captures_of(P, audit["id"])
        f = self.fixed(store.add_finding(P, journey="J:open-list#2", evidence_captures=[walked[0]["id"]], pass_="S1",
                                         rules=["map:journey-steps"], severity="P2", title="The list is far",
                                         impact="A clerk loses time.", evidence="2 steps", fix="Link it."))
        (site / "index.html").write_text(PAGE.format(title="Home", body='<style>@media (max-width: 767px) '
                                                                        '{ a { display: none; } }</style>' + link))
        [out] = store.verify(P, f["id"])
        self.assertEqual((out["result"], out["status"]), ("error", "fixed"), out["message"])
        self.assertIn("found nothing in 10 s", out["message"])
        self.assertEqual([c["id"] for c in store.captures_of(P, audit["id"])], [c["id"] for c in walked])


# the route the invoice list moves to, and the selector the description writes for its Export button
BILLING = "billing.html"
EXPORT = '[data-testid="export"]'


class MovedScreenCase(verify.VerifyCase):
    def judged(self, capture):
        return store.add_finding(P, capture["id"], element=self.element_of(capture, EXPORT)["id"],
                                 pass_="hierarchy", rules=["nielsen:8"], severity="P2",
                                 title="Export reads before the title", impact="The task is lost.",
                                 evidence="Export pulls the eye first.", fix="A quieter Export.")

    def moved(self, finding):
        # the fix ships with the list at another route: the finding's own address answers 404 Not Found
        self.fixed(finding)
        (self.page.parent / BILLING).write_text(verify.FIXED)
        self.page.unlink(missing_ok=True)
        return store.capture(P, self.url.replace("invoices.html", BILLING))[0]


class RouteGoneTest(MovedScreenCase):
    def test_a_recipe_whose_address_answers_404_is_not_verified_and_a_reviewer_accepts_on_the_new_route(self):
        before = self.shot()
        for f in (self.from_signal(before, "overlap"), self.judged(before)):
            with self.subTest(source=f["source"]):
                new = self.moved(f)
                [out] = store.verify(P, f["id"])
                self.assertEqual((out["result"], out["status"]), ("error", "fixed"))
                self.assertIn("/invoices.html answered 404", out["message"])
                self.assertIn(f"dev visual finding move {f['id']} --to VC-", out["message"])
                rc, said, err = self.dev("verify", f["id"], "--accept", "--on", new["id"], "--route", f"/{BILLING}",
                                         "--why", "the list moved to billing")
                self.assertEqual((rc, self.record(f["id"])["status"]), (0, "verified"), err)


class FindingMoveTest(MovedScreenCase):
    def test_a_check_finding_moved_to_a_capture_of_its_new_route_is_verified_there_by_its_check(self):
        before = self.shot()
        f = self.from_signal(before, "overlap")
        new = self.moved(f)
        rc, out, err = self.dev("finding", "move", f["id"], "--to", new["id"], "--why", "the list moved to billing")
        self.assertEqual(rc, 0, err)
        doc = self.record(f["id"])
        self.assertEqual((doc["capture"], doc["anchor"]["selector"], doc["status"]), (new["id"], EXPORT, "fixed"))
        self.assertEqual(doc["evidence_captures"], [new["id"], before["id"]])
        last = doc["history"][-1]
        self.assertEqual((last["by"], last["why"], last["capture"]), ("devuser", "the list moved to billing", new["id"]))
        self.assertIn(f"from {before['id']} (/invoices.html) to {new['id']} (/{BILLING})", last["change"])
        [out] = store.verify(P, f["id"])
        self.assertEqual((out["result"], self.record(f["id"])["status"]), ("pass", "verified"), out["message"])

    def test_a_judgment_finding_moved_to_its_new_screen_waits_there_for_a_reviewer_who_accepts_it(self):
        before = self.shot()
        f = self.judged(before)
        new = self.moved(f)
        store.move_finding(P, f["id"], new["id"], "the list moved to billing")
        [out] = store.verify(P, f["id"])
        self.assertEqual((out["result"], out["status"]), ("none", "fixed"), out["message"])
        store.verify(P, f["id"], accept=True, why="Export is quieter on billing")
        self.assertEqual(self.record(f["id"])["status"], "verified")

    def test_a_verified_finding_that_moves_is_fixed_again_without_the_verification_of_its_old_recipe(self):
        before = self.shot()
        f = self.from_signal(before, "overlap")
        self.fixed(f)
        self.page.write_text(verify.FIXED)
        [out] = store.verify(P, f["id"])
        self.assertEqual(out["result"], "pass")
        proof = self.record(f["id"])["verification"]["capture"]
        new = store.capture(P, self.url)[0]
        store.move_finding(P, f["id"], new["id"], "the list has a new recipe")
        doc = self.record(f["id"])
        self.assertEqual((doc["status"], doc["verification"], doc["history"][-1]["verification"]),
                         ("fixed", None, proof))

    def test_a_finding_is_moved_only_to_a_capture_of_its_audit_with_a_recipe_where_its_element_is_found(self):
        before = self.shot()
        f = self.from_signal(before, "overlap")
        new = self.moved(f)
        experiment = store.capture(P, self.url.replace("invoices.html", BILLING), css="h1 { color: red; }")[0]
        picture = self.tmp / "shot.png"
        picture.write_bytes(base.png(40, 30))
        image = store.capture(P, str(picture))[0]
        (self.page.parent / "about.html").write_text(PAGE.format(title="About", body="<p>Nothing to see</p>"))
        about = store.capture(P, self.url.replace("invoices.html", "about.html"))[0]
        elsewhere = store.capture(P, self.url.replace("invoices.html", BILLING),
                                  audit=store.start(P, "screen", "Another question")["id"])[0]
        for to, says in ((before["id"], f"is on {before['id']} already"), (experiment["id"], "experiment"),
                         (image["id"], "external picture"), (about["id"], "--element E<n>"),
                         (elsewhere["id"], f"--audit {f['audit']}")):
            with self.subTest(says=says):
                rc, out, err = self.dev("finding", "move", f["id"], "--to", to, "--why", "moved")
                self.assertEqual((rc, self.record(f["id"])["capture"]), (1, before["id"]))
                self.assertIn(says, err)
        heading = next(e for e in self.description(about)["elements"] if e["role"] == "heading")
        rc, out, err = self.dev("finding", "move", f["id"], "--to", about["id"], "--element", heading["id"], "--why",
                                "the heading took its place")
        self.assertEqual((rc, self.record(f["id"])["anchor"]["element"]), (0, heading["id"]), err)
        store.close_finding(P, f["id"], "not-a-problem", "the design changed")
        with self.assertRaises(store.VisualError) as e:
            store.move_finding(P, f["id"], new["id"], "moved")
        self.assertIn("not-a-problem", str(e.exception))


if __name__ == "__main__":
    unittest.main()
