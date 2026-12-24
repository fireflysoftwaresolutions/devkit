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

# Dead code that another branch is removing now. Take a line out once its code is gone.
SETTLING = {"4bd7283c", "4cc9fd45"}  # in lib/devkit/visual/; ids, because a name written here would count as a use


class OwnTreeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        found, read, cls.tree, _ = dead.find(ROOT, wide=False)
        cls.left, _, cls.ended = dead._sort_out(ROOT, found, read, {"unused-import", "unreachable"})

    def test_nothing_is_left_that_no_line_of_devkit_uses(self):
        # the likely ones too: here each was looked at once, and a new one gets the same look
        left = [f"{dead.said(x)} ({x['id']}, {x['sure']}): {x['why']}" for x in self.left
                if x["id"] not in SETTLING]
        self.assertEqual(left, [], "use it, delete it, or say why it stays: bin/dev dead --all --accept \"<id>: <why>\"")

    def test_the_whole_tree_was_read(self):
        self.assertEqual((self.tree.unseen, self.tree.unparsed), ([], []))
        self.assertGreater(len(self.tree.sources), 500)

    def test_the_settling_list_holds_only_what_is_still_there(self):
        self.assertEqual(sorted(SETTLING - {x["id"] for x in self.left}), [], "gone: take it out of SETTLING")


if __name__ == "__main__":
    unittest.main()
