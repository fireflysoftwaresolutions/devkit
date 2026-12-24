# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""A failure in a hook that runs around a test is no failure of its body, in each runner whose report tells them apart.
The Jest, Vitest, Playwright and JUnit reports are shortened from real runs (Vitest 5.0, Playwright 1.64, JUnit 5.13
with Surefire 3.5); Node, unittest and a real pytest run here. Run: python3 -m unittest tests.test_testx_hooks -v"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)

from devkit import testx  # noqa: E402
from test_testx import Env, dev, edit, write  # noqa: E402

FEE_TS = """\
import { fee, load } from "./fee";
function ready() { expect(load()).toBe(6); }
describe("late parcels", () => {
  beforeEach(() => {
    expect(fee(10)).toBe(2);
  });
  it("shows a fee", () => { expect(1).toBe(1); });
});
beforeEach(ready);
it("costs two", () => {
  ready();
});
it("costs more", costsMore);
function costsMore() { expect(fee(20)).toBe(4); }
"""


class Folder(unittest.TestCase):
    def folder(self, files):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        top = os.path.realpath(tmp.name)
        write(top, files)
        return top


class JavaScriptHookTests(Folder):
    def stopped(self, *stacks):
        top = self.folder({"web/fee.test.ts": ""})
        test = Path(top, "web/fee.test.ts")
        test.write_text(FEE_TS)
        said = ["AssertionError: expected 0 to be 2\n" + "".join(f"    at {x.replace('@', str(test))}\n" for x in stack) +
                f"    at {top}/node_modules/vitest/dist/run.js:1632:35\n    at new Promise (<anonymous>)\n" for stack in stacks]
        case, = testx.parse_jest_json(json.dumps({"testResults": [{"name": str(test), "assertionResults": [
            {"fullName": "x", "title": "x", "status": "failed", "failureMessages": said}]}]}), top)
        xml = ('<testsuites><testsuite><testcase name="x" classname="fee.test.ts"><failure type="expect.toBe" '
               'message="expect(received).toBe(expected)"><![CDATA[Error: expect(received).toBe(expected)\n\n' +
               "\n\n".join(said) + ']]></failure></testcase></testsuite></testsuites>')
        page, = testx.parse_playwright_junit(xml, top, top, {"claims": ["web"]})
        self.assertEqual(case.get("stopped"), page.get("stopped"))
        return case.get("stopped")

    def test_a_failure_inside_a_hook_s_call_or_in_a_function_a_hook_takes_is_the_hook_s(self):
        self.assertEqual("setup", self.stopped(["@:5:21"]))
        self.assertEqual("setup", self.stopped(["Object.<anonymous> (@:5:21)"]))
        self.assertEqual("setup", self.stopped(["ready (@:2:38)"]))

    def test_a_failure_the_body_reaches_is_the_body_s(self):
        self.assertIsNone(self.stopped(["ready (@:2:38)", "@:11:3"]))  # the body calls the hook's function itself
        self.assertIsNone(self.stopped(["costsMore (@:14:41)"]))  # a body given by its name
        self.assertIsNone(self.stopped(["@:7:47"], ["@:5:21"]))  # the body failed, then a hook after it

    def test_a_stack_without_a_line_of_the_project_says_nothing(self):
        self.assertIsNone(self.stopped([]))


@unittest.skipUnless(shutil.which("node"), "node is not installed, so the node runner cannot run here")
class NodeHookTests(unittest.TestCase):
    def test_only_a_test_whose_body_fails_proves_the_change(self):
        with Env() as e:
            r = e.repo({"package.json": json.dumps({"name": "x", "type": "module", "scripts": {"test": "node --test test/"}}),
                        "fee.mjs": "export const fee = () => 0;\n", "test/old.test.mjs": "import 'node:test';\n"})
            edit(r, {"fee.mjs": "export const fee = () => 2;\n", "test/fee.test.mjs": """
                import assert from "node:assert/strict";
                import { before, beforeEach, describe, test } from "node:test";
                import { fee } from "../fee.mjs";

                describe("each", () => {
                  beforeEach(() => { assert.equal(fee(), 2); });
                  test("in each", () => { assert.ok(fee); });
                });
                describe("all", () => {
                  before(() => { assert.equal(fee(), 2); });
                  test("in all", () => { assert.ok(fee); });
                });
                test("body", () => { assert.equal(fee(), 2); });
                """})
            rc, out, err = dev(r, "prove", "--json", "--runs", "1")
            self.assertEqual(0, rc, out + err)
            self.assertEqual({"each > in each": testx._SETUP_STOPPED, "all > in all": testx._SETUP_STOPPED,
                              "body": "proves the change"},
                             {t["id"].partition("::")[2]: t["verdict"] for t in json.loads(out)["tests"]})


JAVA = """
    class FeeTest {
      static void ready() { assertEquals(5, 6); }
      @Order(1) @BeforeEach
      void prepare() { ready(); }
      @Test void costsTwo() { ready(); }
      @Test void isFree() { assertTrue(true); }
    }
    """


class JUnitHookTests(Folder):
    def case(self, name, *frames, runner="maven"):
        top = self.folder({"src/test/java/com/acme/FeeTest.java": JAVA})
        body = "org.opentest4j.AssertionFailedError: expected: <1> but was: <2>\n" + "".join(
            f"\tat {x}\n" for x in ("org.junit.jupiter.api.AssertionUtils.fail(AssertionUtils.java:39)",) + frames)
        case, = testx.parse_junit(f'<testsuite><testcase name="{name}" classname="com.acme.FeeTest">'
                                  f'<failure message="x" type="org.opentest4j.AssertionFailedError">'
                                  f"<![CDATA[{body}]]></failure></testcase></testsuite>", top, top, runner)
        return case

    def test_a_failure_in_a_method_the_framework_calls_is_told_from_the_test_s(self):
        ready, hook = "com.acme.FeeTest.ready(FeeTest.java:2)", "com.acme.FeeTest.prepare(FeeTest.java:4)"
        for runner in ("maven", "gradle"):
            with self.subTest(runner):
                self.assertEqual("setup", self.case("isFree", ready, hook, runner=runner).get("stopped"))
                body = self.case("costsTwo", ready, "com.acme.FeeTest.costsTwo(FeeTest.java:5)", runner=runner)
                self.assertEqual((None, "assertion"), (body.get("stopped"), body["failure"]))

    def test_a_before_all_failure_is_the_class_s_and_stops_its_tests(self):
        for runner, name, sep in (("maven", "", "#"), ("gradle", "initializationError", "."),
                                  ("gradle", "executionError", ".")):
            with self.subTest(runner, name=name):
                case = self.case(name, "com.acme.FeeTest.prepare(FeeTest.java:4)", runner=runner)
                self.assertEqual("com.acme.FeeTest", case["id"])
                self.assertEqual("setup", testx._cover({"cases": [case], "crash": False}, "x",
                                                       f"com.acme.FeeTest{sep}isFree")[0])


AROUND = """
    import unittest
    import fee


    def setUpModule():
        fee.fee(1)


    class T(unittest.TestCase):
        def check(self):
            self.assertEqual(fee.fee(1), 2)

        def test_cleanup(self):
            self.addCleanup(self.check)

        def test_cleanup_without_a_frame(self):
            self.addCleanup(self.assertEqual, fee.fee(1), 2)

        def test_body(self):
            self.addCleanup(self.check)
            self.check()


    class S(unittest.TestCase):
        def setUp(self):
            self.assertEqual(fee.fee(1), 2)

        def test_set_up(self):
            self.assertTrue(fee)
    """
FEE = {".gitignore": "__pycache__/\n", "fee.py": "def fee(n):\n    return 0\n", "tests/__init__.py": "",
       "tests/test_old.py": "import unittest\n"}


def proven(files, change="def fee(n):\n    return 2\n", base=FEE):
    with Env() as e:
        r = e.repo(base)
        edit(r, {"fee.py": change, **files})
        rc, out, err = dev(r, "prove", "--json", "--runs", "1")
        if not out.strip():
            raise AssertionError(err)
        return {t["id"].rpartition("." if "::" not in t["id"] else "::")[2]: t["verdict"] for t in json.loads(out)["tests"]}


class UnittestAroundTests(unittest.TestCase):
    ROUND = {"test_cleanup": testx._SETUP_STOPPED, "test_cleanup_without_a_frame": testx._SETUP_STOPPED,
             "test_body": "proves the change", "test_set_up": testx._SETUP_STOPPED}

    def test_a_cleanup_that_fails_is_no_failure_of_the_body(self):
        self.assertEqual(self.ROUND, proven({"tests/test_fee.py": AROUND}))

    def test_a_module_set_up_that_fails_stops_every_test_of_it(self):
        found = proven({"tests/test_fee.py": AROUND.replace("fee.fee(1)\n\n\n", "assert fee.fee(1) == 2\n\n\n", 1)})
        self.assertEqual({testx._SETUP_STOPPED}, set(found.values()))

    @unittest.skipUnless(importlib.util.find_spec("pytest"), "the Python that runs this suite has no pytest")
    def test_pytest_runs_them_inside_the_call_and_they_still_count_as_around_it(self):
        base = dict(FEE, **{"pytest.ini": "[pytest]\npythonpath = .\n"})
        self.assertEqual(self.ROUND, proven({"tests/test_fee.py": AROUND}, base=base))


GROUPS = """
    import asyncio
    import unittest
    import fee


    async def costs_two():
        assert fee.fee(1) == 2


    async def together():
        async with asyncio.TaskGroup() as group:
            group.create_task(costs_two())


    class T(unittest.IsolatedAsyncioTestCase):
        async def test_body(self):
            async with asyncio.TaskGroup() as group:
                group.create_task(costs_two())

        async def test_cleanup(self):
            self.addAsyncCleanup(together)


    class S(unittest.TestCase):
        def setUp(self):
            asyncio.run(together())

        def test_set_up(self):
            self.assertTrue(fee)
    """


@unittest.skipIf(sys.version_info < (3, 11), "asyncio.TaskGroup and exception groups need Python 3.11")
class ExceptionGroupTests(unittest.TestCase):
    # a task group raises its tasks' failures as a group, whose traceback is printed as a tree: `  |   File …`
    ROUND = {"test_body": "proves the change", "test_cleanup": testx._SETUP_STOPPED, "test_set_up": testx._SETUP_STOPPED}

    def test_a_task_that_fails_in_the_body_fails_the_body(self):
        self.assertEqual(self.ROUND, proven({"tests/test_fee.py": GROUPS}))

    @unittest.skipUnless(importlib.util.find_spec("pytest"), "the Python that runs this suite has no pytest")
    def test_pytest_tells_them_apart_too(self):
        base = dict(FEE, **{"pytest.ini": "[pytest]\npythonpath = .\n"})
        self.assertEqual(self.ROUND, proven({"tests/test_fee.py": GROUPS}, base=base))


class PytestAroundTests(Folder):
    def stopped(self, body):
        top = self.folder({"tests/test_fee.py": AROUND})
        case, = testx.parse_junit(f'<testsuite><testcase classname="tests.test_fee.T" name="test_body"><failure message="x">'
                                  f"{body}</failure></testcase></testsuite>", top, top, "pytest")
        return case.get("stopped")

    def test_the_traceback_names_the_function_that_failed(self):
        self.assertEqual("setup", self.stopped("    def setUp(self):\n&gt;       assert 0\ntests/test_fee.py:3: AssertionError"))
        self.assertIsNone(self.stopped("    def test_body(self):\n&gt;       self.check()\n\ntests/test_fee.py:18: \n"
                                       "    def check(self):\n&gt;       assert 0"))
        self.assertEqual("setup", self.stopped("tests/test_fee.py:9: in check\n    assert 0"))
        self.assertIsNone(self.stopped("tests/test_fee.py:9: AssertionError"))  # --tb=line names no function


if __name__ == "__main__":
    unittest.main()
