# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""`dev test prove`: undoing only some changed files (--only), the time limit of each run (--timeout), and a test whose
child process could not import what the change adds. Hermetic: tiny git repositories in temporary folders
(test_testx.Env). Run: python3 -m unittest tests.test_testx_only -v"""
import json
import os
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)

from devkit import testx  # noqa: E402
from test_testx import Env, dev, edit, git, write  # noqa: E402

BASE = {".gitignore": "__pycache__/\n*.pid\n", "fee.py": "def fee(n):\n    return 0\n", "tests/__init__.py": "",
        "tests/test_old.py": "import unittest\n"}
CASE = "import subprocess\nimport sys\nimport time\nimport unittest\n{head}\n\n\nclass T(unittest.TestCase):\n{body}"


def method(name, *lines):
    return f"    def {name}(self):\n" + "".join(f"        {x}\n" for x in lines) + "\n"


def prove(r, *args):
    rc, out, err = dev(r, "prove", "--json", "--runs", "1", *args)
    data = json.loads(out) if out.strip() else {}
    return rc, {t["id"].rpartition(".")[2]: (t["verdict"], t["message"]) for t in data.get("tests", [])}, out + err


class OnlyTests(unittest.TestCase):
    TEST = CASE.format(head="import fee\nimport shop", body=method("test_fee", "self.assertEqual(shop.price(10), 12)"))

    def repo(self, e):
        r = e.repo(BASE)
        edit(r, {"fee.py": "def fee(n):\n    return 2\n", "shop.py": "import fee\n\n\ndef price(n):\n    return n + fee.fee(n)\n",
                 "tests/test_shop.py": self.TEST})
        return r

    def test_a_test_that_needs_a_new_module_proves_a_change_to_another_file(self):
        with Env() as e:
            r = self.repo(e)
            self.assertEqual(2, prove(r)[0])  # the whole branch undone: shop.py is gone
            for only in ("fee.py", "./fee.py"):
                rc, found, text = prove(r, "tests/test_shop.py", "--only", only)
                self.assertEqual((0, "proves the change"), (rc, found["test_fee"][0]), text)

    def test_with_since_it_undoes_a_later_change_to_the_new_module_itself_and_nothing_else(self):
        with Env() as e:
            r = self.repo(e)
            git(r, "add", "-A")
            git(r, "commit", "-q", "-m", "feat: add a shop")
            edit(r, {"shop.py": "import fee\nimport tax\n\n\ndef price(n):\n    return n + fee.fee(n) + tax.tax(n)\n",
                     "tax.py": "def tax(n):\n    return 1\n", "tests/test_shop.py": self.TEST.replace("12", "13")})
            rc, found, text = prove(r, "--since", "HEAD", "--only", "shop.py")
            self.assertEqual((0, "proves the change"), (rc, found["test_fee"][0]), text)

    def test_a_test_that_does_not_reach_the_named_file_does_not_prove_it(self):
        with Env() as e:
            r = self.repo(e)
            edit(r, {"other.py": "X = 1\n"})
            rc, found, text = prove(r, "--only", "other.py")
            self.assertEqual((1, "does not test the change"), (rc, found["test_fee"][0]), text)

    def test_a_file_that_did_not_change_is_refused(self):
        with Env() as e:
            r = self.repo(e)
            for name in ("tests/test_old.py", "nothing.py", "tests/test_shop.py"):
                rc, _, text = prove(r, "--only", name)
                self.assertEqual(2, rc, text)
                self.assertIn(f"--only {name}: no changed file", text)


WAITS = "import time\n\n\ndef fee(n):\n    {0}\n    return 2\n"


class TimeLimitTests(unittest.TestCase):
    def test_a_run_without_the_change_that_hangs_is_stopped_and_names_the_test(self):
        base = dict(BASE, **{"fee.py": "import time\n\n\ndef fee(n):\n    while n > 5:\n        time.sleep(0.1)\n    return 0\n"})
        with Env() as e:
            r = e.repo(base)
            edit(r, {"fee.py": "def fee(n):\n    return 2\n", "tests/test_fee.py": CASE.format(head="import fee", body=(
                method("test_a_small_parcel", "self.assertEqual(fee.fee(1), 2)") +
                method("test_b_large_parcel", "self.assertEqual(fee.fee(10), 2)") +
                method("test_c_after_it", "self.assertEqual(fee.fee(2), 2)")))})
            began = time.monotonic()
            rc, found, text = prove(r, "--timeout", "0.1")
            self.assertLess(time.monotonic() - began, 60)
            self.assertEqual({"test_a_small_parcel": "proves the change", "test_b_large_parcel": testx._HUNG_WITHOUT,
                              "test_c_after_it": testx._CUT_SHORT}, {k: v for k, (v, _) in found.items()}, text)
            self.assertIn("still running: tests.test_fee.T.test_b_large_parcel", found["test_c_after_it"][1])

    def test_a_run_with_the_change_that_hangs_fails_names_the_test_and_leaves_no_process(self):
        with Env() as e:
            r = e.repo(BASE)
            edit(r, {"fee.py": "def fee(n):\n    return 2\n", "tests/test_fee.py": CASE.format(head="import fee", body=method(
                "test_waits", f"p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])",
                f"open({str(e.root / 'child.pid')!r}, 'w').write(str(p.pid))", "p.wait()"))})
            rc, _, text = prove(r, "--timeout", "0.1")
            self.assertEqual(1, rc, text)
            self.assertIn("still running: tests.test_fee.T.test_waits", text)
            with self.assertRaises(ProcessLookupError):
                os.kill(int((e.root / "child.pid").read_text()), 0)

    def test_the_run_without_the_change_gets_ten_times_the_run_with_it_and_a_minute_at_least(self):
        with Env() as e, mock.patch.object(testx, "run_tests", wraps=testx.run_tests) as runs:
            r = e.repo(BASE)
            edit(r, {"fee.py": "def fee(n):\n    return 2\n", "tests/test_fee.py": CASE.format(
                head="import fee", body=method("test_fee", "self.assertEqual(fee.fee(1), 2)"))})
            self.assertEqual(0, prove(r)[0])
            self.assertEqual([600, 60], [c.kwargs["timeout"] for c in runs.call_args_list])

    def test_each_runner_s_output_names_the_test_that_was_running(self):
        started = '{"Action":"run","Test":"TestFee"}\n{"Action":"pass","Test":"TestFee"}\n{"Action":"run","Test":"TestWait"}\n'
        for runner, text, name in (
                ("pytest", "tests/test_fee.py::test_a PASSED  [ 50%]\ntests/test_fee.py::test_b[a b] ", "tests/test_fee.py::test_b[a b]"),
                ("pytest", "tests/test_fee.py::test_a PASSED  [ 50%]\n", ""), ("go", started, "TestWait"),
                ("maven", "[INFO] Running com.acme.ATest\n[INFO] Tests run: 1, Failures: 0 -- in com.acme.ATest\n"
                          "[INFO] Running com.acme.BTest\n", "com.acme.BTest"), ("jest", "RUNS web/fee.test.js\n", "")):
            with self.subTest(runner, name=name):
                self.assertEqual(name, testx._hung({"name": runner}, text))


SAYS = "p = subprocess.run([sys.executable, '-c', {0!r}], capture_output=True, text=True{1})"


class ChildImportTests(unittest.TestCase):
    def test_a_test_whose_child_cannot_import_the_new_module_is_told_from_the_ones_beside_it(self):
        reads = "import {0}; print({0}.fee(1))"
        with Env() as e:
            r = e.repo(dict(BASE, **{"shop/__init__.py": ""}))
            path = f", env={{'PATH': os.environ['PATH'], 'PYTHONPATH': os.environ['PYTHONPATH']}}"
            edit(r, {"fee.py": "def fee(n):\n    return 2\n", "refund.py": "def fee(n):\n    return 2\n",
                     "tests/test_fee.py": CASE.format(head="import os\nimport threading\nimport fee", body=(
                         method("test_a_changed_module_in_a_child", SAYS.format(reads.format("fee"), ""),
                              "self.assertEqual(p.stdout.strip(), '2')") +
                         method("test_b_new_module_in_a_child", SAYS.format(reads.format("refund"), ""),
                              "self.assertEqual(p.stdout.strip(), '2')") +
                         method("test_c_new_module_in_a_child_of_its_own", SAYS.format(reads.format("refund"), path),
                              "self.assertEqual(p.stdout.strip(), '2')") +
                         method("test_d_changed_module", "self.assertEqual(fee.fee(1), 2)")))})
            write(r, {"conftest.txt": ""})
            rc, found, text = prove(r)
            self.assertEqual(0, rc, text)
            self.assertEqual({"test_a_changed_module_in_a_child": "proves the change",
                              "test_b_new_module_in_a_child": testx._CHILD_STOPPED,
                              "test_c_new_module_in_a_child_of_its_own": testx._CHILD_STOPPED,
                              "test_d_changed_module": "proves the change"}, {k: v for k, (v, _) in found.items()}, text)
            self.assertIn("No module named 'refund'", found["test_b_new_module_in_a_child"][1])

    def test_a_child_that_misses_a_module_the_change_never_had_costs_no_proof(self):
        with Env() as e:
            r = e.repo(BASE)
            edit(r, {"fee.py": "def fee(n):\n    return 2\n", "tests/test_fee.py": CASE.format(head="import fee", body=method(
                "test_fee", SAYS.format("import a_plugin_nobody_has", ""), "self.assertEqual((p.returncode, fee.fee(1)), (1, 2))"))})
            rc, found, text = prove(r)
            self.assertEqual((0, "proves the change"), (rc, found["test_fee"][0]), text)

    def test_pytest_names_its_tests_from_its_own_folder(self):
        self.assertTrue(testx._same_test("packages/lockers/tests/test_a.py::T::test_x[1]", "tests/test_a.py::T::test_x[1]"))
        self.assertFalse(testx._same_test("tests/test_a.py::test_x[1]", "tests/test_a.py::test_x[2]"))
        self.assertFalse(testx._same_test("tests/other_test_a.py::test_x", "test_a.py::test_x"))


if __name__ == "__main__":
    unittest.main()
