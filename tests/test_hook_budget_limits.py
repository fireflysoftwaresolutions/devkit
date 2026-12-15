# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# The time limits devkit's hook settings give each event, in Claude Code's and Codex's settings, and the time budget
# each agent's hook run takes from its own limit.
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_hook_budget_limits
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
sys.path.insert(0, str(ROOT / "tests"))
import _hermetic  # noqa: E402

_hermetic.activate()  # a probe that imports this module by path gets the suite's temporary home too

from devkit import bugs, hooks  # noqa: E402


class HookLimitTests(unittest.TestCase):
    def test_subagent_start_has_the_limit_of_the_other_lane_hooks(self):
        for rel in ("config/claude/settings.json", "config/codex/hooks.json"):
            hooks_ = json.loads((ROOT / rel).read_text())["hooks"]
            limit = {e: h["timeout"] for e, groups in hooks_.items() for g in groups for h in g["hooks"]}
            with self.subTest(settings=rel):
                self.assertEqual(limit["SubagentStart"], limit["SubagentStop"])

    def test_a_codex_session_end_keeps_to_its_own_three_seconds(self):
        # Codex gives SessionEnd 3 s and Claude Code 10 s: each agent's hook keeps to its own limit
        bugs._hook_limits.cache_clear()
        self.assertLess(hooks._budget_seconds("session-end", "codex"), 3)
        self.assertEqual(hooks._budget_seconds("session-end", "claude"), 8)


if __name__ == "__main__":
    unittest.main()
