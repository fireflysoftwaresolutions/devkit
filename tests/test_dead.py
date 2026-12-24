# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""`dev dead`: dead and copied code, each kind with a live twin that must stay silent. Small git repositories in
temporary folders. Run: python3 -m unittest tests.test_dead"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)
import _sandbox  # noqa: E402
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
                    "run.py": APP + "kind = 'open'\nprint(fees.table[f'on_{kind}'])\n"})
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
                                    "run.py": APP + "import lockers.a, lockers.b\nprint(lockers.a.__name__, lockers.b.__name__)\n"}),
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
                                                         "    return 1\n", "src/Api.java": "import a.Gone;\n" + "// a line\n" * 200 +
                                    "@jakarta.annotation.Generated(value = \"tool\")\nclass Api {\n}\n"}), [])


class ReachedOutOfSightTests(DeadRepo):
    """Code something reaches without writing its name: only likely, beside a twin that stays sure."""

    def level(self, files, *args):
        self.write(files)
        return {n: x["sure"] for (_, n), x in self.found(*args)[1].items()}

    def test_the_exports_of_a_module_handed_on_whole_are_likely_in_typescript(self):
        one = "export const tallDoor = 1;\n"
        for use in ("drizzle(1, { schema });", "for (const k in schema) run(schema[k]);", "run(...Object.values(schema));"):
            with self.subTest(use=use):
                self.assertEqual(self.level({"package.json": '{"name": "a", "private": true}', "web/schema.ts": one,
                                             "web/db.ts": f"import * as schema from './schema';\n{use}\n"}),
                                 {"tallDoor": "likely"})
        for line in ("const s = require('./schema');\nmodule.exports = { ...s };", "module.exports = require('./schema');",
                     "import('./schema.js').then(m => run(m));", "export * as schema from './schema';"):
            with self.subTest(line=line):
                self.assertEqual(self.level({"web/db.ts": line + "\n"}).get("tallDoor"), "likely")
        self.assertEqual(self.level({"web/db.ts": "import * as schema from './schema';\nrun(schema.doors);\n"}),
                         {"tallDoor": "sure"})

    def test_the_index_of_a_folder_handed_on_whole_is_likely(self):
        self.assertEqual(self.level({"package.json": '{"name": "a", "private": true}', "web/rules/index.ts":
                                     "export const tallDoor = 1;\n", "web/db.ts": "import * as all from './rules';\nrun(all);\n"}),
                         {"tallDoor": "likely"})

    def test_the_names_of_a_module_handed_on_whole_are_likely_in_python(self):
        rules = {"lockers/rules.py": "def by_size(x):\n    return x\n"}
        for use in ("from lockers import rules\ngetattr(rules, input())(1)\n",
                    "import inspect\nfrom lockers import rules as r\nprint(inspect.getmembers(r))\n",
                    "import lockers.rules\nprint(vars(lockers.rules))\n",
                    "import importlib\nm = importlib.import_module('lockers.rules')\nprint(m)\n",
                    "import importlib\nm = importlib.import_module(f'lockers.{input()}')\nprint(m)\n"):
            with self.subTest(use=use):
                self.assertEqual(self.level({**rules, "run.py": APP + use}).get("by_size"), "likely")
        self.assertEqual(self.level({**rules, "run.py": APP + "from unittest import mock\nfrom lockers import rules\n"
                                     "print(rules.other, mock.patch.object(rules, 'other'))\n"})["by_size"], "sure")

    def test_a_private_method_called_by_a_computed_name_is_likely(self):
        body = "    def _open(self):\n        return 1\n"
        code = "class Door:\n    def act(self, action):\n        return {}\n\n" + body
        run = {"run.py": APP + "from lockers import door\ndoor.Door().act('open')\n"}
        for call in ("getattr(self, f'_{action}')()", "getattr(self, '_' + action)()", "getattr(self, action)()",
                     "methodcaller(f'_{action}')(self)"):
            with self.subTest(call=call):
                self.assertEqual(self.level({**run, "lockers/door.py": code.format(call)}), {"Door._open": "likely"})
        plain = "class Door:\n" + body
        self.assertEqual(self.level({"lockers/door.py": plain, "run.py": APP + "from lockers import door\n"
                                     "getattr(door.Door(), f'_{input()}')()\n"}), {"Door._open": "likely"})
        self.assertEqual(self.level({"lockers/door.py": plain, "run.py": APP + "from lockers import door\n"
                                     "print(door.Door())  # not getattr(door, f'_{x}')\n"}), {"Door._open": "sure"})
        self.assertEqual(self.level({**run, "lockers/door.py": code.format("getattr(self, 'size')")}), {"Door._open": "sure"})
        self.assertEqual(self.level({"lockers/door.py": "", "run.py": APP, "web/box.ts": "export default class Box {\n"
                                     "  act(a: string) { return this[a](); }\n  private open() { return 1; }\n}\n"}),
                         {"open": "likely", "box.ts": "likely"})

    def test_an_annotation_over_several_lines_registers_the_method_under_it(self):
        java = """class Fees {
  @Scheduled(
      cron = "0 0 * * *",
      zone = "Europe/Madrid")
  private void nightly() { }

  void other() { log(
      "x"); }
  private void gone() { }
}
"""
        self.assertEqual({n: v for n, v in self.level({"src/Fees.java": java}).items() if n != "Fees"}, {"gone": "sure"})

    def test_an_unused_import_of_a_module_of_the_project_is_likely(self):
        self.assertEqual(self.level({"lockers/signals.py": "print('registers')\n", "lockers/fees.py":
                                     "import os\nfrom . import signals\n" + FEES}), {"signals": "likely", "os": "sure"})

    def test_an_acceptance_ends_when_only_the_indentation_of_python_changes(self):
        body = "def _late(x):\n    if x:\n        x = 1\n    x = 2\n"
        self.write({"lockers/fees.py": FEES + body})
        dev("dead", "--accept", f"{self.found()[1][('unused-function', '_late')]['id']}: a plugin calls it")
        self.assertEqual(self.found()[0], 0)
        self.write({"lockers/fees.py": FEES + body.replace("\n    x = 2", "\n        x = 2")})
        self.assertEqual(self.found()[0], 1)

    def test_the_gates_leave_out_a_very_large_file_and_say_so(self):
        big = "export default 1;\nfunction lone() { return 1; }\n" + "const a = { b: [1, 2, 3], c: 'text' };\n" * 15000
        self.write({"web/big.js": big, "lockers/fees.py": FEES + "\n\ndef _late(x):\n    return x\n"})
        files = [str(self.top / f) for f in ("web/big.js", "lockers/fees.py")]
        notes = []
        self.assertEqual([x["name"] for x in dead.added_by(self.top, files, notes=notes)], ["_late"])
        self.assertEqual(len(notes), 1)
        self.assertIn("not checked: web/big.js", notes[0])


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

    def test_two_copies_of_one_block_in_a_file_have_an_id_each(self):
        self.write({"lockers/a.py": f"def a(days):\n{self.BLOCK}\n    return size_1\n", "lockers/doors.py":
                    f"b = 1\nif b:\n{self.BLOCK}\n    x = 1\nwhile b:\n{self.BLOCK}\n    y = 2\n"})
        self.found("--all", "--duplicates")
        ids = [x["id"] for x in self.data["findings"] if x["kind"] == "duplicate"]
        self.assertEqual((len(ids), len(set(ids))), (2, 2))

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

    def test_a_configured_ruff_is_named_and_its_own_exceptions_are_respected(self):
        self.write({"pyproject.toml": "[tool.ruff]\n", "lockers/fees.py": "import os\n" + FEES})
        got = self.found()[1][("unused-import", "os")]
        self.assertEqual(got["sure"], "sure")
        self.assertIn("ruff check --select F401", got["why"])
        self.write({"pyproject.toml": "[tool.ruff.lint.per-file-ignores]\n'lockers/*' = ['F401']\n"})
        self.assertEqual(self.found()[1][("unused-import", "os")]["sure"], "likely")


class SameAnswerTests(unittest.TestCase):
    """One tree, one answer, to the byte: whoever asks, wherever, and with whatever else is installed."""
    FILES = {
        "lockers/__init__.py": "", "run.py": APP, "guide.md": "Call `early` first. A caf\u00e9.\n",
        "lockers/fees.py": "import os\nimport re\n" + FEES + "\n\ndef early(x):\n    return x\n\n\ndef _late(x):\n    return "
                           "f'{x} {_late(x)}'\n\n\ndef on_open(x):\n    return x\n\n\nclass Bill:\n    def _tax(self):\n"
                           "        return f\"\"\"\n{self}\n\"\"\"\n        return 1\n",
        "lockers/new.py": "def pick(x):\n    match x:\n        case 1:\n            return 2\n",
        "lockers/quotes.py": "def quoted(x):\n    return f'{x['a']}'\n",
        "lockers/doors.py": "def handle(kind):\n    return globals()[f'on_{kind}']\n",
        "web/a.ts": "import { b, c } from './b';\nexport const caf\u00e9 = 1;\nexport const lone = 1;\nfunction gone() { return b; }\n",
        "web/b.ts": "export const b = 1;\nexport const c = 2;\nexport function deep() { return 1; b(); }\n",
        "src/Fees.java": "package a;\nimport java.util.Map;\nclass Fees {\n  private int gone(int x) { return 1; }\n}\n",
        "one.py": f"def a(days):\n{CopyTests.BLOCK}\n    return size_1\n",
        "two.py": f"def b(days):\n    x = 1\n{CopyTests.BLOCK}\n    return x\n", "pyproject.toml": "[tool.ruff]\n"}
    CALL = "import sys; sys.path.insert(0, {lib!r}); from devkit import cli; sys.exit(cli.main(sys.argv[1:]))"

    def repo(self, base, names):
        top = Path(base) / "lockers"
        for rel in names:
            (top / rel).parent.mkdir(parents=True, exist_ok=True)
            (top / rel).write_text(self.FILES[rel], encoding="utf-8")
        core.git(top, "init", "-q", "-b", "main")
        for args in (("add", "pyproject.toml", "run.py"), ("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "s")):
            core.git(top, *args)
        return top

    def test_every_way_of_asking_gives_the_same_bytes(self):
        with tempfile.TemporaryDirectory() as d:
            d = os.path.realpath(d)
            one, two = self.repo(f"{d}/x", sorted(self.FILES)), self.repo(f"{d}/y/deeper", sorted(self.FILES, reverse=True))
            (two / ".git" / "info" / "exclude").write_text("web/\n")  # what one clone ignores
            tools = Path(d) / "tools"
            tools.mkdir()
            (tools / "ruff").write_text("#!/bin/sh\necho '[]'\n")
            (tools / "ruff").chmod(0o755)
            conf = Path(d) / "gitconfig"
            conf.write_text(f"[diff]\n\tnoprefix = true\n\trenames = false\n\talgorithm = histogram\n\tcontext = 9\n"
                            f"[core]\n\texcludesFile = {d}/ignored\n\tquotepath = true\n[grep]\n\tpatternType = perl\n")
            (Path(d) / "ignored").write_text("web/\n")
            other = "/usr/bin/python3" if os.path.exists("/usr/bin/python3") else sys.executable
            ways = {"plain": (sys.executable, one, {"PYTHONHASHSEED": "0"}), "another hash seed": (sys.executable, one, {"PYTHONHASHSEED": "7"}),
                    "a third hash seed": (sys.executable, one, {"PYTHONHASHSEED": "4242"}),
                    "another clone, its files written in another order": (sys.executable, two, {}),
                    "the C locale": (sys.executable, one, {"LC_ALL": "C", "LANG": "C", "PYTHONUTF8": "0", "PYTHONCOERCECLOCALE": "0"}),
                    "a Latin-1 locale": (sys.executable, one, {"LC_ALL": "en_NZ.ISO8859-1", "PYTHONUTF8": "0"}),
                    "a subfolder": (sys.executable, one / "web", {}), "the system's Python": (other, one, {}),
                    "its own git settings": (sys.executable, one, {"GIT_CONFIG_GLOBAL": str(conf)}),
                    "a ruff on this machine": (sys.executable, one, {"PATH": f"{tools}{os.pathsep}{os.environ['PATH']}"})}
            for args in ((), ("--all", "--duplicates"), ("--duplicates",)):
                seen = {}
                for name, (python, cwd, extra) in ways.items():
                    p = subprocess.run([python, "-c", self.CALL.format(lib=str(Path(dead.__file__).parents[1])), "dead", "--json", *args],
                                       cwd=str(cwd), env=_sandbox.env(**extra), capture_output=True, timeout=120)
                    seen[name] = (p.returncode, p.stdout, p.stderr if not p.stdout else b"")
                kinds = {x["kind"] for x in json.loads(seen["plain"][1])["findings"]}
                self.assertTrue({"unused-function", "unused-import", "unused-export", "unreachable", "unused-method"} <= kinds, kinds)
                for name, got in seen.items():
                    with self.subTest(way=name, args=args):
                        self.assertEqual(got, seen["plain"])


class ProofTests(DeadRepo):
    """Sure needs every file of the repository read: what devkit cannot read makes it likely."""

    def one(self, **files):
        self.write({"lockers/fees.py": FEES + "\n\ndef early_bird(x):\n    return x\n", **files})
        return self.found()[1].get(("unused-function", "early_bird"), {"sure": "used"})["sure"]

    def test_a_file_that_cannot_be_read_makes_what_it_could_name_likely(self):
        self.assertEqual(self.one(), "sure")
        self.write({"lockers/secret.py": "x = 1\n"})
        (self.top / "lockers/secret.py").chmod(0)
        self.addCleanup((self.top / "lockers/secret.py").chmod, 0o644)
        self.assertEqual(self.one(), "likely")

    def test_code_in_syntax_devkit_does_not_know_still_counts_as_a_use(self):
        self.assertEqual(self.one(**{"lockers/odd.py": "from lockers.fees import early_bird\nmatch 1:\n  case ((\n"}), "used")

    def test_a_name_after_an_escape_or_in_a_wide_or_binary_file_is_found(self):
        for name, data in (("a.json", b'{"run": "\\nearly_bird()"}'), ("b.rc", "call early_bird".encode("utf-16")),
                           ("c.bin", b"\0\1early_bird\0"), ("d.min.js", b"early_bird()"), ("e.svg", b"<svg onload='early_bird()'/>")):
            with self.subTest(file=name):
                self.write({"lockers/fees.py": FEES + "\n\ndef early_bird(x):\n    return x\n"})
                (self.top / name).write_bytes(data)
                self.assertNotIn(("unused-function", "early_bird"), self.found()[1])
                (self.top / name).unlink()

    def test_the_same_name_in_another_spelling_is_a_doubt(self):
        for spelled in ("early-bird", "earlyBird"):
            with self.subTest(spelled=spelled):
                self.assertEqual(self.one(**{"jobs.yml": f"run: {spelled}\n"}), "likely")

    def test_code_with_brackets_that_do_not_match_is_never_sure(self):
        code = "export default 1;\nfunction lone() { return 1; }\n"
        self.assertEqual(self.sure({"web/a.js": code}), [("unused-function", "lone")])
        self.assertEqual(self.sure({"web/a.js": code + "const a = (1];\n"}), [])

    def test_a_submodule_may_use_it(self):
        self.write({"lockers/fees.py": FEES + "\n\ndef early_bird(x):\n    return x\n"})
        head = core.gitout(self.top, "rev-parse", "HEAD")
        core.git(self.top, "update-index", "--add", "--cacheinfo", f"160000,{head},kit")
        self.assertEqual(self.found()[1][("unused-function", "early_bird")]["sure"], "likely")

    def test_every_finding_says_to_look_before_deleting(self):
        self.write({"lockers/fees.py": "import os\n" + FEES + "    print(1)\n\n\ndef early(x):\n    return x\n", "guide.md": "`early`\n",
                    "lockers/lonely.py": "RATE = 1\n"})
        got = self.found()[1]
        self.assertGreater(len(got), 3)
        for x in got.values():
            self.assertTrue(x["check"].startswith("Look before you delete it: "), x)
        self.assertEqual(dev("dead")[1].count("Look before you delete it: "), len(got))


class ConfigTests(DeadRepo):
    def config(self, text):
        self.write({dead.ACCEPTED: text})
        rc, out, err = dev("dead", "--json")
        return rc, err

    def test_a_broken_or_unknown_setting_is_an_error_with_its_line(self):
        ok = '"file": "a.py", "kind": "unused-import", "name": "x", "code": "1", "why": "w"'
        for text, line, words in (
                ('{"version": 1,\n "accepted": {\n}', 3, "JSON"), ('{"version": 1,\n "acepted": {}}', 2, "acepted"),
                ('{"version": 2}', 1, "version"), ('{"accepted": {}}', 1, "version"), ("[]", 1, "object"),
                ('{"version": 1,\n "leave_out": "docs/"}', 2, "list"), ('{"version": 1,\n "leave_out": ["/etc"]}', 2, "/etc"),
                ('{"version": 1,\n "leave_out": ["../x"]}', 2, "../x"), ('{"version": 1,\n "leave_out": ["**"]}', 2, "everything"),
                ('{"version": 1,\n "leave_out": ["nothere/"]}', 2, "no file"),
                (f'{{"version": 1, "accepted": {{\n "abc": {{{ok}}}}}}}', 2, "abc"),
                (f'{{"version": 1, "accepted": {{\n\n "0011aabb": {{{ok.replace(chr(34) + "w" + chr(34), chr(34) * 2)}}}}}}}', 3, "why"),
                (f'{{"version": 1, "accepted": {{\n "0011aabb": {{{ok}, "x": 1}}}}}}', 2, "x"),
                (f'{{"version": 1, "accepted": {{\n "0011aabb": {{{ok}}},\n "0011aabb": {{{ok}}}}}}}', 3, "twice")):
            with self.subTest(text=text):
                rc, err = self.config(text)
                self.assertEqual(rc, 2, err)
                self.assertIn(f"{dead.ACCEPTED}:{line}:", err)
                self.assertIn(words, err)

    def test_what_is_left_out_is_not_reported_and_still_uses_other_code(self):
        self.write({"lockers/fees.py": FEES + "\n\ndef early(x):\n    return x\n", "old/a.py": "from lockers.fees import early\nimport os\n"
                    "early(1)\n", dead.ACCEPTED: '{"version": 1, "leave_out": ["old/"]}'})
        self.assertEqual(self.found(), (0, {}))
        self.write({dead.ACCEPTED: '{"version": 1, "leave_out": []}'})
        self.assertEqual([k for k in self.found()[1]], [("unused-import", "os")])

    def test_accepting_keeps_what_is_left_out_and_marks_the_baseline(self):
        self.write({"old/a.py": "import os\n", "lockers/b.py": "import os\n", dead.ACCEPTED: '{"version": 1, "leave_out": ["old/"]}'})
        self.commit()
        self.assertEqual(dev("dead", "--baseline", "--why", "it was there")[0], 0)
        kept = json.loads((self.top / dead.ACCEPTED).read_text())
        self.assertEqual(kept["leave_out"], ["old/"])
        self.assertTrue(all(e["baseline"] for e in kept["accepted"].values()) and kept["accepted"])
        self.assertEqual(self.config((self.top / dead.ACCEPTED).read_text())[0], 0)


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
        log = self.turn()
        data, sess = {"transcript_path": str(log), "cwd": str(self.top)}, {"top": str(self.top)}
        self.write({"lockers/fees.py": FEES + "\n\ndef early(x):\n    return x\n"})
        self.assertIn("`early`", hooks._dead_gate(data, sess) or "")
        self.write({"run.py": APP + "print(fees.early(1))\n"})
        self.assertIsNone(hooks._dead_gate(data, sess))

    def test_the_stop_hook_tells_the_developer_what_it_did_not_check(self):
        self.write({"lockers/fees.py": FEES + "\n\ndef early(x):\n    return x\n", dead.ACCEPTED: '{"version": 1,\n "acepted": {}}'})
        sess = {"top": str(self.top)}
        self.assertIsNone(hooks._dead_gate({"transcript_path": str(self.turn()), "cwd": str(self.top)}, sess))
        self.assertIn(f"dead code not checked: {dead.ACCEPTED}:2:", sess["dead_unchecked"])
        (self.top / dead.ACCEPTED).unlink()
        self.assertIn("`early`", hooks._dead_gate({"transcript_path": str(self.turn()), "cwd": str(self.top)}, sess))
        self.assertNotIn("dead_unchecked", sess)

    def turn(self):
        log = self.top.parent / "turn.jsonl"
        log.write_text("\n".join(json.dumps(x) for x in (
            {"type": "user", "message": {"role": "user", "content": "add a fee"}},
            {"type": "assistant", "message": {"role": "assistant", "content": [
                {"type": "tool_use", "id": "t1", "name": "Edit", "input": {"file_path": str(self.top / "lockers/fees.py"),
                                                                          "old_string": "a", "new_string": "b"}}]}})) + "\n")
        return log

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
        notes = []
        self.assertEqual(dead.added_by(self.top, files, seconds=0, notes=notes), [])
        self.assertIn("not checked: ran out of time", notes[0])
        dev("dead", "--accept", f"{found[0]['id']}: the next step calls it")
        self.assertEqual(dead.added_by(self.top, files), [])

    def test_what_is_only_likely_sends_nobody_back(self):
        self.write({"lockers/fees.py": FEES + "\n\ndef early(x):\n    return x\n", "guide.md": "Call `early`.\n"})
        self.assertEqual(self.gate("lockers/fees.py"), [])


class LocalCiTests(DeadRepo):
    def test_dev_ci_run_names_the_dead_code_of_the_change_and_still_passes(self):
        self.write({".github/workflows/ci.yml": "on: push\njobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n"
                                                "      - name: Check\n        run: test -f run.py\n"})
        self.commit()
        rc, out, err = dev("ci", "--run")
        self.assertEqual(rc, 0, out + err)
        self.assertNotIn("dead code", out + err)
        self.write({"lockers/fees.py": FEES + "\n\ndef early(x):\n    return x\n\n\ndef lone(x):\n    return x\n", "guide.md": "`lone`\n"})
        rc, out, err = dev("ci", "--run")
        self.assertEqual(rc, 0, out + err)
        self.assertIn("1 piece of dead code, which fails nothing here: lockers/fees.py:5 unused-function `early`", out + err)
        self.assertNotIn("`lone`", out + err)


class MapTests(DeadRepo):
    def test_the_map_counts_what_looks_dead_in_each_module(self):
        self.write({"lockers/fees.py": FEES + "\n\ndef _early(x):\n    return x\n"})
        rows = {m["name"]: m["dead"] for m in asfound.facts(self.top)["modules"]}
        self.assertEqual(sum(rows.values()), 1, rows)
        self.assertIn("Looks dead", asfound.render(asfound.facts(self.top)))


if __name__ == "__main__":
    unittest.main()
