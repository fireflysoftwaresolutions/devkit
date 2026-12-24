# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""The skills step of `dev install` and `dev config repair` (lib/devkit/setup.py, _install_skills) when a source cannot
be fetched (no network during an update) or a file cannot be copied. The step names the skill and the reason, installs
the others, and never takes away a skill that worked before. Sources are fetched from a temporary folder; the skills,
links and state are temporary. Run: python3 -m unittest tests.test_setup_skills -v"""
import contextlib
import io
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

SKILLS = {"s0": "skills/s0", "s1": "skills/s1", "s2": "skills/s2"}
PINS = {"modern-web-guidance": "1.0.1"}
CALL = "npx -y modern-web-guidance@latest search x\n"


class SkillsStepCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.src, self.share = root / "src", root / "share" / "skills"
        self.claude, self.agents = root / ".claude", root / ".agents"
        for rel in SKILLS.values():
            (self.src / rel / "guides").mkdir(parents=True)
            (self.src / rel / "SKILL.md").write_text("---\nname: x\n---\n" + CALL)
            (self.src / rel / "guides" / "use.md").write_text(CALL)
        (root / "devkit" / "agents" / "skills").mkdir(parents=True)
        self.state = root / "state"
        self.state.mkdir()
        self.share.mkdir(parents=True)
        sources = [{"repo": "example/skills", "ref": "0" * 40, "license": "MIT", "skills": SKILLS, "pin_npx": PINS}]
        for p in (mock.patch.object(setup, "SKILLS_SHARE", self.share),
                  mock.patch.object(setup, "CLAUDE_HOME", self.claude),
                  mock.patch.object(setup, "AGENTS_HOME", self.agents),
                  mock.patch.object(setup, "STATE", root / "state"),
                  mock.patch.object(setup, "DEVKIT_HOME", root / "devkit"),
                  mock.patch.object(setup, "_fetch_source", lambda s: self.src),
                  mock.patch.object(ext, "effective_skill_sources", lambda *a, **k: sources),
                  mock.patch.dict(core.CFG, {"skills": {"groups": []}, "agents": {}})):
            p.start()
            self.addCleanup(p.stop)

    def run_step(self) -> str:
        with contextlib.redirect_stdout(io.StringIO()) as out:
            setup.install_skills(quiet=True)
        return out.getvalue()

    def fetch(self, ref, fails=False):
        """The next step's source is at `ref`; with `fails`, its host cannot be reached."""
        def source(src):
            if fails:
                raise RuntimeError(f"clone {src['repo']}: Could not resolve host: github.com")
            return self.src
        sources = [{"repo": "example/skills", "ref": ref * 40, "license": "MIT", "skills": SKILLS, "pin_npx": PINS}]
        for p in (mock.patch.object(setup, "_fetch_source", source),
                  mock.patch.object(ext, "effective_skill_sources", lambda *a, **k: sources)):
            p.start()
            self.addCleanup(p.stop)

    def assert_installed(self, names):
        for home in (self.claude, self.agents):
            for name in names:
                with self.subTest(home=home.name, skill=name):
                    skill = home / "skills" / name / "SKILL.md"
                    self.assertTrue(skill.is_file(), f"{name} is not linked in {home.name}")
                    self.assertIn("modern-web-guidance@1.0.1", skill.read_text())
                    self.assertTrue((home / "skills" / name / ".devkit-source").is_file())


class UnreachableSourceTests(SkillsStepCase):
    # an update moves a source to a new commit while its host cannot be reached: the skills installed before stay
    # linked, and stay in the record a repair compares with. The step unlinked every one of them and said ✓
    def test_an_update_without_network_keeps_the_skills_installed_before(self):
        self.run_step()
        self.fetch("1", fails=True)
        out = self.run_step()
        self.assert_installed(SKILLS)
        managed = json.loads((self.state / "skills-managed.json").read_text())
        self.assertEqual(sorted(managed), sorted(SKILLS))
        self.assertIn("Could not resolve host", out)
        self.assertIn("s0, s1, s2 stay as installed before", out)

    # with no network, every source waited for its own clone to give up: 45 of them, minutes each on a network that
    # drops packets. The first one that cannot reach the host answers for the rest, in one line
    def test_the_sources_after_an_unreachable_one_are_not_tried_and_share_its_line(self):
        self.run_step()
        tried = []

        def source(src):
            tried.append(src["repo"])
            raise RuntimeError(f"clone {src['repo']}: fatal: Failed to connect to github.com port 443")
        sources = [{"repo": repo, "ref": "1" * 40, "license": "MIT", "skills": {name: f"skills/{name}"}}
                   for repo, name in (("example/skills", "s0"), ("example/other", "extra"))]
        with mock.patch.object(setup, "_fetch_source", source), \
                mock.patch.object(ext, "effective_skill_sources", lambda *a, **k: sources):
            out = self.run_step()
        self.assertEqual(tried, ["example/skills"])
        self.assertEqual(out.count("✗"), 1, out)
        self.assertIn("s0 stays as installed before; extra not installed", out)

    def test_a_first_install_without_network_says_which_skills_are_missing(self):
        self.fetch("1", fails=True)
        out = self.run_step()
        self.assertIn("s0, s1, s2 not installed", out)
        self.assertFalse((self.claude / "skills" / "s0").exists())

    # a folder of that name from another source is not this source's skill: it is not taken for it
    def test_a_skill_of_another_source_is_not_kept_for_this_one(self):
        self.run_step()
        (self.share / "s1" / ".devkit-source").write_text("someone/else@1 skills/s1\n")
        self.fetch("1", fails=True)
        self.run_step()
        self.assertTrue((self.claude / "skills" / "s0").exists())
        self.assertFalse((self.claude / "skills" / "s1").exists())


class UncopiableSkillTests(SkillsStepCase):
    @unittest.skipIf(os.geteuid() == 0, "root reads a file whatever its mode")
    def test_a_skill_with_a_file_it_cannot_read_is_named_with_the_fix_and_the_others_are_installed(self):
        unreadable = self.src / "skills/s1/guides/use.md"
        unreadable.chmod(0)
        self.addCleanup(unreadable.chmod, 0o644)
        out = self.run_step()
        self.assertIn("s1: could not be copied", out)
        self.assertIn("dev install --only skills", out)
        self.assert_installed(["s0", "s2"])
        self.assertFalse((self.share / "s1").exists(), "a half-copied skill was left")
        self.assertFalse((self.claude / "skills" / "s1").exists())

    @unittest.skipIf(os.geteuid() == 0, "root reads a file whatever its mode")
    def test_a_skill_that_can_no_longer_be_copied_stays_as_installed_before(self):
        self.run_step()
        unreadable = self.src / "skills/s1/guides/use.md"
        unreadable.chmod(0)
        self.addCleanup(unreadable.chmod, 0o644)
        self.assertIn("s1: could not be copied", self.run_step())
        self.assert_installed(SKILLS)


if __name__ == "__main__":
    unittest.main()
