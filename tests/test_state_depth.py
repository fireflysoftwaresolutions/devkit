# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# devkit's own state records skip the JSON nesting-depth walk, and nothing else does: a record under the state folder,
# opened without following a link, a regular file this user owns that neither group nor others may write. A handoff
# file, a link into one, and a record others may write keep the full check; a value too deep to parse reads as
# unreadable on the trusted path too, never as a crash.
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_state_depth
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS.parent / "lib"))
sys.path.insert(0, str(TESTS))
import _hermetic  # noqa: E402

_hermetic.activate()  # a probe that imports this module by path gets the suite's temporary home too

from devkit import core, state  # noqa: E402

DEEP = '{"a":' * (core.JSON_MAX_DEPTH + 20) + "1" + "}" * (core.JSON_MAX_DEPTH + 20)  # past the walk's limit


class TrustedDepthTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(os.path.realpath(tmp.name))
        self.state, self.handoff = root / "state", root / "handoff"
        (self.state / "sessions").mkdir(parents=True, mode=0o700)
        self.handoff.mkdir(mode=0o700)
        for p in (mock.patch.object(core, "STATE", self.state), mock.patch.object(core, "HANDOFF", self.handoff)):
            p.start()
            self.addCleanup(p.stop)

    def record(self, text, mode=0o600, name="claude-s1.json"):
        f = self.state / "sessions" / name
        f.write_text(text)
        os.chmod(f, mode)
        return f

    def test_a_deep_record_of_devkit_s_own_state_reads_without_the_walk(self):
        doc = state.read(self.record(DEEP))
        self.assertIsInstance(doc, dict)
        self.assertIn("a", doc)

    def test_the_same_text_in_a_handoff_file_is_refused(self):
        f = self.handoff / "note.json"
        f.write_text(DEEP)
        self.assertIsNone(core.read_json(f))
        self.assertIsInstance(state.read(self.record(DEEP)), dict)  # while devkit's own record reads

    def test_a_link_from_the_state_folder_to_a_handoff_file_is_checked_and_refused(self):
        target = self.handoff / "note.json"
        target.write_text(DEEP)
        os.chmod(target, 0o600)
        link = self.state / "sessions" / "claude-s2.json"
        link.symlink_to(target)
        self.assertIsNone(state.read(link))
        self.assertIsInstance(state.read(self.record(DEEP)), dict)  # the same text as devkit's own record reads

    def test_a_record_the_group_may_write_is_checked_and_refused(self):
        self.assertIsNone(state.read(self.record(DEEP, mode=0o620)))
        self.assertIsInstance(state.read(self.record(DEEP, mode=0o600)), dict)  # owner-only, it reads

    def test_a_value_too_deep_to_parse_reads_as_unreadable_on_the_trusted_path(self):
        self.assertIsInstance(state.read(self.record(DEEP, name="claude-s3.json")), dict)  # past the walk's limit
        f = self.record("[" * 200000 + "]" * 200000)
        self.assertIsNone(state.read(f))
        with self.assertRaises(state.StateBusy):  # a writer is told it does not parse, never crashes
            state.load(f)


if __name__ == "__main__":
    unittest.main()
