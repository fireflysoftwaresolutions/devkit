# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""The crew gates read a red run and planted faults from a member's own transcript.
Run: python3 -m unittest tests.test_flow_proofs"""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)
from devkit import crew, gates  # noqa: E402
import test_crew_gates as base  # noqa: E402

RED = ("dev test red tests/test_calc.py", "1 test(s) red for the right reason, recorded. Write the code now")
PLANTED = ("dev test mutants calc.py", "6 caught · 0 survived · 0 accepted with a reason")


class FlowProofTests(base.GateCase):
    def owed(self, *ran, size="feature", risks=(), member="tank"):
        self.write("calc.py", "def add(a, b):\n    return a + b\n")
        self.write("tests/test_calc.py", base.GOOD_TEST)
        for command, output in ran:
            self.tx.bash("bin/" + command, result=output)
        with mock.patch.object(gates, "_run_of", lambda agent, session: {"size": size, "risks": list(risks)}):
            found = gates.crew_gates(crew.member(member), self.tx.save(), str(self.repo), session="s1", agent="claude")
        return [f["item"] for f in found if f["rule"] == "proofs"]

    def test_a_red_run_meets_the_proof(self):
        self.assertIn("dev test red", self.owed())
        self.assertNotIn("dev test red", self.owed(RED))

    def test_a_red_run_is_no_run_of_passing_tests(self):
        self.assertIn("dev test", self.owed(RED, PLANTED))

    def test_planted_faults_stand_in_for_a_red_run(self):
        self.assertNotIn("dev test red", self.owed(PLANTED))

    def test_planted_faults_in_a_file_the_member_did_not_change_stand_in_for_nothing(self):
        other = ("dev test mutants other.py", PLANTED[1])
        self.assertIn("dev test red", self.owed(other))

    def test_listing_old_red_runs_proves_nothing(self):
        self.assertIn("dev test red", self.owed(("dev test red --show", "2026-12-24 10:00 · 1a2b · test_ac1")))

    def test_the_qa_engineer_owes_planted_faults_only_in_a_run_with_a_risk(self):
        self.assertNotIn("dev test mutants", self.owed(member="mouse"))
        self.assertIn("dev test mutants", self.owed(member="mouse", risks=["money"]))
        self.assertNotIn("dev test mutants", self.owed(PLANTED, member="mouse", risks=["money"]))


if __name__ == "__main__":
    unittest.main()
