# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
#
# What devkit keeps of a hook run the agent stopped at its time limit, and of a slow one. A killed run left a start
# mark with no session, no duration and no place, so its timeout report (bug registry #57, #58, #49, #65, #70) said
# only which hook timed out. Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_hook_timeouts
import contextlib
import io
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS.parent / "lib"))
sys.path.insert(0, str(TESTS))

import _hermetic  # noqa: E402

_hermetic.activate()

from devkit import bugs, hooks, progress  # noqa: E402

# a Stop hook whose handler reads its payload, says it is ready, and then hangs until the agent stops it
CHILD = """
import io, json, sys, time
from pathlib import Path
sys.path.insert(0, {lib!r})
from devkit import bugs, hooks
bugs.BUGS = Path(sys.argv[1])
bugs.install_channel = lambda: "release"  # devkit's frames named as a release names them

def hangs(agent):
    hooks._stdin_json()
    Path(sys.argv[2]).write_text("ready")
    time.sleep(60)

hooks.HANDLERS["stop"] = hangs
sys.stdin = io.StringIO(json.dumps({{"session_id": "s-killed", "hook_event_name": "Stop"}}))
hooks.run("stop", "claude")
"""


class KilledHookTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bugs = self.root / "bugs"
        patch = mock.patch.object(bugs, "BUGS", self.bugs)
        patch.start()
        self.addCleanup(patch.stop)

    def run_and_stop(self):
        # the hook in its own process, stopped with SIGTERM once its handler runs, as the agent stops it at the limit
        script, ready = self.root / "child.py", self.root / "ready"
        script.write_text(CHILD.format(lib=str(TESTS.parent / "lib")))
        env = {k: v for k, v in os.environ.items() if k != "DEVKIT_HEADLESS"}
        proc = subprocess.Popen([sys.executable, str(script), str(self.bugs), str(ready)], env=env,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        self.addCleanup(lambda: proc.poll() is None and proc.kill())
        deadline = time.monotonic() + 30
        while not ready.exists() and proc.poll() is None and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertTrue(ready.exists(), proc.stderr.read().decode() if proc.poll() is not None else "not ready")
        proc.send_signal(signal.SIGTERM)
        proc.wait(30)
        [mark] = list((self.bugs / "hooks-running").glob("stop.*.json"))
        return proc.returncode, json.loads(mark.read_text())

    # the mark of a stopped run keeps its session, how long it ran and where it was; the timeout report carries them
    def test_a_stopped_run_leaves_its_session_duration_and_place_for_its_report(self):
        rc, mark = self.run_and_stop()
        self.assertEqual(rc, 128 + signal.SIGTERM)
        self.assertEqual(mark.get("session"), "s-killed")
        self.assertIsInstance(mark.get("elapsed"), (int, float))
        self.assertIn("hooks.run", mark.get("phase") or [])
        [found] = bugs.stale_hooks(now=time.time() + 3600)
        occ = json.loads((self.bugs / "occurrences.jsonl").read_text().splitlines()[-1])
        self.assertEqual((occ["kind"], occ["event"], occ["session"]), ("hook", "stop", "s-killed"))
        self.assertEqual(occ["frames"], mark["phase"])
        self.assertEqual(occ.get("duration"), mark["elapsed"])


class SlowHookTimingTests(unittest.TestCase):
    # a hook run at least HOOK_SLOW_S long is recorded in timing/ (kind hook), with its event and session
    def test_a_slow_hook_run_is_recorded_with_its_event_and_session(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        payload = json.dumps({"session_id": "s-slow", "hook_event_name": "Stop"})
        with mock.patch.object(progress, "TIMING", Path(tmp.name) / "timing"), \
                mock.patch.object(bugs, "BUGS", Path(tmp.name) / "bugs"), \
                mock.patch.object(hooks, "HOOK_SLOW_S", 0.0, create=True), \
                mock.patch.dict(hooks.HANDLERS, {"stop": lambda agent: hooks._stdin_json()}), \
                mock.patch("sys.stdin", io.StringIO(payload)), contextlib.redirect_stdout(io.StringIO()):
            os.environ.pop("DEVKIT_HEADLESS", None)
            hooks.run("stop", "claude")
            recs = progress.records(1, "hook")
        self.assertEqual([(r["what"], r["session"], r["agent"]) for r in recs], [("stop", "s-slow", "claude")])
        self.assertGreaterEqual(recs[0]["secs"], 0)


if __name__ == "__main__":
    unittest.main()
