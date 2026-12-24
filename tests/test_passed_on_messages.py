# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# A message for a member whose lane ended before reading it: the lane that takes its step next hears it from devkit, a
# resumed lane gets it as it is, and the sender is told. Also the reason a decision carries, and how often the tech
# lead hears that a reading lane may have written files.
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_passed_on_messages -v
import contextlib
import io
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
sys.path.insert(0, str(ROOT / "tests"))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)
from devkit import cli, messaging  # noqa: E402
from devkit import progress as pg  # noqa: E402
from test_coord_scenarios import Scenario  # noqa: E402
from test_progress import launch  # noqa: E402


class LateMessageTests(Scenario):
    def setUp(self):
        super().setUp()
        pg.start("Invoices", plan=["export=20m", "import=20m"], now=self.m(0))
        pg.assign("export", "Tank", why="test", now=self.m(0))
        launch("a_old", "devkit:tank", "Tank: export", at=self.m(1))

    def end_early(self, at=5):
        self.end("a_old", "export", self.m(at), check="⚠ half done")

    def mail(self, to):
        return pg.messages_context("claude", "s1", to)

    def test_the_lane_that_takes_the_step_next_hears_the_answer(self):
        q = pg.crew_ask("Do voided invoices count?", from_agent="a_old", now=self.m(3))
        self.end_early()
        a = pg.crew_answer(q["id"], "No, only issued ones", now=self.m(6))
        self.assertIn("ended before the answer", self.mail("main"))
        launch("a_new", "devkit:tank", "Tank: export", at=self.m(7))
        self.assertIn(f"sent {a['id']} to the lane on “export” before you: No, only issued ones",
                      self.mail("a_new"))

    def test_a_message_sent_just_before_the_end_is_not_lost(self):
        m = pg.crew_ask("Leave out the tax column. " * 20, to="a_old", now=self.m(4))
        self.end_early()
        self.assertIn(m["id"], self.mail("main"))
        launch("a_new", "devkit:tank", "Tank: export", at=self.m(7))
        self.assertIn(f"dev crew read {m['id']}", self.mail("a_new"))
        self.assertIn("Leave out the tax column", pg.crew_read(m["id"], from_agent="a_new")["text"])

    def test_a_lane_on_another_step_neither_hears_nor_reads_it(self):
        m = pg.crew_ask("Leave out the tax column", to="a_old", now=self.m(4))
        self.end_early()
        pg.assign("import", "Tank", why="test", now=self.m(6))
        launch("a_side", "devkit:tank", "Tank: import", at=self.m(7))
        self.assertNotIn("tax column", self.mail("a_side"))
        with self.assertRaises(messaging.MessageError):
            pg.crew_read(m["id"], from_agent="a_side")

    def test_a_resumed_lane_gets_the_message_itself(self):
        self.end_early()
        pg.crew_ask("Leave out the tax column", to="a_old", now=self.m(6))
        self.assertIn("ended before your message", self.mail("main"))
        self.resume("a_old", self.m(8))
        self.assertIn("Leave out the tax column", self.mail("a_old"))


class DecisionReasonTests(Scenario):
    def cli(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            return cli.main(["crew", "ask", *args]), out.getvalue()

    def test_the_developer_sees_why_a_decision_is_asked(self):
        pg.start("Invoices", plan=["export=20m"], now=self.m(0), mode="guided")
        d = pg.crew_decision("Which export format?", options="A: CSV | B: PDF", recommend="A",
                             why="the accountants import CSV", now=self.m(1))
        asked = pg.ask_calls(self.run_(), [d["id"]])["calls"][0]["questions"][0]["question"]
        self.assertIn("Why: the accountants import CSV", asked)

    def test_a_reason_on_a_plain_question_is_refused_with_where_it_goes(self):
        pg.start("Invoices", plan=["export=20m"], now=self.m(0))
        rc, out = self.cli("Which export format?", "--why", "the accountants import CSV")
        self.assertEqual(rc, 2)
        self.assertIn("--why goes with --decision", out)


class PossibleWriteNoticeTests(Scenario):
    def test_the_tech_lead_hears_of_possible_writes_of_one_lane_once_in_a_while(self):
        self.t0 = time.time() - 20 * 60  # the last call opens now: an expired one's audit reads the ledger at that time
        pg.start("Invoices", plan=["export=20m"], now=self.m(0))
        launch("a_ser", "devkit:seraph", "Seraph: read the export", at=self.m(1))
        launch("a_tank", "devkit:tank", "Tank: export", at=self.m(1))
        for minute, name in ((2.1, "a.csv"), (3, "b.csv"), (4, "c.csv"), (20, "d.csv")):
            for aid in ("a_tank", "a_ser"):  # both lanes' commands name the file
                pg.call_opened("claude", {"session_id": "s1", "tool_use_id": f"{aid}{name}", "agent_id": aid,
                                          "tool_name": "Bash", "tool_input": {"command": f"cp seed.csv {name}"},
                                          "cwd": "/"}, now=self.m(minute))
            pg.scope_written("claude", "s1", "a_ser", [name], now=self.m(minute))
        told = [m["text"] for m in self.run_()["messages"] if "during a shell call" in m["text"]]
        self.assertEqual(["a.csv" in t or "d.csv" in t for t in told], [True, True])
        self.assertEqual(self.run_()["agents"]["a_ser"]["scope_writes"]["paths"], ["a.csv", "b.csv", "c.csv", "d.csv"])


if __name__ == "__main__":
    unittest.main()
