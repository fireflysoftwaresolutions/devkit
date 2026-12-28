# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""devkit's own pins: config/tools.json and the tool lockfiles it names keep every invariant of the pins file.

tests/test_toolrun.py proves the runner and its checks on fixture pins; this file holds devkit's real data to them.
"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)
from devkit import toolrun  # noqa: E402

TREE = Path(__file__).resolve().parents[1]


class CommittedPinsKeepTheirInvariants(unittest.TestCase):
    """PRAC-AC-1, PRAC-AC-107: the pins devkit ships are exact, old enough and verifiable offline."""

    def test_prac_ac_1_the_committed_pins_file_breaks_no_invariant(self):
        """PRAC-AC-1, PRAC-AC-107: devkit's own config/tools.json and its lockfiles pass every check, pnpm at or
        above its minimum among them."""
        pins_file = TREE / "config" / "tools.json"
        self.assertTrue(pins_file.is_file(), "config/tools.json is missing")
        data = json.loads(pins_file.read_text())
        self.assertEqual(toolrun.problems(data, TREE), [])
        pnpm = data["tools"]["pnpm"]
        self.assertEqual(pnpm["minimum"], "12.22.0")
        self.assertGreaterEqual(tuple(map(int, pnpm["version"].split("."))), (12, 22, 0))
        kinds = {pin["kind"] for pin in data["tools"].values()}
        self.assertTrue({"npm", "binary", "image"} <= kinds, kinds)
        for name, pin in data["tools"].items():
            if pin["kind"] == "npm" and not pin.get("project"):
                lock = json.loads((TREE / pin["lockfile"]).read_text())
                self.assertEqual(lock["packages"][f"node_modules/{name}"]["integrity"], pin["integrity"], name)


if __name__ == "__main__":
    unittest.main()
