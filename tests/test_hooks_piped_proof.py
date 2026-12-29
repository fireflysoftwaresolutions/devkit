# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# A crew member's proof that runs where its exit code is not its own (a pipe, a redirect, a compound command) counts
# only by the record its `dev` command leaves of itself, and the command writes one only when its call carries the
# call token. Where the agent checks the developer's permission rules, devkit stamps the token on one bare devkit
# call only, never on a pipe: the PreToolUse hook then tells the member, before the call runs, to run the proof alone,
# so the crew gates do not send its report back for it. Where the call carries its token, the proof's own record
# counts (tests/test_proof_records.py), and the hook says nothing.
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_hooks_piped_proof -v
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402

_hermetic.activate()
from test_identity_token import TokenCase  # noqa: E402

ALONE = "as a command of its own"  # the words of the advice that tell the member how to run the proof


class PipedProofWarningTests(TokenCase):
    # the Release engineer works in a lane of the session's run (TokenCase.plan_with_link)
    def setUp(self):
        super().setUp()
        self.plan_with_link()

    def advice(self, command, aid="a_link", mode="default"):
        # -> (the context the hook gives the call, the call token it stamped or "")
        _, token, _ = self.hook(command, aid=aid, permission_mode=mode)
        return (self.last.get("additionalContext") or ""), token

    def test_a_proof_whose_call_cannot_record_it_is_told_to_run_alone_before_it_runs(self):
        # in Claude Code's default mode the piped call goes out without its token, so its dev command records nothing
        # and the gates would read tail's exit code; the member heard of it only when its report was sent back
        for command, proof in (("dev test prove tests/test_size.py 2>&1 | tail -20", "dev test prove"),
                               ("dev docs check > /tmp/docs.log 2>&1", "dev docs check"),
                               ("cd lockers && dev test run tests/test_size.py; echo done", "dev test")):
            with self.subTest(command=command):
                told, token = self.advice(command)
                self.assertEqual(token, "")
                self.assertIn(f"`{proof}` {ALONE}", told)
        # the calls whose result counts as they run hear nothing: one run alone, a piped one that carries its token,
        # the tech lead's own (no gate judges it), and a pipe of a dev command that is no proof
        for name, command, aid, mode in (
                ("alone", "dev test prove tests/test_size.py", "a_link", "default"),
                ("with its token", "dev test prove tests/test_size.py | tail -20", "a_link", "bypassPermissions"),
                ("the tech lead's", "dev test prove tests/test_size.py | tail -20", None, "default"),
                ("no proof", "dev ci | tail -5", "a_link", "default")):
            with self.subTest(name):
                self.assertNotIn(ALONE, self.advice(command, aid, mode)[0])


if __name__ == "__main__":
    unittest.main()
