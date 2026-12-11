# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""The skills step of `dev install` and `dev config repair` (lib/devkit/setup.py, _install_skills) when it is not alone
or a file cannot be copied. `dev config repair` starts at every session start, at every settings change and from the
repair job, so several steps often run at once: each must finish with every skill installed and linked, never stop on
a folder or link another step removed or created. A step that cannot copy a skill names it and the fix, and installs
the others. Sources are fetched from a temporary folder; the skills, links and state are temporary.
Run: python3 -m unittest tests.test_setup_skills -v"""
import contextlib
import io
import multiprocessing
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
FORK = multiprocessing.get_context("fork")  # the children share this test's patched paths


def _step(results):
    """One skills step, as a `dev config repair` process runs it: what it raised, or "" when it finished."""
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            setup.install_skills(quiet=True)
        results.put("")
    except BaseException as e:  # noqa: BLE001 - the test reports every class a step raised
        results.put(f"{type(e).__name__}: {e}")


def _hold(path, ready, release):
    """Another devkit process installing the skills: it holds the lock on the shared skills folder until released."""
    with core.file_lock(path, 5) as got:
        if got:
            ready.set()
        release.wait(30)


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
        (root / "state").mkdir()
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

    def assert_installed(self, names):
        for home in (self.claude, self.agents):
            for name in names:
                with self.subTest(home=home.name, skill=name):
                    skill = home / "skills" / name / "SKILL.md"
                    self.assertTrue(skill.is_file(), f"{name} is not linked in {home.name}")
                    self.assertIn("modern-web-guidance@1.0.1", skill.read_text())
                    self.assertTrue((home / "skills" / name / ".devkit-source").is_file())


class ConcurrentStepsTests(SkillsStepCase):
    def test_steps_started_together_all_finish_with_every_skill_installed(self):
        for _ in range(8):
            results = FORK.Queue()
            steps = [FORK.Process(target=_step, args=(results,)) for _ in range(4)]
            for s in steps:
                s.start()
            raised = [r for r in (results.get(timeout=60) for _ in steps) if r]
            for s in steps:
                s.join(30)
            self.assertEqual(raised, [])
        self.assert_installed(SKILLS)

    def test_a_step_that_waits_too_long_for_another_changes_nothing_and_says_what_to_run(self):
        ready, release = FORK.Event(), FORK.Event()
        holder = FORK.Process(target=_hold, args=(self.share, ready, release))
        holder.start()
        self.addCleanup(holder.join, 30)
        self.addCleanup(release.set)
        self.assertTrue(ready.wait(10), "the other step never took the skills folder")
        with mock.patch.object(setup, "SKILLS_LOCK_WAIT", 0.2, create=True):
            out = self.run_step()
        self.assertIn("another devkit process is installing the skills", out)
        self.assertIn("dev install --only skills", out)
        self.assertEqual(list(self.share.iterdir()), [])
        self.assertFalse((self.claude / "skills").exists())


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


if __name__ == "__main__":
    unittest.main()
