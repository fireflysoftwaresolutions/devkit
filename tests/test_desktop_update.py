# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# After a devkit update, the installed Claude Desktop extension needs installing again only when something in it
# changed: its launcher runs the installed devkit, so a bundle that differs by its version number alone does the same.
# Run: python3 -m unittest tests.test_desktop_update -v
import contextlib
import io
import json
import os
import subprocess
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


    # a release that changes the launcher asks for one install; once it is installed, the releases after it ask for none
    def test_a_changed_launcher_asks_once_not_at_every_update(self):
        launcher = self.folder / "server" / "launcher.py"
        launcher.write_text(launcher.read_text() + "# before this release\n")
        self.assertFalse(desktop.status()["current"])
        desktop.stage(self.folder)  # the person installs this release's bundle
        for later in ("99.1.0", "99.1.1"):
            with self.subTest(later), mock.patch.object(core, "VERSION", later):
                self.assertTrue(desktop.status()["current"])

    def test_the_launchers_help_does_not_call_the_public_repository_private(self):
        launcher = ROOT / "desktop" / "server" / "launcher.py"
        said = subprocess.run([sys.executable, "-I", "-S", "-c", "import runpy, sys; m = runpy.run_path(sys.argv[1]); "
                               "print(m['help_text']({'tried': [], 'reason': ''}))", str(launcher)],
                              capture_output=True, text=True, check=True).stdout
        self.assertIn("git clone https://github.com/fireflysoftwaresolutions/devkit", said)
        self.assertNotIn("private", said)
        self.assertNotIn("gh repo clone", said)  # it needed a sign-in the public repository does not


class OldBundleTests(unittest.TestCase):
    # `dev install` packs one bundle per version and never removed any: the newest ones stay, as the pinned copies do
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dist = Path(tmp.name)
        for p in (mock.patch.object(desktop, "dist_dir", lambda: self.dist),
                  mock.patch.object(core, "VERSION", "26.11.2")):
            p.start()
            self.addCleanup(p.stop)

    def test_the_newest_bundles_and_this_versions_stay(self):
        for v in ("26.11.2", "26.11.9", "26.11.10", "26.11.28", "26.12.0", "26.12.1"):
            (self.dist / f"devkit-{v}.mcpb").write_text(v)
        (self.dist / "devkit-notes.txt").write_text("mine")
        (self.dist / "devkit-mine.mcpb").write_text("mine")  # no version devkit gives
        (self.dist / "devkit-26.10.1.mcpb").symlink_to(self.dist / "devkit-notes.txt")
        self.assertEqual(desktop.prune_bundles(keep=3), (["devkit-26.11.9.mcpb", "devkit-26.11.10.mcpb"], ""))
        self.assertEqual(sorted(f.name for f in self.dist.iterdir()), [
            "devkit-26.10.1.mcpb", "devkit-26.11.2.mcpb", "devkit-26.11.28.mcpb", "devkit-26.12.0.mcpb",
            "devkit-26.12.1.mcpb", "devkit-mine.mcpb", "devkit-notes.txt"])
        self.assertEqual(desktop.prune_bundles(keep=3), ([], ""))

    # old bundles are only clutter: a folder devkit may not write leaves them, with the reason, and the install goes on
    @unittest.skipIf(os.geteuid() == 0, "root writes in any folder")
    def test_bundles_that_cannot_be_removed_stay_with_the_reason(self):
        for v in ("26.11.9", "26.11.10", "26.12.0", "26.12.1"):
            (self.dist / f"devkit-{v}.mcpb").write_text(v)
        self.addCleanup(self.dist.chmod, 0o755)
        for mode in (0o555, 0o000):  # not to be written, not even to be read
            with self.subTest(oct(mode)):
                self.dist.chmod(mode)
                removed, why = desktop.prune_bundles(keep=3)
                self.dist.chmod(0o755)
                self.assertEqual(removed, [])
                self.assertIn("Permission denied", why)
        self.assertEqual(len(list(self.dist.iterdir())), 4)


class ServerInstructionsTests(unittest.TestCase):
    # Claude Desktop starts the extension's server for its Code tab too, where the session is the one that writes code
    def test_the_instructions_do_not_tell_a_code_session_that_it_is_a_chat(self):
        self.assertNotIn("here in chat", mcp.INSTRUCTIONS)
        self.assertRegex(mcp.INSTRUCTIONS, r"In (its|the) chat or Cowork, report and plan")


if __name__ == "__main__":
    unittest.main()
