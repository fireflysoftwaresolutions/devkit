# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
#
# `dev test prove` in a repository of notes: Markdown, one probe script, and a folder with a git repository of its own.
# git lists such a folder as one name that ends with "/", never its files.
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_flow_defects_prove
import argparse
import contextlib
import io
import os
import subprocess
import tempfile
import sys
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE / "lib"))
sys.path.insert(0, str(TREE / "tests"))

import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)

from unittest import mock  # noqa: E402

from devkit import testx  # noqa: E402

PROBE = "import unittest\n\n\nclass ProbeTests(unittest.TestCase):\n    def test_sum(self):\n" \
        "        self.assertEqual(sum([1, 2]), 3)\n"


def git(where, *args):
    subprocess.run(["git", "-C", str(where), "-c", "user.name=Ana", "-c", "user.email=ana@example.com", *args],
                   check=True, capture_output=True)


class NotesRepositoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.top = base / "notes"
        self.plans = self.top / "plans" / "acme"
        self.plans.mkdir(parents=True)
        (self.plans / "plan.md").write_text("# Plan\n")
        git(base, "init", "-q", "-b", "main", str(self.top))
        git(self.top, "add", "-A")
        git(self.top, "commit", "-qm", "notes")
        patch = mock.patch.object(testx, "TMP_ROOT", str(base / "tmp"))
        patch.start()
        self.addCleanup(patch.stop)

    def nested(self):
        # a folder with its own .git copied under plans/
        inner = self.plans / "prototype"
        inner.mkdir()
        (inner / "README.md").write_text("# Prototype\n")
        git(self.plans, "init", "-q", str(inner))
        git(inner, "add", "-A")
        git(inner, "commit", "-qm", "prototype")

    def prove(self):
        out, here = io.StringIO(), os.getcwd()
        a = argparse.Namespace(test_cmd="prove", project=None, listed=False, runner=None, since="HEAD", tests=[],
                               runs=1, isolated_imports=False, json=False, verbose=False)
        os.chdir(self.top)
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                rc = testx.cmd_test(a)
        finally:
            os.chdir(here)
        return rc, out.getvalue()

    def test_a_nested_repository_is_no_production_change_to_undo(self):
        self.nested()
        (self.plans / "test_probe.py").write_text(PROBE)
        rc, out = self.prove()
        self.assertNotEqual(rc, 0)
        self.assertIn("no production change to prove against", out)

    def test_a_changed_note_beside_a_nested_repository_is_still_proven_against(self):
        self.nested()
        (self.plans / "test_probe.py").write_text(PROBE)
        (self.plans / "plan.md").write_text("# Plan\n\nA second step.\n")
        rc, out = self.prove()
        self.assertEqual(rc, 1, out)
        self.assertIn("do not test your change", out)


if __name__ == "__main__":
    unittest.main()
