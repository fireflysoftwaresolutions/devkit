# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""`dev test red`: new tests fail before the code, for the right reason. Run: python3 -m unittest tests.test_redrun"""
import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)
from devkit import cli, core, flow, gates, redrun  # noqa: E402

TEST = """import unittest
{head}

class FeeTests(unittest.TestCase):
    def test_ac1_a_late_parcel_costs_two_euros(self):
        {body}
"""


class LockersRepo(unittest.TestCase):
    """A small Python project in a git repository of its own, with the test process inside it."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(os.path.realpath(tmp.name)) / "lockers"
        (self.top / "tests").mkdir(parents=True)
        (self.top / "lockers").mkdir()
        (self.top / "lockers" / "__init__.py").write_text("")
        (self.top / "lockers" / "fees.py").write_text("def late(days):\n    return 0\n")
        (self.top / "tests" / "__init__.py").write_text("")
        for args in (("init", "-q", "-b", "main"), ("add", "-A"),
                     ("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "start")):
            core.git(self.top, *args)
        here = os.getcwd()
        self.addCleanup(os.chdir, here)
        os.chdir(self.top)


class RedRunTests(LockersRepo):
    def red(self, head, body):
        (self.top / "tests" / "test_fees.py").write_text(TEST.format(head=head, body=body))
        a = cli.build_parser().parse_args(["test", "red", "tests/test_fees.py", "--since", "HEAD"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = a.fn(a)
        return rc, out.getvalue(), redrun.records(str(self.top))

    def test_a_failed_assertion_is_red_and_recorded_with_its_commit(self):
        rc, out, kept = self.red("from lockers import fees", "self.assertEqual(fees.late(1), 2)")
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(kept), 1)
        self.assertIn("test_ac1_a_late_parcel_costs_two_euros", kept[0]["tests"][0])
        self.assertEqual(kept[0]["head"], core.gitout(self.top, "rev-parse", "HEAD"))

    def test_the_projects_own_missing_module_is_red(self):
        rc, out, _ = self.red("from lockers import refunds", "self.assertEqual(refunds.of(1), 2)")
        self.assertEqual(rc, 0, out)

    def test_a_test_that_passes_already_is_refused_and_not_recorded(self):
        rc, out, kept = self.red("from lockers import fees", "self.assertEqual(fees.late(1), 0)")
        self.assertEqual((rc, kept), (1, []))
        self.assertIn("passes already", out)

    def test_a_typo_in_a_package_name_a_crash_and_a_syntax_error_are_refused(self):
        for head, body in (("import jsno", "self.assertEqual(jsno.x, 2)"),
                           ("", "self.assertEqual(undefined_name, 2)"),
                           ("from lockers import (", "pass")):
            rc, out, kept = self.red(head, body)
            self.assertEqual((rc, kept), (1, []), out)


class RedProofTests(unittest.TestCase):
    def test_the_proof_is_owed_for_code_in_a_feature_or_product_run_only(self):
        phase = {"phase": "Tests first", "proof": "dev test red"}
        for size, files, owed in (("feature", ["api/fees.py"], True), ("product", ["api/fees.py"], True),
                                  ("fix", ["api/fees.py"], False), ("", ["api/fees.py"], False),
                                  ("feature", ["docs/fees.md"], False), ("feature", [], False)):
            self.assertEqual(gates.red_owed(phase, files, {"size": size}), owed, (size, files))
        self.assertTrue(gates.red_owed({"proof": "dev test"}, ["docs/x.md"], {}), "another proof has its own rule")

    def test_every_member_who_writes_code_starts_from_a_red_test(self):
        from devkit import crew, raci
        for a in raci.activities():
            if a["id"] not in flow.BUILDS - {"cicd", "infrastructure"}:
                continue
            for who in a["R"]:
                if who == "keymaker":
                    continue  # reviews and scans; the Backend engineer writes single sign-on's code
                phases = [p.get("proof") for p in crew.member(who)["procedure"]]
                self.assertIn("dev test red", phases, who)
                self.assertLess(phases.index("dev test red"), phases.index("dev test prove"), who)

    def test_the_qa_engineer_is_consulted_before_code_is_written(self):
        from devkit import raci
        for kind in ("frontend", "backend", "mobile", "feature", "database"):
            self.assertIn("mouse", raci.activity(kind)["C"], kind)


if __name__ == "__main__":
    unittest.main()
