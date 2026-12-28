# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# What a failed commit or push of the handoff repository does to the commands that end with a sync, and what
# `dev status` says about it.
#
# dev adopt and dev gc --apply end with a sync of the handoff repository. When its push failed, they exited 1 after a
# move or a cleanup that worked, dev adopt without a word, because the sync gave them the exit code of a `dev sync` a
# person runs. They now exit 0, the result of their own work, and dev adopt says in one line that the
# handoff changes did not reach the remote. `dev status` never showed the failure: it now lists it under Needs you,
# read from its record when shown, and a commit that failed is said to be not committed, as the sync's own last line
# says it, with or without a remote.
#
# End to end: bin/dev in its own process, in the sandbox of tests/test_sync_by_hand.py (a home folder, a handoff
# repository and its bare remote in a temporary folder), no network, no background sync and no notification. Tests
# carry comments, not docstrings.
# Run: python3 -m unittest tests.test_sync_adopt_exit
import os
import subprocess
import sys
import time
import unittest

from tests.test_sync_by_hand import DEV, WARNING, ByHandSyncCase

NOT_REACHED = "not all handoff changes reached the remote: `dev sync` says why and tries again"
NOT_COMMITTED = "the handoff changes were not committed (the warning above says why); the next dev sync tries again"


class CommandCase(ByHandSyncCase):
    def dev(self, *args, cwd=None):
        p = subprocess.run([sys.executable, str(DEV), *args], env=self.env, cwd=str(cwd or self.home),
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=240)
        return p.returncode, " ".join((p.stdout + p.stderr).split())


class CommandsThatEndWithASyncTests(CommandCase):
    def test_dev_adopt_exits_0_after_its_move_and_says_the_handoff_did_not_reach_the_remote(self):
        stray = self.home / "Development" / "stray" / "gadget"
        self.git(self.home, "init", "-q", str(stray))
        self.git(stray, "remote", "add", "origin", "https://github.com/acme/gadget.git")
        (stray / "a.txt").write_text("a\n")
        self.git(stray, "add", "-A")
        self.git(stray, "commit", "-q", "-m", "start")
        for record in (self.handoff / "presence").glob("*.json"):  # so only the sync after the move can write it
            record.unlink()
        self.refuse_pushes()
        rc, out = self.dev("adopt", str(stray))
        self.assertEqual(rc, 0, out)
        self.assertTrue((self.home / "Development" / "acme" / "gadget" / "a.txt").exists(), out)
        self.assertFalse(stray.exists())
        self.assertIn(NOT_REACHED, out)
        # the sync after the move also writes this Mac's presence, which an error swallowed under quiet skipped before
        self.assertTrue(list((self.handoff / "presence").glob("*.json")), out)

    def test_dev_gc_apply_exits_0_after_its_cleanup_and_the_sync_says_the_push_failed(self):
        attempts = self.state / "notification-attempts"
        attempts.mkdir(parents=True, exist_ok=True)
        old = attempts / "old.json"  # a desktop notification attempt eight days old: the cleanup removes it
        old.write_text("{}")
        then = time.time() - 8 * 86400
        os.utime(old, (then, then))
        self.refuse_pushes()
        rc, out = self.dev("gc", "--apply", "--yes")
        self.assertEqual(rc, 0, out)
        self.assertFalse(old.exists(), out)
        self.assertIn(WARNING, out)


class StatusShowsTheHandoffFailureTests(CommandCase):
    def test_dev_status_lists_a_push_the_remote_refused_right_after_the_sync(self):
        self.refuse_pushes()
        self.plan("x.md")
        self.assertEqual(self.sync()[0], 1)
        project = self.home / "Development" / "acme" / "widget"
        for where in (self.home, project):  # outside a project, and in one
            rc, out = self.dev("status", cwd=where)
            self.assertEqual(rc, 0, out)
            self.assertIn("The handoff repository could not be pushed since", out)
            self.assertIn("remote: refused by the test", out)

    def test_dev_status_says_a_commit_that_failed_was_not_committed(self):
        self.hold_index_lock()
        self.plan("y.md")
        self.assertEqual(self.sync()[0], 1)
        rc, out = self.dev("status")
        self.assertEqual(rc, 0, out)
        self.assertIn("The handoff repository's changes could not be committed since", out)
        self.assertIn("File exists", out)
        self.assertNotIn("could not be pushed", out)


class CommitWithoutARemoteTests(CommandCase):
    def test_a_commit_that_fails_without_a_remote_says_the_changes_were_not_committed(self):
        self.git(self.handoff, "remote", "remove", "origin")
        self.hold_index_lock()
        self.plan("y.md")
        rc, out = self.sync()
        self.assertEqual(rc, 1, out)
        self.assertIn(NOT_COMMITTED, out)
        self.assertNotIn("reached the remote", out)
        self.assertIn("?? plans/y.md", self.untracked())


if __name__ == "__main__":
    unittest.main()
