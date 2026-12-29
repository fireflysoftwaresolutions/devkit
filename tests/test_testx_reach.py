# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""What plain `dev test` starts: the selection on a branch that reaches much of the suite, and a document that code names
only in a comment. Hermetic: tiny git repositories in temporary folders (test_testx.Env).
Run: python3 -m unittest tests.test_testx_reach -v"""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)

from devkit import testx  # noqa: E402
from test_testx import Env, dev, git, numbered, write  # noqa: E402


class WideBranchTests(unittest.TestCase):
    def setUp(self):
        for name in ("WIDE_CHANGES", "WIDE_TESTS"):
            p = mock.patch.object(testx, name, 3)
            p.start()
            self.addCleanup(p.stop)

    def wide(self, e):
        r = e.repo(numbered(5))
        for n in (range(4), range(4, 5)):  # the last commit changes one file
            write(r, {f"src_{i:03d}.py": f"N = {i + 1000}\n" for i in n})
            git(r, "commit", "-qam", "feat: renumber")
        return r

    def test_the_tests_of_the_uncommitted_changes_run_and_the_rest_is_named(self):
        with Env() as e:
            r = self.wide(e)
            write(r, {"src_002.py": "N = 2002\n"})
            rc, out, err = dev(r)
            self.assertEqual(0, rc, out + err)
            self.assertIn("1 test(s) passed", out)
            self.assertIn("partial: this branch reaches 5 test file(s)", out)
            data = json.loads(dev(r, "--json")[1])
            self.assertEqual(["tests/test_src_002.py"], data["partial"]["ran"])
            self.assertEqual(4, len(data["partial"]["left_out"]))

    def test_a_failure_among_them_fails_the_run(self):
        with Env() as e:
            r = self.wide(e)
            write(r, {"src_002.py": "N = None\n", "tests/test_src_002.py":
                      "import unittest\nimport src_002\n\n\nclass T(unittest.TestCase):\n    def test_n(self):\n"
                      "        self.assertEqual(src_002.N, 2)\n"})
            self.assertEqual(1, dev(r)[0])

    def test_with_nothing_uncommitted_nothing_starts_and_the_last_commit_s_command_is_named(self):
        with Env() as e:
            r = self.wide(e)
            rc, out, err = dev(r)
            self.assertEqual(2, rc, out + err)
            self.assertIn("the 1 test file(s) your last commit reaches: dev test --since HEAD~1", err)
            rc, out, err = dev(r, "--since", "HEAD~1")
            self.assertEqual(0, rc, out + err)
            self.assertIn("1 test(s) passed", out)


class DocumentNamedInACommentTests(unittest.TestCase):
    FILES = {
        "GUIDE.md": "# Guide\n",
        "web/package.json": '{"scripts": {"test": "vitest run"}, "devDependencies": {"vitest": "1"}}\n',
        "web/open.js": "// see GUIDE.md for the order\n/* GUIDE.md again */\nexport const open = 1;\n",
        "web/open.test.js": "import { open } from './open.js';\n",
        "lockers.py": "WIDTH = 3  # GUIDE.md says why\n",
        "tests/test_lockers.py": "import lockers\n",
    }

    def reached(self, **files):
        with Env() as e:
            r = e.repo({**self.FILES, **{k.replace("__", "/"): v for k, v in files.items()}}, branch=None)
            return testx.blast_radius(str(r), ["GUIDE.md"])["tests"]

    def test_code_that_names_a_document_only_in_a_comment_does_not_read_it(self):
        self.assertEqual([], self.reached())

    def test_code_that_names_it_in_a_string_reads_it(self):
        self.assertEqual(["tests/test_lockers.py", "web/open.test.js"], self.reached(
            **{"web__open.js": "const url = 'https://x'; export const open = read('GUIDE.md');\n",
               "lockers.py": "HASH = '#'; TEXT = open('GUIDE.md').read()\n"}))


class DocumentNamedInADocstringTests(unittest.TestCase):
    FILES = DocumentNamedInACommentTests.FILES
    reached = DocumentNamedInACommentTests.reached

    # a Python docstring (a module's, a class's, a function's) and any other string that stands alone as a statement
    # are prose: they point a reader to the guide, and no code reads it there
    def test_code_that_names_a_document_only_in_its_docstrings_does_not_read_it(self):
        self.assertEqual([], self.reached(**{"lockers.py": '"""Locker sizes (GUIDE.md, "Sizes")."""\n\n\n'
                                                           'class Locker:\n    """As GUIDE.md says."""\n\n'
                                                           '    def width(self):\n        """\n        GUIDE.md\n'
                                                           '        """\n        return 3\n\n\n"GUIDE.md again"\n'}))


if __name__ == "__main__":
    unittest.main()
