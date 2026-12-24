# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# Plugins Claude Code gets from the claude.ai account, as `dev ext` and `dev doctor` show them, and a plugin whose
# skills load twice. Real files in temporary homes; no process, no network.
# Run: python3 -m unittest tests.test_ext_updates -v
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

from devkit import ext, setup  # noqa: E402

ORG, ACCOUNT = "0a0a0a0a-org", "0b0b0b0b-account"
SYNCED = "plugin:claude:parcels-desktop@synced"
TWINS = "plugin skills load once"


class Home(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.h = ext.Homes(claude=self.root / ".claude", codex=self.root / ".codex",
                           agents_skills=self.root / ".agents/skills", skills_share=self.root / "share/skills",
                           claude_json=self.root / ".claude.json", apps=(self.root / "ChatGPT.app",))
        for d in (self.h.claude / "plugins", self.h.codex, self.h.agents_skills, self.h.skills_share):
            d.mkdir(parents=True)
        self.lock = self.root / "ext-lock.json"
        for name, value in (("lock_file", self.lock), ("drift_seen_file", self.root / "ext-drift.json"),
                            ("homes", self.h)):
            p = mock.patch.object(ext, name, return_value=value)
            p.start()
            self.addCleanup(p.stop)

    def write(self, path: Path, doc) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(doc if isinstance(doc, str) else json.dumps(doc))

    def plugin_folder(self, path: Path, name: str, version: str, skills=()) -> Path:
        self.write(path / ".claude-plugin/plugin.json", {"name": name, "version": version})
        for s in skills:
            self.write(path / "skills" / s / "SKILL.md", f"---\nname: {s}\ndescription: x\n---\n")
        return path

    def marketplace_plugin(self, pid: str, version: str, skills=()) -> None:
        name, _, market = pid.partition("@")
        path = self.plugin_folder(self.h.claude / "plugins/cache" / market / name / version, name, version, skills)
        f = self.h.claude / "plugins/installed_plugins.json"
        doc = json.loads(f.read_text()) if f.exists() else {"plugins": {}}
        doc["plugins"][pid] = [{"scope": "user", "version": version, "installPath": str(path)}]
        self.write(f, doc)

    def rows(self) -> dict:
        return {r["id"]: r for r in ext.current_rows(str(self.root))}

    def doctor(self, name: str) -> tuple:
        return next(c for c in ext.doctor_checks(str(self.root)) if c[1] == name)


class SyncedPluginTests(Home):
    # Claude Code's own layout: the record names the folder, which for an uploaded plugin is an id
    def sync(self, bucket=f"{ORG}_{ACCOUNT}", folder="0c0c0c0c-plugin", version="2.0.0", skills=()):
        base = self.h.claude / "plugins/synced" / bucket
        self.write(self.h.claude_json, {"oauthAccount": {"organizationUuid": ORG, "accountUuid": ACCOUNT}})
        self.plugin_folder(base / folder, "parcels-desktop", "1.0.0", ("old-one",))
        self.plugin_folder(base / f"{folder}~g2", "parcels-desktop", version, skills)
        self.write(base / "manifest.json", {"plugins": [{"name": folder, "version": "0002", "generation": 2}]})
        return base

    # it loads with its hooks and servers in every terminal session, so it is listed; the person turned it on for
    # their own account, so it asks for nothing
    def test_a_plugin_synced_from_the_account_is_listed_and_asks_for_nothing(self):
        self.sync()
        row = self.rows()[SYNCED]
        self.assertEqual((row["layer"], row["state"], row["version"], row["enabled"], row["drift"]),
                         ("account", "synced", "2.0.0", True, []))

    def test_a_synced_plugin_turned_off_in_the_settings_shows_as_off(self):
        self.sync()
        self.write(self.h.claude / "settings.json", {"enabledPlugins": {"parcels-desktop@synced": False}})
        self.assertFalse(self.rows()[SYNCED]["enabled"])

    def test_another_accounts_synced_plugins_are_not_this_sessions(self):
        self.sync(bucket="another-org_another-account")
        self.assertNotIn(SYNCED, self.rows())

    def test_an_unreadable_sync_record_lists_nothing_and_breaks_nothing(self):
        for text in ("{", "[]", '{"plugins": [1, {"name": 3}, {"name": "../../x"}]}'):
            with self.subTest(text=text):
                self.write(self.sync() / "manifest.json", text)
                self.assertEqual([i for i in self.rows() if i.endswith("@synced")], [])

    def test_doctor_names_a_synced_copy_of_an_installed_plugin_and_how_to_turn_it_off(self):
        self.sync(skills=("route", "label", "quote"))
        self.marketplace_plugin("parcels@acme", "3.0.0", ("route", "label", "quote", "refund"))
        _, _, ok, detail, fix = self.doctor(TWINS)
        self.assertEqual(ok, setup.DOCTOR_WARN)
        self.assertIn("parcels-desktop@synced repeats 3 skills of parcels@acme", detail)
        self.assertIn("claude plugin disable parcels-desktop@synced", fix)
        self.write(self.h.claude / "settings.json", {"enabledPlugins": {"parcels-desktop@synced": False}})
        self.assertIs(self.doctor(TWINS)[2], True)

    def test_two_plugins_that_share_one_skill_name_are_not_copies(self):
        self.sync(skills=("route", "docs", "quote"))
        self.marketplace_plugin("parcels@acme", "3.0.0", ("docs", "refund", "label"))
        self.assertIs(self.doctor(TWINS)[2], True)


if __name__ == "__main__":
    unittest.main()
