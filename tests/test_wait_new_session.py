# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# `dev watch --wait` when a compaction gives the conversation a new session id: the wait armed before ends once and
# says how to arm again, and every wait armed after it waits for the run where it is now, whichever id its process
# still carries, and also when the conversation goes back to its first id.
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_wait_new_session -v
import json
import os
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

for _d in ("lib", "tests"):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / _d))
import _hermetic  # noqa: E402

_hermetic.activate()
from devkit import hooks, identity, watch  # noqa: E402
from devkit import progress as pg  # noqa: E402
from test_state_e2e import dev  # noqa: E402
from test_watch import WatchCase  # noqa: E402


class NewSessionIdTests(WatchCase):
    PID = os.getpid()  # a process that runs, as the agent's does

    def setUp(self):
        super().setUp()
        self.run_with_member()
        self.record("s1", started=time.time() - 3600, pid=self.PID)
        self.stack.enter_context(mock.patch.object(identity, "consumer", lambda for_me, cwd=None: "main"))

    def record(self, sid, **fields):
        f = pg.session_path("claude", sid)
        have = json.loads(f.read_text()) if f.exists() else {}
        f.write_text(json.dumps({**have, "agent": "claude", "session": sid, **fields}))

    def claims(self, sid, takeover=False):
        # the hook that registers session `sid` in the conversation's agent process
        hooks._claim_process("claude", sid, pg.session_path("claude", sid), self.PID, takeover=takeover)

    def compacted(self):
        self.record("s2", started=time.time())
        self.claims("s2")

    def wait_from(self, sid, *actions):
        # a wait whose process names session `sid`, while a member asks a question in the conversation's run
        script = self.world(*actions, lambda: self.ask())
        with mock.patch.dict(os.environ, {"DEVKIT_SESSION": f"claude:{sid}"}), \
                mock.patch.object(pg, "_ancestor_pids", lambda: []), \
                mock.patch.object(sys, "argv", ["dev", "watch", "--wait"]):
            rc, out, err = dev("watch", "--wait", "--timeout", "5")
        return rc, out + err, script

    def ask(self):
        sid = next(s for s in ("s1", "s2") if pg.load_run("claude", s))
        pg._ask_into("claude", sid, "May I rename the column?", None, "a1", self.clock.t)

    def test_a_wait_armed_under_the_new_id_waits(self):
        self.compacted()
        rc, out, _ = self.wait_from("s2")
        self.assertEqual(rc, 0, out)
        self.assertIn("May I rename the column?", out)

    def test_a_wait_from_a_process_that_still_names_the_old_id_waits_for_the_moved_run(self):
        self.compacted()
        rc, out, _ = self.wait_from("s1")
        self.assertEqual(rc, 0, out)
        self.assertIn("May I rename the column?", out)

    def test_a_wait_after_the_conversation_went_back_to_its_first_id_waits(self):
        self.compacted()
        self.claims("s1", takeover=True)  # the first id's own main-session call: the live conversation
        self.assertIsNotNone(pg.load_run("claude", "s1"))
        rc, out, _ = self.wait_from("s1")
        self.assertEqual(rc, 0, out)
        self.assertIn("May I rename the column?", out)

    def test_the_wait_armed_before_the_new_id_ends_once_and_says_how_to_arm_again(self):
        rc, out, script = self.wait_from("s1", self.compacted)
        self.assertEqual(rc, watch.EXIT["timeout"], out)
        self.assertIn("goes on under session claude:s2", out)
        self.assertIn("arm again: dev watch --wait", out)
        self.assertEqual(script.calls, 1)

    def test_a_newer_session_that_starts_never_gives_its_run_to_an_older_record(self):
        # without the live conversation's own call, an older record that registers again takes nothing
        self.compacted()
        self.claims("s1")
        self.assertIsNone(pg.load_run("claude", "s1"))


if __name__ == "__main__":
    unittest.main()
