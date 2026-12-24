# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""`dev flow map`: the architecture of an existing project, read from its code. Run: python3 -m unittest tests.test_asfound"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)
from devkit import asfound, core, flowdocs, work  # noqa: E402

COMPOSE = "services:\n  web:\n    build: .\n  db:\n    image: postgres:18\nvolumes:\n  data:\n"


class MapTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(os.path.realpath(tmp.name)) / "lockers"
        self.plans = Path(os.path.realpath(tmp.name)) / "plans"
        for m in (mock.patch.object(work, "PLANS", self.plans), mock.patch.object(work, "_commit", lambda *a, **k: None)):
            m.start()
            self.addCleanup(m.stop)

    def repo(self, files):
        for name, text in files.items():
            f = self.top / name
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(text)
        for args in (("init", "-q", "-b", "main"), ("add", "-A"),
                     ("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "start")):
            core.git(self.top, *args)
        return {m["name"]: m for m in asfound.facts(self.top)["modules"]}

    def python(self):
        return self.repo({
            "src/lockers/__init__.py": "", "src/lockers/orders/__init__.py": "",
            "src/lockers/orders/api.py": "from lockers.billing import fees\n",
            "src/lockers/billing/__init__.py": "", "src/lockers/billing/fees.py": "from lockers.orders import api\n",
            "src/lockers/audit/__init__.py": "", "src/lockers/audit/log.py": "import json\n",
            "tests/test_fees.py": "from lockers.billing import fees\n\ndef test_fee():\n    assert fees\n",
            "docker-compose.yml": COMPOSE, "Dockerfile": "FROM scratch\nCMD [\"serve\"]\n",
            "contracts/openapi.yaml": "openapi: 3.1.0\n", "db/migrations/0001_init.sql": "select 1;\n"})

    def test_modules_uses_cycles_and_untested_code_are_read_from_python(self):
        mods = self.python()
        self.assertEqual(mods["src/lockers/orders"]["uses"], ["src/lockers/billing"])
        self.assertEqual(asfound.facts(self.top)["cycles"], [["src/lockers/billing", "src/lockers/orders"]])
        self.assertEqual((mods["src/lockers/audit"]["tested"], mods["src/lockers/billing"]["tested"]), (0, 1))

    def test_processes_contracts_and_stores_name_their_file(self):
        self.python()
        d = asfound.facts(self.top)
        self.assertEqual([(n, w) for n, w, _ in d["processes"]],
                         [("image", 'CMD ["serve"]'), ("web", "built here"), ("db", "postgres:18")])
        self.assertIn("docker-compose.yml:4", [f for _, _, f in d["processes"]])
        self.assertEqual((d["contracts"], d["migrations"], d["stores"]),
                         (["contracts/openapi.yaml"], ["db/migrations"], [("postgres", "docker-compose.yml")]))

    def test_java_packages_are_modules_below_their_common_folder(self):
        base = "src/main/java/com/acme/lockers/"
        mods = self.repo({base + "orders/Order.java": "package com.acme.lockers.orders;\nimport com.acme.lockers.billing.Fee;\n",
                          base + "billing/Fee.java": "package com.acme.lockers.billing;\nimport java.util.List;\n",
                          base + "billing/Tax.java": "package com.acme.lockers.billing;\n"})
        self.assertEqual(mods[base + "orders"]["uses"], [base + "billing"])
        self.assertEqual(mods[base + "billing"]["uses"], [])

    def test_each_package_of_a_monorepo_is_a_module(self):
        mods = self.repo({"packages/ui/src/button.ts": "export const b = 1;\n", "packages/ui/src/link.ts": "export const l = 1;\n",
                          "packages/api/src/main.ts": "import { b } from '../../ui/src/button';\n", "tools/run.js": "1;\n"})
        self.assertEqual(sorted(mods), ["packages/api", "packages/ui", "tools"])
        self.assertEqual(mods["packages/api"]["uses"], ["packages/ui"])

    def test_a_second_run_reads_the_code_again_and_keeps_the_answers(self):
        self.python()
        f, _ = asfound.write(self.top, "acme/lockers")
        self.assertEqual(len(flowdocs.check(f)), len(asfound.QUESTIONS))
        text = f.read_text()
        for q in asfound.QUESTIONS:
            text = text.replace(f"| {q} | | |", f"| {q} | 40 stores | the manual, page 3 |")
        f.write_text(text)
        (self.top / "src/lockers/returns").mkdir()
        (self.top / "src/lockers/returns/desk.py").write_text("x = 1\n")
        asfound.write(self.top, "acme/lockers")
        self.assertIn("src/lockers/returns", f.read_text())
        self.assertIn("40 stores", f.read_text())
        self.assertEqual(flowdocs.check(f), [])

    def test_a_map_whose_marks_were_removed_is_left_as_it_is(self):
        self.python()
        f, _ = asfound.write(self.top, "acme/lockers")
        whole = f.read_text().replace("| Who runs it, and where | | |", "| Who runs it, and where | Ana | her word |")
        for text in (whole.replace(asfound.START, ""), whole.replace(asfound.END, "")):
            f.write_text(text)
            with self.assertRaisesRegex(ValueError, "marks"):
                asfound.write(self.top, "acme/lockers")
            self.assertEqual(f.read_text(), text)
        f.write_text(whole.replace("What the code shows", f"`{asfound.END}` closes it. What the code shows", 1))
        for _ in range(2):
            asfound.write(self.top, "acme/lockers")
        self.assertEqual((f.read_text().count("## Modules\n"), "| Ana | her word |" in f.read_text()), (1, True))

    def test_a_file_linked_from_outside_the_repository_is_not_read(self):
        self.python()
        outside = self.top.parent / "secret.py"
        outside.write_text("from lockers.audit import log\n" * 50)
        (self.top / "src/lockers/orders/linked.py").symlink_to(outside)
        self.assertNotIn("linked.py", str(asfound.sources(self.top)))

    def test_a_repository_of_tests_alone_is_no_existing_project(self):
        self.repo({f"tests/test_{i}.py": "def test_x():\n    assert 1\n" for i in range(20)})
        self.assertFalse(asfound.existing(self.top))

    def test_an_answer_needs_a_source_and_an_unknown_says_how_to_learn_it(self):
        def left(answer, source=""):
            return asfound.unanswered("## What the code cannot say\n\n| Question | Answer | Source |\n| --- | --- | --- |\n"
                                      f"| Load | {answer} | {source} |\n")
        self.assertEqual(left("40 a minute"), ["Load: no source"])
        self.assertEqual(left("unknown"), ["Load: unknown, and not how to learn it"])
        self.assertEqual(left("pendiente"), ["Load: no answer"])
        self.assertEqual(left("unknown: read the November access log"), [])
        self.assertEqual(left("40 a minute", "the November access log"), [])

    def test_the_map_says_how_far_the_code_moved_on(self):
        self.python()
        self.assertEqual(asfound.age(self.top, "acme/lockers"), -1)
        asfound.write(self.top, "acme/lockers")
        self.assertEqual(asfound.age(self.top, "acme/lockers"), 0)
        core.git(self.top, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "--allow-empty", "-qm", "next")
        self.assertEqual(asfound.age(self.top, "acme/lockers"), 1)

    def test_a_repository_without_code_has_nothing_to_map(self):
        self.repo({"README.md": "# Lockers\n"})
        with self.assertRaisesRegex(ValueError, "no source files"):
            asfound.write(self.top, "acme/lockers")
        self.assertFalse(asfound.existing(self.top))


if __name__ == "__main__":
    unittest.main()
