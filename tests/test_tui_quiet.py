# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""The setup wizard's help text on a light terminal: help, hints and descriptions take the quiet color (stone deep
#62645B, 6.0:1 on white; 241 with 256 colors), never faint, which Terminal.app's white profile draws at 3.95:1. When
the theme is unknown, help keeps the terminal's own text color. Only rules stay faint. The tests force colors and
the theme; they never read the terminal. Run: python3 -m unittest tests.test_tui_quiet"""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402,F401

from devkit import tui  # noqa: E402

FAINT = "\x1b[2m"


def drawn(truecolor=True, term="xterm-256color", **env) -> str:
    """A question with help, a focused option with its description, the key hints and the step bar."""
    base = {k: v for k, v in os.environ.items() if k not in ("DEVKIT_THEME", "COLORFGBG", "TERM")}
    with mock.patch.dict(os.environ, dict(base, TERM=term, **env), clear=True):
        tui.set_color(True, truecolor)
        try:
            select = tui.Select("Stacks", [tui.Option("python", "Python", desc="uv and pyright")],
                                help="devkit installs the tools for each.")
            return "\n".join(select.lines(80) + tui.step_header(2, 3, "Stacks", 80))
        finally:
            tui.set_color()


class QuietHelpTests(unittest.TestCase):
    def test_on_a_light_theme_help_and_hints_are_stone_deep_never_faint_and_rules_stay_faint(self):
        for truecolor, code in ((True, "\x1b[38;2;98;100;91m"), (False, "\x1b[38;5;241m")):
            with self.subTest(truecolor=truecolor):
                text = drawn(truecolor, COLORFGBG="0;15")
                for words in ("devkit installs the tools for each.", "uv and pyright", "↑↓ move"):
                    self.assertIn(code + words, text)
                    self.assertNotIn(FAINT + words, text)
                self.assertIn(FAINT + "─", text)  # the step bar's track is a rule: faint, not quiet

    def test_on_an_unknown_theme_help_keeps_the_terminals_text_color(self):
        text = drawn(True)
        self.assertNotIn(FAINT + "devkit installs the tools for each.", text)
        self.assertIn("  devkit installs the tools for each.", tui.strip(text))
        self.assertNotIn("38;2;98;100;91m" + "devkit installs", text)


class QuietFootTests(unittest.TestCase):
    def test_a_quiet_line_under_a_question_wraps_by_its_visible_width(self):
        """A footer line drawn in a truecolor quiet color is as wide as its words: its escape codes never push it onto
        a second line (the welcome's time line, 77 characters, fits an 80-column window)."""
        from devkit import wizard
        text = "About 3 minutes of questions, then 10 to 20 minutes of installing on its own."
        with mock.patch.dict(os.environ, {"COLORFGBG": "0;15", "TERM": "xterm-256color"}):
            tui.set_color(True, True)
            try:
                lines = wizard._wrapped("  " + tui.dim(text), 79)
            finally:
                tui.set_color()
        self.assertEqual([tui.strip(x) for x in lines], ["  " + text])
        self.assertIn("\x1b[38;2;98;100;91m", lines[0])  # still quiet


if __name__ == "__main__":
    unittest.main()
