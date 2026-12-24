# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""devkit keeps no dead code: nothing in its own tree is left that no line of it uses, unless .devkit/dead-code.json gives
the reason. No time limit, and the same answer on every machine. Run: python3 -m unittest tests.test_dead_here"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
sys.path.insert(0, str(ROOT / "tests"))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)
from devkit import dead  # noqa: E402


class OwnTreeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (ROOT / ".git").exists():
            raise unittest.SkipTest("this tree is no git checkout (an exported archive): dev dead reads what git lists")
        found, read, cls.tree, _ = dead.find(ROOT, wide=False)
        cls.left = dead._sort_out(ROOT, found, read, ())[0]

    def test_nothing_is_left_that_no_line_of_devkit_uses(self):
        # the likely ones too: here each was looked at once, and a new one gets the same look
        left = [f"{dead.said(x)} ({x['id']}, {x['sure']}): {x['why']}" for x in self.left]
        self.assertEqual(left, [], "use it, delete it, or say why it stays: bin/dev dead --all --accept \"<id>: <why>\"")

    def test_the_whole_tree_was_read(self):
        self.assertEqual((self.tree.unseen, self.tree.unparsed), ([], []))
        self.assertGreater(len(self.tree.sources), 500)


if __name__ == "__main__":
    unittest.main()
