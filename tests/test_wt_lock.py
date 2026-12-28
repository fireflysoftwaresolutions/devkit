# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
#
# Every command that removes a worktree holds the "free" lock that dev free holds from its question to its last
# deletion (gc.free_lock), so none removes a worktree while dev free asks about it or another cleanup runs: dev wt rm,
# dev branch prune --apply, dev pr merge's clean-up and dev release's. Here another process holds the lock, as a
# dev free waiting at its question in another terminal does; each command keeps the worktree and its branch and says
# who may hold the lock and how to remove the worktree afterwards. A caller that holds the lock already (gc.apply)
# removes worktrees without waiting for itself.
#
# The sandbox of tests/test_gc.py (a bare origin, devkit's state in a temp folder, gh answering from the test), so
# nothing outside a temp folder is read or deleted. Tests carry comments, not docstrings.
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from test_gc import GcCase  # noqa: E402
from devkit import branches, cli, core, gc, gitx  # noqa: E402

# A process that holds a lock the way core.Lock does (an flock on STATE/locks/<name>.lock) until its stdin closes.
HOLD = ("import fcntl, os, sys\n"
        "fd = os.open(sys.argv[1], os.O_RDWR | os.O_CREAT, 0o644)\n"
        "fcntl.flock(fd, fcntl.LOCK_EX)\n"
        "print('held', flush=True)\n"
        "sys.stdin.read()\n")


class WorktreeLockCase(GcCase):
    # fix/picked is merged by content into origin/main and checked out, clean, in its own worktree: every command
    # below removes that worktree when it may.
    def setUp(self):
        super().setUp()
        self.land(*self.feature("fix/picked", "fix: keep the picked thing"))
        self.wt = self.worktree("fix/picked")
        patch = mock.patch.object(gc, "FREE_WAIT", 0, create=True)  # a busy lock is refused at once, not in 5 s
        patch.start()
        self.addCleanup(patch.stop)

    def hold_elsewhere(self):
        lock = core.Lock("free").path
        lock.parent.mkdir(parents=True, exist_ok=True)
        proc = subprocess.Popen([sys.executable, "-c", HOLD, str(lock)], stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, text=True)

        def release():
            proc.stdin.close()
            proc.wait(timeout=10)
            proc.stdout.close()
        self.addCleanup(release)
        self.assertEqual(proc.stdout.readline(), "held\n")

    def assert_kept(self, said, again):
        self.assertTrue(self.wt.is_dir(), said)
        self.assertTrue(self.local("fix/picked"), said)
        self.assertIn(f"kept {core.tilde(str(self.wt))}: dev free or another cleanup is running", said)
        self.assertIn(f"wait for it to finish, then {again}", said)


class CommandsWaitForTheFreeLockTests(WorktreeLockCase):
    def test_wt_rm_keeps_the_worktree_while_another_process_holds_the_free_lock(self):
        self.hold_elsewhere()
        with mock.patch.object(cli, "_reg", lambda prs=True: self.reg()):
            rc, out = self.dev("wt", "rm", "fix/picked")
        self.assertEqual(rc, 1, out)
        self.assert_kept(out, f"dev wt rm {core.tilde(str(self.wt))}")

    def test_branch_prune_apply_keeps_the_worktree_and_its_branch_while_the_free_lock_is_held(self):
        self.hold_elsewhere()
        rc, out = self.dev("branch", "prune", "--local", "--apply")
        self.assertEqual(rc, 1, out)
        self.assertIn("not deleted local fix/picked: ", out)
        self.assert_kept(out, "dev branch prune --apply")

    def test_pr_merge_cleanup_keeps_the_worktree_while_the_free_lock_is_held(self):
        self.hold_elsewhere()
        note, said = gitx._after_merge(gitx.ctx(self.repo), "fix/picked")  # a warning, never the success line
        self.assertEqual(note, "")
        self.assert_kept(said, f"dev wt rm {core.tilde(str(self.wt))}")

    def test_release_cleanup_keeps_the_worktree_while_the_free_lock_is_held(self):
        self.hold_elsewhere()
        lines = gitx.released_branches(gitx.ctx(self.repo), None, apply=True)
        self.assert_kept(" ".join(" ".join(lines).split()), "dev branch prune --apply")


class UnopenableFreeLockTests(WorktreeLockCase):
    # When devkit cannot open the lock file (a read-only state folder or a full disk on a Mac; here a link to a folder
    # that is gone), the worktree stays and the command says why, instead of failing after its merge or release.
    def setUp(self):
        super().setUp()
        lock = core.Lock("free").path
        lock.parent.mkdir(parents=True, exist_ok=True)
        lock.symlink_to(self.root / "gone" / "free.lock")

    def assert_kept_for_the_lock_file(self, said):
        self.assertTrue(self.wt.is_dir(), said)
        self.assertTrue(self.local("fix/picked"), said)
        self.assertIn(f"kept {core.tilde(str(self.wt))}: devkit cannot open its lock file", said)

    def test_pr_merge_cleanup_keeps_the_worktree_and_says_the_lock_file_cannot_be_opened(self):
        note, said = gitx._after_merge(gitx.ctx(self.repo), "fix/picked")
        self.assertEqual(note, "")
        self.assert_kept_for_the_lock_file(said)

    def test_branch_prune_apply_keeps_the_worktree_and_says_the_lock_file_cannot_be_opened(self):
        rc, out = self.dev("branch", "prune", "--local", "--apply")
        self.assertEqual(rc, 1, out)
        self.assert_kept_for_the_lock_file(out)


class HolderOfTheFreeLockTests(WorktreeLockCase):
    # gc.apply holds the lock around its branch pruning: a second flock in the same process would wait for the first
    # and refuse, so the caller that holds it says so and the worktree goes.
    def test_prune_by_a_caller_that_holds_the_free_lock_removes_the_worktree(self):
        plan = branches.prune_plan(str(self.repo), offline=True, where=("local",))
        with core.Lock("free") as held:
            self.assertTrue(held)
            done = branches.prune(plan, only=lambda r: r["name"] == "fix/picked", locked=True)
        self.assertEqual([(r["name"], r["result"]) for r in done], [("fix/picked", "deleted")], done)
        self.assertFalse(self.wt.exists())
        self.assertEqual(self.local("fix/picked"), "")


if __name__ == "__main__":
    unittest.main()
