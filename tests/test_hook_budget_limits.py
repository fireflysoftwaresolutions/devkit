# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# The time limits devkit's hook settings give each event, in Claude Code's and Codex's settings.
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_hook_budget_limits
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class HookLimitTests(unittest.TestCase):
    def test_subagent_start_has_the_limit_of_the_other_lane_hooks(self):
        for rel in ("config/claude/settings.json", "config/codex/hooks.json"):
            hooks_ = json.loads((ROOT / rel).read_text())["hooks"]
            limit = {e: h["timeout"] for e, groups in hooks_.items() for g in groups for h in g["hooks"]}
            with self.subTest(settings=rel):
                self.assertEqual(limit["SubagentStart"], limit["SubagentStop"])


if __name__ == "__main__":
    unittest.main()
