# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""`dev test mutants`: a planted fault no test catches is killed or explained. Run: python3 -m unittest tests.test_mutants"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)
from devkit import gates, mutants  # noqa: E402
from test_redrun import LockersRepo  # noqa: E402

FEES = "def late(days):\n    if days > 3:\n        return 5\n    return 0\n"
WEAK = """import unittest
from lockers import fees

class FeeTests(unittest.TestCase):
    def test_a_late_parcel_costs_five(self):
        self.assertEqual(fees.late(10), 5)

    def test_a_parcel_in_time_is_free(self):
        self.assertEqual(fees.late(1), 0)
"""
EDGES = WEAK + """
    def test_the_third_day_is_free_and_the_fourth_is_not(self):
        self.assertEqual((fees.late(3), fees.late(4)), (0, 5))
"""


class MutantTests(LockersRepo):
    def plant(self, tests, *args, code=FEES):
        from test_flow_decisions import dev
        (self.top / "lockers" / "fees.py").write_text(code)
        (self.top / "tests" / "test_fees.py").write_text(tests)
        return dev("test", "mutants", "lockers/fees.py", *args)

    def test_a_boundary_no_test_checks_survives_and_fails_the_command(self):
        rc, out, _ = self.plant(WEAK)
        self.assertEqual(rc, 1)
        self.assertIn("lockers/fees.py:2 · > to >= · if days > 3:", out)
        self.assertIn("lockers/fees.py:2 · 3 to 4", out)

    def test_the_boundary_cases_kill_every_fault_and_the_checkout_is_untouched(self):
        rc, out, err = self.plant(EDGES)
        self.assertEqual(rc, 0, out + err)
        self.assertIn("0 survived", out)
        self.assertEqual((self.top / "lockers" / "fees.py").read_text(), FEES)

    def test_a_reason_accepts_one_survivor_and_no_other(self):
        _, out, _ = self.plant(WEAK)
        ids = re.findall(r"✗ (\w{8}) ·", re.sub(r"\x1b\[\d+m", "", out))
        self.assertEqual(len(ids), 2)
        self.assertEqual(self.plant(WEAK, "--accept", f"{ids[0]}:")[0], 2)
        rc, out, _ = self.plant(WEAK, "--accept", f"{ids[0]}: the caller never asks for day three")
        self.assertEqual(rc, 1)
        self.assertIn("1 survived · 1 accepted", out)

    def test_faults_left_out_are_never_reported_as_caught(self):
        rc, out, _ = self.plant(EDGES, "--max", "1")
        self.assertEqual(rc, 1)
        self.assertIn("not planted", out)

    def test_a_negated_group_is_planted_as_valid_code(self):
        faults = [t for _, said, t in mutants.python_faults("if not (a or b):\n    c = 1\n") if said == "not removed"]
        self.assertEqual(len(faults), 1)
        compile(faults[0], "x", "exec")

    def test_a_form_feed_does_not_move_the_faults_after_it(self):
        for _, said, text in mutants.python_faults("A = 1\n\x0c\ndef f(x):\n    return x > 3\n"):
            compile(text, said, "exec")
        self.assertIn("x >= 3", " ".join(t for _, _, t in mutants.python_faults("A = 1\n\x0c\nB = x > 3\n")))

    def test_accepting_one_fault_accepts_no_twin_of_it_elsewhere(self):
        code = "def late(days):\n    if days > 3:\n        return 5\n    if days > 3:\n        return 5\n    return 0\n"
        _, out, _ = self.plant(WEAK, code=code)
        ids = re.findall(r"✗ (\w{8}) ·", re.sub(r"\x1b\[\d+m", "", out))
        self.assertEqual(len(ids), len(set(ids)), out)

    def test_an_accepted_fault_stays_with_its_function(self):
        one = "def late(days):\n    return days > 3\n"
        twin = "def early(days):\n    return days > 3\n\n\n" + one
        def ids(code):
            return {(where, said): k for k, where, said in mutants.named("fees.py", code)}
        before, after = ids(one), ids(twin)
        self.assertEqual(before[("late", "> to >=")], after[("late", "> to >=")])
        self.assertNotEqual(after[("early", "> to >=")], after[("late", "> to >=")])

    def test_a_form_feed_in_another_language_keeps_the_line_numbers(self):
        self.assertEqual([n for n, s, _ in mutants.text_faults("a = 1;\n\x0c\nb = a < 3;\n") if s == "< to <="], [3])

    def test_a_bad_range_and_a_file_that_is_no_text_are_refused_plainly(self):
        self.assertEqual(self.plant(EDGES, "--lines", "abc")[0], 2)
        (self.top / "lockers" / "old.py").write_bytes("# caf\xe9\nx = 1\n".encode("latin-1"))
        from test_flow_decisions import dev
        rc, _, err = dev("test", "mutants", "lockers/old.py", "--tests", "tests/test_fees.py")
        self.assertEqual(rc, 2, err)

    def test_tests_that_fail_already_prove_nothing(self):
        rc, _, err = self.plant(WEAK.replace("5)", "6)"))
        self.assertEqual(rc, 2)
        self.assertIn("do not pass before", err)

    def test_other_languages_change_operators_outside_strings_and_comments(self):
        said = [(n, s) for n, s, _ in mutants.text_faults("// a < b\nif (a <= 10 && b) { log(\"x == 1\"); }\n")]
        self.assertEqual(said, [(2, "<= to <"), (2, "&& to ||"), (2, "10 to 11")])

    def test_the_proof_is_owed_only_where_the_run_carries_a_risk(self):
        phase = {"proof": "dev test mutants"}
        self.assertTrue(gates.red_owed(phase, ["api/fees.py"], {"size": "product", "risks": ["money"]}))
        self.assertFalse(gates.red_owed(phase, ["api/fees.py"], {"size": "product", "risks": []}))
        self.assertFalse(gates.red_owed(phase, ["docs/a.md"], {"size": "product", "risks": ["money"]}))


if __name__ == "__main__":
    unittest.main()
