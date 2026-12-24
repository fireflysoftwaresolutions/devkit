# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
#
# The required-skills check on tags: listing tags needs no release skill; creating, signing or deleting one does.
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_flow_defects_tags
import sys
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE / "lib"))
sys.path.insert(0, str(TREE / "tests"))

import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)

from devkit import skillguard  # noqa: E402


def release_words(command) -> list:
    # the command words the release rule matched in `command`, [] when it did not match
    return [w for rule, ran in skillguard.rules_for_commands([command]) if rule["id"] == "release" for w in ran]


class TagRuleTests(unittest.TestCase):
    def test_a_command_that_only_lists_tags_needs_no_release_skill(self):
        for command in ("git tag", "git tag -l", "git tag --list 'v*'", "git tag --contains 1a2b3c", "git tag -n3",
                        "git tag --points-at HEAD", "git tag --sort=-creatordate | head -3", "git tag 2>/dev/null",
                        "git tag > /tmp/tags.txt", "git -C ../api tag -l", "latest=$(git tag -l)", "git fetch && git tag"):
            with self.subTest(command=command):
                self.assertEqual(release_words(command), [])

    def test_a_command_that_creates_signs_or_deletes_a_tag_needs_it(self):
        for command in ("git tag v26.12.1", "git tag 'v26.12.1'", "git tag -a v26.12.1 -m 'the release'",
                        "git tag -s v26.12.1", "git tag -d v26.12.1", "git tag -f v26.12.1",
                        "git tag --sort=refname v26.12.1", "git fetch && git tag v26.12.1",
                        "git tag -l && git tag v26.12.1", "git tag $(dev calver)", "git tag `dev calver`",
                        "git tag -l 'rc*' | xargs git tag -d", "echo v26.12.1 | xargs git tag"):
            with self.subTest(command=command):
                self.assertEqual(release_words(command), ["git tag"])

    def test_the_other_release_commands_still_need_it(self):
        self.assertEqual(release_words("git tag -l && dev release 26.12.1"), ["dev release"])


if __name__ == "__main__":
    unittest.main()
