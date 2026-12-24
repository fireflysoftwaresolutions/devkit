# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# A decision whose question and options need room: accepted whole, offered to the developer with a short label and the
# whole text beside it, read whole with `dev crew read`, answered by the short label, and kept in the audit trail with
# every option.
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_decision_length -v
import json
import sys
import unittest
from pathlib import Path

for _d in ("lib", "tests"):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / _d))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)
from devkit import audit  # noqa: E402
from devkit import progress as pg  # noqa: E402
from test_crew import run_cli  # noqa: E402
from test_progress import TempState  # noqa: E402


def words(start, size):
    return (start + " parcel locker" * 60)[:size - 1] + "."


QUESTION = words("Which lockers take a late parcel", 600)
OPTIONS = [f"{letter}: " + words(start, 300) for letter, start in
           (("A", "keep"), ("B", "return"), ("C", "move"), ("D", "refuse"))]


class DecisionLengthTests(unittest.TestCase):
    def setUp(self):
        self.state = TempState().__enter__()
        self.addCleanup(self.state.__exit__, None, None, None)
        pg.start("Lockers", plan=["build", "ship"], mode="guided")

    def ask(self, question=QUESTION, options=OPTIONS, *more):
        return run_cli("crew", "ask", "--decision", question, "--options", " | ".join(options), "--recommend", "B", *more)

    def decision(self):
        return pg.load_run("claude", "s1")["decisions"][-1]

    def test_a_question_of_600_characters_and_four_options_of_300_are_kept_whole(self):
        rc, _, err = self.ask()
        self.assertEqual((rc, err), (0, ""))
        self.assertEqual((self.decision()["question"], self.decision()["options"]), (QUESTION, OPTIONS))

    def test_one_character_more_is_refused_with_the_limit(self):
        rc, _, err = self.ask(question=QUESTION + "?")
        self.assertEqual(rc, 2)
        self.assertIn("601 characters", err)
        self.assertIn("600", err)
        rc, _, err = self.ask(options=OPTIONS[:3] + [OPTIONS[3] + "x"])
        self.assertEqual(rc, 2)
        self.assertIn("option D has 301 characters", err)
        self.assertIn("300", err)
        self.assertEqual(pg.load_run("claude", "s1").get("decisions") or [], [])

    def test_the_developer_is_offered_a_short_label_with_the_whole_option_beside_it(self):
        self.ask(options=OPTIONS[:2] + ["C: ask the courier"])
        offered = pg.ask_calls(pg.load_run("claude", "s1"))["calls"][0]["questions"][0]
        self.assertIn(QUESTION, offered["question"])
        labels = [o["label"] for o in offered["options"]]
        self.assertTrue(labels[0].startswith("B: return parcel locker"), labels)
        self.assertTrue(labels[0].endswith("… (Recommended)"), labels)
        self.assertLessEqual(max(map(len, labels)), 100)
        self.assertEqual(offered["options"][0]["description"], OPTIONS[1])
        self.assertEqual(offered["options"][2], {"label": "C: ask the courier", "description": ""})
        self.assertIn(OPTIONS[1], run_cli("crew", "decisions", "--ask")[1])

    def test_the_whole_decision_is_read_with_crew_read(self):
        self.ask()
        page = json.loads(run_cli("crew", "read", "D1")[1])
        self.assertEqual((page["text"], page["options"], page["recommend"]), (QUESTION, OPTIONS, "B"))

    def test_the_short_label_answers_the_decision(self):
        long = ["A: approve" + words("", 200), "B: changes" + words("", 200)]
        d = {"id": "D1", "question": "Ship?", "options": long, "recommend": "A"}
        for label, option in zip(pg.ask_labels(d), long):
            self.assertEqual(pg.option_of(d, label), option)

    def test_the_audit_trail_keeps_every_option_and_the_one_that_was_chosen(self):
        self.ask()
        run_cli("crew", "decide", "D1", pg.ask_labels(self.decision())[3])
        asked, decided = audit.records(1, "crew.decision")[-1], audit.records(1, "crew.decided")[-1]
        kept = asked["ref"]["options"].split(" | ")
        self.assertEqual([o[:2] for o in kept], ["A:", "B:", "C:", "D:"])
        self.assertLessEqual(len(asked["ref"]["options"]), audit.VALUE_CUT)
        self.assertEqual(decided["detail"], kept[3])
        self.assertEqual([o[:2] for o in asked["ref"]["labels"].split(" | ")], ["B:", "A:", "C:", "D:"])
        self.ask()
        run_cli("crew", "decide", "D2", OPTIONS[2])  # its whole text names it too
        self.assertEqual(audit.query(action="crew.decided")[-1]["detail"], kept[2])
        self.assertTrue(audit.verify(team=False)["ok"])


if __name__ == "__main__":
    unittest.main()
