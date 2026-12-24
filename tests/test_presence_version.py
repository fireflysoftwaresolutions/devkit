# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
#
# Two Macs share one handoff repository and one of them runs an older devkit: its presence file says which, and `dev
# team` and `dev doctor` name it, without refusing anything. Tests carry comments, not docstrings (`dev test prove`
# leaves out tests with one). Run: python3 -m unittest tests.test_presence_version
import json
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import _hermetic  # noqa: E402

_hermetic.activate()
sys.path.insert(0, str(ROOT / "lib"))

from devkit import core, setup, ui, work  # noqa: E402
from test_cli_wiring import TempState, dev  # noqa: E402
from test_work import TempHandoff  # noqa: E402

MISSING = object()


class PresenceVersionTests(unittest.TestCase):
    def setUp(self):
        self.handoff = TempHandoff().__enter__()
        self.addCleanup(self.handoff.__exit__, None, None, None)
        for p in (mock.patch.object(core, "STATE", self.handoff.root.parent / "state"),
                  mock.patch.object(core, "VERSION", "26.12.5"), mock.patch.object(core, "pinned_release", dict),
                  mock.patch.dict(core.CFG, {"github_user": "ana"}), mock.patch.object(ui, "COLOR", False)):
            p.start()
            self.addCleanup(p.stop)
        work.write_presence([], a=work.actor("human", user="ana"))  # this Mac

    def other(self, version=MISSING, who="bob@m-0b0b0b0b", hours_ago=0):
        user, host = who.split("@")
        doc = {"user": user, "host": host, "updated": work.now_iso(time.time() - hours_ago * 3600), "locks": [],
               "sessions": []}
        (work.PRESENCE / f"{who}.json").write_text(json.dumps(
            doc if version is MISSING else {**doc, "devkit": version}))

    def team(self):
        with TempState():
            rc, out = dev("team")
        self.assertEqual(rc, 0, out)
        return [ln.strip() for ln in out.splitlines() if "devkit" in ln]

    def test_the_presence_names_the_installed_devkit_and_an_update_publishes_at_once(self):
        [f] = work.PRESENCE.glob("ana@*.json")
        self.assertEqual(json.loads(f.read_text())["devkit"], "26.12.5")
        with mock.patch.object(core, "pinned_release", lambda: {"version": "26.12.6"}):  # the hooks' copy, not ours
            self.assertTrue(work.write_presence([], a=work.actor("human", user="ana")))
        self.assertEqual(json.loads(f.read_text())["devkit"], "26.12.6")

    def test_dev_team_names_a_mac_on_an_older_devkit_once(self):
        self.other("26.12.4")
        self.other("26.12.5", who="eve@m-0e0e0e0e")
        [line] = self.team()
        self.assertIn("26.12.4", line)
        self.assertIn("older than this Mac's 26.12.5", line)

    def test_doctor_warns_and_names_the_mac(self):
        self.other("26.12.4")
        _, name, ok, detail, fix = setup.team_versions_check()
        self.assertEqual((name, ok), ("other Macs' devkit", setup.DOCTOR_WARN))
        self.assertIn("bob@m-0b0b0b0b runs devkit 26.12.4", detail)
        self.assertIn("dev update", fix)

    # a devkit from before presence named its version is older than any that reads it
    def test_a_presence_without_a_version_is_an_older_devkit(self):
        self.other()
        self.assertIn("an older devkit", self.team()[0])
        self.assertIn("bob@m-0b0b0b0b runs an older devkit", setup.team_versions_check()[3])

    def test_macs_on_the_same_or_a_newer_devkit_or_long_gone_are_no_warning(self):
        self.other("26.12.5")
        self.other("26.12.9", who="eve@m-0e0e0e0e")
        self.other("26.11.2", who="old@m-0f0f0f0f", hours_ago=24 * 30)
        self.assertEqual(self.team(), [])
        self.assertIs(setup.team_versions_check()[2], True)

    # a presence file is another person's text: what is no version is never printed
    def test_a_version_that_is_no_version_is_not_printed(self):
        self.other("26.1.1\x1b[2J; rm")
        self.assertNotIn("rm", self.team()[0])
        self.assertNotIn("rm", setup.team_versions_check()[3])


if __name__ == "__main__":
    unittest.main()
