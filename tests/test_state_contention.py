# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# The session's lock (state.hold, an exclusive flock on <state>/locks/rec-<agent>-<sid>.lock) under the conditions a
# busy Mac gives it, with real processes: many hook processes at once, and a lock file or record that cannot be
# opened or written because its disk is read-only or full. A hook fails open in each: it files no devkit bug, and a
# launch the lock kept out is recorded at the next hook. A holder that dies: test_state_lock_recovery.
# Progress state, the audit trail and devkit's bug registry in a temporary folder (test_progress.TempState).
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_state_contention -v
import errno
import json
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parent
LIB = TESTS.parent / "lib"
sys.path.insert(0, str(LIB))
sys.path.insert(0, str(TESTS))
import _hermetic  # noqa: E402

_hermetic.activate()  # run alone, this module gets the suite's temporary home too

from devkit import bugs, hooks, state  # noqa: E402
from devkit import progress as pg  # noqa: E402
from test_budget import _held  # noqa: E402
from test_progress import TempState  # noqa: E402

# a hook process of this session: the pre-tool hook's own call for a crew launch (hooks._pre_tool), with the wait a
# hook has for the session's record, in a devkit of its own pointed at the test's state
HOOK = r'''
import json, sys, time
sys.path.insert(0, sys.argv[1])
from pathlib import Path
from devkit import audit, bugs, hooks, state
from devkit import progress as pg
root = Path(sys.argv[2])
pg.RUNS, pg.SESSIONS, audit.AUDIT, bugs.BUGS = root / "runs", root / "sessions", root / "audit", root / "bugs"
state.WAIT, state.SAY_BUSY = float(sys.argv[3]), False
t0 = time.monotonic()
try:
    pg.note_agent_launch("claude", {"session_id": "s1", "tool_use_id": sys.argv[4],
                                    "tool_input": {"description": "Neo: " + sys.argv[4], "subagent_type": "devkit:neo"}})
except Exception as e:
    hooks._swallowed("pre-tool", e)
print(json.dumps({"secs": time.monotonic() - t0}))
'''

def hook_bugs() -> list:
    # every hook occurrence devkit's bug registry recorded in this test
    f = bugs.BUGS / "occurrences.jsonl"
    return [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []


class LockCase(unittest.TestCase):
    def setUp(self):
        self.state = TempState().__enter__()
        self.addCleanup(self.state.__exit__, None, None, None)
        self.root = Path(self.state.tmp.name)
        self.env = dict(os.environ, HOME=str(self.root / "home"))
        self.session = pg.session_path("claude", "s1")

    def hooks_at_once(self, tids, wait):
        # one hook process per launch, all started together -> each one's seconds in its call
        procs = [subprocess.Popen([sys.executable, "-c", HOOK, str(LIB), str(self.root), str(wait), tid],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=self.env, text=True)
                 for tid in tids]
        outs = [p.communicate(timeout=60) for p in procs]
        self.assertEqual([p.returncode for p in procs], [0] * len(procs), [err[-600:] for _, err in outs])
        return [json.loads(out.strip().splitlines()[-1])["secs"] for out, _ in outs]

    def launches(self) -> set:
        return set((state.read(self.session) or {}).get("launches") or {})


class ManyHookProcessesTests(LockCase):
    def test_every_launch_of_many_hook_processes_at_once_is_recorded_whether_the_lock_was_free_or_busy(self):
        busy = [f"toolu_busy{i}" for i in range(12)]
        free = [f"toolu_free{i}" for i in range(12)]
        # another devkit process holds the session's lock for as long as twelve hooks wait for it (a hook's wait is
        # its budget's time left, here 0.1 s): each one finds it busy
        with _held(self.session):
            self.hooks_at_once(busy, 0.1)
        self.assertEqual(self.launches() & set(busy), set())  # kept for the next hook, not half-applied
        # then twelve hooks at once that race only each other, each with a hook's whole wait
        t0 = time.monotonic()
        secs = self.hooks_at_once(free, state.HOOK_WAIT)
        took = time.monotonic() - t0
        self.assertEqual(self.launches() & set(free), set(free))
        pg.reconcile_hook("claude", {"session_id": "s1"})  # the session's next hook
        self.assertEqual(self.launches(), set(busy) | set(free))
        self.assertEqual(hook_bugs(), [])
        self.assertLess(max(secs), state.HOOK_WAIT, f"the longest call took {max(secs):.3f} s; all {took:.2f} s")


class UnwritableLockTests(LockCase):
    def test_a_lock_file_on_a_read_only_or_full_disk_is_a_refusal_and_a_hook_files_no_bug(self):
        lock, real = state.lock_file(self.session), os.open

        for code in (errno.EROFS, errno.ENOSPC, errno.EACCES):
            def refused(path, flags, *a, **k):  # the operating system's answer when the lock file is opened
                if str(path) == str(lock):
                    raise OSError(code, os.strerror(code), str(path))
                return real(path, flags, *a, **k)
            with self.subTest(error=errno.errorcode[code]), mock.patch.object(state.os, "open", refused):
                try:
                    state.update(self.session, lambda d: d.update(x=1))
                    raised = None
                except Exception as e:
                    raised = e
                # a `dev` command refuses with what to do (exit 75), never a crash; still an OSError with its errno
                self.assertIsInstance(raised, state.StateBusy)
                self.assertEqual((isinstance(raised, OSError), getattr(raised, "errno", None)), (True, code))
                self.assertIn(f"claude-s1.json cannot be locked: {os.strerror(code)}", str(raised))
                self.assertIn("then try again", str(raised))
                try:  # the pre-tool hook's own call (hooks._pre_tool)
                    pg.note_agent_launch("claude", {"session_id": "s1", "tool_use_id": "toolu_ro",
                                                    "tool_input": {"description": "Neo: x"}})
                except Exception as e:
                    hooks._swallowed("pre-tool", e)
        self.assertEqual(hook_bugs(), [])  # the disk is not devkit's defect

    def test_a_record_write_on_a_full_disk_is_a_refusal_a_hook_files_no_bug_and_the_record_stays_whole(self):
        # the lock file is there already, so the lock works; the write's temporary file finds no space
        before, real = state.read(self.session), state.tempfile.mkstemp

        def full(*a, **k):
            if k.get("dir") == str(self.session.parent):
                raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), k["dir"])
            return real(*a, **k)
        with mock.patch.object(state.tempfile, "mkstemp", full):
            try:
                state.update(self.session, lambda d: d.update(x=1))
                raised = None
            except Exception as e:
                raised = e
            try:  # the pre-tool hook's own call (hooks._pre_tool)
                pg.note_agent_launch("claude", {"session_id": "s1", "tool_use_id": "toolu_full",
                                                "tool_input": {"description": "Neo: x"}})
            except Exception as e:
                hooks._swallowed("pre-tool", e)
        self.assertIsInstance(raised, state.StateBusy)
        self.assertEqual(getattr(raised, "errno", None), errno.ENOSPC)
        self.assertIn("claude-s1.json cannot be written: No space left on device", str(raised))
        self.assertEqual(state.read(self.session), before)
        self.assertEqual(hook_bugs(), [])


if __name__ == "__main__":
    unittest.main()
