# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""`dev dead`: dead and copied code, each kind with a live twin that must stay silent. Small git repositories in
temporary folders. Run: python3 -m unittest tests.test_dead"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)
from devkit import asfound, core, dead, gates, hooks  # noqa: E402
from test_flow_decisions import dev  # noqa: E402

APP = "from lockers import fees\n\nprint(fees.late(3))\n"
FEES = "def late(days):\n    return days * 2\n"


class DeadRepo(unittest.TestCase):
    """A project of parcel lockers whose first commit is on main; what a test writes after it is the change."""
    START = {"lockers/__init__.py": "", "lockers/fees.py": FEES, "run.py": APP}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(os.path.realpath(tmp.name)) / "lockers"
        self.top.mkdir()
        self.write(self.START)
        core.git(self.top, "init", "-q", "-b", "main")
        self.commit("start")
        here = os.getcwd()
        self.addCleanup(os.chdir, here)
        os.chdir(self.top)

    def write(self, files):
        for rel, text in files.items():
            f = self.top / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(text)

    def commit(self, said="more"):
        core.git(self.top, "add", "-A")
        core.git(self.top, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", said)

    def found(self, *args):
        """(exit code, {(kind, name): finding}) of `dev dead --json`."""
        rc, out, err = dev("dead", "--json", *args)
        self.assertTrue(out.strip(), err)
        self.data = json.loads(out)
        return rc, {(x["kind"], x["name"]): x for x in self.data["findings"]}

    def sure(self, files, *args):
        """The sure findings once these files are written, as sorted (kind, name)."""
        self.write(files)
        return sorted(k for k, x in self.found(*args)[1].items() if x["sure"] == "sure")


class PythonTests(DeadRepo):
    def test_a_new_function_nothing_uses_fails_and_a_used_one_does_not(self):
        self.write({"lockers/fees.py": FEES + "\n\ndef early(days):\n    return early(days - 1)\n",
                    "lockers/size.py": "def small(x):\n    return x < 3\n", "run.py": APP + "from lockers import size\n"
                    "size.small(1)\n"})
        rc, got = self.found()
        self.assertEqual((rc, list(got)), (1, [("unused-function", "early")]))
        x = got[("unused-function", "early")]
        self.assertEqual((x["file"], x["line"], x["sure"]), ("lockers/fees.py", 5, "sure"))
        self.assertIn("early", x["check"])

    def test_nothing_is_said_of_dead_code_that_was_there_before(self):
        self.write({"lockers/old.py": "def _gone():\n    return 1\n"})
        self.commit()
        self.write({"lockers/fees.py": FEES + "\n\nRATE = 2\n", "run.py": APP + "print(fees.RATE)\n"})
        self.assertEqual(self.found(), (0, {}))
        self.assertEqual(self.found("--all")[0], 0)
        self.assertIn(("unused-function", "_gone"), self.found("--all")[1])

    def test_a_change_that_takes_the_last_use_away_owns_what_it_leaves(self):
        self.write({"run.py": "print(3)\n"})
        rc, got = self.found()
        self.assertEqual((rc, list(got)), (1, [("unused-function", "late")]))

    def test_a_name_in_a_string_a_template_or_a_configuration_file_is_used(self):
        names = ("by_getattr", "by_config", "by_template", "by_entry")
        code = "".join(f"\n\ndef {n}():\n    return 1\n" for n in (*names, "by_nobody"))
        self.assertEqual(self.sure({
            "lockers/fees.py": FEES + code, "run.py": APP + "getattr(fees, 'by_getattr')()\n",
            "jobs.yml": "job: lockers.fees:by_config\n", "page.html": "<p>{{ by_template }}</p>\n",
            "app.toml": "[scripts]\nfees = 'lockers.fees:by_entry'\n"}), [("unused-function", "by_nobody")])

    def test_what_a_decorator_registers_is_used_and_a_plain_wrapper_is_not_a_registration(self):
        self.assertEqual(self.sure({"lockers/fees.py": FEES + "import functools\nfrom web import app\n\n\n"
                                    "@app.route('/fees')\ndef page():\n    return 1\n\n\n"
                                    "@functools.lru_cache()\ndef cached():\n    return 1\n"}),
                         [("unused-function", "cached")])

    def test_a_name_built_at_run_time_is_never_sure(self):
        self.write({"lockers/fees.py": FEES + "\n\ndef on_open(x):\n    return x\n\n\ndef off_open(x):\n    return x\n",
                    "run.py": APP + "kind = 'open'\nprint(getattr(fees, f'on_{kind}'))\n"})
        got = self.found()[1]
        self.assertEqual({n: x["sure"] for (_, n), x in got.items()}, {"on_open": "likely", "off_open": "sure"})
        self.assertIn("run.py:5", got[("unused-function", "on_open")]["why"])

    def test_a_comment_or_a_document_that_names_it_makes_it_likely(self):
        self.write({"lockers/fees.py": FEES + "\n\ndef early(x):\n    return x\n", "guide.md": "Call `early` first.\n"})
        rc, got = self.found()
        self.assertEqual((rc, got[("unused-function", "early")]["sure"]), (0, "likely"))
        self.assertIn("guide.md", got[("unused-function", "early")]["why"])

    def test_a_public_name_of_a_library_is_likely_and_a_private_one_is_sure(self):
        self.write({"pyproject.toml": "[build-system]\nrequires = []\n",
                    "lockers/fees.py": FEES + "\n\ndef early(x):\n    return x\n\n\ndef _late(x):\n    return x\n"})
        self.assertEqual({n: x["sure"] for (_, n), x in self.found()[1].items()}, {"early": "likely", "_late": "sure"})

    def test_code_only_tests_use_is_told_and_fails_nothing(self):
        self.write({"lockers/fees.py": FEES + "\n\ndef early(x):\n    return x\n",
                    "tests/test_fees.py": "from lockers import fees\n\n\ndef test_early():\n    assert fees.early(1) == 1\n"})
        rc, got = self.found()
        self.assertEqual((rc, {k: x["sure"] for k, x in got.items()}), (0, {("test-only", "early"): "likely"}))

    def test_a_same_name_in_another_file_does_not_keep_a_private_function(self):
        self.assertEqual(self.sure({"lockers/a.py": "def _fmt(x):\n    return x\n",
                                    "lockers/b.py": "def _fmt(x):\n    return x\n\n\nprint(_fmt(1))\n",
                                    "run.py": APP + "import lockers.a, lockers.b\nprint(lockers.a, lockers.b)\n"}),
                         [("unused-function", "_fmt")])

    def test_classes_methods_constants_and_inner_functions(self):
        self.assertEqual(self.sure({"lockers/fees.py": FEES + """
import json

LIMIT = 3
USED = 4


class Bill:
    def total(self):
        return self._sum() + USED

    def _sum(self):
        def add(a):
            return a

        def drop(a):
            return a
        return add(1)

    def _tax(self):
        return 2


class Plain:
    pass


class Page(json.JSONEncoder):
    def default(self, o):
        return o

    def _hook(self):
        return 1
""", "run.py": APP + "print(fees.Bill().total())\n"}),
                         [("unused-class", "Plain"), ("unused-constant", "LIMIT"), ("unused-function", "Bill._sum.drop"),
                          ("unused-method", "Bill._tax")])

    def test_inner_functions_handed_on_all_at_once_are_used(self):
        body = "    def door(a):\n        return a\n    return "
        self.assertEqual(self.sure({"run.py": APP + f"\n\ndef kept():\n{body}dict(**locals())\n\n\ndef lost():\n{body}1\n"
                                                    "kept(), lost()\n"}), [("unused-function", "lost.door")])

    def test_a_framework_file_and_a_file_a_configuration_loads_keep_their_names(self):
        self.assertEqual(self.sure({
            "lockers/migrations/0001_start.py": "def upgrade():\n    return 1\n\n\nrevision = '1'\n",
            "lockers/settings.py": "DEBUG = True\n", "conftest.py": "def pytest_configure(config):\n    return 1\n",
            "site_hook.py": "def on_page(x):\n    return x\n", "site.yml": "hooks: [site_hook.py]\n",
            "tests/test_x.py": "import pytest\n\npytestmark = pytest.mark.slow\n\n\nclass TestX:\n    def test_a(self):\n"
                               "        assert 1 == 1 * 1\n"}), [])

    def test_unused_imports(self):
        self.assertEqual(self.sure({"lockers/fees.py": """from __future__ import annotations
import os
import json
import re  # noqa: F401
import readline
from decimal import Decimal
from datetime import (
    date,
    time as clock,
)
from typing import List
try:
    import fast
except ImportError:
    fast = None


def late(days: "List[int]"):
    return json.dumps(days)
""", "run.py": APP + "print(fees.Decimal)\n"}), [("unused-import", "clock"), ("unused-import", "date"),
                                                  ("unused-import", "os")])

    def test_the_import_a_change_leaves_without_a_use_is_its_own(self):
        self.write({"lockers/fees.py": "import math\n\n\ndef late(days):\n    return math.ceil(days)\n"})
        self.commit()
        self.assertEqual(self.sure({"lockers/fees.py": "import math\n\n\ndef late(days):\n    return days\n"}),
                         [("unused-import", "math")])

    def test_code_that_can_never_run(self):
        self.write({"lockers/fees.py": """def late(days):
    if False:
        days = 1
    while True:
        if days:
            break
    for x in range(days):
        continue
        print("after continue")
    if days:
        return 1
    try:
        return days
    finally:
        print("runs")


def nothing():
    return
    yield


def stop(x):
    raise ValueError(x)
    print("after raise")


def forever():
    while True:
        late(1)
    print("after the loop")
""", "run.py": APP + "fees.nothing(), fees.stop(1), fees.forever()\n"})
        self.assertEqual([x["line"] for x in self.found()[1].values()], [3, 9, 25, 31])


class OtherLanguageTests(DeadRepo):
    def test_javascript_and_typescript(self):
        self.assertEqual(self.sure({
            "package.json": '{"name": "lockers", "private": true}',
            "web/fees.ts": """import { rate, size as wide } from "./rates";
import type { Locker } from "./rates";
import * as all from "./rates";
export function late(days: number): number { return days * rate; }
export function early(days: number): number { return days; }
export const doors = (): Locker[] => [];
function helper() { return 1; }
function used() { return `${inside()}`; }
function inside() { return 2; }
const LIMIT = 3;
export default function Page() { return used(); }
class Box {
  private open() { return 1; }
  private shut() { return this.open(); }
}
export { helper2 };
function helper2() { return new Box(); }
""", "web/rates.ts": "export const rate = 2;\nexport const size = 3;\nexport interface Locker { id: string }\n",
            "web/main.ts": 'import { late, doors } from "./fees";\nlate(1); doors();\n'}),
            [("unused-constant", "LIMIT"), ("unused-export", "early"), ("unused-export", "helper2"),
             ("unused-function", "helper"), ("unused-import", "all"), ("unused-import", "wide"), ("unused-method", "shut")])

    def test_routes_barrels_and_published_packages_keep_their_exports(self):
        code = "export function GET() { return 1; }\n"
        self.assertEqual(self.sure({"package.json": '{"name": "lockers", "private": true, "dependencies": {"next": "16"}}',
                                    "app/fees/page.ts": code.replace("GET", "metadata"), "app/fees/route.ts": code,
                                    "web/fees.ts": "export const rate = 1;\n",
                                    "web/index.ts": 'export * from "./fees";\n',
                                    "kit/package.json": '{"name": "kit", "main": "a.js"}',
                                    "kit/a.js": "export function open() { return 1; }\n"}), [])
        self.assertEqual(self.sure({"package.json": '{"name": "lockers", "private": true}',
                                    "app/fees/page.ts": code.replace("GET", "metadata")}), [("unused-export", "GET"),
                                                                                              ("unused-export", "metadata")])

    def test_code_after_a_return_in_javascript(self):
        self.write({"web.js": """export default function a(x) {
  if (x)
    return 1;
  switch (x) { case 1: return 2; case 2: return 3; default: }
  const f = () => { return () =>
    x === 1 &&
    x; };
  if (f) { return x; function hoisted() { return 1; } }
  if (f) { return x
  }
  if (f) { throw new Error("no"); x = hoisted(); }
  return {
    a: 1,
  };
  x = 2;
}
function b(x) {
  if (false) { x(); }
  return x
  b(1)
}
b(2);
"""})
        self.assertEqual([x["line"] for x in self.found()[1].values() if x["sure"] == "sure"], [11, 15, 18, 20])

    def test_java_kotlin_php_go_and_csharp(self):
        self.assertEqual(self.sure({
            "src/Fees.java": """package a;
import java.util.List;
import java.util.Map;
public class Fees extends Base {
  private static final int LIMIT = 3;
  private int used(List<String> x) { return 1; }
  private int gone(int x) { if (x > 1) { return x; } return gone(2); }
  @EventListener
  private void heard(int x) { used(null); }
  private void readObject(java.io.ObjectInputStream in) { }
}
""", "src/Fees.kt": "import a.b.getValue\nimport a.b.Box\nprivate fun gone2(x: Int): Int = x\nprivate fun kept(x: Int) = x\n"
                    "class Page : Base() { val a = kept(1) }\n",
            "src/Doors.kt": "private fun gone6(x: Int) =\n    x\nprivate const val WIDE = 2\nclass Door(val x: Int)\n"
                            "class Two(val x: Int) { val y = Door(WIDE) }\nval z = Two(1)\n",
            "src/fees.php": """<?php
use A\\Gone;
use A\\Kept;
class Fees extends Base {
  private function used() { return new Kept(); }
  private function gone3() { return $this->USED(); }
  private function __clone() { }
}
""", "go.mod": "module lockers\n",
            "fees/fees.go": """package fees

func gone4(x int) int {
	return x
}

func kept4(x int) int {
	if x > 1 {
		return x
	}
	panic("no")
}

type width int

type door struct{ w width }

var wide width = 3

func Late(d door) int { return kept4(int(d.w) + int(wide)) }
""", "src/Fees.cs": """class Fees : Base {
  private int Gone5(int x) { return x; }
  private int Kept5(int x) { return Local(); int Local() { return Kept5(1); } }
  [OnOpen]
  private void Heard5() { }
}
"""}), [("unused-constant", "LIMIT"), ("unused-function", "gone2"), ("unused-function", "gone4"), ("unused-function", "gone6"),
        ("unused-import", "Box"),
        ("unused-import", "Gone"), ("unused-import", "Map"), ("unused-method", "Gone5"), ("unused-method", "Kept5"),
        ("unused-method", "gone"), ("unused-method", "gone3")])

    def test_a_file_nobody_imports_is_likely_and_an_entry_point_is_not_told(self):
        self.write({"lockers/lonely.py": "RATE = 1\n", "job.py": "RATE = 1\nif __name__ == '__main__':\n    print(RATE)\n"})
        rc, got = self.found()
        self.assertEqual(got[("unused-file", "lonely.py")]["sure"], "likely")
        self.assertNotIn(("unused-file", "job.py"), got)

    def test_generated_code_is_left_alone(self):
        self.assertEqual(self.sure({"lockers/client.py": "# Code generated by tool. DO NOT EDIT.\nimport os\n\n\ndef _x():\n"
                                                         "    return 1\n"}), [])


class CopyTests(DeadRepo):
    BLOCK = "\n".join(f"    size_{i} = days * {i} + width_{i}(days, {i}, 'door{i}')" for i in range(14))

    def test_a_copied_block_is_found_whatever_its_white_space_and_comments(self):
        self.write({"lockers/fees.py": FEES + f"\n\ndef a(days):\n{self.BLOCK}\n    return size_1\n"})
        self.commit()
        again = self.BLOCK.replace(" + ", "  +  # again\n        ").replace("days * ", "days*")
        self.write({"lockers/doors.py": f"def b(days):\n    x = 1\n{again}\n    return x\n"})
        dup = [x for x in self.found("--duplicates")[1].values() if x["kind"] == "duplicate"]
        self.assertEqual([(x["file"], x["line"]) for x in dup], [("lockers/doors.py", 3)])
        self.assertEqual(dup[0]["end"], 3 + 2 * 14 - 1)
        self.assertIn("lockers/fees.py:6-", dup[0]["why"])
        self.assertEqual([x for x in self.found()[1] if x[0] == "duplicate"], [])

    def test_a_block_that_differs_or_is_short_is_no_copy(self):
        self.write({"lockers/fees.py": FEES + f"\n\ndef a(days):\n{self.BLOCK}\n",
                    "lockers/doors.py": f"def b(days):\n{self.BLOCK.replace('days', 'hours')}\n",
                    "lockers/short.py": "def c(days):\n" + "\n".join(self.BLOCK.split("\n")[:5]) + "\n"})
        self.assertEqual([x for x in self.found("--duplicates")[1] if x[0] == "duplicate"], [])


class AcceptTests(DeadRepo):
    LONE = "\n\ndef early(days):\n    return days\n"

    def setUp(self):
        super().setUp()
        self.write({"lockers/fees.py": FEES + self.LONE})
        self.id = self.found()[1][("unused-function", "early")]["id"]

    def test_two_runs_agree_and_an_edit_elsewhere_keeps_the_id(self):
        first = self.found("--all", "--duplicates")
        self.assertEqual(self.found("--all", "--duplicates"), first)
        self.write({"lockers/fees.py": "import math\n\n\nX = math.pi\nprint(X)\n" + FEES + self.LONE})
        self.assertEqual(self.found()[1][("unused-function", "early")]["id"], self.id)

    def test_a_reason_accepts_one_finding_and_a_missing_one_or_an_unknown_id_is_refused(self):
        self.assertEqual(dev("dead", "--accept", f"{self.id}: ")[0], 2)
        self.assertEqual(dev("dead", "--accept", "00000000: a plugin calls it")[0], 2)
        self.assertFalse((self.top / dead.ACCEPTED).exists())
        self.assertEqual(dev("dead", "--accept", f"{self.id}: a plugin calls it")[0], 0)
        self.assertEqual(self.found(), (0, {}))
        self.assertEqual([x["accepted"] for x in self.data["accepted"]], ["a plugin calls it"])

    def test_an_acceptance_ends_when_its_code_changes_or_goes_away(self):
        dev("dead", "--accept", f"{self.id}: a plugin calls it")
        self.write({"lockers/fees.py": FEES + self.LONE.replace("return days", "return days + 1")})
        rc, got = self.found()
        self.assertEqual((rc, list(got)), (1, [("unused-function", "early")]))
        self.assertEqual([x["what"] for x in self.data["ended"]], ["its code changed"])
        self.write({"lockers/fees.py": FEES})
        self.assertEqual(self.found()[0], 0)
        self.assertEqual([x["id"] for x in self.data["ended"]], [self.id])
        dev("dead", "--prune")
        self.assertEqual(dead.accepted(self.top), {})

    def test_a_baseline_accepts_the_old_code_and_not_the_change(self):
        self.write({"lockers/old.py": "def _gone():\n    return 1\n"})
        core.git(self.top, "checkout", "-q", "--", "lockers/fees.py")
        self.commit()
        self.write({"lockers/fees.py": FEES + self.LONE})
        self.assertEqual(dev("dead", "--baseline")[0], 2)
        self.assertEqual(dev("dead", "--baseline", "--why", "it was there when we started")[0], 0)
        kept = dead.accepted(self.top).values()
        self.assertIn("_gone", [x["name"] for x in kept])
        self.assertIn("unused-file", [x["kind"] for x in kept])
        self.assertNotIn("early", [x["name"] for x in kept])
        self.assertEqual(self.found()[0], 1)
        self.assertEqual(self.data["ended"], [])

    def test_paths_limit_the_answer(self):
        self.write({"lockers/other.py": "def _alone():\n    return 1\n"})
        self.assertEqual([k for k in self.found("lockers/other.py")[1] if k[0] == "unused-function"],
                         [("unused-function", "_alone")])


class ToolTests(DeadRepo):
    def test_a_tool_the_project_configures_decides_for_what_it_covers(self):
        self.write({"package.json": '{"name": "lockers", "private": true, "devDependencies": {"knip": "5"}}',
                    "web/a.ts": "import { x } from './b';\nexport const lone = 1;\n", "web/b.ts": "export const x = 1;\n"})
        rc, got = self.found()
        self.assertEqual(self.data["tools"], ["knip"])
        self.assertEqual(got[("unused-export", "lone")]["sure"], "likely")
        self.assertIn("npx knip", got[("unused-export", "lone")]["why"])
        self.assertEqual(got[("unused-import", "x")]["sure"], "sure")

    def test_the_answer_of_the_projects_ruff_replaces_devkits(self):
        ruff = self.top / ".venv" / "bin" / "ruff"
        self.write({"pyproject.toml": "[tool.ruff]\n", ".gitignore": ".venv\n", "lockers/fees.py": "import os\nimport re\n" + FEES})
        ruff.parent.mkdir(parents=True)
        row = {"filename": str(self.top / "lockers/fees.py"), "message": "`re` imported but unused", "location": {"row": 2}}
        ruff.write_text(f"#!/bin/sh\ncat <<'X'\n{json.dumps([row])}\nX\n")
        ruff.chmod(0o755)
        self.assertEqual(self.sure({}), [("unused-import", "re")])


class GateTests(DeadRepo):
    def gate(self, *files, written=None):
        return gates._dead_findings(str(self.top), [str(self.top / f) for f in files], written)

    def test_the_stop_hook_sends_back_sure_dead_code_of_the_turns_files_only(self):
        head = core.gitout(self.top, "rev-parse", "HEAD")
        self.write({"lockers/fees.py": FEES + "\n\ndef early(x):\n    return x\n", "lockers/b.py": "def _b():\n    return 1\n"})
        self.commit()  # a commit of the turn hides nothing
        said = dead.stop_gate(self.top, [str(self.top / "lockers/fees.py")], head)
        self.assertIn("lockers/fees.py:5 unused-function `early`", said)
        self.assertNotIn("lockers/b.py", said)
        self.assertIsNone(dead.stop_gate(self.top, [str(self.top / "run.py")], head))

    def test_the_stop_hook_reads_the_turns_edits_and_goes_quiet_once_the_code_is_used(self):
        log = self.top.parent / "turn.jsonl"
        log.write_text("\n".join(json.dumps(x) for x in (
            {"type": "user", "message": {"role": "user", "content": "add a fee"}},
            {"type": "assistant", "message": {"role": "assistant", "content": [
                {"type": "tool_use", "id": "t1", "name": "Edit", "input": {"file_path": str(self.top / "lockers/fees.py"),
                                                                          "old_string": "a", "new_string": "b"}}]}})) + "\n")
        data, sess = {"transcript_path": str(log), "cwd": str(self.top)}, {"top": str(self.top)}
        self.write({"lockers/fees.py": FEES + "\n\ndef early(x):\n    return x\n"})
        self.assertIn("`early`", hooks._dead_gate(data, sess) or "")
        self.write({"run.py": APP + "print(fees.early(1))\n"})
        self.assertIsNone(hooks._dead_gate(data, sess))

    def test_a_member_answers_for_the_lines_it_wrote(self):
        self.write({"lockers/fees.py": FEES + "\n\ndef early(x):\n    return x\n\n\ndef other(x):\n    return x\n"})
        path = os.path.realpath(self.top / "lockers/fees.py")
        got = self.gate("lockers/fees.py", written={path: (False, ["def early(x):\n    return x\n"])})
        self.assertEqual([f["rule"] for f in got], ["dead"])
        self.assertIn("`early`", got[0]["evidence"])
        self.assertNotIn("`other`", got[0]["evidence"])

    def test_the_gate_lets_the_work_through_when_its_time_is_up_or_the_reason_is_given(self):
        self.write({"lockers/fees.py": FEES + "\n\ndef early(x):\n    return x\n"})
        files = [str(self.top / "lockers/fees.py")]
        found = dead.added_by(self.top, files)
        self.assertEqual(len(found), 1)
        self.assertEqual(dead.added_by(self.top, files, seconds=0), [])
        dev("dead", "--accept", f"{found[0]['id']}: the next step calls it")
        self.assertEqual(dead.added_by(self.top, files), [])

    def test_what_is_only_likely_sends_nobody_back(self):
        self.write({"lockers/fees.py": FEES + "\n\ndef early(x):\n    return x\n", "guide.md": "Call `early`.\n"})
        self.assertEqual(self.gate("lockers/fees.py"), [])


class MapTests(DeadRepo):
    def test_the_map_counts_what_looks_dead_in_each_module(self):
        self.write({"lockers/fees.py": FEES + "\n\ndef _early(x):\n    return x\n"})
        rows = {m["name"]: m["dead"] for m in asfound.facts(self.top)["modules"]}
        self.assertEqual(sum(rows.values()), 1, rows)
        self.assertIn("Looks dead", asfound.render(asfound.facts(self.top)))


if __name__ == "__main__":
    unittest.main()
