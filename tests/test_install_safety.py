# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
#
# What `dev install` leaves when it does not go well: a copy it cannot write, two installs at once, a killed one, a
# step that failed, a session that still runs an old copy. Everything runs in the sandbox of test_pinned_install: a
# temporary HOME and a temporary devkit-like repository with a release tag. Tests carry comments, not docstrings
# (`dev test prove` leaves out tests with one). Run: python3 -m unittest tests.test_install_safety
import contextlib
import io
import json
import os
import stat
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _hermetic  # noqa: E402

_hermetic.activate()

from devkit import approvals, core, setup  # noqa: E402
import test_pinned_install as pinned  # noqa: E402  (its sandbox)


class InstallCase(pinned.Sandbox):
    # `dev install` from the checkout, up to where it starts itself again from the copy it pinned -> (exit code or
    # None when it got there, what it printed)
    def run_install(self, **kw):
        with mock.patch.object(core, "source_home", lambda: self.src), \
                mock.patch("os.execv", side_effect=pinned.Execd), contextlib.redirect_stdout(io.StringIO()) as out:
            try:
                rc = setup.run_install(**kw)
            except pinned.Execd:
                rc = None
        return rc, out.getvalue()


class PinFailureTests(InstallCase):
    # a copy that cannot be written (a full disk, a folder without permission) refuses the install with the system's
    # reason; the installed copy and its record stay as they were. It ended in devkit's crash report.
    def test_a_copy_that_cannot_be_written_is_refused_with_its_reason_and_changes_nothing(self):
        before = self.install()
        record = core.install_record()
        pinned.commit(self.src, "26.11.4")
        pinned.git(self.src, "tag", "v26.11.4")
        pinned.git(self.src, "push", "-q", "origin", "v26.11.4")
        # nosemgrep: python.lang.security.audit.insecure-file-permissions.insecure-file-permissions
        os.chmod(core.pin_root(), 0o555)
        try:
            rc, out = self.run_install()
        finally:
            # nosemgrep: python.lang.security.audit.insecure-file-permissions.insecure-file-permissions
            os.chmod(core.pin_root(), 0o755)
        self.assertEqual(rc, 1)
        self.assertIn("Permission denied", out)
        self.assertIn(f"{before.name} stays installed", out)
        self.assertEqual(core.install_record(), record)
        self.assertEqual(setup.verify_pin(before), [])

    # the copy the hooks run is being replaced and the new one cannot be moved into its place: the old one comes back
    def test_a_replacement_that_fails_puts_the_running_copy_back(self):
        copy = self.install()
        # nosemgrep: python.lang.security.audit.insecure-file-permissions.insecure-file-permissions
        os.chmod(copy / "README.md", 0o644)
        (copy / "README.md").write_text("changed\n")  # so the copy is rebuilt from git
        rename = os.rename

        def full(src, dst, *a, **k):
            if Path(dst) == copy and ".tmp-" in str(src):
                raise OSError(28, "No space left on device")
            return rename(src, dst, *a, **k)
        with mock.patch("os.rename", full):
            rc, out = self.run_install()
        self.assertEqual(rc, 1)
        self.assertIn("No space left on device", out)
        self.assertTrue((copy / "bin" / "dev").is_file())
        self.assertEqual([d.name for d in core.pin_root().iterdir()], [copy.name])

    # installing the same release again leaves the folder that running hooks read from alone: no moment without it
    def test_an_intact_copy_of_the_same_commit_is_not_replaced(self):
        copy = self.install()
        inode = copy.stat().st_ino
        self.assertEqual(self.install(), copy)
        self.assertEqual(copy.stat().st_ino, inode)
        self.assertEqual([d.name for d in core.pin_root().iterdir()], [copy.name])

    # a rollback to a version no longer on this Mac says how to get it, not only that it is missing
    def test_a_rollback_to_a_version_without_a_copy_says_how_to_install_it(self):
        self.install()
        rc, out = self.run_install(version="26.11.2")
        self.assertEqual(rc, 1)
        self.assertIn("no pinned copy of 26.11.2", out)
        self.assertIn("checkout v26.11.2", out)


class OneInstallTests(InstallCase):
    # a second install while one runs changes nothing and says so: both wrote the same copy, settings and links
    def test_a_second_install_while_one_runs_is_refused(self):
        with core.Lock(setup.INSTALL_LOCK) as held, mock.patch.object(setup, "INSTALL_WAIT", 0):
            self.assertTrue(held)
            rc, out = self.run_install()
        self.assertEqual(rc, 1)
        self.assertIn("another dev install is running", out)
        self.assertFalse(core.pin_root().exists())
        self.assertIsNone(self.run_install()[0])  # once it ended, the install goes on


class RunningSessionPinTests(InstallCase):
    # a session keeps the hooks it started with, which name the copy of that day: removing it leaves every hook of the
    # session failing. The record names the version; after a compaction only the process's start tells the copy
    def session(self, **kw):
        pid = os.getpid()
        rec = {"agent": "claude", "session": "s1", "pid": pid, "pid_start": approvals.pid_start(pid), **kw}
        (self.state / "sessions").mkdir(parents=True, exist_ok=True)
        (self.state / "sessions" / "claude-s1.json").write_text(json.dumps(rec))

    def copies(self, n):
        out = []
        for i in range(n):
            pinned.commit(self.src, f"26.11.{4 + i}")
            out.append(self.install(why="prune test"))
        return out

    def test_the_copy_a_running_session_started_with_is_kept(self):
        copies = self.copies(6)
        self.session(devkit="26.11.4")
        self.assertEqual(setup.prune_pins(), [copies[1].name, copies[2].name][::-1])
        self.assertTrue(copies[0].is_dir())

    def test_the_copy_installed_when_the_sessions_process_started_is_kept(self):
        copies = self.copies(6)
        made = [json.loads((c / core.PIN_MANIFEST).read_text())["created"] for c in copies]
        self.session(devkit="26.11.9", pid_started=(made[1] + made[2]) / 2)
        self.assertEqual(sorted(setup.prune_pins()), sorted([copies[0].name, copies[2].name]))
        self.assertTrue(copies[1].is_dir())

    def test_a_session_that_ended_keeps_no_copy(self):
        self.copies(6)
        self.session(devkit="26.11.4", pid=2 ** 22 + 7)
        self.assertEqual(len(setup.prune_pins()), 3)


if __name__ == "__main__":
    unittest.main()
