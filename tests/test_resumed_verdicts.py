# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# A reviewer resumed under the same agent id (SendMessage) records its verdict: after its lane ended, was stopped or
# lost, after its review was assigned again, and after a compaction gave the session a new id. When another lane runs
# the review meanwhile, the refusal names the one command that records the verdict from the resumed lane.
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_resumed_verdicts -v
import json
import os
import re
import shlex
import sys
import unittest
from pathlib import Path

for _d in ("lib", "tests"):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / _d))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)
from devkit import approvals, cli, gates, state  # noqa: E402
from devkit import progress as pg  # noqa: E402
from test_coord_scenarios import Scenario  # noqa: E402
from test_progress import launch  # noqa: E402

REPORT = ("**[Firefly> DevKit · Code reviewer (Seraph)]** api · `main` · review\n- **Done:** read the api\n"
          "- **Check:** ✓ read it\n- **Next:** merge")


class ResumedVerdictTests(Scenario):
    def begin(self, how):
        # the api is built, and Seraph's lane a1 reviewed it and is gone: `how` it ended
        self.sid = "s1"
        pg.start("Lockers", plan=["api=9m", "review=9m after api", "labels=9m", "extra=9m after labels"], now=self.m(0))
        pg.assign("api", "Tank", why="t", now=self.m(0))
        launch("a_tank", "devkit:tank", "Tank: api", at=self.m(1))
        pg.step("api built", which="api", check="✓ 9 tests", from_agent="a_tank", now=self.m(2))
        self.end("a_tank", "api", self.m(3))
        pg.assign("review", "Seraph", activity="review", why="t", now=self.m(3))
        launch("a1", "devkit:seraph", "Seraph: review", at=self.m(4))
        if how == "ended":
            self.end("a1", "review", self.m(6), member="seraph", check="⚠ half")
            pg.reopen("review", "read the rest", now=self.m(7))
        elif how == "stopped":
            pg.lane_stopped("a1", "TaskStop", agent="claude", sid="s1", now=self.m(6))
        else:  # its process died without a stop
            run = self.run_()
            moves = approvals.stop_moves(run, "a1", "silent", at=self.m(6), now=self.m(6))
            approvals.apply(run, [dict(mv, to="lost") if mv.get("kind") == "lane" else mv for mv in moves], self.m(6))
            pg._save(run)

    def compact(self):
        # the session goes on under a new id in the same process, and its run with it
        now = self.m(8)
        (pg.SESSIONS / "claude-s2.json").write_text(json.dumps(
            {"agent": "claude", "session": "s2", "project": "acme/api", "pid": 67065, "started": now}))
        f = pg.session_path("claude", "s1")
        state.replace(f, dict(state.read(f), pid_superseded=67065, superseded_by="s2", started=self.m(0)))
        self.assertTrue(pg.adopt_process_run("claude", "s2", 67065))
        os.environ["DEVKIT_SESSION"], self.sid = "claude:s2", "s2"

    def resume_a1(self):
        pg.bind("claude", {"session_id": self.sid, "agent_id": "a1", "agent_type": "devkit:seraph"}, now=self.m(9))

    def report_a1(self):
        # its report, which the crew gates pass -> (the review's state, whose approval is still owed)
        f = pg.session_path("claude", self.sid)
        sess = state.read(f)
        sess.setdefault(gates.PASSED, {})["a1"] = self.m(12)
        state.replace(f, sess)
        pg.on_subagent("claude", {"session_id": self.sid, "agent_id": "a1", "agent_type": "devkit:seraph",
                                  "last_assistant_message": REPORT}, False, now=self.m(12))
        run = pg.load_run("claude", self.sid)
        return next(s["state"] for s in run["plan"] if s["name"] == "review"), pg.approvals_owed(run)

    def each(self, check):
        for how in ("ended", "stopped", "lost"):
            for compacted in (False, True):
                with self.subTest(how=how, compacted=compacted):
                    self.doCleanups()
                    self.setUp()
                    self.begin(how)
                    check(compacted)

    def closes_its_review(self):
        self.resume_a1()
        pg.step("review done", which="review", check="✓ read it", from_agent="a1", now=self.m(11))
        self.assertEqual(self.report_a1(), ("done", []))

    def test_a_resumed_reviewer_closes_a_review_assigned_again(self):
        for to in ("Seraph", "Seraph: review"):
            def check(compacted, to=to):
                pg.assign("review", to, why="t", now=self.m(7))
                if compacted:
                    self.compact()
                self.closes_its_review()
            self.each(check)

    def test_a_later_step_that_cannot_start_yet_never_keeps_the_resumed_reviewer_out(self):
        def check(compacted):
            pg.assign("extra", "Seraph: review", why="t", now=self.m(7))  # it waits for the labels
            if compacted:
                self.compact()
            self.closes_its_review()
        self.each(check)

    def test_when_another_lane_runs_the_review_the_refusal_names_the_command_that_records_the_verdict(self):
        def check(compacted):
            launch("a2", "devkit:seraph", "Seraph: review", at=self.m(7))
            if compacted:
                self.compact()
            self.resume_a1()
            with self.assertRaises(pg.StepError) as refused:
                pg.step("review done", which="review", check="✓ read it", from_agent="a1", now=self.m(10))
            named = re.findall(r"dev progress step [^()]*--approves \"[^\"]*\"", str(refused.exception))
            self.assertEqual(len(named), 1, str(refused.exception))
            a = cli.build_parser().parse_args(shlex.split(named[0])[1:])
            self.assertEqual((a.step, a.approves), (None, "api"))
            pg.step("verdict on the api", check="✓ read it", approves=a.approves, from_agent="a1", now=self.m(11))
            self.assertEqual(self.report_a1(), ("running", []))  # approved, and the other lane keeps its step
        self.each(check)

    def test_the_author_of_the_work_is_never_told_to_approve_it(self):
        self.begin("stopped")
        launch("a2", "devkit:seraph", "Seraph: review", at=self.m(7))
        self.resume("a_tank", self.m(9))
        with self.assertRaises(pg.StepError) as refused:
            pg.step("review done", which="review", check="✓ read it", from_agent="a_tank", now=self.m(10))
        self.assertNotIn("--approves", str(refused.exception))


if __name__ == "__main__":
    unittest.main()
