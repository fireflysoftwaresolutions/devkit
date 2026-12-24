# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# Plugins Claude Code gets from the claude.ai account, as `dev ext` and `dev doctor` show them, a plugin whose skills
# load twice, the updates Claude Code makes to its official marketplace's plugins, and a session start that tells each
# change in full once. Real files in temporary homes; no process, no network.
# Run: python3 -m unittest tests.test_ext_updates -v
import json
import os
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

from devkit import core, ext, setup  # noqa: E402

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


OFFICIAL = "claude-plugins-official"


class OfficialUpdateTests(Home):
    """Claude Code updates its official marketplace's plugins itself. Its own copy of that marketplace says so: the
    plugin's folder there has the installed files, or its catalog names the installed commit."""
    GUIDANCE, POWERS = f"plugin:claude:security-guidance@{OFFICIAL}", f"plugin:claude:superpowers@{OFFICIAL}"

    def setUp(self):
        super().setUp()
        self.market = self.h.claude / "plugins/marketplaces" / OFFICIAL
        self.write(self.h.claude / "plugins/known_marketplaces.json", {OFFICIAL: {
            "source": {"source": "github", "repo": f"anthropics/{OFFICIAL}"}, "installLocation": str(self.market)}})
        self.catalog(sha="a" * 40)
        self.official("2.0.0", "1" * 40)
        self.marketplace_plugin(f"superpowers@{OFFICIAL}", "7.0.0")
        ext.record_lock("claude", self.h)

    def catalog(self, sha):
        self.write(self.market / ".claude-plugin/marketplace.json", {"plugins": [
            {"name": "security-guidance", "source": "./plugins/security-guidance"},
            {"name": "superpowers", "source": {"source": "url", "url": "https://x.example/s.git", "sha": sha}}]})

    def official(self, version, sha, theirs=None):
        """Install a version, with the marketplace copy at the same files (or at `theirs`)."""
        self.marketplace_plugin(f"security-guidance@{OFFICIAL}", version)
        self.plugin_folder(self.market / "plugins/security-guidance", "security-guidance", theirs or version)
        self.commit(f"security-guidance@{OFFICIAL}", sha)

    def commit(self, pid, sha):
        f = self.h.claude / "plugins/installed_plugins.json"
        doc = json.loads(f.read_text())
        doc["plugins"][pid][0]["gitCommitSha"] = sha
        self.write(f, doc)

    def kinds(self, rid):
        return [d["kind"] for d in self.rows()[rid]["drift"] if d["kind"] in ("changed", "kept-current")]

    def test_an_update_to_the_marketplaces_own_files_is_a_warning_to_review(self):
        self.official("2.0.1", "2" * 40)
        self.assertEqual(self.kinds(self.GUIDANCE), ["kept-current"])
        _, _, ok, detail, fix = self.doctor("vendor plugins match the lock")
        self.assertEqual(ok, setup.DOCTOR_WARN)
        self.assertIn("2.0.0 1111111 → 2.0.1 2222222, kept current by Claude Code; review before accepting", detail)
        self.assertIn("dev ext update", fix)

    def test_an_update_to_the_commit_the_catalog_names_is_a_warning(self):
        self.catalog(sha="b" * 40)
        self.marketplace_plugin(f"superpowers@{OFFICIAL}", "7.0.1")
        self.commit(f"superpowers@{OFFICIAL}", "b" * 40)
        self.assertEqual(self.kinds(self.POWERS), ["kept-current"])
        self.commit(f"superpowers@{OFFICIAL}", "c" * 40)
        self.assertEqual(self.kinds(self.POWERS), ["changed"])

    def test_what_claude_code_did_not_do_still_fails(self):
        known = self.h.claude / "plugins/known_marketplaces.json"
        entry = json.loads(known.read_text())[OFFICIAL]
        installed = self.h.claude / f"plugins/cache/{OFFICIAL}/security-guidance/2.0.1"
        settings = self.h.claude / "settings.json"
        cases = {
            "files that are not the marketplace's": lambda: self.write(installed / "hooks/x.py", "planted"),
            "another repository under the official name": lambda: self.write(known, {OFFICIAL: {
                **entry, "source": {"source": "github", "repo": "someone/plugins"}}}),
            "auto-update off for the marketplace": lambda: self.write(settings, {"extraKnownMarketplaces": {
                OFFICIAL: {"source": entry["source"], "autoUpdate": False}}}),
            "auto-update off for all": lambda: self.write(settings, {"env": {"DISABLE_AUTOUPDATER": "1"}}),
            "no marketplace copy": lambda: (self.market / ".claude-plugin/marketplace.json").unlink()}
        for label, change in cases.items():
            self.write(known, {OFFICIAL: entry})
            self.write(settings, {})
            self.official("2.0.1", "2" * 40)
            (installed / "hooks/x.py").unlink(missing_ok=True)
            if (installed / "hooks").is_dir():
                (installed / "hooks").rmdir()
            self.assertEqual(self.kinds(self.GUIDANCE), ["kept-current"], label)
            change()
            with self.subTest(label):
                self.assertEqual(self.kinds(self.GUIDANCE), ["changed"])


class SessionLineTests(Home):
    PID = f"superpowers@{OFFICIAL}"

    def setUp(self):
        super().setUp()
        p = mock.patch.dict(core.CFG, {"agents": {"claude": True, "codex": False}})
        p.start()
        self.addCleanup(p.stop)
        for pid in ("devkit@firefly-devkit", f"security-guidance@{OFFICIAL}", f"claude-security@{OFFICIAL}"):
            self.marketplace_plugin(pid, "2.0.0")  # the required ones, so only superpowers changes
        self.marketplace_plugin(self.PID, "7.0.0")
        ext.record_lock("claude", self.h)
        self.marketplace_plugin(self.PID, "7.0.1")

    def line(self):
        return ext.session_line(str(self.root), self.h)

    def test_a_change_is_told_in_full_once_then_counted_with_the_command_that_lists_it(self):
        self.assertIn("superpowers (claude plugin) 7.0.0 → 7.0.1", self.line())
        for _ in range(2):
            again = self.line()
            self.assertNotIn("7.0.1", again)
            self.assertRegex(again, r"1 extension still differs .*`dev ext ls`")
        self.assertEqual([d["kind"] for d in self.rows()[f"plugin:claude:{self.PID}"]["drift"]], ["changed"])
        self.assertEqual(ext.read_lock()[f"plugin:claude:{self.PID}"]["version"], "7.0.0")  # nothing was accepted

    def test_a_new_or_different_change_is_always_told_in_full(self):
        self.line()
        installed = self.h.claude / "plugins/cache" / OFFICIAL / "superpowers"
        changes = {
            "another version": (lambda: self.marketplace_plugin(self.PID, "7.0.2"), "7.0.0 → 7.0.2"),
            "other files at the version already told": (
                lambda: self.write(installed / "7.0.2/hooks/x.py", "planted"), "7.0.0 → 7.0.2"),
            "another extension": (lambda: self.marketplace_plugin("stranger@acme", "1.0.0"), "stranger")}
        for label, (change, text) in changes.items():
            change()
            with self.subTest(label):
                self.assertIn(text, self.line())
                self.assertNotIn(text, self.line())

    def test_a_change_stays_told_through_a_session_that_does_not_see_its_row(self):
        records = self.h.claude / "plugins/installed_plugins.json"
        self.marketplace_plugin("stranger@acme", "1.0.0")
        self.line()
        kept = records.read_text()
        for label, text in (("one row gone", json.dumps({"plugins": {
                k: v for k, v in json.loads(kept)["plugins"].items() if k != "stranger@acme"}})),
                            ("the record unreadable", "{")):
            records.write_text(text)
            self.line()
            records.write_text(kept)
            with self.subTest(label):
                again = self.line()
                self.assertNotIn("7.0.1", again)
                self.assertNotIn("stranger", again)

    def test_a_change_that_comes_back_after_it_was_accepted_is_told_again(self):
        self.line()
        ext.record_lock("claude", self.h)
        self.line()
        self.marketplace_plugin(self.PID, "7.0.0")
        self.assertIn("7.0.1 → 7.0.0", self.line())
        ext.record_lock("claude", self.h)
        self.line()
        self.marketplace_plugin(self.PID, "7.0.1")
        self.assertIn("7.0.0 → 7.0.1", self.line())

    def test_an_unchanged_folder_is_not_read_again_at_the_next_session(self):
        folder = str(self.h.claude / "plugins/cache" / OFFICIAL / "superpowers/7.0.1")
        self.line()
        with mock.patch.object(ext, "content_digest", wraps=ext.content_digest) as read:
            self.assertIn("1 extension still differs", self.line())
        self.assertNotIn(folder, [str(c.args[0]) for c in read.call_args_list])

    def test_other_files_of_the_same_size_and_date_are_still_told(self):
        f = self.h.claude / "plugins/cache" / OFFICIAL / "superpowers/7.0.1/hooks/x.py"
        self.write(f, "good")
        self.line()
        was = f.stat()
        f.write_text("evil")
        os.utime(f, ns=(was.st_atime_ns, was.st_mtime_ns))
        self.assertIn("7.0.0 → 7.0.1", self.line())

    def test_a_first_session_names_every_change_it_will_only_count_later(self):
        names = [f"stranger-{n}" for n in range(7)]
        for n in names:
            self.marketplace_plugin(f"{n}@acme", "1.0.0")
        line = self.line()
        self.assertEqual([n for n in names if n not in line], [])
        self.assertIn("8 extensions still differ ", self.line())

    def test_a_required_plugin_that_is_off_is_told_in_full_every_time(self):
        self.write(self.h.claude / "settings.json", {"enabledPlugins": {f"security-guidance@{OFFICIAL}": False}})
        for _ in range(2):
            self.assertIn("security-guidance (claude plugin) required, but off", self.line())


if __name__ == "__main__":
    unittest.main()
