# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""`dev dashboard` opens the page in the developer's browser, but never from a devkit that runs in a test sandbox (a
temporary HOME, core.sandbox_path): a test's devkit child would open a browser on the developer's screen. `open` is
a stand-in. Run: python3 -m unittest tests.test_dashboard_open -v"""
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)

from devkit import core, dashboard  # noqa: E402


class OpenInBrowserTests(unittest.TestCase):
    def test_the_page_opens_in_the_browser_only_outside_a_test_sandbox(self):
        tmp = Path(tempfile.mkdtemp(prefix="open-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        opened = tmp / "opened.txt"
        stand_in = tmp / "open"  # macOS `open`, played by a script that records what it was asked to open
        stand_in.write_text(f"#!/bin/sh\nprintf '%s\\n' \"$*\" >> '{opened}'\n")
        stand_in.chmod(0o755)
        page = tmp / "dashboard.html"
        with mock.patch.dict(os.environ, {"PATH": f"{tmp}{os.pathsep}{os.environ['PATH']}"}):
            with mock.patch.object(core, "sandbox_path", return_value=["/var/tmp/devkit-test/bin"]):
                dashboard.open_in_browser(page)
            self.assertFalse(opened.exists(), "a test sandbox's devkit opened the developer's browser")
            with mock.patch.object(core, "sandbox_path", return_value=[]):
                dashboard.open_in_browser(page)
        self.assertEqual(opened.read_text().splitlines(), [str(page)])


if __name__ == "__main__":
    unittest.main()
