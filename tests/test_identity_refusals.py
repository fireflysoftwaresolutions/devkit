# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
#
# identity.IdentityError and progress.StepError are devkit's refusals (core.Refusal): a command that forgets to
# catch one still refuses with the reason and exit 2. Before, the refusal reached cli.main's crash handler, exited
# 70 and was reported to the bug registry as devkit's own crash (bug registry: dev commit and dev crew owner on
# 26.11.24, dev watch on 26.11.21). Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_identity_refusals
import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS.parent / "lib"))
sys.path.insert(0, str(TESTS))

import _hermetic  # noqa: E402

_hermetic.activate()

from devkit import bugs, cli, identity, progress  # noqa: E402


class UncaughtRefusalTests(unittest.TestCase):
    # `dev watch` names its session before any handler: an identity or step refusal raised there reaches cli.main
    # uncaught, which refuses with the reason instead of reporting a crash
    def test_an_uncaught_identity_or_step_refusal_refuses_instead_of_crashing(self):
        for exc in (identity.IdentityError("devkit cannot tell who runs this command: run it as a command of its own"),
                    progress.StepError("no progress run in this session: dev progress start \"<goal>\"")):
            with self.subTest(type(exc).__name__):
                err = io.StringIO()
                with mock.patch.object(progress, "resolve_session", side_effect=exc), \
                        mock.patch.object(bugs, "handle_crash", return_value=70) as crash, \
                        contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                    rc = cli.main(["watch"])
                self.assertEqual(rc, 2)
                self.assertIn(f"dev watch: {exc}", err.getvalue())
                self.assertEqual(crash.call_count, 0)


if __name__ == "__main__":
    unittest.main()
