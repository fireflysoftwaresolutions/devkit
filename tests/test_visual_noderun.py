# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
#
# lib/devkit/visual/noderun.py stops a node driver that outlived its timeout with what it started. The capture driver
# (capture.cjs) starts the design detector detached, in a process group of its own, and the detector's command line
# does not name the run's folder: while the driver runs, its parentage leads to it; once the driver failed and was
# reaped, only the TMPDIR the detector inherited does, and the driver's pid may be another process's. A stand-in
# driver here starts a detector the way capture.cjs does (detached, stdout piped, the other streams ignored): a
# wrapper process that runs the detector, which runs its engine as a child of its own, the way `dev impeccable
# detect` does. None of them answers, and each writes its pid to a file outside the run's folder. After the timeout,
# or after the driver fails, none of the three may be left.
# The tests need node and skip without it. Tests carry comments, not docstrings: `dev test prove` leaves out tests
# with a docstring.
# Run: python3 -m unittest tests.test_visual_noderun
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import _hermetic  # noqa: E402

_hermetic.activate()
sys.path.insert(0, str(ROOT / "lib"))

from devkit.visual import noderun  # noqa: E402

NODE = shutil.which("node")
TIMEOUT = 8  # seconds: time for the wrapper, the detector and its engine to start, even on a loaded Mac

# argv: the pid file. Each process appends its pid, the engine last, and then waits two minutes.
ENGINE = "require('fs').appendFileSync(process.argv[1], String(process.pid) + '\\n'); setTimeout(() => {}, 120000);"
DETECTOR = ("require('fs').appendFileSync(process.argv[1], String(process.pid) + '\\n'); "
            "require('child_process').spawn(process.execPath, ['-e', " + json.dumps(ENGINE) + ", process.argv[1]], "
            "{ stdio: ['ignore', 'inherit', 'ignore'] }).on('exit', () => process.exit(1));")
WRAPPER = ("import os, subprocess, sys; f = open(sys.argv[-1], 'a'); f.write(str(os.getpid()) + '\\n'); f.close(); "
           "sys.exit(subprocess.call(sys.argv[1:]))")
# argv: the wrapper's command as JSON. Starts it as capture.cjs starts the detector, then hangs.
DRIVER = r"""
const [command, ...args] = JSON.parse(process.argv[1]);
require('child_process').spawn(command, args, { stdio: ['ignore', 'pipe', 'ignore'], detached: true });
setInterval(() => {}, 1000);
"""
# argv: the wrapper's command as JSON, then the pid file. Starts it as capture.cjs starts the detector, waits until
# the wrapper, the detector and the engine have all written their pids, then fails with exit 3.
CRASHING_DRIVER = r"""
const fs = require('fs');
const [command, ...args] = JSON.parse(process.argv[1]);
require('child_process').spawn(command, args, { stdio: ['ignore', 'pipe', 'ignore'], detached: true });
setInterval(() => {
  let started = 0;
  try { started = fs.readFileSync(process.argv[2], 'utf8').split('\n').filter(Boolean).length; } catch (_) {}
  if (started >= 3) process.exit(3);
}, 50);
"""
# argv: the pid file. A process that writes its pid, starts a detached child that writes its own, and waits.
BYSTANDER = r"""
const fs = require('fs');
fs.appendFileSync(process.argv[1], String(process.pid) + '\n');
require('child_process').spawn(process.execPath, ['-e',
  "require('fs').appendFileSync(process.argv[1], String(process.pid) + '\\n'); setTimeout(() => {}, 120000);",
  process.argv[1]], { stdio: 'ignore', detached: true });
setTimeout(() => {}, 120000);
"""


def _alive(pid: int) -> bool:
    # a process that ended but was not reaped yet (a zombie) has ended
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(state) and not state.startswith("Z")


@unittest.skipUnless(NODE, "node is not on PATH")
class TheTimeoutStopsTheDriversDetachedChildren(unittest.TestCase):
    def setUp(self):
        self.top = Path(tempfile.mkdtemp(prefix="visual-noderun-test-"))
        self.addCleanup(shutil.rmtree, self.top, True)
        self.pid_file = self.top / "detector.pid"
        self.addCleanup(self._kill)

    def _pids(self):
        try:
            return [int(line) for line in self.pid_file.read_text().split()]
        except (OSError, ValueError):
            return []

    def _kill(self):
        # what the code under test left running is stopped here, by pid, so a failing test leaves nothing
        for pid in self._pids():
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass

    def test_a_hung_detector_started_detached_is_stopped_with_its_wrapper_and_engine(self):
        wrapper = [sys.executable, "-c", WRAPPER, NODE, "-e", DETECTOR, str(self.pid_file)]
        with self.assertRaises(subprocess.TimeoutExpired):
            noderun.run([NODE, "-e", DRIVER, json.dumps(wrapper)], timeout=TIMEOUT, within=self.top)
        pids = self._pids()
        self.assertEqual(len(pids), 3, f"the wrapper, the detector and its engine did not all start: {pids}")
        for pid, who in zip(pids, ("wrapper", "detector", "engine")):
            deadline = time.monotonic() + 5
            while _alive(pid) and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertFalse(_alive(pid), f"the {who} {pid} outlived the stopped run")


    # The driver fails (a crash, an error exit) after it started the detector: by the time run() stops what it
    # started, the driver is reaped and its detached detector belongs to launchd, so the driver's parentage no longer
    # leads to it. The detector, its wrapper and its engine inherited TMPDIR, which names the run's folder.
    @unittest.skipUnless(sys.platform == "darwin", "ps -E (each process's environment) is macOS's")
    def test_a_driver_that_fails_leaves_no_detached_detector_behind(self):
        wrapper = [sys.executable, "-c", WRAPPER, NODE, "-e", DETECTOR, str(self.pid_file)]
        result = noderun.run([NODE, "-e", CRASHING_DRIVER, json.dumps(wrapper), str(self.pid_file)],
                             timeout=TIMEOUT * 2, within=self.top)
        self.assertEqual(result.returncode, 3, result.stderr)
        pids = self._pids()
        self.assertEqual(len(pids), 3, f"the wrapper, the detector and its engine did not all start: {pids}")
        for pid, who in zip(pids, ("wrapper", "detector", "engine")):
            deadline = time.monotonic() + 5
            while _alive(pid) and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertFalse(_alive(pid), f"the {who} {pid} outlived the failed driver")

    # Once the driver is reaped, its pid is free and may be another process's: stop() then matches nobody by that pid,
    # neither the process nor its children. A bystander that leads a group of its own, with a detached child, stands
    # in for the process that took the pid; neither names the run's folder.
    def test_a_reaped_driver_s_pid_never_leads_to_another_process_or_its_children(self):
        bystander = subprocess.Popen([NODE, "-e", BYSTANDER, str(self.pid_file)], stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        self.addCleanup(bystander.wait)
        self.addCleanup(bystander.kill)
        deadline = time.monotonic() + TIMEOUT
        while len(self._pids()) < 2 and time.monotonic() < deadline:
            time.sleep(0.05)
        pids = self._pids()
        self.assertEqual(pids[:1], [bystander.pid], f"the bystander and its child did not both start: {pids}")
        folder = tempfile.mkdtemp(prefix="devkit-node-", dir=str(self.top))
        reaped = types.SimpleNamespace(pid=bystander.pid, returncode=1)  # what a driver is after communicate()
        noderun.stop(reaped, folder)
        # a group stop() killed ends within a second, the bystander's child with it
        with self.assertRaises(subprocess.TimeoutExpired, msg="stop() killed the bystander that took the pid"):
            bystander.wait(timeout=1)
        self.assertTrue(_alive(pids[1]), "stop() killed the child of the bystander that took the pid")


if __name__ == "__main__":
    unittest.main()
