# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# A member's shell call that nothing works on: its shell ended without a result, or never started. The pins are real
# files that real processes wrote, as the PreToolUse hook's stamp makes a call's shell do.
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_stuck_calls -v
import subprocess
import sys
import time
import unittest
from pathlib import Path

for _d in ("lib", "tests"):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / _d))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)
from devkit import crew, identity  # noqa: E402
from devkit import progress as pg  # noqa: E402
from test_progress import TempState, launch  # noqa: E402


class StuckCallTests(unittest.TestCase):
    def setUp(self):
        self.state = TempState().__enter__()
        self.addCleanup(self.state.__exit__, None, None, None)
        self.now = time.time()
        pg.start("Invoices", plan=["export=20m"], now=self.now - 600)
        pg.assign("export", "Tank", why="test", now=self.now - 600)
        launch("a_tank", "devkit:tank", "Tank: export", at=self.now - 590)
        self.pin = Path(self.state.tmp.name) / "pin"

    def call(self, opened, shell=""):
        # the member's Bash call, opened at `opened`; `shell`: the command of the shell that writes its pin
        data = {"session_id": "s1", "agent_id": "a_tank", "tool_name": "Bash", "tool_use_id": "t1", "cwd": "/",
                "tool_input": {"command": "make export"}}
        pg.call_opened("claude", data, now=opened)
        pg.call_note(data, pin=str(self.pin), pin_by="shell")
        if not shell:
            return data
        p = subprocess.Popen(["/bin/sh", "-c", identity.pin_stamp(self.pin) + shell])
        self.addCleanup(lambda: (p.poll() is None and p.kill(), p.wait()))
        if shell == "true":
            p.wait()
        while not self.pin.exists():
            time.sleep(0.01)
        return data

    def main_hook(self, at):
        pg.reconcile_hook("claude", {"session_id": "s1"}, now=at)
        return [m["text"] for m in pg.load_run("claude", "s1").get("messages") or [] if "waits on" in m["text"]]

    def test_a_call_whose_shell_ended_is_told_once_after_its_grace(self):
        self.call(self.now - 5, "true")
        self.assertEqual(self.main_hook(self.now), [])  # its result's hook may still run
        told = self.main_hook(self.now + 100)
        self.assertEqual(len(told), 1, told)
        self.assertIn("Backend engineer (Tank) waits on `make export`, whose process has ended", told[0])
        self.assertEqual(len(self.main_hook(self.now + 200)), 1)
        self.assertIn("has no process", pg.crew_summary(pg.load_run("claude", "s1"), now=self.now + 200))

    def test_a_call_that_still_runs_is_left_alone(self):
        self.call(self.now - 5, "sleep 30; true")
        self.main_hook(self.now)
        self.assertEqual(self.main_hook(self.now + 300), [])

    def test_a_call_that_never_started_reads_as_a_permission_that_waits(self):
        data = self.call(self.now - 60)
        self.assertEqual(self.main_hook(self.now), [])
        told = self.main_hook(self.now + 240)
        self.assertEqual(len(told), 1, told)
        self.assertIn("may wait for the developer's permission", told[0])
        busy = crew.ready_view(pg.load_run("claude", "s1"))["busy"]
        self.assertIn("permission", busy[0]["stuck"])
        pg.call_closed(dict(data, hook_event_name="PostToolUse"))
        self.main_hook(self.now + 260)
        self.assertEqual(crew.ready_view(pg.load_run("claude", "s1"))["busy"][0]["stuck"], "")


if __name__ == "__main__":
    unittest.main()
