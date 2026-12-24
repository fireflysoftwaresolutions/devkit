# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
#
# `dev update` when the checkout is at the newest release already, which says nothing about what the hooks run: after a
# rollback, or an install that was stopped, it said "already at the newest release" and installed nothing, every time.
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_update_due
import contextlib
import io
import sys
import unittest
from argparse import Namespace
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _hermetic  # noqa: E402

_hermetic.activate()

from devkit import cli, core, setup  # noqa: E402
import test_pinned_install as pinned  # noqa: E402  (its sandbox)


class UpdateDueTests(pinned.Sandbox):
    def setUp(self):
        super().setUp()
        pinned.commit(self.origin, "26.11.4", tag=True)

    def update(self):
        with mock.patch.object(core, "source_home", lambda: self.src), \
                mock.patch("os.execv", side_effect=pinned.Execd) as execv, \
                contextlib.redirect_stdout(io.StringIO()) as out:
            try:
                rc = cli.cmd_update(Namespace(yes=True))
            except pinned.Execd:
                rc = None
        return rc, execv.called, out.getvalue()

    def checkout(self, tag):
        pinned.git(self.src, "fetch", "-q", "--tags")
        pinned.git(self.src, "checkout", "-q", tag)

    def finished(self, copy):
        with mock.patch.object(setup, "DEVKIT_HOME", copy):
            setup.record_finished()

    def test_after_a_rollback_the_update_installs_the_newest_release_again(self):
        self.finished(self.install())  # 26.11.3 stays installed; the checkout is at 26.11.4 already
        self.checkout("v26.11.4")
        _, installs, out = self.update()
        self.assertTrue(installs, out)
        self.assertIn("devkit 26.11.3 is installed, not the checkout's version", out)

    def test_an_update_that_was_stopped_is_finished_by_the_next_one(self):
        self.checkout("v26.11.4")
        self.install()
        _, installs, out = self.update()
        self.assertTrue(installs, out)
        self.assertIn("stopped before its last step", out)

    def test_a_finished_install_of_the_newest_release_is_left_alone(self):
        self.checkout("v26.11.4")
        self.finished(self.install())
        rc, installs, out = self.update()
        self.assertEqual((rc, installs), (0, False), out)


if __name__ == "__main__":
    unittest.main()
