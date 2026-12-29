# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""devkit's lock on one file (lib/devkit/core.py, file_lock) when its lock file is removed: `dev sleep` deletes the
lock files nobody holds, and a process that opened one just before keeps no lock of its own. The state folder is
temporary. Run: python3 -m unittest discover -s tests -t ."""
import fcntl
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)

from devkit import core  # noqa: E402


class FileLockRemovedTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        p = mock.patch.object(core, "STATE", self.root / "state")
        p.start()
        self.addCleanup(p.stop)

    def test_a_lock_file_removed_between_its_open_and_its_flock_never_gives_two_holders(self):
        path, real = self.root / "plan.md", core._flock_within
        other_holds, release, other = threading.Event(), threading.Event(), []

        def hold():  # another process: it locks the file the path names now
            with core.file_lock(path, wait=5) as ok:
                if ok:
                    other_holds.set()
                    release.wait(5)

        def race(fd, wait):
            if not other:  # between this open and its flock: the lock file is removed, and another process locks
                os.unlink(next((core.STATE / "locks" / "files").glob("*.lock")))
                other.append(threading.Thread(target=hold))
                other[0].start()
                other_holds.wait(5)
            return real(fd, wait)
        with mock.patch.object(core, "_flock_within", race):
            with core.file_lock(path, wait=0.3) as ok:
                both = ok and other_holds.is_set()
        release.set()
        other[0].join(5)
        self.assertTrue(other_holds.is_set())
        self.assertFalse(both, "two holders of the lock on one file")


class LockExitTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = mock.patch.object(core, "STATE", Path(tmp.name) / "state")
        p.start()
        self.addCleanup(p.stop)

    def test_a_second_exit_of_a_named_lock_touches_no_file(self):
        # flush_handoff leaves its lock on an early return and again in its finally: the second exit unlocks nothing
        lock, ops, real = core.Lock("handoff-flush"), [], fcntl.flock
        self.assertTrue(lock.__enter__())

        def flock(fd, op):
            ops.append(op)
            return real(fd, op)
        with mock.patch.object(core.fcntl, "flock", flock):
            lock.__exit__(None, None, None)
            lock.__exit__(None, None, None)
        self.assertEqual(ops, [fcntl.LOCK_UN])
        with core.Lock("handoff-flush") as free:
            self.assertTrue(free)


@unittest.skipIf(os.geteuid() == 0, "root writes every file: no lock file it cannot write")
class LockUnwritableTests(unittest.TestCase):
    # A lock file the user cannot write: one a `sudo dev …` run left owned by root and readable by all, a state folder
    # made read-only, a full disk. A lock needs no write access to its file, only to open it.
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = mock.patch.object(core, "STATE", Path(tmp.name) / "state")
        p.start()
        self.addCleanup(p.stop)
        self.locks = core.STATE / "locks"
        self.locks.mkdir(parents=True)
        self.addCleanup(self.locks.chmod, 0o755)

    def test_a_lock_file_the_user_cannot_write_still_locks_and_excludes(self):
        # The sync's lock file is read-only: the lock is taken (the command runs instead of crashing on the open),
        # and while it is held a second holder is refused.
        f = self.locks / "sync.lock"
        f.write_text("")
        f.chmod(0o444)
        with core.Lock("sync") as held:
            self.assertTrue(held)
            with core.Lock("sync", wait=0) as second:
                self.assertFalse(second)
        with core.Lock("sync", wait=0) as again:
            self.assertTrue(again)

    def test_a_file_lock_whose_lock_file_the_user_cannot_write_still_locks_and_excludes(self):
        # core.file_lock (one file's lock: plans, records, the scheduled sync's writes) on a read-only lock file: it
        # is taken, and a second holder in another thread waits and gives up.
        path = core.STATE.parent / "plan.md"
        with core.file_lock(path, wait=0) as first:
            self.assertTrue(first)
        lock = next((self.locks / "files").glob("*.lock"))
        lock.chmod(0o444)
        other = []
        with core.file_lock(path, wait=0) as held:
            self.assertTrue(held)
            t = threading.Thread(target=lambda: other.append(core.file_lock(path, wait=0).__enter__()))
            t.start()
            t.join(5)
        self.assertEqual(other, [False])

    def test_a_lock_file_that_cannot_be_created_is_a_refusal_naming_it_and_the_fix(self):
        # The locks folder is read-only and the lock file is not there yet: entering the lock refuses with the file
        # and why (a refusal: `dev <command>: …` and its fix, never a crash report), and it is still an OSError for
        # the callers that fail open on one.
        self.locks.chmod(0o555)
        with self.assertRaises(core.Refusal) as caught:
            with core.Lock("sync"):
                self.fail("a lock whose file cannot be created was taken")
        self.assertIsInstance(caught.exception, OSError)
        self.assertIn(str(self.locks / "sync.lock"), str(caught.exception))
        self.assertIn("Permission denied", str(caught.exception))
        self.assertIn("writable", caught.exception.fix)


if __name__ == "__main__":
    unittest.main()
