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

    def test_a_new_function_a_new_parameter_and_a_package_deep_in_the_tree_are_missing_behavior(self):
        (self.top / "backend" / "app" / "returns").mkdir(parents=True)
        (self.top / "backend" / "app" / "returns" / "__init__.py").write_text("")
        for head, body in (("from lockers import fees", "self.assertEqual(fees.early(1), 2)"),
                           ("from lockers import fees", "self.assertEqual(fees.late(1, shop=2), 2)"),
                           ("from returns import desk", "self.assertEqual(desk.x, 2)")):
            rc, out, _ = self.red(head, body)
            self.assertEqual(rc, 0, out)

    def test_code_a_compiler_cannot_find_yet_is_missing_behavior_and_a_broken_build_is_not(self):
        def verdict(text, rc=1):
            log = self.top / "run.log"
            log.write_text(text)
            return bool(redrun._not_compiled({"rc": rc, "log": str(log)}))
        for line in ("FeesTest.java:9: error: cannot find symbol", "./fees_test.go:8:9: undefined: Refund",
                     "error CS0103: The name 'Refund' does not exist in the current context",
                     "fees.test.ts(4,10): error TS2305: Module has no exported member 'refund'"):
            self.assertTrue(verdict("compiling\n" + line), line)
        self.assertFalse(verdict("FeesTest.java:9: error: ';' expected"))
        self.assertFalse(verdict("Could not resolve dependencies for project"))
        self.assertTrue(redrun.judge(self.top, {"status": "failed", "message": "Cannot find module '@/lib/refund' from "
                                                                               "'a.test.ts'"})[0])

    def test_a_mistake_in_the_test_itself_is_no_missing_behavior(self):
        (self.top / "api" / "requests").mkdir(parents=True)
        (self.top / "api" / "requests" / "pay.txt").write_text("x")
        for head, body in (("", "self.asertEqual(1, 2)"), ("def helper(a):\n    return a\n", "helper(1, 2)"),
                           ("import requests_like_nothing", "pass"), ("import requests.nothing_like_it", "pass")):
            rc, out, _ = self.red(head, body)
            self.assertEqual(rc, 1, out)
        for text in ("error TS2304: Cannot find name 'describe'.",
                     "FeesTest.java:9: error: cannot find symbol\n  @Test\n   ^\n  symbol:   class Test"):
            (self.top / "run.log").write_text(text)
            self.assertEqual(redrun._not_compiled({"rc": 1, "log": str(self.top / "run.log")}), "", text)

    def test_a_name_the_test_framework_gives_is_a_mistake_of_the_test_in_a_case_s_message_too(self):
        def red(message, failure="TypeError"):
            return redrun.judge(self.top, {"status": "failed", "message": message, "failure": failure})[0]
        for message in ("TypeError: vi.mocked is not a function", "TypeError: expect(...).toCostTwo is not a function",
                        "error TS2304: Cannot find name 'describe'.", "undefined: assertFee", "TypeError: jest is not a function"):
            self.assertFalse(red(message), message)
        for message in ("TypeError: fees.refund is not a function", "TypeError: refund(...).total is not a function",
                        "error TS2304: Cannot find name 'refund'.", "undefined: Refund"):
            self.assertTrue(red(message), message)

    def test_an_import_that_fails_says_that_no_assertion_ran(self):
        _, out, _ = self.red("from lockers import refunds", "self.assertTrue(True)")
        self.assertIn("no assertion ran yet", out)

    def test_a_missing_attribute_of_something_that_is_not_ours_is_refused(self):
        rc, out, _ = self.red("import json", "self.assertEqual(json.laods('1'), 1)")
        self.assertEqual(rc, 1, out)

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
