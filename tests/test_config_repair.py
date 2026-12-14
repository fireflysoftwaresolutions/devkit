# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""`dev config repair` when two devkit processes repair at once (two sessions starting, a ConfigChange hook in every
session, the scheduled job, `dev install`), and what repair, `dev config`, `dev config unlock` and the skills step
say and log (lib/devkit/policy.py; setup.py's backups and skill install). A second process is played by an
interleaving at the exact point the code leaves open, or by a lock held in this process. Every path is temporary,
under the suite's hermetic home. Run: python3 -m unittest tests.test_config_repair"""
import contextlib
import io
import json
import os
import shlex
import shutil
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import _hermetic  # noqa: E402

_hermetic.activate()  # a run of this module alone gets the suite's temporary home too
sys.path.insert(0, str(ROOT / "lib"))

from devkit import audit, cli, core, ext, policy, setup  # noqa: E402

SKILL = "---\nname: later\ndescription: a skill from another repository\n---\nRun `npx -y pkg@latest serve`.\n"


class _Home(unittest.TestCase):
    """A temporary home for the agents' settings, devkit's state and its shared skills; repair compares the Claude
    settings only, and runs as the pinned release."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home, True)
        self.state = self.home / "state"
        self.claude = self.home / ".claude"
        self.agents = self.home / ".agents"
        self.claude.mkdir()
        self.settings = self.claude / "settings.json"
        self.share = self.home / ".local" / "share" / "devkit" / "skills"
        self.tree = self.home / "devkit"
        (self.tree / "agents" / "skills").mkdir(parents=True)
        homes = [(m, name, value) for m in (setup, policy) for name, value in
                 (("STATE", self.state), ("CLAUDE_HOME", self.claude), ("AGENTS_HOME", self.agents))]
        for p in [mock.patch.object(m, name, value) for m, name, value in homes] + [
                mock.patch.object(core, "STATE", self.state), mock.patch.object(audit, "AUDIT", self.home / "audit"),
                mock.patch.object(setup, "SKILLS_SHARE", self.share),
                mock.patch.object(setup, "DEVKIT_HOME", self.tree),
                mock.patch.object(core, "is_current_pin", lambda: False),
                mock.patch.object(policy, "diff", lambda **k: policy.diff_claude())]:
            p.start()
            self.addCleanup(p.stop)

    def log(self) -> str:
        f = self.state / "logs" / "config.log"
        return f.read_text() if f.exists() else ""

    def write_settings(self, **extra):
        """The user settings exactly as devkit writes them, plus `extra` keys."""
        with contextlib.redirect_stdout(io.StringIO()):
            setup.write_claude_settings()
        if extra:
            s = json.loads(self.settings.read_text())
            s.update(extra)
            self.settings.write_text(json.dumps(s))


class BackupRaceTests(_Home):
    # two repairs rotate the same file's copies, and both remove the oldest one
    def test_backup_keeps_rotating_when_another_process_removed_the_oldest_copy_first(self):
        settings = self.home / "settings.json"
        settings.write_text("{}")
        for _ in range(10):
            setup.backup(settings)
        real = Path.unlink

        def other_process_first(path, *a, **k):  # the other repair removed this oldest copy a moment earlier
            if path.exists():
                real(path)
            return real(path, *a, **k)
        with mock.patch.object(Path, "unlink", other_process_first):
            copy = setup.backup(settings)
        self.assertEqual(copy.read_text(), "{}")
        self.assertEqual(len(list((self.state / "backups").iterdir())), 10)


class SkillCopyRaceTests(_Home):
    """Another repair deletes and copies the same skill folder while this one copies or pins it. Whatever the other
    process does to the installed folder, this one installs a whole copy."""

    def source(self, plugin=False) -> Path:
        src = self.home / "src"
        (src / "skills" / "later").mkdir(parents=True)
        (src / "skills" / "later" / "SKILL.md").write_text(SKILL)
        if plugin:
            (src / "skills" / "later" / ".claude-plugin").mkdir()
            (src / "skills" / "later" / ".claude-plugin" / "plugin.json").write_text('{"name": "later"}')
        return src

    def install(self, src: Path, pins=None, quiet=True) -> str:
        entry = {"repo": "example/later", "ref": "0" * 40, "license": "MIT", "skills": {"later": "skills/later"}}
        if pins:
            entry["pin_npx"] = pins
        out = io.StringIO()
        with mock.patch.object(ext, "effective_skill_sources", lambda: [dict(entry)]), \
                mock.patch.object(setup, "_fetch_source", lambda s: src), contextlib.redirect_stdout(out):
            setup.install_skills(quiet=quiet)
        return out.getvalue()

    def assert_installed(self, text=SKILL):
        final = self.share / "later"
        self.assertEqual((final / "SKILL.md").read_text(), text)
        self.assertTrue((final / ".devkit-source").is_file())
        self.assertEqual(os.readlink(self.claude / "skills" / "later"), str(final))
        self.assertEqual(sorted(p.name for p in self.share.iterdir()), ["later"])  # nothing half-built left beside it

    def test_a_copy_another_repair_puts_in_place_meanwhile_is_replaced_whole(self):
        src, final, real = self.source(), self.share / "later", shutil.copytree

        def other_copies_meanwhile(s, d, *a, **k):  # the other repair's copy lands while this one copies
            if not final.exists():
                real(s, final, *a, **k)
            return real(s, d, *a, **k)
        with mock.patch.object(setup.shutil, "copytree", other_copies_meanwhile):
            self.install(src)  # before the fix: FileExistsError
        self.assert_installed()

    def test_a_folder_another_repair_removes_right_after_the_copy_still_ends_installed(self):
        src, final, real = self.source(), self.share / "later", shutil.copytree
        final.mkdir(parents=True)
        (final / "SKILL.md").write_text("an older copy")

        def other_removes_after(s, d, *a, **k):  # the other repair removes the installed folder to copy it again
            done = real(s, d, *a, **k)
            shutil.rmtree(final, ignore_errors=True)
            return done
        with mock.patch.object(setup.shutil, "copytree", other_removes_after):
            self.install(src)  # before the fix: FileNotFoundError
        self.assert_installed()

    def test_a_folder_another_repair_fills_while_this_one_deletes_it_ends_installed(self):
        src, final, real = self.source(), self.share / "later", shutil.rmtree
        final.mkdir(parents=True)
        (final / "SKILL.md").write_text("an older copy")

        def other_fills_meanwhile(path, *a, **k):  # the other repair's copy lands in the folder this one deletes
            if Path(path) == final:
                (final / "SKILL.md").unlink()  # this deletion, half done
                (final / "SKILL.md").write_text(SKILL)
                os.rmdir(final)  # before the fix: OSError, directory not empty
            return real(path, *a, **k)
        with mock.patch.object(setup.shutil, "rmtree", other_fills_meanwhile):
            self.install(src)
        self.assert_installed()

    def test_a_folder_another_repair_removes_while_this_one_copies_into_it_ends_installed(self):
        src, final, real = self.source(), self.share / "later", shutil.copytree
        (src / "skills" / "later" / "guide.md").write_text("more of the skill")

        def other_removes_midway(s, d, *a, **k):  # the other repair deletes the folder this one is copying into
            def copy(one, to):
                shutil.copy2(one, to)
                shutil.rmtree(final, ignore_errors=True)
            return real(s, d, *a, copy_function=copy, **k)
        with mock.patch.object(setup.shutil, "copytree", other_removes_midway):
            self.install(src)  # before the fix: shutil.Error, which the bug registry reports as Exception
        self.assert_installed()
        self.assertEqual((final / "guide.md").read_text(), "more of the skill")

    def test_a_folder_another_repair_removes_while_this_one_pins_it_ends_installed_and_pinned(self):
        src, final, real = self.source(), self.share / "later", setup.pin_npx

        def other_removes_then_pin(skill_dir, pins):  # the other repair removes the folder this one is pinning
            shutil.rmtree(final, ignore_errors=True)
            return real(skill_dir, pins)
        with mock.patch.object(setup, "pin_npx", other_removes_then_pin):
            self.install(src, pins={"pkg": "1.2.3"})  # before the fix: FileNotFoundError
        self.assert_installed(SKILL.replace("pkg@latest", "pkg@1.2.3"))

    def test_a_skill_folder_holding_a_claude_plugin_is_not_linked_and_its_path_is_named(self):
        # Claude Code loads a skill folder that holds .claude-plugin/ as the plugin <name>@skills-dir, with its own
        # hooks and MCP servers, past devkit's catalog
        src, final = self.source(plugin=True), self.share / "later"
        own = self.tree / "agents" / "skills" / "mine"  # one of devkit's own skills, given one too
        (own / ".claude-plugin").mkdir(parents=True)
        (own / "SKILL.md").write_text("---\nname: mine\n---\n")
        for home in (self.claude / "skills", self.agents / "skills"):  # linked before they held one
            home.mkdir(parents=True)
            (home / "later").symlink_to(final)
            (home / "mine").symlink_to(own)
        self.state.mkdir()
        (self.state / "skills-managed.json").write_text(json.dumps({"later": ["claude", "codex"],
                                                                    "mine": ["claude", "codex"]}))
        out = self.install(src, quiet=False)
        for home in (self.claude / "skills", self.agents / "skills"):
            self.assertEqual([p.name for p in home.iterdir()], [], home)
        self.assertIn(f"{core.tilde(final)} holds .claude-plugin/", out)
        self.assertIn(f"{core.tilde(own)} holds .claude-plugin/", out)
        self.assertEqual(json.loads((self.state / "skills-managed.json").read_text()), {})
        self.assertEqual(policy.diff_skills(), [])  # so no repair tries to link them again


class RepairLockTests(_Home):
    """Repair takes the config-repair lock, then compares: a repair that waited writes only what the one before it
    left different, and one that cannot get the lock changes nothing and says why."""

    def test_a_repair_that_cannot_get_the_lock_changes_nothing_and_says_another_repair_runs(self):
        self.write_settings(disableAllHooks=True)
        before = self.settings.read_bytes()
        with core.Lock("config-repair", wait=0) as held, \
                mock.patch.object(policy, "REPAIR_WAIT", 0.3, create=True):
            self.assertTrue(held)
            got = policy.repair(quiet=True)
        self.assertEqual(self.settings.read_bytes(), before)
        self.assertEqual(list(got), [])
        self.assertEqual(len(got.left), 1)
        self.assertIn("another devkit process is repairing", got.left[0])
        self.assertNotRegex(self.log(), r"\brepaired ")

    def test_a_repair_that_waited_finds_nothing_left_once_the_repair_before_it_wrote(self):
        self.write_settings(disableAllHooks=True)
        compared, result, real = threading.Event(), {}, policy.diff

        def diff(**k):
            out = real(**k)
            compared.set()
            return out
        with mock.patch.object(policy, "diff", diff):
            with core.Lock("config-repair", wait=0) as held:  # the repair that started first
                self.assertTrue(held)
                t = threading.Thread(target=lambda: result.update(got=policy.repair(quiet=True)))
                t.start()
                compared.wait(0.5)  # a repair without the lock compares now; one that waits for it cannot
                self.write_settings()  # the first repair restores the settings, then ends
            t.join(30)
        self.assertFalse(t.is_alive())
        self.assertEqual(list(result["got"]), [])
        self.assertNotRegex(self.log(), r"\brepaired ")

    def test_repair_logs_a_claude_setting_only_when_it_wrote_it(self):
        # B-igtxxylw9uf7: a drift compared before another writer restored it is no repair of this one
        self.write_settings(disableAllHooks=True)
        got = policy.repair(quiet=True)  # it writes: the drift is logged and returned
        self.assertEqual([(d.target, d.key) for d in got], [("claude", "disableAllHooks")])
        self.assertEqual(self.log().count("repaired claude disableAllHooks: true -> false"), 1)
        self.assertNotIn("disableAllHooks", json.loads(self.settings.read_text()))
        restored = self.settings.read_bytes()
        stale = [policy.Drift("claude", "disableAllHooks", True, False)]  # compared before that write
        with mock.patch.object(policy, "diff", lambda **k: list(stale)):
            again = policy.repair(quiet=True)  # it writes nothing: nothing to log or return
        self.assertEqual((list(again), again.left), ([], []))
        self.assertEqual(self.log().count("repaired claude"), 1)
        self.assertEqual(self.settings.read_bytes(), restored)


class ProjectOverrideTests(unittest.TestCase):
    # B-igtxxylw9uf7: the doctor row "no project switches devkit off" reads disableAllHooks as Claude Code does
    def test_any_top_level_disable_all_hooks_but_false_switches_devkit_off(self):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root, True)
        files = {"acme/one/.claude/settings.json": '{"disableAllHooks": 1}',
                 "acme/two/.claude/settings.local.json": '{"disableAllHook\\u0073": true}',
                 "acme/three/.claude/settings.json": '{"disableAllHooks": "yes"}',
                 "acme/off/.claude/settings.json": '{"disableAllHooks": false}',
                 "acme/nested/.claude/settings.json": '{"x": {"disableAllHooks": true}}'}
        for rel, text in files.items():
            (root / rel).parent.mkdir(parents=True)
            (root / rel).write_text(text)
        got = {str(Path(f).relative_to(root)): what for f, what in policy.project_overrides(root)}
        self.assertEqual(sorted(got), ["acme/one/.claude/settings.json", "acme/three/.claude/settings.json",
                                       "acme/two/.claude/settings.local.json"])
        self.assertIn("disables every hook", got["acme/one/.claude/settings.json"])
        self.assertIn("disableAllHooks is 1", got["acme/one/.claude/settings.json"])


class SettingsNotAnObjectHintTests(unittest.TestCase):
    # B-igu1dtdthzvg: neither repair nor dev config edit can fix user settings that are JSON but no object
    def test_dev_config_names_the_fix_for_user_settings_that_are_no_object(self):
        drifts = policy.diff_claude(settings=[1])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli.config_report(drifts, {}, {}, cols=120)
        text = out.getvalue()
        self.assertIn("Make it a settings object", text)
        self.assertIn("dev install --only claude", text)
        self.assertNotIn("dev config repair", text)
        self.assertNotIn("dev config edit", text)


class UnlockTests(_Home):
    """`dev config unlock`: devkit's hooks go back into the user settings, then the managed-settings drop-in goes
    (`sudo rm`, faked here: the test removes the temporary file it names)."""

    def setUp(self):
        super().setUp()
        self.managed = self.home / "managed" / "50-devkit.json"
        self.managed.parent.mkdir()
        self.managed.write_text('{"_devkit": {}}')
        with contextlib.redirect_stdout(io.StringIO()):
            setup.write_claude_settings(include_hooks=False)  # as `dev config lock` leaves them
        p = mock.patch.object(policy, "MANAGED_FILE", self.managed)
        p.start()
        self.addCleanup(p.stop)

    def unlock(self, sudo):
        calls, err = [], io.StringIO()

        def call(argv, *a, **k):
            calls.append(argv)
            return sudo(argv)
        with mock.patch.object(policy.subprocess, "call", call), contextlib.redirect_stderr(err):
            rc = policy.unlock()
        return rc, calls, err.getvalue()

    def hooks_in_user_settings(self) -> set:
        s = json.loads(self.settings.read_text())
        return {h["command"] for groups in (s.get("hooks") or {}).values() for g in groups for h in g["hooks"]}

    def test_unlock_says_the_hooks_are_in_both_tiers_only_while_the_drop_in_stays(self):
        # B-igu1dtdthzvg: a removal that fails leaves the lock on and devkit's hooks in both tiers
        want = {c for cmds in policy.claude_hooks().values() for c in cmds}
        rc, _, err = self.unlock(lambda argv: 1)  # the password was refused, or sudo was stopped
        self.assertEqual(rc, 1)
        self.assertTrue(self.managed.exists())
        self.assertEqual(self.hooks_in_user_settings() & want, want)
        self.assertIn("both", err)
        self.assertIn(f"sudo rm -f {shlex.quote(str(self.managed))}", err)
        self.assertIn("unlock left the managed-settings drop-in", self.log())
        self.assertNotIn("lock off", self.log())

        def rm(argv):
            os.remove(argv[-1])
            return 0
        rc, calls, err = self.unlock(rm)  # again, and this time the drop-in goes: a successful unlock
        self.assertEqual((rc, err), (0, ""))
        self.assertEqual(calls, [["sudo", "rm", "-f", str(self.managed)]])
        self.assertFalse(self.managed.exists())
        self.assertEqual(self.hooks_in_user_settings() & want, want)
        self.assertIn("lock off: managed-settings drop-in removed", self.log())


if __name__ == "__main__":
    unittest.main()
