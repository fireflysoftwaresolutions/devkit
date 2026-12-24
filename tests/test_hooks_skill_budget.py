# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
#
# The required-skills check of the Stop hook and of the PostToolUse checklist (hooks.turn_checklist,
# hooks._skills_in_budget, skillguard.on_stop). The checklist ran the check on a copy of the session record, so its
# reading was thrown away and every Agent result or commit read the whole turn's transcript again (6.8 s per Agent
# result on a long transcript); a Stop killed at its time limit saved no offset either, so the next Stop read it all
# again. Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_hooks_skill_budget
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS.parent / "lib"))
sys.path.insert(0, str(TESTS))

import _hermetic  # noqa: E402

_hermetic.activate()

from devkit import hooks, skillguard as sg  # noqa: E402
from test_language_neutral_hooks import HookCase  # noqa: E402
from test_skillguard import make_repo, tool_use  # noqa: E402


class SkillCheckCase(HookCase):
    # a turn that wrote Spring code in a repository: the Spring rule asks for java-springboot (it matches by name and
    # content, wherever the temporary folder is)
    def setUp(self):
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        repo = make_repo(root / "repo", {"src/App.java": "import org.springframework.boot.*;\n"})
        self.transcript = root / "t.jsonl"
        self.transcript.write_text(tool_use("Write", file_path=str(repo / "src" / "App.java"), content="x") + "\n")
        self.data = {"session_id": "s1", "transcript_path": str(self.transcript), "cwd": str(repo)}
        self.sess = {"turn_started": 1, "turn_class": "dev"}
        patch = mock.patch.object(sg, "installed", lambda agent: {"java-springboot", "backend"})
        patch.start()
        self.addCleanup(patch.stop)

    def stop_data(self):
        return dict(self.data, hook_event_name="Stop", stop_hook_active=False)


class ChecklistReadingTests(SkillCheckCase):
    # the checklist keeps the offset it read to and the skills it found; it marks none as asked, so the Stop reads on
    # from that offset and still asks for them
    def test_the_checklist_keeps_its_reading_and_the_stop_asks_without_reading_it_again(self):
        items = dict(hooks.turn_checklist("claude", self.data, self.sess))
        self.assertIn("`java-springboot`", items.get("skills") or "")
        self.assertEqual(self.sess.get("skills_offset"), self.transcript.stat().st_size)
        self.assertNotIn("skills_nudged", self.sess)
        with mock.patch.object(sg, "read", wraps=sg.read) as read:
            why = sg.on_stop("claude", self.stop_data(), self.sess)
        self.assertEqual([c.args[2] for c in read.call_args_list], [self.transcript.stat().st_size])
        self.assertIn("`java-springboot`", why or "")
        self.assertIn("java-springboot", self.sess.get("skills_nudged") or [])
        self.assertIsNone(sg.on_stop("claude", self.stop_data(), self.sess))  # asked once: nothing stays due


class BudgetTests(SkillCheckCase):
    # a check that runs past its budget lets the turn go (fails open) and keeps the offset it read to, so the next
    # Stop reads on from there instead of the whole transcript
    def test_a_check_past_its_budget_fails_open_and_keeps_its_offset(self):
        release = threading.Event()
        self.addCleanup(release.set)

        def stuck(paths):
            release.wait(30)
            return []
        with mock.patch.object(hooks, "SKILLS_BUDGET", 1.0), mock.patch.object(sg, "rules_for_files", stuck):
            why = hooks._skills_in_budget("claude", self.stop_data(), self.sess)
        self.assertIsNone(why)
        self.assertEqual(self.sess.get("skills_offset"), self.transcript.stat().st_size)
        self.assertNotIn("skills_nudged", self.sess)


if __name__ == "__main__":
    unittest.main()
