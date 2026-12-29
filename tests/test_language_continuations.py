# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# A short continuation ("please continue", "continúa", "go on", "sigue") is too short to tell a language, so the reply
# follows the language of the developer's earlier messages, whatever language its own few words belong to. A short
# question ("como vamos?") is a sentence of the developer's own and may change the language, so it still asks for none
# it has no words of (tests/test_language.py).
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_language_continuations -v
import sys
import tempfile
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS.parent / "lib"))
sys.path.insert(0, str(TESTS))

import _sandbox  # noqa: E402,F401

from devkit import language  # noqa: E402
from test_language_samples import PROMPTS, claude_transcript  # noqa: E402

AUTO = {"language": "auto"}
CONTINUATIONS = ("Please continue", "please continue", "continue", "continúa", "go on", "carry on", "please go on",
                 "keep going", "sigue")


class ShortContinuationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.transcript = Path(tmp.name) / "s.jsonl"

    def test_a_short_continuation_in_any_language_follows_the_earlier_messages(self):
        # "go on" has words of English, French and Catalan: after Spanish messages it asked for no language at all,
        # and "continúa" after English ones did the same, so the reply's language went unchecked
        for lang in ("es", "en"):
            claude_transcript(self.transcript, [PROMPTS[lang][0], PROMPTS[lang][1]])
            for prompt in CONTINUATIONS:
                with self.subTest(earlier=lang, prompt=prompt):
                    self.assertEqual(language.wanted(prompt, str(self.transcript), AUTO)[0], lang)


if __name__ == "__main__":
    unittest.main()
