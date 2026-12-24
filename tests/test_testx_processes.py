# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""The processes a `dev test` run started end with it: what a test left running, and the runner of a dev that is stopped.
Hermetic: tiny git repositories in temporary folders (test_testx.Env).
Run: python3 -m unittest tests.test_testx_processes -v"""
import os
import signal
import subprocess
import sys
import time
import unittest
from pathlib import Path

LIB = str(Path(__file__).resolve().parents[1] / "lib")
sys.path.insert(0, LIB)
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)

from test_testx import Env, dev  # noqa: E402

# a test that starts a server and leaves it running, or waits in it, after writing its process id
LEAVES = """
    import subprocess, sys, unittest


    class T(unittest.TestCase):
        def test_server(self):
            p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
            with open("server.pid", "w") as fh:
                fh.write(str(p.pid))
            {then}
    """


def until(check, secs=20):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        found = check()
        if found:
            return found
        time.sleep(0.05)
    return check()


def gone(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


class LeftProcessTests(unittest.TestCase):
    def repo(self, e, then):
        r = e.repo({".gitignore": "server.pid\n__pycache__/\n", "tests/test_server.py": LEAVES.replace("{then}", then)})
        self.addCleanup(self.stop, r / "server.pid", (r / "server.pid").exists)
        return r

    def stop(self, path, exists):
        if exists():
            with self.subTest("clean up"):
                os.kill(int(path.read_text()), signal.SIGKILL)

    def test_what_a_test_leaves_running_stops_with_the_run(self):
        with Env() as e:
            r = self.repo(e, "self.assertFalse(p.poll())")
            began = time.monotonic()
            rc, out, err = dev(r, "run", "tests/test_server.py")
            self.assertEqual(0, rc, out + err)
            self.assertLess(time.monotonic() - began, 45)  # the server holds the run's output open for a minute
            pid = int((r / "server.pid").read_text())
            self.assertTrue(until(lambda: gone(pid)))

    def test_a_stopped_dev_test_stops_its_runner_and_the_tests_children(self):
        with Env() as e:
            r = self.repo(e, "p.wait()")
            code = ("import sys\nfrom pathlib import Path\nfrom devkit import core, testx\n"
                    f"core.STATE = Path({str(e.root / 'state')!r})\ntestx.TMP_ROOT = Path({str(e.root / 'devtmp')!r})\n"
                    f"testx.run_tests({str(r)!r}, testx.detect({str(r)!r})[0], all_=True)\n")
            p = subprocess.Popen([sys.executable, "-c", code], env=dict(os.environ, PYTHONPATH=LIB),
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.addCleanup(p.kill)
            pid = int(until(lambda: (r / "server.pid").exists() and (r / "server.pid").read_text()) or 0)
            self.assertTrue(pid)
            p.send_signal(signal.SIGTERM)
            self.assertEqual(128 + signal.SIGTERM, p.wait(timeout=30))
            self.assertTrue(until(lambda: gone(pid)))


if __name__ == "__main__":
    unittest.main()
