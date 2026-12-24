# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# Whose wait `dev watch --wait` is while many crew lanes keep the session's record busy: a background call closes as it
# starts, so the wait names its caller from the call's kept record and its shell's pin, also when the hooks could not
# write the session record in time. And a member reads its own messages when only its call token names its lane.
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_wait_caller -v
import contextlib
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

for _d in ("tests", "lib"):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / _d))
import _hermetic  # noqa: E402

_hermetic.activate()
from devkit import identity, state  # noqa: E402
from devkit import progress as pg  # noqa: E402
from test_identity_token import AGENT, SIBLING, TokenCase  # noqa: E402

WAIT = ("dev", "watch", "--wait")


class BusySessionWaitTests(TokenCase):
    def setUp(self):
        super().setUp()
        self.plan_with_link()  # a crew lane works, so a caller devkit cannot name is refused
        self.closed(self.hook("git status")[0])  # and the session's calls carry tokens

    @contextlib.contextmanager
    def busy(self):
        # the session record is held by the hooks of other lanes for as long as this one may wait
        with mock.patch.object(identity, "_session_update", side_effect=state.StateBusy("held by another hook")):
            yield

    def wait(self, token=""):
        identity._forget()
        env = {identity.CALL_VAR: token} if token else {}
        with mock.patch.dict(os.environ, env), mock.patch.object(sys, "argv", list(WAIT)):
            return identity.consumer(False)

    def tokenless(self, **inp):
        # the hook could not list the call, so it goes out without its token: its shell still writes its pin
        with self.busy():
            data, token, new = self.hook(" ".join(WAIT), run_in_background=True, **inp)
        self.assertEqual(token, "")
        self.assertIn("set -C; printf", new)
        identity.pin_path("s1", data["tool_use_id"]).write_text(f"{self.shell}\n")
        self.closed(data)
        return data

    def test_a_wait_whose_close_the_session_record_has_not_listed_yet_is_the_tech_leads(self):
        data, token, _ = self.hook(" ".join(WAIT), run_in_background=True)
        with self.busy():
            self.closed(data)
        self.assertEqual(self.wait(token), "main")

    def test_a_state_change_in_that_window_is_still_refused(self):
        data, token, _ = self.hook("dev progress add extra", run_in_background=True)
        with self.busy():
            self.closed(data)
        self.assertEqual(self.dev("progress", "add", "extra", token=token)[0], 2)
        self.assertFalse(self.added())

    def test_a_wait_that_went_out_without_its_token_is_named_by_its_shells_pin(self):
        self.tokenless()
        self.chain = [(self.shell, ""), (AGENT, self.agent_line)]
        self.assertEqual(self.wait(), "main")

    def test_a_members_tokenless_wait_is_the_members(self):
        self.tokenless(aid="a_link")
        self.chain = [(self.shell, ""), (AGENT, self.agent_line)]
        self.assertEqual(self.wait(), "a_link")

    def test_the_same_wait_in_another_shell_names_nobody(self):
        self.tokenless()
        self.chain = [(SIBLING, "zsh"), (AGENT, self.agent_line)]
        with self.assertRaises(identity.IdentityError):
            self.wait()


class MemberReadTests(TokenCase):
    # the Release engineer's `dev crew read` inside a longer command: no lane variable, only the call's token
    def test_a_member_reads_a_message_to_its_lane_and_no_one_elses(self):
        self.plan_with_link()
        long = "Check the locker sizes in the release notes. " * 20
        mine = pg._ask_into("claude", "s1", long, "a_link", "main", 1.0)
        lead = pg._ask_into("claude", "s1", long, "main", "ci", 1.0)
        for ref, rc in ((mine["id"], 0), (lead["id"], 2)):
            with self.subTest(ref=ref):
                _, token, _ = self.hook(f"for r in {ref}; do dev crew read $r --json; done", aid="a_link")
                got, out = self.dev("crew", "read", ref, "--json", token=token)
                self.assertEqual(got, rc, out)
                self.assertEqual("Check the locker sizes" in out, rc == 0)


if __name__ == "__main__":
    unittest.main()
