# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# A member closes its step with `dev progress step --step <name> --check "✓ …"`, the tech lead commits the work, and
# the member records the same step once more (the commit's id in its evidence, or a corrected Check) before its report
# lands. That record restates the close of a step that was already done: it is evidence, not work on the step, so the
# member's stop leaves the step closed and the tech lead does not close it twice. Work after the close still counts:
# an edit of a file of the step's scope, or a note that names it (tests/test_review_rework.py).
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_progress_late_report -v
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402

_hermetic.activate()
from devkit import progress as pg  # noqa: E402
from test_progress import gates_passed, launch  # noqa: E402
from test_review_rework import TANK, Base, report  # noqa: E402


class LateRecordOfAClosedStepTests(Base):
    # the Backend engineer's x (scope src/**) is closed at m10, by the member itself or by the tech lead
    def closed(self, by):
        pg.start("Fix", plan=["x=30m [backend]", "wrap=5m"], now=self.m(0))
        pg.assign("x", "Tank", activity="backend", scope="src/**", now=self.m(0))
        launch("a_tank", "devkit:tank", f"{TANK}: x", at=self.m(1))
        if by == "member":
            pg.step("x built", which="x", check="✓ 3 of 3 tests", from_agent="a_tank", now=self.m(10))
        else:
            pg.step("x built", which="x", check="⚠ 2 of 3 tests", from_agent="a_tank", now=self.m(8))
            pg.step("x", which="x", check="✓ ran the 3 tests myself", now=self.m(10), force=True)
        self.assertEqual(self.st("x")["state"], "done")

    def late_record_and_report(self):
        # after the tech lead's commit, the member records x again at m14 and reports at m16
        pg.step("x built and committed", which="x", check="✓ 3 of 3 tests; committed as 3f9c2a1",
                from_agent="a_tank", now=self.m(14))
        gates_passed("a_tank", at=self.m(15))
        self.stop("a_tank", "devkit:tank", report(TANK, "x", "✓ 3 of 3 tests; committed as 3f9c2a1"), self.m(16))

    def assert_still_closed(self):
        x = self.st("x")
        self.assertEqual((x["state"], x["finished"]), ("done", self.m(10)))
        self.assertEqual(self.told("unverified again"), [])

    def test_a_late_record_and_report_of_a_step_the_member_closed_leave_it_closed(self):
        # the six cases of the report: the second record read as the member's work after its own close, so its stop
        # made the step unverified and the tech lead closed it again
        self.closed("member")
        self.late_record_and_report()
        self.assert_still_closed()

    def test_a_late_record_and_report_of_a_step_the_tech_lead_closed_leave_it_closed(self):
        self.closed("the tech lead")
        self.late_record_and_report()
        self.assert_still_closed()


if __name__ == "__main__":
    unittest.main()
