# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# A step's scope changed in place, when a second step of one member on the same files is news, whose work a file is
# once its lane went on, and the short update of a long plan. Through the progress API.
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_scope_changes -v
import sys
import unittest
from pathlib import Path

for _d in ("lib", "tests"):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / _d))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)
from devkit import progress as pg  # noqa: E402
from test_coord_scenarios import Scenario  # noqa: E402
from test_progress import launch  # noqa: E402


class ScopeCase(Scenario):
    def step_(self, name):
        return next(s for s in self.run_()["plan"] if s["name"] == name)

    def give(self, step, scope, at=0, to="Tank"):
        pg.assign(step, to, scope=scope, why="test", now=self.m(at))

    def told(self):
        return " ".join(m["text"] for m in self.run_().get("messages") or [] if m["to"] == "main")


class ChangeInPlaceTests(ScopeCase):
    def setUp(self):
        super().setUp()
        pg.start("Lockers", plan=["doors=20m", "codes=20m"], now=self.m(0))
        self.give("doors", "lib/doors/**,docs/doors.md")

    def test_a_signed_scope_adds_and_removes_and_keeps_the_rest(self):
        self.give("doors", "+tests/test_doors.py,-docs/doors.md", at=1)
        self.assertEqual(self.step_("doors")["scope"], ["lib/doors/**", "tests/test_doors.py"])

    def test_an_added_file_another_working_member_holds_is_still_refused(self):
        self.give("codes", "lib/codes/**", to="Neo")
        launch("a_neo", "devkit:neo", "Neo: codes", at=self.m(1))
        with self.assertRaisesRegex(pg.StepError, "overlaps the files"):
            self.give("doors", "+lib/codes/hash.py", at=2)
        self.assertEqual(self.step_("doors")["scope"], ["lib/doors/**", "docs/doors.md"])

    def test_a_change_that_cannot_be_meant_changes_nothing(self):
        for scope in ("+a.py,b.py", "-lib/other/**", "-lib/doors/**,-docs/doors.md", "+../secrets/**"):
            with self.subTest(scope=scope), self.assertRaises(pg.StepError):
                self.give("doors", scope, at=1)
        self.assertEqual(self.step_("doors")["scope"], ["lib/doors/**", "docs/doors.md"])


class FollowUpTests(ScopeCase):
    # the Backend engineer closed doors; codes is the follow-up on the same files
    def setUp(self):
        super().setUp()
        pg.start("Lockers", plan=["doors=20m", "codes=20m after doors", "review=10m after doors"], now=self.m(0))
        self.give("doors", "lib/doors/**")
        launch("a_tank", "devkit:tank", "Tank: doors", at=self.m(1))
        pg.step("doors built", which="doors", check="✓ 9 tests pass", from_agent="a_tank", now=self.m(5))

    def edit(self, path, at):
        pg.note_edit("claude", {"session_id": "s1", "agent_id": "a_tank", "tool_name": "Edit", "tool_use_id": f"e{at}",
                                "cwd": "/", "tool_input": {"file_path": path}}, now=self.m(at))

    def test_a_follow_up_on_the_files_of_a_finished_step_is_no_news(self):
        self.give("codes", "lib/doors/**", at=6)
        self.assertNotIn("overlaps the scope", self.told())

    def test_the_overlap_is_told_while_a_review_of_the_finished_step_is_at_work(self):
        pg.assign("review", "Seraph", activity="review", now=self.m(6))
        launch("a_ser", "devkit:seraph", "Seraph: review", at=self.m(6))
        self.give("codes", "lib/doors/**", at=7)
        self.assertIn("the scope of “codes” overlaps the scope of “doors”", self.told())

    def test_work_on_the_next_step_leaves_the_closed_one_closed(self):
        pg.assign("codes", "Tank: doors", why="test", now=self.m(6))
        self.assertEqual(self.held("codes"), ("a_tank", "running"))
        self.edit("lib/doors/lock.py", 8)
        self.end("a_tank", "codes", self.m(9))
        self.assertEqual(self.held("doors")[1], "done")

    def test_rework_with_no_other_step_still_reopens_the_question(self):
        self.edit("lib/doors/lock.py", 8)
        self.end("a_tank", "doors", self.m(9))
        self.assertEqual(self.held("doors")[1], "unverified")


class LongPlanUpdateTests(ScopeCase):
    def test_the_update_of_a_long_plan_shows_what_runs_and_counts_the_rest(self):
        pg.start("Lockers", plan=[f"part-{i}=5m" for i in range(60)], now=self.m(0))
        run = pg.step("part-0 built", which="part-0", check="✓ 9 tests pass", now=self.m(2))
        text = pg.render_update(run, branch="b", now=self.m(2))
        self.assertIn("part-0", text)
        self.assertIn("part-1", text)  # it runs now
        self.assertNotIn("part-40", text)
        self.assertIn("58 more steps are not shown", text)
        self.assertIn("- **Progress:** 1 of 60 steps", text)
        self.assertIn("part-40", pg.render_update(self.run_(), branch="b", now=self.m(2)))  # --verbose: all of it


if __name__ == "__main__":
    unittest.main()
