# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""The timestamped copies `dev install` keeps of the agents' files before it changes them (lib/devkit/setup.py,
backup): rotation keeps the newest ones, however many were made in one second. The state folder and the files are
temporary. Run: python3 -m unittest discover -s tests -t ."""
import multiprocessing
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from devkit import setup  # noqa: E402

SECOND = time.strptime("20261118-101500", "%Y%m%d-%H%M%S")  # every copy is made in this second


class BackupRotationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.file = root / "settings.json"
        self.backups = root / "state" / "backups"
        real = time.strftime
        for p in (mock.patch.object(setup, "STATE", root / "state"),
                  mock.patch.object(setup.time, "strftime", lambda fmt, t=None: real(fmt, SECOND))):
            p.start()
            self.addCleanup(p.stop)

    def kept(self) -> list:
        return sorted(int(p.read_text()) for p in self.backups.iterdir())

    def test_the_newest_copies_are_kept_when_more_than_ten_come_in_one_second(self):
        for n in range(14):
            self.file.write_text(str(n))
            setup.backup(self.file, keep=3)
        self.assertEqual(self.kept(), [11, 12, 13])

    def test_a_name_rotation_freed_is_never_given_to_the_newest_copy(self):
        for n in range(4):
            self.file.write_text(str(n))
            setup.backup(self.file, keep=2)
        self.assertEqual(self.kept(), [2, 3])
        self.assertFalse((self.backups / "settings.json.20261118-101500").exists())


def _back_up(file, results):
    """One devkit process backing up `file` five times, as a repair or an install writing it does: what it raised, or
    "" when every copy was made."""
    try:
        for _ in range(5):
            setup.backup(file, keep=3)
        results.put("")
    except BaseException as e:  # noqa: BLE001 - the test reports every class a backup raised
        results.put(f"{type(e).__name__}: {e}")


class ConcurrentBackupTests(unittest.TestCase):
    """Two processes writing one settings file (two repairs, a repair and an install) back it up at the same time:
    each rotation removes the same old copies, and one that another process removed first is no error."""

    def test_backups_made_by_several_processes_at_once_all_succeed(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        file = root / "settings.json"
        file.write_text('{"model": "opus"}\n')
        fork = multiprocessing.get_context("fork")  # the children share this test's patched state folder
        with mock.patch.object(setup, "STATE", root / "state"):
            for _ in range(6):
                results = fork.Queue()
                procs = [fork.Process(target=_back_up, args=(file, results)) for _ in range(4)]
                for p in procs:
                    p.start()
                raised = [r for r in (results.get(timeout=60) for _ in procs) if r]
                for p in procs:
                    p.join(30)
                self.assertEqual(raised, [])
        newest = max((root / "state" / "backups").iterdir(), key=lambda p: p.stat().st_mtime_ns)
        self.assertEqual(newest.read_text(), '{"model": "opus"}\n')


if __name__ == "__main__":
    unittest.main()
