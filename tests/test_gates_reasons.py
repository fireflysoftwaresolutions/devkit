# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# What the tech lead and a member hear when the crew gates do not count a report, and which verdicts still count:
# the reason is the real one (a missing proof, a Check that is not ✓, gates that did not judge), a request for changes
# counts under a report whose Check is ✗, and the tech lead's waiver reaches the gate however it was written down.
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_gates_reasons -v
import json
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
sys.path.insert(0, str(ROOT / "tests"))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)
from devkit import canary, gates  # noqa: E402
from devkit import progress as pg  # noqa: E402
from test_approvals_token import StopCase  # noqa: E402
from test_crew_gates import GOOD_TEST, LINK, GateCase  # noqa: E402

ASKS = ("**[Firefly> DevKit · Code reviewer (Seraph)]** api · `main` · review\n- **Done:** read the diff\n"
        "- **Check:** ✗ the locker code is reused\n- **Next:** the Backend engineer fixes it")


class ReviewerCase(StopCase):
    def notices(self):
        return [m["text"] for m in self.run_().get("messages") or [] if m.get("to") == "main"
                and m.get("from") == "devkit"]

    def last_why(self, step):
        return [h for h in self.run_()["history"] if h["step"] == step][-1]["why"]


class NegativeReportTests(ReviewerCase):
    # a report whose Check is ✗ is a judged stop: what it asks for counts, what it approves needs a ✓-grade proof
    def test_a_request_for_changes_counts_under_a_report_with_a_cross(self):
        pg.step("verdict", check="✗ the locker code is reused", from_agent="a_seraph", approves="api", now=self.at(21))
        self.assertEqual(self.stop(self.passing(), last_assistant_message=ASKS), "")
        given = [a for a in self.run_()["approvals"] if a["via"] == "step"]
        self.assertEqual([(a["by"], a["steps"], a["verdict"]) for a in given], [("seraph", ["api"], "changes")])
        self.assertEqual([t for t in self.notices() if "for nothing" in t], [])

    def test_a_check_mark_on_one_step_counts_when_the_report_asks_for_changes_elsewhere(self):
        pg.step("verdict", check="✓ read the diff", from_agent="a_seraph", approves="api", now=self.at(21))
        self.stop(self.passing(), last_assistant_message=ASKS)
        given = [a for a in self.run_()["approvals"] if a["via"] == "step"]
        self.assertEqual([(a["steps"], a["verdict"]) for a in given], [(["api"], "approved")])

    def test_a_check_mark_under_a_cross_does_not_count_without_a_successful_proof(self):
        pg.step("verdict", check="✓ read the diff", from_agent="a_seraph", approves="api", now=self.at(21))
        tr = self.transcript('dev progress step "review done" --step review --check "✓ read the diff" | tail -3')
        self.assertEqual(self.stop(tr, last_assistant_message=ASKS), "")  # it ran, which a ✗ report needs, no more
        self.assertEqual([a for a in self.run_().get("approvals") or [] if a["verdict"] == "approved"], [])
        self.assertIn("dev progress step", self.last_why("api"))
        self.assertIn("✗ the locker code is reused", self.last_why("api"))

    def test_a_later_review_with_a_cross_takes_back_its_members_earlier_approval(self):
        run = self.run_()
        run["approvals"] = [{"ts": self.at(13), "by": "seraph", "steps": ["api"], "verdict": "approved", "via": "step"}]
        run["agents"]["a_seraph"]["updates"][0].update(check="✗ the locker code is reused")
        pg._save(run)
        self.assertEqual(pg.approvals_owed(self.run_()), [])
        self.stop(self.passing(), last_assistant_message=ASKS)
        self.assertEqual(pg.approvals_owed(self.run_()), [("seraph", ["api"])])

    def test_a_step_sent_back_by_name_is_not_approved_by_the_reviews_own_check_mark(self):
        pg.step("api sent back", check="✗ the locker code is reused", from_agent="a_seraph", approves="api",
                now=self.at(21))
        self.stop(self.passing())  # the report, and the review's own record, are ✓
        self.assertEqual(self.plan()["review"]["state"], "done")
        self.assertEqual(pg.approvals_owed(self.run_()), [("seraph", ["api"])])

    def test_a_cross_recorded_on_the_review_wins_over_a_reports_check_mark(self):
        pg.step("the fix is still to come", which="review", check="⚠ on hold until the fix lands",
                from_agent="a_seraph", now=self.at(22))
        self.stop(self.passing())  # the report's own Check is ✓
        self.assertEqual(self.plan()["review"]["state"], "unverified")
        self.assertIn("on hold until the fix lands", self.last_why("review"))
        self.assertEqual([a for a in self.run_().get("approvals") or [] if a["verdict"] == "approved"], [])


class NamedReasonTests(ReviewerCase):
    def test_a_stop_the_gates_never_judged_says_so(self):
        with mock.patch.object(canary, "check_subagent", side_effect=RuntimeError("the canary broke")):
            self.stop(self.passing())
        told = [t for t in self.notices() if "for nothing" in t]
        self.assertEqual(len(told), 1, told)
        self.assertIn("did not judge", told[0])
        self.assertIn("did not judge", self.last_why("review"))

    def test_the_step_names_the_proof_its_review_missed(self):
        self.stop()
        self.stop(stop_hook_active=True)
        self.assertIn("proofs: dev progress step", self.last_why("review"))

    def test_a_let_through_stop_with_no_verdict_claims_none(self):
        run = self.run_()
        pg._tell_uncounted(run, {"persona": "Tank"}, time.time(), "proofs: dev test")
        self.assertNotIn("counts for nothing", run["messages"][-1]["text"])
        self.assertIn("proofs: dev test", run["messages"][-1]["text"])


class WaiverReachesTheGateTests(GateCase):
    # The Release engineer's brief forbids the full local CI run, in the words a brief is really written in.
    WHY = "the tech lead runs it on the integrated tree"

    def setUp(self):
        super().setUp()
        (self.repo / ".gitlab-ci.yml").write_text("test:\n  script: make test\n")  # without CI nothing is owed
        self.tx.skill("communicating").bash('dev progress step "release branch ready" --check "dev test: 40 passed"')

    def stop(self, session="", lane="a1"):
        data = {"agent_id": lane, "agent_transcript_path": self.tx.save(), "cwd": str(self.repo), "session_id": session}
        return gates.check("Link", data, {}, "owner/repo", roster={"members": [LINK]},
                           lead_name="Release engineer (Link)")

    def test_a_bold_or_numbered_waiver_line_counts(self):
        for line in (f"- **Waived proof:** `dev ci --run` — {self.WHY}", f"**Waived proof: dev ci --run** — {self.WHY}",
                     f"3. Waived proof: `dev ci --run` — {self.WHY}"):
            with self.subTest(line=line):
                self.tx.brief(f"## Task\n\nShip it.\n\n{line}\n")
                self.assertIsNone(self.stop())

    def test_a_waiver_the_tech_lead_sent_the_lane_counts_and_a_members_own_does_not(self):
        from test_progress import TempState, launch
        line = f"Waived proof: dev ci --run — {self.WHY}"
        with TempState():
            pg.start("Ship", plan="pack=10m")
            pg.assign("pack", "Link", activity="release")
            launch("a_link", "devkit:link", "Release engineer (Link): pack")
            m = pg.crew_ask("May I skip dev ci --run?", from_agent="a_link")
            pg.crew_ask(line, from_agent="a_link")  # the member writes it itself
            self.assertEqual(self.stop("s1", "a_link")["decision"], "block")
            pg.crew_answer(m["id"], f"Yes.\n{line}")
            self.assertIsNone(self.stop("s1", "a_link"))
            self.assertEqual(self.stop("s1", "a_tank")["decision"], "block")  # it was sent to one lane only


class WideBranchProofTests(GateCase):
    # On a branch that reaches a large part of the suite, plain `dev test` does not start and names what to run.
    REFUSED = ("⚠ not started: this branch differs from origin/main in 140 file(s), which reach 80 test file(s)\n"
               "  → the tests of the files you touched: dev test run <test files>")

    def member(self):
        self.write("lockers.py", "SIZE = 3\n")
        self.tx.skill("superpowers:test-driven-development").skill("testing").skill("communicating")
        return self

    def judged(self):
        self.tx.skill("test-driven-development").bash('dev progress step "built it" --check "✓ 12 tests pass"')
        from test_crew_gates import KID
        return gates.crew_gates(KID, self.tx.save(), str(self.repo), successful=True)

    def test_a_run_of_named_test_files_still_proves_after_a_plain_run_that_never_started(self):
        self.member().tx.bash("dev test run tests/test_lockers.py", "✓ 12 passed")
        self.tx.bash("dev test", self.REFUSED, is_error=True)
        self.assertEqual(self.judged(), [])

    def test_a_plain_run_that_never_started_is_answered_with_the_run_that_counts(self):
        self.member().tx.bash("dev test", self.REFUSED, is_error=True)
        found = self.judged()
        self.assertEqual([f["item"] for f in found], ["dev test"])
        self.assertIn("did not start", found[0]["evidence"])
        self.assertIn("dev test run <test files>", found[0]["fix"])

    # A later devkit runs the tests of the uncommitted changes on such a branch, says "partial:" and exits 0
    PARTIAL = ("✓ 3 test(s) passed\n⚠ partial: this branch reaches 80 test file(s), too many to start here, so only "
               "those of your uncommitted changes ran\n")

    def test_a_partial_pass_alone_does_not_prove_the_change(self):
        self.member()
        for command, output in (("dev test", self.PARTIAL),
                                ("dev test --json", json.dumps({"partial": {"ran": ["tests/test_a.py"]}, "steps": [
                                    {"runs": [{"passed": 3, "failed": 0}]}]}))):
            with self.subTest(command=command):
                self.tx.bash(command, output)
                found = self.judged()
                self.assertEqual([f["item"] for f in found], ["dev test"])
                self.assertIn("partial", found[0]["evidence"])

    def test_a_run_of_the_changed_test_files_proves_beside_a_partial_pass(self):
        self.member().write("tests/test_calc.py", GOOD_TEST)
        self.tx.bash("dev test run tests/test_calc.py", "✓ 2 test(s) passed")
        self.tx.bash("dev test", self.PARTIAL)
        self.assertEqual(self.judged(), [])

    def test_a_run_of_other_test_files_names_the_changed_one_it_leaves_out(self):
        self.member().write("tests/test_calc.py", GOOD_TEST)
        self.tx.bash("dev test run tests/test_other.py", "✓ 2 test(s) passed")
        found = self.judged()
        self.assertEqual([f["item"] for f in found], ["dev test"])
        self.assertIn("dev test run tests/test_calc.py", found[0]["fix"])

    def test_a_failing_run_is_never_hidden_by_a_later_one_that_did_not_start(self):
        self.member().tx.bash("dev test run tests/test_lockers.py", "✗ 1 failed", is_error=True)
        self.tx.bash("dev test", self.REFUSED, is_error=True)
        self.assertEqual([f["item"] for f in self.judged()], ["dev test"])


if __name__ == "__main__":
    unittest.main()
