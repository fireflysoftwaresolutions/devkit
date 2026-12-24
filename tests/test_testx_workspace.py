# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""`dev test` and `dev test prove` in a workspace whose root configures pytest for its packages (a uv workspace):
where pytest runs, and how its results are matched to the tests. Hermetic: git repositories in temporary folders. The
whole commands run against a stand-in for pytest, which names its tests from its rootdir as pytest does, and once more
against the real pytest when the Python that runs this suite has it.
Run: python3 -m unittest tests.test_testx_workspace -v"""
import importlib.util
import json
import os
import sys
import unittest
import venv
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)

from devkit import testx  # noqa: E402
from test_testx import Env, dev, edit, write  # noqa: E402

TEST_SIZE = """
    import pytest
    from lockers.size import fits
    from packages.lockers.tests.helpers import LIMIT


    @pytest.mark.parametrize("width", [1, 2])
    def test_small(width):
        assert fits(width) and width < LIMIT
    """
WORKSPACE = {
    ".gitignore": ".venv/\n__pycache__/\n.pytest_cache/\n",
    "pyproject.toml": """
        [project]
        name = "parcels"

        [tool.uv.workspace]
        members = ["packages/*"]

        [tool.pytest.ini_options]
        addopts = "--import-mode=importlib"
        testpaths = ["packages"]
        """,
    "packages/lockers/pyproject.toml": "[project]\nname = 'lockers'\n",
    "packages/lockers/src/lockers/__init__.py": "",
    "packages/lockers/src/lockers/size.py": "def fits(width):\n    return width < 10\n",
    "packages/lockers/tests/__init__.py": "",
    "packages/lockers/tests/conftest.py": "",
    "packages/lockers/tests/helpers.py": "LIMIT = 10\n",
    "packages/lockers/tests/test_size.py": TEST_SIZE,
    # nothing in this package names pytest: only the workspace's configuration does
    "packages/invoices/pyproject.toml": "[project]\nname = 'invoices'\n",
    "packages/invoices/src/invoices/__init__.py": "",
    "packages/invoices/src/invoices/total.py": "def total(lines):\n    return sum(lines)\n",
    "packages/invoices/tests/__init__.py": "",
    "packages/invoices/tests/test_total.py": "from invoices.total import total\n\n\ndef test_total():\n"
                                             "    assert total([1, 2]) == 3\n",
}
WIDER = {"packages/lockers/src/lockers/size.py": "def fits(width):\n    return width <= 10\n"}
SIZE_IDS = "packages/lockers/tests/test_size.py::"

# pytest for these repositories: it climbs to the folder that configures it, names every test from there in its JUnit
# report, takes its arguments from the folder it runs in, and reports a fixture's failure as an error of the test
STANDIN = '''
import glob, importlib.util, inspect, os, sys, traceback
import xml.etree.ElementTree as ET


class mark:
    @staticmethod
    def parametrize(name, values):
        return lambda fn: setattr(fn, "cases", [(f"[{v}]", {name: v}) for v in values]) or fn


def fixture(fn):
    fn.fixture = True
    return fn


def rootdir():
    d = os.getcwd()
    while d != "/":
        path = os.path.join(d, "pyproject.toml")
        if os.path.isfile(path) and "[tool.pytest" in open(path).read():
            return d
        d = os.path.dirname(d)
    return os.getcwd()


def main():
    root, args = rootdir(), [a for a in sys.argv[1:] if not a.startswith("-")]
    left_out = [os.path.abspath(a.split("=", 1)[1]) for a in sys.argv[1:] if a.startswith("--ignore=")]
    report = next(a.split("=", 1)[1] for a in sys.argv[1:] if a.startswith("--junitxml="))
    suite, bad, gone = ET.Element("testsuite", name="pytest"), 0, 0
    for arg in args or ["."]:
        path, _, only = arg.partition("::")
        files = [path] if path.endswith(".py") else sorted(glob.glob(path + "/**/test_*.py", recursive=True))
        for f in (os.path.abspath(x) for x in files):
            if any(f.startswith(x + "/") for x in left_out):
                continue
            if not os.path.isfile(f):
                gone += 1
                continue
            dotted = os.path.relpath(f, root)[:-3].replace("/", ".")
            try:
                spec = importlib.util.spec_from_file_location(dotted, f)
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
            except Exception as e:
                bad += 1
                case = ET.SubElement(suite, "testcase", classname="", name=dotted)
                ET.SubElement(case, "error", message="collection failure").text = f"E   {type(e).__name__}: {e}"
                continue
            for name, fn in list(vars(mod).items()):
                for tail, kw in getattr(fn, "cases", [("", {})]) if name.startswith("test_") else ():
                    if only not in ("", name, name + tail):
                        continue
                    case = ET.SubElement(suite, "testcase", classname=dotted, name=name + tail)
                    kind = "error"
                    try:
                        kw = dict(kw, **{p: getattr(mod, p)() for p in inspect.signature(fn).parameters if p not in kw})
                        kind = "failure"
                        fn(**kw)
                    except Exception as e:
                        bad += 1
                        said = f"{type(e).__name__}: {e}"
                        ET.SubElement(case, kind, message=said if kind == "failure" else
                                      f'failed on setup with "{said}"').text = traceback.format_exc()
    ET.ElementTree(suite).write(report)
    if gone:
        print("ERROR: file or directory not found")
        return 4
    return 1 if bad else 0 if len(suite) else 5


if __name__ == "__main__":
    sys.exit(main())
'''


def runners(files):
    with Env() as e:
        r = e.repo(files, branch=None)
        return str(r), {x["root"]: x for x in testx.detect(str(r))}


class WhereItRunsTests(unittest.TestCase):
    def test_a_workspace_runs_its_packages_from_the_folder_that_configures_pytest(self):
        with Env() as e:
            top = str(e.repo(WORKSPACE, branch=None))
            found = {x["root"]: x for x in testx.detect(top)}
            for package, f in (("packages/lockers", "packages/lockers/tests/test_size.py"),
                               ("packages/invoices", "packages/invoices/tests/test_total.py")):
                with self.subTest(package=package):
                    r = found[package]
                    self.assertEqual("pytest", r["name"])
                    one = testx.build_command(top, r, files=[f])
                    self.assertEqual((top, [f]), (one["cwd"], one["argv"][-1:]))
                    self.assertEqual([package], testx.build_command(top, r, all_=True)["argv"][-1:])
                    self.assertEqual([f + "::test_x"], testx._unit_ids(top, r, f, ["test_x"]))

    def test_a_workspace_without_testpaths_runs_its_members_only(self):
        files = dict(WORKSPACE)
        files["pyproject.toml"] = files["pyproject.toml"].replace('testpaths = ["packages"]', "").replace(
            'members = ["packages/*"]', 'members = ["packages/*"]\n        exclude = ["packages/invoices"]')
        files["packages/lockers/tests/conftest.py"] = files["packages/invoices/tests/conftest.py"] = ""
        _, found = runners(files)
        self.assertEqual({"packages/lockers": ".", "packages/invoices": None},
                         {k: r.get("run_from") for k, r in found.items() if k != "."})

    def test_a_package_that_configures_pytest_itself_runs_in_its_own_folder(self):
        files = dict(WORKSPACE, **{"packages/lockers/pyproject.toml": "[tool.pytest.ini_options]\n"})
        top, found = runners(files)
        self.assertEqual(os.path.join(top, "packages/lockers"), testx._rootdir(top, found["packages/lockers"]))

    def test_the_folder_and_the_runner_the_project_declares_win(self):
        ci = """
            on: push
            jobs:
              test:
                runs-on: ubuntu-latest
                steps:
                  - run: python -m pytest
                    working-directory: packages/lockers
                  - run: python -m unittest discover -s tests -t .
                    working-directory: packages/invoices
            """
        top, found = runners(dict(WORKSPACE, **{".github/workflows/ci.yml": ci}))
        self.assertEqual(os.path.join(top, "packages/lockers"), testx._rootdir(top, found["packages/lockers"]))
        self.assertEqual("unittest", found["packages/invoices"]["name"])

    def test_uv_keeps_the_environment_of_the_package(self):
        with Env() as e:
            top = str(e.repo(dict(WORKSPACE, **{"uv.lock": "version = 1\n"}), branch=None))
            with mock.patch.object(testx.shutil, "which", lambda n: "/opt/bin/uv" if n == "uv" else None):
                r = next(x for x in testx.detect(top) if x["root"] == "packages/lockers")
            self.assertEqual(["uv", "run", "--project", "packages/lockers", "pytest"],
                             testx.build_command(top, r, all_=True)["argv"][:5])


class ReportNamesTests(unittest.TestCase):
    # pytest that runs in packages/lockers under the workspace's configuration names its tests from the workspace
    def cases(self, xml):
        with Env() as e:
            top = str(e.repo(WORKSPACE, branch=None))
            return testx.parse_junit(xml, top, os.path.join(top, "packages/lockers"), "pytest")

    def test_a_name_from_the_folder_above_is_no_doubled_path(self):
        case, = self.cases('<testsuite><testcase classname="packages.lockers.tests.test_size" name="test_small[1]">'
                           '<failure message="assert False"/></testcase></testsuite>')
        self.assertEqual(("tests/test_size.py::test_small[1]", "packages/lockers/tests/test_size.py"),
                         (case["id"], case["file"]))

    def test_a_module_that_does_not_load_reruns_by_its_file(self):
        case, = self.cases('<testsuite><testcase classname="" name="packages.lockers.tests.test_size">'
                           '<error message="collection failure">E   ImportError: no</error></testcase></testsuite>')
        self.assertEqual("packages/lockers/tests/test_size.py", case["file"])
        own = {"name": "pytest", "root": "packages/lockers", "exec": ["pytest"]}
        self.assertEqual(["tests/test_size.py"], testx.build_command("/r", own, ids=[case])["argv"][-1:])


class WorkspaceRunTests(unittest.TestCase):
    """The commands, against the stand-in."""

    def install(self, site):
        (site / "pytest.py").write_text(STANDIN)

    def repo(self, e, files=WORKSPACE):
        """The workspace with its environment: pytest, and its packages installed in editable mode (a .pth each)."""
        r = e.repo(files)
        venv.create(r / ".venv", with_pip=False, symlinks=True)
        site = next((r / ".venv" / "lib").glob("python*/site-packages"))
        self.install(site)
        for name in ("lockers", "invoices"):
            (site / f"_editable_impl_{name}.pth").write_text(f"{r / 'packages' / name / 'src'}\n")
        return r

    def prove(self, r, *args):
        rc, out, err = dev(r, "prove", "--json", "--runs", "2", *args)
        self.assertTrue(out.strip(), err)
        return rc, {t["id"]: t["verdict"] for t in json.loads(out)["tests"]}

    def test_each_case_of_a_changed_test_is_proven_by_its_own_result(self):
        with Env() as e:
            r = self.repo(e)
            edit(r, {**WIDER, "packages/lockers/tests/test_size.py": TEST_SIZE.rstrip() + """


    @pytest.mark.parametrize("width", [9, 10])
    def test_edge(width):
        assert fits(width)
    """})
            self.assertEqual((1, {SIZE_IDS + "test_edge[9]": "does not test the change",
                                  SIZE_IDS + "test_edge[10]": "proves the change"}), self.prove(r))

    def test_an_untracked_test_file_named_on_the_command_line_is_proven(self):
        new = "packages/lockers/tests/test_edge.py"
        with Env() as e:
            r = self.repo(e)
            edit(r, {**WIDER, new: "from lockers.size import fits\n\n\ndef test_ten():\n    assert fits(10)\n"})
            self.assertEqual((0, {new + "::test_ten": "proves the change"}), self.prove(r, new))

    def test_a_fixture_that_fails_without_the_change_proves_nothing(self):
        new = "packages/lockers/tests/test_edge.py"
        with Env() as e:
            r = self.repo(e)
            edit(r, {**WIDER, new: """
                import pytest
                from lockers.size import fits


                @pytest.fixture
                def locker():
                    assert fits(10)
                    return 10


                def test_ten(locker):
                    assert locker == 10
                """})
            self.assertEqual((2, {new + "::test_ten": testx._SETUP_STOPPED}), self.prove(r))

    def test_a_recorded_failure_runs_again_until_it_passes(self):
        with Env() as e:
            r = self.repo(e)
            edit(r, {"packages/lockers/src/lockers/size.py": "def fits(width):\n    return width < 2\n"})
            self.assertEqual(1, dev(r, "run", "packages/lockers/tests/test_size.py")[0])
            rc, out, err = dev(r, "run", "--failed")
            self.assertEqual(1, rc, out + err)
            self.assertIn("1 test(s), 0 passed, 1 failed", out)
            edit(r, WIDER)
            rc, out, err = dev(r, "run", "--failed")
            self.assertEqual(0, rc, out + err)
            self.assertIn("1 test(s) passed", out)

    # the workspace's own runner has no test: each one is a package's, whose runner runs it
    def test_the_whole_suite_passes_though_the_workspace_folder_has_no_test_of_its_own(self):
        with Env() as e:
            rc, out, err = dev(self.repo(e), "--all")
            self.assertEqual(0, rc, out + err)
            self.assertIn("3 test(s) passed", out)


@unittest.skipUnless(importlib.util.find_spec("pytest"), "the Python that runs this suite has no pytest")
class RealPytestTests(WorkspaceRunTests):
    """The same commands, against the pytest of the Python that runs this suite."""

    def install(self, site):
        found = Path(importlib.util.find_spec("pytest").origin).parents[1]
        (site / "_pytest_of_this_run.pth").write_text(f"{found}\n")


if __name__ == "__main__":
    unittest.main()
