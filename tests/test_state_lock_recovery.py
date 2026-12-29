# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# The session's lock after its holder dies: a holder killed halfway through a write (SIGKILL, or the SIGTERM an agent
# sends a hook at its time limit), and a lock file a dead process left behind with its pid in it. The lock is an
# exclusive flock, which the kernel lets go when its process ends, and a write lands by renaming a whole temporary
# file over the record, so the next hook gets the lock at once and finds the record whole. devkit 26.12.1 already
# behaves so; these tests keep it so (a lock that relied on a pid file, or a write in place, fails them).
# Progress state in a temporary folder (test_state_contention.LockCase).
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_state_lock_recovery -v
import signal
import subprocess
import sys
import time
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS.parent / "lib"))
sys.path.insert(0, str(TESTS))
import _hermetic  # noqa: E402

_hermetic.activate()  # run alone, this module gets the suite's temporary home too

from devkit import state  # noqa: E402
from devkit import progress as pg  # noqa: E402
from test_state_contention import LIB, LockCase  # noqa: E402

# a holder of the session's lock that stops halfway through a write: the new record is in its temporary file, not
# renamed over the record yet; a pre-tool hook's SIGTERM handler is installed, as hooks.run installs it
HOLDER = r'''
import json, os, sys, time
sys.path.insert(0, sys.argv[1])
from pathlib import Path
from devkit import bugs, hooks, state
from devkit import progress as pg
root = Path(sys.argv[2])
pg.SESSIONS, bugs.BUGS = root / "sessions", root / "bugs"
hooks._on_term_installed("pre-tool", time.monotonic())
f = pg.session_path("claude", "s1")
with state.hold(f):
    doc = dict(state.load(f), half="written by a holder that never finished")
    f.with_name(f".{f.name}.{os.getpid()}.halfway.tmp").write_text(json.dumps(doc)[:40])
    print("held", flush=True)
    time.sleep(60)
'''



class KilledHolderTests(LockCase):
    def holder(self):
        p = subprocess.Popen([sys.executable, "-c", HOLDER, str(LIB), str(self.root)], stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, env=self.env, text=True)
        self.addCleanup(lambda: p.poll() is None and p.kill())
        self.assertEqual(p.stdout.readline().strip(), "held", p.stderr.read() if p.poll() is not None else "")
        return p

    def test_a_holder_killed_mid_write_frees_the_lock_at_once_and_leaves_the_record_whole(self):
        for sig in (signal.SIGKILL, signal.SIGTERM):  # SIGTERM: the agent stops a hook at its time limit
            with self.subTest(signal=sig.name):
                p = self.holder()
                p.send_signal(sig)
                p.wait(timeout=10)
                t0 = time.monotonic()
                with mock.patch.object(state, "WAIT", state.HOOK_WAIT):
                    pg.note_agent_launch("claude", {"session_id": "s1", "tool_use_id": f"toolu_after_{sig.name}",
                                                    "tool_input": {"description": "Neo: x"}})
                took = time.monotonic() - t0
                doc = state.read(self.session)
                self.assertIn(f"toolu_after_{sig.name}", doc.get("launches") or {})
                self.assertNotIn("half", doc)  # the holder's unfinished write never reached the record
                # under the hook's own wait: a lock still held would have used it all, then refused
                self.assertLess(took, state.HOOK_WAIT, f"took {took:.3f} s")


class StaleLockFileTests(LockCase):
    def test_a_lock_file_a_dead_process_left_with_its_pid_in_it_does_not_hold_the_record(self):
        lock = state.lock_file(self.session)
        lock.parent.mkdir(parents=True, exist_ok=True)
        dead = subprocess.Popen([sys.executable, "-c", "import fcntl, os, sys\n"
                                 "fd = os.open(sys.argv[1], os.O_RDWR | os.O_CREAT, 0o600)\n"
                                 "fcntl.flock(fd, fcntl.LOCK_EX)\nos.write(fd, str(os.getpid()).encode())\n"
                                 "os._exit(0)\n", str(lock)], env=self.env)
        dead.wait(timeout=10)
        self.assertEqual(lock.read_text(), str(dead.pid))  # the file is still there, with a pid nobody runs
        t0 = time.monotonic()
        with mock.patch.object(state, "WAIT", state.HOOK_WAIT):
            state.update(self.session, lambda d: d.update(after="the dead process"))
        took = time.monotonic() - t0
        self.assertEqual(state.read(self.session).get("after"), "the dead process")
        # under the hook's own wait: a lock still held would have used it all, then refused
        self.assertLess(took, state.HOOK_WAIT, f"took {took:.3f} s")


if __name__ == "__main__":
    import unittest
    unittest.main()
