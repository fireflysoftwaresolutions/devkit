# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# A hook run's time budget (lib/devkit/budget.py): every lock wait of a hook, a record's (state.hold) and a file's
# (core.file_lock), ends by the hook's deadline; and a hook's budget is its event's limit less a margin.
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_budget
import contextlib
import fcntl
import os
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parent
sys.path.insert(0, str(ROOT / "lib"))
sys.path.insert(0, str(TESTS))
import _hermetic  # noqa: E402

_hermetic.activate()  # a probe that imports this module by path gets the suite's temporary home too

from devkit import bugs, core, hooks, state  # noqa: E402
from test_bugs_detect import BugState  # noqa: E402
from test_language_neutral_hooks import HookCase  # noqa: E402


@contextlib.contextmanager
def _held(path):
    # another holder of the record's lock: a descriptor of its own, as another devkit process has
    lock = state.lock_file(path)
    lock.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(lock), os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(fd, fcntl.LOCK_EX)
    try:
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _limits(**seconds):
    # the hook settings' time limits as the budget reads them (bugs._hook_limits), by event
    return mock.patch.object(bugs, "_hook_limits",
                             lambda agent=None: {k.replace("_", "-"): v for k, v in seconds.items()})


class LockWaitTests(BugState, HookCase):
    # a wait inside a real hook run, which has its event's budget: a 1 s limit gives 0.8 s
    def setUp(self):
        super().setUp()
        self.bug_state()

    def in_hook(self, work, limit):
        # `work` as the prompt hook's handler, under a `limit` second time limit -> what it returned
        out = []

        def handler(agent):
            hooks._stdin_json()
            out.append(work())
        with mock.patch.dict(hooks.HANDLERS, {"prompt": handler}), _limits(prompt=limit):
            self.hook("prompt", {"session_id": "s9", "hook_event_name": "UserPromptSubmit", "cwd": str(self.root)})
        return out[0] if out else None

    def test_a_record_lock_wait_ends_by_the_hooks_deadline(self):
        record = self.root / "runs" / "claude-s9.json"

        def wait():
            t0 = time.monotonic()
            try:
                with state.hold(record, wait=3.0):
                    return "taken"
            except state.StateHeld:
                return time.monotonic() - t0
        with _held(record):
            waited = self.in_hook(wait, limit=1)
        self.assertLess(waited, 1.5)  # the budget's 0.8 s less its reserve, not the 3 s asked for
        self.assertEqual(self.in_hook(wait, limit=0), "taken")  # no time left at all: a free lock is still taken

    def test_a_file_lock_wait_ends_by_the_hooks_deadline(self):
        target = self.root / "notes.md"
        taken, release = threading.Event(), threading.Event()

        def holder():  # another holder: file_lock is re-entrant only within one thread
            with core.file_lock(target, 0):
                taken.set()
                release.wait(10)

        def wait():
            t0 = time.monotonic()
            with core.file_lock(target, 3.0) as got:
                return "taken" if got else time.monotonic() - t0
        with mock.patch.object(core, "STATE", self.root):
            t = threading.Thread(target=holder)
            t.start()
            try:
                self.assertTrue(taken.wait(5))
                waited = self.in_hook(wait, limit=1)
            finally:
                release.set()
                t.join(10)
        self.assertLess(waited, 1.5)  # the budget's 0.8 s less its reserve, not the 3 s asked for

    def test_a_hooks_budget_is_its_limit_less_a_margin(self):
        # 2 s of margin, a fifth of a limit under 10 s; no budget for an event the settings give no limit
        with _limits(pre_tool=15, stop=10, session_end=3):
            self.assertEqual(hooks._budget_seconds("pre-tool"), 13.0)
            self.assertEqual(hooks._budget_seconds("stop"), 8.0)
            self.assertAlmostEqual(hooks._budget_seconds("session-end"), 2.4)
            self.assertIsNone(hooks._budget_seconds("statusline"))


if __name__ == "__main__":
    unittest.main()
