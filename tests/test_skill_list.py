# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# What devkit's own skills and commands add to the list every Claude Code session carries. Claude Code keeps that list
# within 1% of the context window and drops whole descriptions when it is over, so long ones hide other skills.
# Run: python3 -m unittest tests.test_skill_list -v
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILLS = sorted((ROOT / "plugin" / "skills").glob("*/SKILL.md"))
COMMANDS = sorted((ROOT / "plugin" / "commands").glob("*.md"))
ONE, ALL = 330, 8000  # characters: one description; every name and description together


def front_matter(path: Path) -> dict:
    head = re.match(r"---\n(.*?)\n---\n", path.read_text(encoding="utf-8"), re.S).group(1)
    return {k: v.strip().strip('"') for k, v in re.findall(r"^([\w-]+): *(.*)$", head, re.M)}


class SkillListTests(unittest.TestCase):
    def test_each_description_is_short_and_says_when_to_use_the_skill(self):
        for f in SKILLS:
            d = front_matter(f)["description"]
            with self.subTest(skill=f.parent.name):
                self.assertLessEqual(len(d), ONE)
                self.assertRegex(d, r"\bUse (when|before|at|for|whenever|after)\b")
                self.assertNotRegex(d, r"[<>]")  # Claude Code shows them as &lt; and &gt;

    def test_the_whole_list_stays_within_its_share(self):
        listed = sum(len(f"- devkit:{f.parent.name}: {front_matter(f)['description']}\n") for f in SKILLS)
        listed += sum(len(f"- devkit:{f.stem}: {front_matter(f)['description']}\n") for f in COMMANDS
                      if front_matter(f).get("disable-model-invocation") != "true")
        self.assertLessEqual(listed, ALL)

    def test_a_command_is_the_developers_to_type_and_takes_no_room_in_the_list(self):
        self.assertEqual([f.stem for f in COMMANDS
                          if front_matter(f).get("disable-model-invocation") != "true"], [])


if __name__ == "__main__":
    unittest.main()
