# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""`dev test` when a test file no longer loads (an import error, a syntax error): the other recorded failures, and the
other files of a run, still run, and the summary names the file that did not load with its error. Hermetic: tiny git
repositories in temporary folders (test_testx.Env), a stand-in for pytest, real unittest, a sample Jest report.
Run: python3 -m unittest tests.test_testx_collect -v"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)

from devkit import testx  # noqa: E402
from test_testx import Env, dev, edit, recorded, seed  # noqa: E402

# A stand-in for pytest 9 as devkit sees it: `python -m pytest [-q] [--junitxml=R] [--continue-on-collection-errors]
# <file>[::<test>]…`. A module it cannot import is a collection error, in the JUnit report as pytest writes it (no
# classname, the dotted module as the name, "collection failure", the module's line and the error on an `E` line). A
# <file>::<test> it cannot resolve is a usage error that stops the session before any test runs (exit 4), with or
# without --continue-on-collection-errors: "not found" when the module loads and has no such test, "found no
# collectors" when the module did not load. Otherwise a collection error stops the session (exit 2) unless
# --continue-on-collection-errors is given; then the other tests run, and the run exits 1.
STANDIN_PYTEST = '''
import importlib.util
import os
import sys
import traceback
import xml.etree.ElementTree as ET


def _load(path):
    spec = importlib.util.spec_from_file_location(path[:-3].replace("/", "."), path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _report(argv, suite):
    report = next((a.split("=", 1)[1] for a in argv if a.startswith("--junitxml=")), None)
    if report:
        root = ET.Element("testsuites")
        root.append(suite)
        ET.ElementTree(root).write(report, encoding="utf-8", xml_declaration=True)


def main(argv):
    suite = ET.Element("testsuite", name="pytest")
    targets = [a for a in argv if not a.startswith("-")]
    modules, refused, errors, ran, failed = {}, [], 0, 0, 0
    for target in targets:
        path, _, name = target.partition("::")
        if path not in modules:
            try:
                modules[path] = _load(path)
            except Exception as e:
                modules[path] = None
                errors += 1
                line = next((f.lineno for f in reversed(traceback.extract_tb(e.__traceback__))
                             if f.filename.endswith(path)), 1)
                tc = ET.SubElement(suite, "testcase", classname="", name=path[:-3].replace("/", "."), time="0")
                ET.SubElement(tc, "error", message="collection failure").text = (
                    f"ImportError while importing test module '{os.path.abspath(path)}'.\\n"
                    f"{path}:{line}: in <module>\\nE   {type(e).__name__}: {e}")
        if name and modules[path] is None:
            refused.append(f"found no collectors for {os.path.abspath(path)}::{name}")
        elif name and not hasattr(modules[path], name):
            refused.append(f"not found: {os.path.abspath(path)}::{name}\\n(no match in any of [<Module {path}>])")
    if refused:
        for line in refused:
            print(f"ERROR: {line}")
        _report(argv, suite)
        print(f"{errors} error in 0.01s" if errors else "no tests ran in 0.01s")
        return 4
    if errors and "--continue-on-collection-errors" not in argv:
        _report(argv, suite)
        print(f"Interrupted: {errors} error during collection")
        return 2
    for target in targets:
        path, _, name = target.partition("::")
        mod = modules[path]
        for n in [name] if name else [n for n in vars(mod or {}) if n.startswith("test_")] if mod else []:
            ran += 1
            tc = ET.SubElement(suite, "testcase", classname=path[:-3].replace("/", "."), name=n, time="0.001")
            try:
                getattr(mod, n)()
            except Exception as e:
                failed += 1
                ET.SubElement(tc, "failure", message=f"{type(e).__name__}: {e}").text = repr(e)
    _report(argv, suite)
    print(f"{failed} failed, {ran - failed} passed, {errors} error in 0.01s")
    return 1 if failed or errors else 0 if ran else 5


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
'''

IMPORTS = "import sys\nfrom pathlib import Path\n\nsys.path.insert(0, str(Path(__file__).resolve().parents[1]))\n" \
          "import calc  # noqa: E402\n"
BROKEN = "def add(a, b):\n    return a - b\n"
FIXED = "def add(a, b):\n    return a + b\n"

PYTEST_BASE = {
    "pytest.ini": "[pytest]\n",
    "pytest.py": STANDIN_PYTEST,
    "calc.py": BROKEN,
    "tests/test_a.py": IMPORTS + "\n\ndef test_a():\n    assert calc.add(1, 2) == 3\n",
    "tests/test_b.py": IMPORTS + "\n\ndef test_b():\n    assert calc.add(2, 2) == 4\n",
    "tests/test_c.py": IMPORTS + "\n\ndef test_c():\n    assert calc.add(0, 5) == 5\n",
    ".gitignore": "__pycache__/\n",
}
# test_b.py as it no longer loads: it imports a module that is gone
NO_IMPORT = PYTEST_BASE["tests/test_b.py"].replace("import calc  # noqa: E402\n",
                                                   "import calc  # noqa: E402\nimport no_such_module  # noqa: E402\n")


def seed_pytest(r, *ids):
    """The record an earlier pytest run left: one failure per node id."""
    p = testx.state_path(r)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"failures": {str(r): [
        {"runner": "pytest", "root": ".", "id": i, "file": i.partition("::")[0], "line": 6, "message": "assert", "ts": 1}
        for i in ids]}}))


class PytestFileThatNoLongerLoadsTests(unittest.TestCase):
    # three recorded failures; then the code is fixed and one of their files stops importing. pytest refuses node ids
    # in a module it cannot collect for the whole session (exit 4): the other two still run, pass and leave the
    # record, the file that did not load stays recorded by its file, and the summary names it with its error
    def test_the_other_recorded_failures_run_when_one_file_does_not_load(self):
        with Env() as e:
            r = e.repo(PYTEST_BASE)
            seed_pytest(r, "tests/test_a.py::test_a", "tests/test_b.py::test_b", "tests/test_c.py::test_c")
            edit(r, {"calc.py": FIXED, "tests/test_b.py": NO_IMPORT})
            rc, out, err = dev(r, "run", "--failed")
            self.assertEqual(rc, 1, out + err)
            self.assertEqual(recorded(e), ["tests/test_b.py"], out + err)
            self.assertIn("1 test file did not load, so its tests did not run: tests/test_b.py:6 "
                          "ModuleNotFoundError: No module named 'no_such_module'", out)

    # a recorded failure whose test was renamed makes pytest refuse the whole session too ("not found", exit 4): the
    # renamed one is forgotten, and the one that still fails runs, fails and stays recorded
    def test_a_renamed_recorded_failure_does_not_hide_one_that_still_fails(self):
        with Env() as e:
            r = e.repo(PYTEST_BASE)
            seed_pytest(r, "tests/test_a.py::test_a", "tests/test_c.py::test_c_renamed")
            rc, out, err = dev(r, "run", "--failed")
            self.assertEqual(rc, 1, out + err)
            self.assertEqual(recorded(e), ["tests/test_a.py::test_a"], out + err)
            self.assertIn("forgotten: tests/test_c.py::test_c_renamed", err)

    # test files named on the command line: one that does not load no longer stops the others (pytest's
    # --continue-on-collection-errors), and the summary names it with its error
    def test_named_files_run_when_one_of_them_does_not_load(self):
        with Env() as e:
            r = e.repo(dict(PYTEST_BASE, **{"calc.py": FIXED}))
            edit(r, {"tests/test_b.py": NO_IMPORT})
            rc, out, err = dev(r, "run", "tests/test_a.py", "tests/test_b.py")
            self.assertEqual(rc, 1, out + err)
            self.assertIn("2 test(s), 1 passed, 1 failed", out)
            self.assertIn("1 test file did not load, so its tests did not run: tests/test_b.py:6 "
                          "ModuleNotFoundError: No module named 'no_such_module'", out)


UNITTEST_BASE = {
    "calc.py": BROKEN,
    "tests/__init__.py": "",
    "tests/test_a.py": "import unittest\n\nimport calc\n\n\nclass A(unittest.TestCase):\n    def test_a(self):\n"
                       "        self.assertEqual(calc.add(1, 2), 3)\n",
    "tests/test_b.py": "import unittest\n\nimport calc\n\n\nclass B(unittest.TestCase):\n    def test_b(self):\n"
                       "        self.assertEqual(calc.add(2, 2), 4)\n",
    "tests/test_c.py": "import unittest\n\nimport calc\n\n\nclass C(unittest.TestCase):\n    def test_c(self):\n"
                       "        self.assertEqual(calc.add(0, 5), 5)\n",
    ".gitignore": "__pycache__/\n",
}


class UnittestFileThatNoLongerLoadsTests(unittest.TestCase):
    # unittest loads each name on its own and reports an ImportError for that name alone, but any other error while
    # a named module imports (a syntax error) ended the whole run before any test: the other recorded failures still
    # run, and the summary names the file with its error
    def test_the_other_recorded_failures_run_when_one_module_has_a_syntax_error(self):
        with Env() as e:
            r = e.repo(UNITTEST_BASE)
            seed(r, ("tests.test_a.A.test_a", "tests/test_a.py"), ("tests.test_b.B.test_b", "tests/test_b.py"),
                 ("tests.test_c.C.test_c", "tests/test_c.py"))
            edit(r, {"calc.py": FIXED,
                     "tests/test_b.py": UNITTEST_BASE["tests/test_b.py"].replace("calc.add(2, 2), 4)", "calc.add(2, 2), 4")})
            rc, out, err = dev(r, "run", "--failed")
            self.assertEqual(rc, 1, out + err)
            self.assertEqual(recorded(e), ["tests.test_b.B.test_b"], out + err)
            self.assertRegex(out, r"1 test file did not load, so its tests did not run: tests/test_b\.py:8 SyntaxError")


# what Jest 29 writes for a test file that fails before any of its tests runs: no assertion results, and a message
# that opens with its own heading
JEST_SUITE_FAILED = {"numTotalTests": 0, "testResults": [{
    "assertionResults": [], "name": "/repo/tests/b.test.js", "status": "failed",
    "message": "  \u001b[1m\u25cf \u001b[22mTest suite failed to run\n\n    Cannot find module './nope' from "
               "'tests/b.test.js'\n\n    > 1 | const nope = require('./nope');\n"}]}


class JestFileThatNoLongerLoadsTests(unittest.TestCase):
    # Jest runs every test file on its own, so the others run; the file that failed is named with its error, not
    # with the heading Jest puts above every such error
    def test_a_test_file_that_failed_to_run_is_named_with_its_error(self):
        cases = testx.parse_jest_json(json.dumps(JEST_SUITE_FAILED), "/repo")
        self.assertEqual([(c["id"], c["status"], c["message"]) for c in cases],
                         [("tests/b.test.js", "failed", "Cannot find module './nope' from 'tests/b.test.js'")])


if __name__ == "__main__":
    unittest.main()
