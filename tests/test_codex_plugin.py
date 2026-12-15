# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""Codex plugins have no slash commands: devkit's Codex copy carries each command as a skill of the same name."""
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)
from devkit import core, setup  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


class CodexPluginTests(unittest.TestCase):
    def test_every_command_becomes_a_skill_and_shared_skills_stay(self):
        saved = setup.CODEX_MARKET
        with tempfile.TemporaryDirectory() as d:
            setup.CODEX_MARKET = Path(d) / "market"
            try:
                root = setup.build_codex_plugin()
            finally:
                setup.CODEX_MARKET = saved
            skills = {p.name for p in (root / "plugin" / "skills").iterdir()}
            shared = {p.name for p in (ROOT / "plugin" / "skills").iterdir() if (p / "SKILL.md").exists()}
            commands = {p.stem for p in (ROOT / "plugin" / "commands").glob("*.md")}
            self.assertTrue(shared <= skills)
            self.assertTrue(commands <= skills, commands - skills)
            self.assertFalse(commands & shared, "a command and a skill share a name: Claude Code would show two")
            for name in commands:
                text = (root / "plugin" / "skills" / name / "SKILL.md").read_text()
                m = re.match(r"---\nname: (.+)\ndescription: (.+)\n---\n", text)
                self.assertIsNotNone(m, name)
                self.assertEqual(m.group(1), name)
                self.assertTrue(json.loads(m.group(2)))
                self.assertNotIn("$ARGUMENTS", text)
            market = json.loads((root / ".agents" / "plugins" / "marketplace.json").read_text())
            self.assertEqual(market["plugins"][0]["source"]["path"], "./plugin")
            self.assertTrue((root / "plugin" / ".codex-plugin" / "plugin.json").exists())



class InstalledCurrencyTests(unittest.TestCase):
    """doctor must tell an outdated install from a current one, for Claude and Codex alike, not just that a file
    exists: the instructions and the crew roles are compared with what this checkout would write."""

    def test_instructions_are_current_only_when_they_match_this_checkout(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "AGENTS.md"
            self.assertEqual(setup.instructions_state(f), "missing")
            f.write_text("# my own rules\n")
            self.assertEqual(setup.instructions_state(f), "hand-written")
            f.write_text(setup.render_instructions())
            self.assertEqual(setup.instructions_state(f), "current")
            f.write_text(setup.render_instructions().replace("dev progress note", "dev progress step", 1))
            self.assertEqual(setup.instructions_state(f), "outdated")  # an older devkit wrote it

    def test_the_newest_plugin_copy_is_compared_by_version_not_by_text(self):
        with tempfile.TemporaryDirectory() as d:
            src, cache = Path(d) / "src", Path(d) / "cache"
            (src / "skills").mkdir(parents=True)
            (src / "skills" / "a.md").write_text("new\n")
            for v, body in (("26.11.2", "old\n"), ("26.11.10", "new\n")):
                (cache / v / "skills").mkdir(parents=True)
                (cache / v / "skills" / "a.md").write_text(body)
            self.assertFalse(setup.plugin_copy_stale(cache, src))  # 26.11.10 is the newest, and it is current

    def test_stale_crew_roles_are_named(self):
        from devkit import crew
        roles = crew.codex_roles()
        with tempfile.TemporaryDirectory() as d:
            for name, role in roles.items():
                (Path(d) / f"{name}.toml").write_text(setup.codex_role_text(role))
            self.assertEqual(setup.stale_codex_roles(Path(d), roles), [])
            (Path(d) / "neo.toml").write_text(setup.codex_role_text(roles["neo"]).replace("Neo", "Neo (old)", 1))
            (Path(d) / "tank.toml").unlink()
            self.assertEqual(setup.stale_codex_roles(Path(d), roles), ["neo", "tank"])

FIX = ROOT / "tests" / "fixtures" / "codex"
READ_FROM = "/Users/devuser/.local/share/devkit/releases/26.11.28-4d9b3c0/plugin"
CLAUDE_TEXT = (f"Installed plugins:\n\n  ❯ devkit@firefly-devkit\n    Version: 26.11.28\n    Read from: {READ_FROM}\n"
               "    Scope: user\n    Status: ✔ enabled\n\n  ❯ frontend-design@claude-plugins-official\n"
               "    Version: 1.1.1\n    Scope: user\n    Status: ✔ enabled\n")  # Claude Code 2.1.346, home replaced


def claude_answers(json_answer=None, text_answer=(0, CLAUDE_TEXT, "")):
    """`claude plugin list [--json]` as Claude Code 2.1.346 answered (tests/fixtures/codex/claude-plugin-list.json)."""
    json_answer = json_answer or (0, (FIX / "claude-plugin-list.json").read_text(), "")

    def run(argv, timeout=60, **_):
        argv = [str(a) for a in argv]
        if argv[:3] == ["claude", "plugin", "list"]:
            return json_answer if "--json" in argv else text_answer
        return 1, "", "not faked here"
    return run


def make_plugin(folder: Path, body: str = "new\n") -> Path:
    (folder / "skills" / "a").mkdir(parents=True)
    (folder / "skills" / "a" / "SKILL.md").write_text(body)
    return folder


class ClaudePluginFolderTests(unittest.TestCase):
    """Claude Code reads a directory marketplace in place: the copy check compares the folder it reads."""

    def folder(self, **answers):
        with mock.patch.object(setup, "sh", claude_answers(**answers)):
            return setup.claude_plugin_folder()

    def test_the_folder_claude_code_reads_comes_from_the_json_list(self):
        self.assertEqual(self.folder(), Path(READ_FROM))

    def test_without_a_folder_read_in_place_its_install_path(self):
        doc = json.loads((FIX / "claude-plugin-list.json").read_text())
        for entry in doc:
            entry["readFromFolder"] = None
        self.assertEqual(self.folder(json_answer=(0, json.dumps(doc), "")),
                         Path("/Users/devuser/.claude/plugins/cache/firefly-devkit/devkit/26.11.28"))

    def test_a_claude_code_without_json_gives_its_read_from_line(self):
        self.assertEqual(self.folder(json_answer=(1, "", "error: unknown option '--json'")), Path(READ_FROM))

    def test_nothing_said_is_none(self):
        self.assertIsNone(self.folder(json_answer=(1, "", "error: unknown option '--json'"),
                                      text_answer=(0, "Installed plugins:\n", "")))

    def test_the_copy_row_compares_the_folder_claude_code_reads_not_the_cache(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            make_plugin(root / "devkit" / "plugin")
            make_plugin(root / "cache" / "firefly-devkit" / "devkit" / "26.11.28", "old\n")
            read = make_plugin(root / "read")
            listed = json.loads((FIX / "claude-plugin-list.json").read_text())
            listed[0]["readFromFolder"] = str(read)
            with mock.patch.object(setup, "DEVKIT_HOME", root / "devkit"), \
                    mock.patch.object(setup, "CLAUDE_HOME", root), \
                    mock.patch.object(setup, "sh", claude_answers(json_answer=(0, json.dumps(listed), ""))):
                ok_row = setup.devkit_plugin_copy_check("Claude")
                (read / "skills" / "a" / "SKILL.md").write_text("changed\n")
                stale_row = setup.devkit_plugin_copy_check("Claude")
        self.assertIs(ok_row[2], True, ok_row)
        self.assertIn(str(read.name), ok_row[3])
        self.assertIs(stale_row[2], False, stale_row)


class CodexCopyCheckTests(unittest.TestCase):
    """doctor compares Codex's installed copy with a copy it builds in devkit's tmp, and never rewrites the live
    marketplace copy that Codex and other processes read."""

    def test_the_check_leaves_the_live_marketplace_copy_alone(self):
        saved = setup.CODEX_MARKET
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            setup.CODEX_MARKET = root / "market"
            try:
                setup.build_codex_plugin()  # what dev install placed
            finally:
                setup.CODEX_MARKET = saved
            live = root / "market" / "plugin"
            before = (live.stat().st_ino, live.stat().st_mtime_ns)
            cache = root / "cache"
            shutil.copytree(live, cache / "26.12.0")
            with mock.patch.object(setup, "CODEX_MARKET", root / "market"), \
                    mock.patch.object(setup, "CODEX_HOME", root / "codex"), \
                    mock.patch.object(core, "TMP_ROOT", root / "tmp"):
                current = setup.codex_plugin_copy_stale(cache)
                (cache / "26.12.0" / "skills" / "testing" / "SKILL.md").write_text("old\n")
                stale = setup.codex_plugin_copy_stale(cache)
            self.assertEqual((live.stat().st_ino, live.stat().st_mtime_ns), before)
            self.assertEqual(list((root / "tmp").iterdir()), [])  # the built copy is gone
        self.assertEqual((current, stale), (False, True))


if __name__ == "__main__":
    unittest.main()
