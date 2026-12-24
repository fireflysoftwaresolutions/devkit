# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
#
# The reply language after a short answer: a developer who writes Spanish and picks an option by its English name keeps
# getting Spanish; a full English sentence, or a question of their own, still switches the conversation.
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_flow_defects_language
import json
import tempfile
import sys
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE / "lib"))
sys.path.insert(0, str(TREE / "tests"))

import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)

from devkit import canary, language  # noqa: E402
from test_language_samples import PROMPTS, REPLIES  # noqa: E402

AUTO = {"language": "auto"}
SPANISH = PROMPTS["es"][:2]
OFFER = ("¿Qué diseño prefieres?\n\n1. **The open window with the blue frame and the two doors**: la opción más clara.\n"
         "2. **The closed gate**: la más barata.")


def said(who, text):
    return {"type": who, "message": {"role": who, "content": [{"type": "text", "text": text}]}}


class ShortAnswerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.transcript = Path(tmp.name) / "s.jsonl"

    def write(self, *rows):
        self.transcript.write_text("".join(json.dumps(r) + "\n" for r in rows))
        return str(self.transcript)

    def wanted(self, prompt, *rows):
        return language.wanted(prompt, self.write(*rows), AUTO)

    def test_a_short_english_answer_keeps_a_spanish_conversation(self):
        rows = [said("user", t) for t in SPANISH]
        for answer in ("The open window!", "the second one, please", "yes, do it"):
            with self.subTest(answer=answer):
                self.assertEqual(self.wanted(answer, *rows), ("es", "earlier"))

    def test_the_message_after_a_short_english_answer_keeps_the_language_too(self):
        # one Spanish message only: the short answer after it is no vote for English
        rows = [said("user", SPANISH[0]), said("user", "The open window!")]
        self.assertEqual(self.wanted("ok", *rows), ("es", "earlier"))

    def test_the_whole_name_of_an_offered_option_keeps_the_language_however_long_it_is(self):
        rows = [said("user", SPANISH[0]), said("assistant", OFFER)]
        name = "The open window with the blue frame and the two doors."
        self.assertEqual(self.wanted(name, *rows), ("es", "earlier"))
        # at the end of the turn the answer is in the transcript, and so is the reply to it
        rows += [said("user", name), said("assistant", REPLIES["es"])]
        self.assertEqual(self.wanted(None, *rows), ("es", "earlier"))

    def test_the_whole_name_of_an_option_in_a_codex_rollout_keeps_the_language(self):
        def item(role, kind, text):
            return {"type": "response_item", "payload": {"type": "message", "role": role,
                                                         "content": [{"type": kind, "text": text}]}}
        rows = [item("user", "input_text", SPANISH[0]), item("assistant", "output_text", OFFER)]
        self.assertEqual(self.wanted("The open window with the blue frame and the two doors", *rows),
                         ("es", "earlier"))

    def test_a_full_english_sentence_after_spanish_messages_switches(self):
        rows = [said("user", t) for t in SPANISH] + [said("assistant", OFFER)]
        for sentence in ("Please rebuild the index and tell me when it is done.",
                         "I want the open window with the blue frame and the two doors, but make it wider."):
            with self.subTest(sentence=sentence):
                self.assertEqual(self.wanted(sentence, *rows), ("en", "latest"))

    def test_a_short_answer_with_no_conversation_before_it_still_tells_its_language(self):
        self.assertEqual(self.wanted("The open window!"), ("en", "latest"))

    def test_the_stop_check_accepts_the_spanish_reply_to_an_english_option_name(self):
        data = {"session_id": "s1", "last_assistant_message": REPLIES["es"], "stop_hook_active": False,
                "transcript_path": self.write(*[said("user", t) for t in SPANISH], said("user", "The open window!"))}
        self.assertEqual(canary.language_gate("claude", data, {"turn_started": 1000.0}), "")
        data["last_assistant_message"] = REPLIES["en"]
        self.assertIn("reply in Spanish", canary.language_gate("claude", data, {"turn_started": 2000.0}))


if __name__ == "__main__":
    unittest.main()
