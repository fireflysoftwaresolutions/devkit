# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# The index lock a killed git leaves in the handoff repository (.git/index.lock). git creates it for every write of
# the index and removes it when it ends; a git that is killed meanwhile (devkit's own timeout, a full disk, a Mac that
# lost power) leaves it, and from then on every `git add`, commit and pull of that checkout fails on it, while
# `dev sync` went on saying there was nothing to commit. devkit removes one that no process holds open and no git
# process works on, once it stood still for work.STALE_INDEX_LOCK seconds, and never one that a git may still be
# writing. Two clones of a bare remote in a temporary folder (tests/test_work.py's TwoMacs), no network and no
# background sync.
#
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_work_git_locks
import contextlib
import io
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE / "lib"))
sys.path.insert(0, str(TREE / "tests"))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)

from devkit import cli, work  # noqa: E402
from test_work import A, TwoMacs, _git  # noqa: E402


def committed(root: Path) -> bool:
    # every change in the checkout is committed
    return _git(root, "status", "--porcelain") == ""


def left_lock(root: Path, age: float) -> Path:
    # the index lock a git killed `age` seconds ago left behind
    lock = root / ".git" / "index.lock"
    lock.write_text("")
    then = time.time() - age
    os.utime(lock, (then, then))
    return lock


def quietly(fn, *args, **kw):
    with contextlib.redirect_stderr(io.StringIO()):
        return fn(*args, **kw)


class StaleIndexLockTests(unittest.TestCase):
    def test_a_commit_after_a_killed_git_removes_its_stale_index_lock_and_commits(self):
        # An hour-old index lock that no process holds: the next item written is committed, and the lock is gone.
        with TwoMacs() as macs:
            lock = left_lock(macs.here, 3600)
            iid = quietly(work.create, "acme/api", "Export invoices", why="a reason", a=A)["meta"]["id"]
            self.assertFalse(lock.exists())
            self.assertTrue(committed(macs.here), _git(macs.here, "status", "--porcelain"))
            self.assertIn(iid, _git(macs.here, "log", "-1", "--name-only", "--format="))

    def test_a_lock_is_kept_while_a_git_process_works_in_the_repository(self):
        # A git that still runs in the repository may hold the lock without keeping it open (`git commit` closes it
        # while the editor is open): the lock stays and the item waits uncommitted. Once that git ends, the next
        # commit removes the lock, and the sync after it pushes both items.
        with TwoMacs() as macs:
            lock = left_lock(macs.here, 3600)
            busy = subprocess.Popen(["git", "-C", str(macs.here), "hash-object", "--stdin"], stdin=subprocess.PIPE,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)  # waits for its input
            try:
                first = quietly(work.create, "acme/api", "First", why="a reason", a=A)["meta"]["id"]
                self.assertTrue(lock.exists())
                self.assertFalse(committed(macs.here))
            finally:
                busy.stdin.close()
                busy.wait(10)
            second = quietly(work.create, "acme/api", "Second", why="a reason", a=A)["meta"]["id"]
            self.assertFalse(lock.exists())
            self.assertEqual(quietly(cli.commit_push, quiet=True, urgent=True), "pushed")
            self.assertTrue(committed(macs.here), _git(macs.here, "status", "--porcelain"))
            remote = _git(macs.here, "ls-tree", "-r", "--name-only", "origin/main")
            self.assertIn(first, remote)
            self.assertIn(second, remote)

    def test_a_lock_a_git_left_seconds_ago_is_removed_once_it_stood_still(self):
        # The git that wrote it was killed half a minute ago (a full disk, a timeout) and nothing works in the
        # repository: the next commit does not wait ten minutes for it.
        with TwoMacs() as macs:
            lock = left_lock(macs.here, work.STALE_INDEX_LOCK + 20)
            quietly(work.create, "acme/api", "Right after the disk had space again", why="a reason", a=A)
            self.assertFalse(lock.exists())
            self.assertTrue(committed(macs.here), _git(macs.here, "status", "--porcelain"))

    def test_an_old_index_lock_a_live_process_holds_open_is_kept(self):
        # A process that still has the lock open is a git at work, however old the file: devkit leaves it. When that
        # process ends without removing it, the next commit removes it and commits its own item; the sync after it
        # commits the one that waited.
        with TwoMacs() as macs:
            lock = left_lock(macs.here, 3600)
            holder = subprocess.Popen([sys.executable, "-c", "import sys, time\nf = open(sys.argv[1])\n"
                                       "print('open', flush=True)\ntime.sleep(60)\n", str(lock)],
                                      stdout=subprocess.PIPE, text=True, stdin=subprocess.DEVNULL)
            try:
                self.assertEqual(holder.stdout.readline().strip(), "open")
                quietly(work.create, "acme/api", "While git works", why="a reason", a=A)
                self.assertTrue(lock.exists())
                self.assertFalse(committed(macs.here))
            finally:
                holder.kill()
                holder.wait()
                holder.stdout.close()
            after = quietly(work.create, "acme/api", "After it ended", why="a reason", a=A)["meta"]["id"]
            self.assertFalse(lock.exists())
            self.assertIn(after, _git(macs.here, "log", "-1", "--name-only", "--format="))
            self.assertEqual(quietly(cli.commit_push, quiet=True, urgent=True), "pushed")
            self.assertTrue(committed(macs.here), _git(macs.here, "status", "--porcelain"))

    def test_a_sync_after_a_killed_git_commits_and_pushes_what_waited(self):
        # `dev sync`'s commit and push (cli.commit_push), with a note changed while a stale lock sat in the checkout:
        # it reaches the remote instead of the sync finding nothing to commit.
        with TwoMacs() as macs:
            left_lock(macs.here, 3600)
            note = macs.here / "projects" / "acme" / "api.md"
            note.parent.mkdir(parents=True)
            note.write_text("# acme/api\n")
            self.assertEqual(quietly(cli.commit_push, quiet=True, urgent=True), "pushed")
            self.assertIn("projects/acme/api.md", _git(macs.here, "ls-tree", "-r", "--name-only", "origin/main"))


class IndexLockChangedMeanwhileTests(unittest.TestCase):
    # The checks that a stale lock is a killed git's (lsof, twice) take time. A git that starts meanwhile removes the
    # old lock and makes its own, or writes the one there: the file devkit deletes is then that git's, which loses its
    # index write. devkit looks at the lock again right before it deletes it, and keeps one that is not the file it
    # judged stale.
    def recover_while(self, change):
        with TwoMacs() as macs:
            lock = left_lock(macs.here, 3600)

            def no_git_but_the_lock_changes(root):
                change(lock)
                return False
            with mock.patch.object(work, "_git_works_in", no_git_but_the_lock_changes):
                removed = quietly(work.recover_index_lock, "dev sync")
            return removed, lock.exists()

    def test_a_lock_another_git_made_meanwhile_is_kept(self):
        def made_anew(lock):  # same name and time, another file
            then = lock.stat().st_mtime
            fresh = lock.with_name("index.lock.new")
            fresh.write_text("")
            os.utime(fresh, (then, then))
            os.replace(fresh, lock)
        self.assertEqual(self.recover_while(made_anew), (False, True))

    def test_a_lock_a_git_wrote_meanwhile_is_kept(self):
        def written(lock):  # the same file, changed now
            with lock.open("a") as f:
                f.write("DIRC")
            now = time.time()
            os.utime(lock, (now, now))
        self.assertEqual(self.recover_while(written), (False, True))


if __name__ == "__main__":
    unittest.main()
