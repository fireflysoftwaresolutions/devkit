# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# `dev sync` when the handoff push fails on a full disk: the record of the failure (handoff-push-failed.json) cannot be
# written either, and commit_push still ends with "failed" and its warning, never with a crash (exit 70 at the end of
# dev sync). A real handoff repository one commit ahead of its origin in a temporary folder; the push itself is the
# stand-in that fails, so nothing reaches a network.
# Run: python3 -m unittest tests.test_sync_push_failed
import contextlib
import errno
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE / "lib"))
sys.path.insert(0, str(TREE / "tests"))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)

from devkit import audit, cli, core, work  # noqa: E402
from devkit.core import git  # noqa: E402

FULL = "fatal: unable to write to the pack: No space left on device"


class FullDiskPushTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(core.real(tmp.name))
        self.state, self.handoff, origin = root / "state", root / "handoff", root / "origin.git"
        self.state.mkdir()
        git(root, "init", "-q", "--bare", "-b", "main", str(origin))
        git(root, "init", "-q", "-b", "main", str(self.handoff))
        for args in (("config", "user.name", "Ada"), ("config", "user.email", "ada@example.com"),
                     ("remote", "add", "origin", str(origin))):
            git(self.handoff, *args)
        (self.handoff / "README.md").write_text("# handoff\n")
        git(self.handoff, "add", "-A")
        git(self.handoff, "commit", "-q", "-m", "start")
        git(self.handoff, "push", "-q", "-u", "origin", "main")
        (self.handoff / "notes.md").write_text("a note this Mac has not pushed\n")
        git(self.handoff, "add", "-A")
        git(self.handoff, "commit", "-q", "-m", "a note")  # one commit ahead: the push is due
        for patch in (mock.patch.object(core, "STATE", self.state), mock.patch.object(work, "HANDOFF", self.handoff),
                      mock.patch.object(audit, "AUDIT", self.state / "audit"),
                      mock.patch.object(work, "rebase_fetched", lambda *a, **k: (True, "")),
                      mock.patch.object(work, "pull_rebase", lambda *a, **k: (True, "")),
                      mock.patch.object(work, "push_handoff", lambda *a, **k: (False, FULL))):
            patch.start()
            self.addCleanup(patch.stop)

    def test_a_push_that_fails_on_a_full_disk_is_said_and_never_crashes_dev_sync(self):
        failed = work.push_failed_file()
        real_write = Path.write_text

        def write_text(path, *a, **k):  # the disk is full: the failure's own record cannot be written
            if path == failed:
                raise OSError(errno.ENOSPC, "No space left on device", str(path))
            return real_write(path, *a, **k)
        with mock.patch.object(Path, "write_text", write_text), contextlib.redirect_stderr(io.StringIO()) as err, \
                contextlib.redirect_stdout(io.StringIO()) as out:
            result = cli.commit_push(urgent=True)
        self.assertEqual(result, "failed")
        self.assertIn(f"handoff push failed: {FULL}", err.getvalue() + out.getvalue())
        self.assertFalse(failed.exists())


if __name__ == "__main__":
    unittest.main()
