# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""Each devkit state folder gets a call-pin folder of its own in the account's temporary folder (identity.pin_dir),
so every test home makes one there. Each pin folder names the state folder it serves, and the end of a test run
(tests/_hermetic.py) removes those whose state folder is gone, never one whose state folder is still there (a live
session's, or another run's). A pin that holds bytes that are no text, or that is no regular file, cannot be checked,
so it reads as inside a call until it is old enough to go. The account's temporary folder and the pin folder are
stand-ins here, never the real ones.
Run: python3 -m unittest tests.test_identity_pin_folders -v (and with /usr/bin/python3, for Python 3.9)"""
import os
import shutil
import signal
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
        edited = account / f"devkit-calls-{os.getuid()}-0a1b2c3d"
        edited.mkdir()
        (edited / ".state").write_text(str(root / "gone" / "state") + "\n")
        # nor does a folder with no marker, such as the one an older devkit made for a session that still runs
        unmarked = account / f"devkit-calls-{os.getuid()}-4e5f6a7b"
        unmarked.mkdir()
        (unmarked / "toolu_acme.pin").write_text("72001\n")
        shutil.rmtree(root / "home")  # the test ends, and its home with it
        _hermetic.drop_pin_folders(str(account))  # the run ends
        self.assertEqual(sorted(p.name for p in account.iterdir()),
                         sorted([folders["live"].name, edited.name, unmarked.name]))
        self.assertTrue((unmarked / "toolu_acme.pin").is_file())


class _Waited(Exception):
    pass


class UnreadablePinTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=_hermetic.home_base())
        self.addCleanup(tmp.cleanup)
        pins = Path(os.path.realpath(tmp.name)) / "pins"
        p = mock.patch.object(identity, "pin_dir", lambda: pins)
        p.start()
        self.addCleanup(p.stop)
        identity.make_pin_folder("s1")

    # a pin whose bytes are no text (a member wrote them over its call's pin) cannot be checked: a hook reads as inside
    # a tool call, never as outside every one, until the pin is PIN_GONE_S old and goes
    def test_a_pin_that_is_no_text_reads_as_inside_a_call(self):
        pin = identity.pin_path("s1", "toolu_bytes")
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

    # fn's answer within two seconds, or a failure: a read that waits on a FIFO would wait for the hook's time limit
    def at_once(self, fn):
        def waited(*a):
            raise _Waited()

        before = signal.signal(signal.SIGALRM, waited)
        signal.setitimer(signal.ITIMER_REAL, 2.0)
        try:
            return fn()
        except _Waited:
            self.fail("a pin read waited on a pin that is no regular file")
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, before)

    @staticmethod
    def plant(kind: str, pin: Path):
        if kind == "fifo":  # with no writer: a plain open waits for one
            os.mkfifo(pin, 0o600)
        elif kind == "link":  # to a file that names a process that runs
            target = pin.with_name(f"{pin.name}.target")
            target.write_text("1\n")
            os.symlink(target, pin)
        else:
            pin.mkdir()
            (pin / "acme.txt").write_text("acme\n")

    # a FIFO, a link or a folder planted at a pin's name is read at once, never waited on or followed, and cannot be
    # checked either: while young it reads as inside a call; once PIN_GONE_S old, or dated further than that ahead
    # (a time anyone can set), the hook removes it, and the call's end removes one at its own pin's name at once
    def test_a_pin_that_is_no_regular_file_answers_at_once_and_goes_once_old(self):
        for kind in ("fifo", "link", "folder"):
            for age in ("old", "ahead"):
                pin = identity.pin_path("s1", f"toolu_{kind}_{age}")
                with self.subTest(kind=kind, age=age):
                    self.plant(kind, pin)
                    self.assertIn(pin.name, self.at_once(lambda: identity.in_tool_call(core.lineage())))
                    when = time.time() + (identity.PIN_GONE_S + 60) * (1 if age == "ahead" else -1)
                    os.utime(pin, (when, when), follow_symlinks=False)
                    self.assertEqual(self.at_once(lambda: identity.in_tool_call(core.lineage())), "")
                    self.assertFalse(os.path.lexists(pin))
                if os.path.isdir(pin) and not os.path.islink(pin):  # what a failed case left, so the next starts clean
                    shutil.rmtree(pin)
                elif os.path.lexists(pin):
                    os.unlink(pin)
        pin = identity.pin_path("s1", "toolu_fifo_end")
        self.plant("fifo", pin)
        self.at_once(lambda: identity._drop_marks("s1", "toolu_fifo_end"))
        self.assertFalse(os.path.lexists(pin))


if __name__ == "__main__":
    unittest.main()
