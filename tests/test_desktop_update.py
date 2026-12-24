# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# After a devkit update, the installed Claude Desktop extension needs installing again only when something in it
# changed: its launcher runs the installed devkit, so a bundle that differs by its version number alone does the same.
# Run: python3 -m unittest tests.test_desktop_update -v
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import _hermetic  # noqa: E402

_hermetic.activate()
sys.path.insert(0, str(ROOT / "lib"))

from devkit import core, desktop, mcp, setup  # noqa: E402

OLD = "26.1.0"


class DesktopUpdateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name) / "Claude"
        self.folder = self.base / "Claude Extensions" / desktop.EXT_ID
        self.folder.mkdir(parents=True)
        dist = Path(tmp.name) / "dist"
        for obj, name, value in ((desktop, "claude_dir", lambda: self.base), (desktop, "dist_dir", lambda: dist)):
            p = mock.patch.object(obj, name, value)
            p.start()
            self.addCleanup(p.stop)
        desktop.stage(self.folder)  # what Claude Desktop unpacked from the older version's bundle
        self.change_manifest(version=OLD)
        (self.base / "extensions-installations.json").write_text(json.dumps({"extensions": {desktop.EXT_ID: {
            "id": desktop.EXT_ID, "hash": "ab" * 32, "installedAt": "2026-11-24T14:32:00.000Z"}}}))

    def change_manifest(self, **fields):
        f = self.folder / "manifest.json"
        f.write_text(json.dumps({**json.loads(f.read_text()), **fields}))

    def test_an_older_version_with_the_same_parts_needs_no_new_install(self):
        s = desktop.status()
        self.assertEqual((s["installed_version"], s["current"]), (OLD, True))
        self.assertIn(OLD, s["version_text"])
        self.assertIn(core.VERSION, s["version_text"])

    def test_a_part_that_changed_needs_a_new_install(self):
        launcher = self.folder / "server" / "launcher.py"
        kept = launcher.read_bytes()
        for label, change in (("launcher", lambda: launcher.write_bytes(kept + b"# older\n")),
                              ("tools", lambda: (launcher.write_bytes(kept), self.change_manifest(tools=[]))),
                              ("no launcher", launcher.unlink)):
            change()
            with self.subTest(label):
                self.assertFalse(desktop.status()["current"])

    def test_dev_install_opens_no_installer_for_the_same_parts(self):
        out = io.StringIO()
        with mock.patch.object(setup, "CLAUDE_APP", self.base), contextlib.redirect_stdout(out):
            setup.setup_desktop()
        self.assertIn(OLD, out.getvalue())
        self.assertNotIn(".mcpb", out.getvalue())


class ServerInstructionsTests(unittest.TestCase):
    # Claude Desktop starts the extension's server for its Code tab too, where the session is the one that writes code
    def test_the_instructions_do_not_tell_a_code_session_that_it_is_a_chat(self):
        self.assertNotIn("here in chat", mcp.INSTRUCTIONS)
        self.assertRegex(mcp.INSTRUCTIONS, r"In (its|the) chat or Cowork, report and plan")


if __name__ == "__main__":
    unittest.main()
