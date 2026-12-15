# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""core.user_temp_dir names the temporary folder macOS gives the account, where devkit keeps the call pins: no
variable a process sets may move it. macOS's confstr(_CS_DARWIN_USER_TEMP_DIR) adds DIRHELPER_USER_DIR_SUFFIX to the
folder it returns, and dirhelper then makes that folder as a protected container that nobody can delete, so these
tests never call the real confstr with the variable set: they give user_temp_dir a stand-in libc that records what
the call saw. Run: python3 -m unittest tests.test_core_tempdir -v (and with /usr/bin/python3, for Python 3.9)"""
import ctypes
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402

_hermetic.activate()  # run alone, or imported as a helper, this module gets the suite's temporary home too

from devkit import core  # noqa: E402

SUFFIX = "DIRHELPER_USER_DIR_SUFFIX"


class StandInLibc:
    """libc as user_temp_dir calls it: confstr answers `answer(suffix)`, given the DIRHELPER_USER_DIR_SUFFIX the call
    saw in the environment, and records that value."""

    def __init__(self, answer):
        self.answer, self.seen = answer, []

    def confstr(self, name, buf, size):
        suffix = os.environ.get(SUFFIX)
        self.seen.append(suffix)
        data = self.answer(suffix).encode() + b"\0"
        ctypes.memmove(buf, data, min(len(data), size.value))
        return len(data)


def suffix_kept_from_confstr() -> bool:
    """Does user_temp_dir call confstr without DIRHELPER_USER_DIR_SUFFIX (or not at all, where the system has none)?
    Asked of a stand-in libc, so the real confstr never sees the variable."""
    libc = StandInLibc(lambda suffix: "/private/var/folders/zz/devkit/T/")
    with mock.patch.dict(os.environ, {SUFFIX: "devkit-forged"}), \
            mock.patch.object(core.user_temp_dir, "libc", libc, create=True):
        core.user_temp_dir()
    return libc.seen in ([], [None])


@unittest.skipUnless(sys.platform == "darwin", "confstr names the account's temporary folder on macOS only")
class UserTempDirTests(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop(SUFFIX, None)  # the real confstr below runs without it
        self.base = core.user_temp_dir()

    # the suffix a caller sets never reaches confstr, and the caller's environment keeps it afterwards
    def test_the_dirhelper_suffix_never_reaches_confstr(self):
        self.assertRegex(self.base, r"\A/private/var/folders/[^/]+/[^/]+/T\Z")
        libc = StandInLibc(lambda suffix: f"{self.base}/{suffix + '/' if suffix else ''}")
        with mock.patch.dict(os.environ, {SUFFIX: "forged"}), \
                mock.patch.object(core.user_temp_dir, "libc", libc, create=True):
            got = core.user_temp_dir()
            self.assertEqual(os.environ.get(SUFFIX), "forged")
        self.assertEqual(libc.seen, [None])
        self.assertEqual(got, self.base)

    # an answer that is not /private/var/folders/<x>/<y>/T names no temporary folder of the account's: none, as on Linux
    def test_an_answer_outside_the_accounts_folders_names_none(self):
        other = tempfile.mkdtemp(dir=_hermetic.home_base())
        self.addCleanup(os.rmdir, other)
        inside = tempfile.mkdtemp(dir=self.base)  # a folder below the account's, as the suffix makes one
        self.addCleanup(os.rmdir, inside)
        for answer in (other + "/", inside + "/"):
            with self.subTest(answer=answer), \
                    mock.patch.object(core.user_temp_dir, "libc", StandInLibc(lambda suffix: answer), create=True):
                self.assertEqual(core.user_temp_dir(), "")


if __name__ == "__main__":
    unittest.main()
