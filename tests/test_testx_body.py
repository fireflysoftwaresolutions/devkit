# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""`dev test prove` counts only a failure inside a test's body: what fails around it (setUp, tearDown, a fixture) or a
skip says nothing about its assertions. Hermetic: tiny git repositories in temporary folders (test_testx.Env).
Run: python3 -m unittest tests.test_testx_body -v"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)

from devkit import testx  # noqa: E402
from test_testx import Env, dev, edit, git, write  # noqa: E402

BASE = {".gitignore": "__pycache__/\n", "tax.py": "def tax(n):\n    return 0\n", "tests/__init__.py": "",
        "tests/test_old.py": "import unittest\n"}
FIX = {"tax.py": "def tax(n):\n    return n // 5\n"}
AROUND = """
    import sys
    import unittest
    import tax


    class SetUp(unittest.TestCase):
        def setUp(self):
            self.assertEqual(tax.tax(10), 2)

        def test_it(self):
            self.assertTrue(tax.tax)


    class TearDown(unittest.TestCase):
        def tearDown(self):
            self.assertEqual(tax.tax(10), 2)

        def test_it(self):
            self.assertTrue(tax.tax)

        def test_body(self):
            self.assertEqual(tax.tax(5), 1)


    class Body(unittest.TestCase):
        def test_skips(self):
            if tax.tax(10) != 2:
                self.skipTest("no tax")

        def test_says_error(self):
            print("ERROR: FAILED", file=sys.stderr)
            self.assertEqual(tax.tax(10), 2)

        def test_only_says_error(self):
            print("ERROR: FAILED", file=sys.stderr)
            self.assertTrue(tax.tax)
    """


def verdicts(files):
    with Env() as e:
        r = e.repo(BASE)
        edit(r, {**FIX, **files})
        rc, out, err = dev(r, "prove", "--json", "--runs", "1")
        if not out.strip():
            raise AssertionError(err)
        return rc, {t["id"].replace(t["file"][:-3].replace("/", ".") + ".", ""): t["verdict"] for t in json.loads(out)["tests"]}


class BodyTests(unittest.TestCase):
    def test_only_a_failure_in_the_body_of_a_test_proves_the_change(self):
        rc, found = verdicts({"tests/test_tax.py": AROUND})
        self.assertEqual({"SetUp.test_it": testx._SETUP_STOPPED, "TearDown.test_it": testx._SETUP_STOPPED,
                          "TearDown.test_body": "proves the change", "Body.test_skips": testx._SKIPPED_WITHOUT,
                          "Body.test_says_error": "proves the change",
                          "Body.test_only_says_error": "does not test the change"}, found)
        self.assertEqual(1, rc)

    def test_tests_that_only_fail_around_their_bodies_prove_nothing(self):
        rc, found = verdicts({"tests/test_tax.py": AROUND.split("class TearDown")[0]})
        self.assertEqual((2, {"SetUp.test_it": testx._SETUP_STOPPED}), (rc, found))

    def test_a_file_whose_tests_never_ran_is_listed_beside_the_proven_ones(self):
        rc, found = verdicts({
            "tests/test_tax.py": "import unittest\nimport tax\n\n\nclass T(unittest.TestCase):\n"
                                 "    def test_five(self):\n        self.assertEqual(tax.tax(5), 1)\n",
            # unittest runs no module-level function
            "tests/test_loose.py": "import tax\n\n\ndef test_it():\n    assert tax.tax(5)\n"})
        self.assertEqual((1, {"T.test_five": "proves the change", "tests/test_loose.py": "fails with the change"}),
                         (rc, found))


class NewModuleTests(unittest.TestCase):
    # a test of a module the branch adds stops at its import without the branch; a later fix of that module is proven
    # against the commit before the fix, and the output says how
    def test_a_test_of_an_added_module_names_the_base_that_can_prove_a_later_change(self):
        test = ("import unittest\nimport fee\n\n\nclass T(unittest.TestCase):\n    def test_fee(self):\n"
                "        self.assertEqual(fee.fee(2), 4)\n")
        with Env() as e:
            r = e.repo(BASE)
            write(r, {"fee.py": "def fee(n):\n    return n\n"})
            git(r, "add", "-A")
            git(r, "commit", "-q", "-m", "feat: add a fee")
            edit(r, {"fee.py": "def fee(n):\n    return n * 2\n", "tests/test_fee.py": test})
            rc, out, err = dev(r, "prove", "--runs", "1")
            self.assertEqual(2, rc, out + err)
            self.assertIn("they import a file the change adds", out)
            self.assertIn("dev test prove --since <ref>", out)
            rc, out, err = dev(r, "prove", "--runs", "1", "--since", "HEAD")
            self.assertEqual(0, rc, out + err)


class PytestReportTests(unittest.TestCase):
    def test_a_fixture_s_error_is_told_from_the_body_s_failure(self):
        cases = testx.parse_junit(
            '<testsuite><testcase classname="t" name="a"><error message="failed on setup with &quot;assert 0"/></testcase>'
            '<testcase classname="t" name="b"><error message="failed on teardown with &quot;assert 0"/></testcase>'
            '<testcase classname="t" name="c"><failure message="assert 0"/></testcase></testsuite>', "/r", "/r", "pytest")
        self.assertEqual({"a": "setup", "b": "setup", "c": None}, {c["name"]: c.get("stopped") for c in cases})


if __name__ == "__main__":
    unittest.main()
