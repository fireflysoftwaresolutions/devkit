# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""`dev update` on a branch: `git pull --ff-only` that brings nothing ("Already up to date.") leaves the install as
it is, unless the install itself is still due, as on a checkout detached at a release. Temporary repositories, no
network, no `dev install` (os.execv stops the test where the install would start).
Run: python3 -m unittest tests.test_update_fixes"""
import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)

from devkit import cli, core, hooks, setup  # noqa: E402

ISOLATED = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
GIT_ENV = dict(os.environ, GIT_AUTHOR_NAME="Ada", GIT_AUTHOR_EMAIL="ada@example.com", GIT_COMMITTER_NAME="Ada",
               GIT_COMMITTER_EMAIL="ada@example.com", **ISOLATED)


def git(cwd, *args) -> str:
    return subprocess.run(["git", *args], cwd=str(cwd), check=True, capture_output=True, text=True,
                          env=GIT_ENV).stdout.strip()


class Installs(Exception):
    """os.execv was reached: dev update would run dev install now."""


class BranchUpdateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.remote, self.home = root / "remote", root / "devkit"
        self.remote.mkdir()
        git(self.remote, "init", "-q", "-b", "main")
        (self.remote / "VERSION").write_text("26.12.1\n")
        git(self.remote, "add", "-A")
        git(self.remote, "commit", "-q", "-m", "26.12.1")
        git(root, "clone", "-q", str(self.remote), str(self.home))
        p = mock.patch.dict(core.GIT_ENV, ISOLATED)
        p.start()
        self.addCleanup(p.stop)

    def update(self, due: str):
        """`dev update` with the install's state `due` (setup.install_due) -> (exit code, output, whether it went on
        to dev install)."""
        with mock.patch.object(core, "source_home", lambda: self.home), \
                mock.patch.object(hooks, "confirm_restart", lambda assume_yes=False: True), \
                mock.patch.object(setup, "install_due", lambda home: due), \
                mock.patch("os.execv", side_effect=Installs), contextlib.redirect_stdout(io.StringIO()) as out:
            try:
                rc = cli.cmd_update(cli.build_parser().parse_args(["update"]))
            except Installs:
                return None, out.getvalue(), True
        return rc, out.getvalue(), False

    def test_a_branch_with_nothing_new_installs_nothing(self):
        rc, message, install = cli.update_checkout(self.home)
        self.assertEqual((rc, install), (0, False), message)
        rc, out, installs = self.update(due="")
        self.assertEqual((rc, installs), (0, False), out)

    def test_a_branch_with_nothing_new_still_finishes_an_install_that_is_due(self):
        rc, out, installs = self.update(due="the install of devkit 26.12.1 stopped before its last step")
        self.assertTrue(installs, out)
        self.assertIn("stopped before its last step: installing it now", out)
        (self.remote / "VERSION").write_text("26.12.2\n")  # a pull that brings a commit installs it, due or not
        git(self.remote, "commit", "-q", "-am", "26.12.2")
        rc, out, installs = self.update(due="")
        self.assertTrue(installs, out)


if __name__ == "__main__":
    unittest.main()
