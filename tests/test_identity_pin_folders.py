# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""Each devkit state folder gets a call-pin folder of its own in the account's temporary folder (identity.pin_dir),
so every test home makes one there. Each pin folder names the state folder it serves, and the end of a test run
(tests/_hermetic.py) removes those whose state folder is gone, never one whose state folder is still there (a live
session's, or another run's). A pin that holds bytes that are no text cannot be checked, so it reads as inside a call.
The account's temporary folder and the pin folder are stand-ins here, never the real ones.
Run: python3 -m unittest tests.test_identity_pin_folders -v (and with /usr/bin/python3, for Python 3.9)"""
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import _hermetic  # noqa: E402

_hermetic.activate()
sys.path.insert(0, str(ROOT / "lib"))

from devkit import core, identity  # noqa: E402


class PinFolderLeakTests(unittest.TestCase):
    # a test's home makes a pin folder in the account's temporary folder; once the home is gone, the end of the run
    # leaves none of it there, and keeps the pin folder of a state folder that is still there
    def test_a_sandboxed_hook_run_leaves_no_pin_folder_behind(self):
        tmp = tempfile.TemporaryDirectory(dir=_hermetic.home_base())
        self.addCleanup(tmp.cleanup)
        root = Path(os.path.realpath(tmp.name))
        account = root / "T"  # the account's temporary folder
        account.mkdir()
        sandbox, live = root / "home" / ".local" / "state" / "devkit", root / "live" / "state"
        folders = {}
        with mock.patch.object(core, "user_temp_dir", lambda: str(account)):
            for name, state in (("sandbox", sandbox), ("live", live)):
                state.mkdir(parents=True)
                with mock.patch.object(core, "STATE", state):
                    folders[name] = identity.make_pin_folder("s1").parent  # what a shell call's PreToolUse makes
        for name, folder in folders.items():
            with self.subTest(marked=name):
                self.assertTrue((folder / ".state").is_file(), "the pin folder names no state folder")
        # a marker that does not match its folder's name (edited, or copied from another folder) removes nothing
        edited = account / f"devkit-calls-{os.getuid()}-26ff8324"
        edited.mkdir()
        (edited / ".state").write_text(str(root / "gone" / "state") + "\n")
        shutil.rmtree(root / "home")  # the test ends, and its home with it
        _hermetic.drop_pin_folders(str(account))  # the run ends
        self.assertEqual(sorted(p.name for p in account.iterdir()), sorted([folders["live"].name, edited.name]))


class UnreadablePinTests(unittest.TestCase):
    # a pin whose bytes are no text (a member wrote them over its call's pin) cannot be checked: a hook reads as inside
    # a tool call, never as outside every one, until the pin is PIN_GONE_S old and goes
    def test_a_pin_that_is_no_text_reads_as_inside_a_call(self):
        tmp = tempfile.TemporaryDirectory(dir=_hermetic.home_base())
        self.addCleanup(tmp.cleanup)
        pins = Path(os.path.realpath(tmp.name)) / "pins"
        with mock.patch.object(identity, "pin_dir", lambda: pins):
            pin = identity.pin_path("s1", "toolu_bytes")
            identity.make_pin_folder("s1")
            pin.write_bytes(b"\xff\xfe72001\n")
            try:
                why = identity.in_tool_call(core.lineage())
            except UnicodeDecodeError as e:
                self.fail(f"in_tool_call raised {e!r}")
            self.assertIn(pin.name, why)
            gone = time.time() - identity.PIN_GONE_S - 5
            os.utime(pin, (gone, gone))
            self.assertEqual(identity.in_tool_call(core.lineage()), "")
            self.assertFalse(pin.exists())


if __name__ == "__main__":
    unittest.main()
