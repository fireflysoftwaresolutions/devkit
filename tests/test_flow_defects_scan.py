# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
#
# `dev sec scan` with a scanner that does not end: the scan stops it, and what it started, at its limit and says so.
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_flow_defects_scan
import contextlib
import io
import os
import signal
import tempfile
import time
import sys
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE / "lib"))
sys.path.insert(0, str(TREE / "tests"))

import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)

from unittest import mock  # noqa: E402

from devkit import cli, core, security  # noqa: E402


class ScannerLimitTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root, self.bin = self.base / "notes", self.base / "bin"
        self.root.mkdir()
        self.bin.mkdir()
        (self.root / "plan.md").write_text("# Plan\n")

    def scan(self, limit):
        # `dev sec scan` with only the test's stand-in gitleaks installed -> (exit code, what it printed)
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}"}), \
                mock.patch.object(core, "have", lambda tool: tool == "gitleaks"), \
                mock.patch.object(security, "SCANNER_LIMIT", limit), contextlib.redirect_stdout(out):
            rc = security.scan(self.root)
        return rc, out.getvalue()

    def gitleaks(self, body):
        f = self.bin / "gitleaks"
        f.write_text("#!/bin/sh\n" + body)
        f.chmod(0o755)

    def test_a_scanner_past_its_limit_is_reported_as_unfinished_and_fails_the_scan(self):
        self.gitleaks("exec sleep 4\n")
        rc, out = self.scan(1)
        self.assertEqual(rc, 1, out)
        self.assertIn("did not finish within 1 s; scan incomplete", out)
        self.assertNotIn("invalid JSON", out)

    def test_a_scanner_past_its_limit_leaves_nothing_it_started_running(self):
        # a scanner that works in a child process, as semgrep does
        child = self.base / "child"
        self.gitleaks(f"sleep 60 &\necho $! > '{child}'\nwait\n")
        self.scan(1)
        pid = int(child.read_text())
        deadline = time.monotonic() + 5
        while cli._running(pid) and time.monotonic() < deadline:
            time.sleep(0.05)
        left = cli._running(pid)
        if left:
            os.kill(pid, signal.SIGKILL)
        self.assertFalse(left)

    def test_a_scanner_that_ends_in_time_keeps_its_own_result(self):
        self.gitleaks("echo '[]'\n")
        rc, out = self.scan(30)
        self.assertEqual(rc, 0, out)
        self.assertIn("none found", out)


if __name__ == "__main__":
    unittest.main()
