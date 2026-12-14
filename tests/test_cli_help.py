# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# `dev --help`, the overview of every command: it left out dev bug, dev visual and dev mcp, the session coordination
# verbs and dev progress note, and named ci's init verb as a command. It names each command the parser has, except
# the ones whose help is hidden (dev hook, dev __complete, which completion leaves out too) and `help`, which is this
# overview, so a new command cannot ship without its line.
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_cli_help
import argparse
import contextlib
import io
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _sandbox  # noqa: E402,F401  (the environment of a devkit child: the suite's stand-ins first on PATH)
from devkit import cli  # noqa: E402


def named() -> set:
    # the first word of each command a row of the overview names (`find <pattern> · grep <regex>` names two)
    return {part.split()[0] for _, rows in cli.COMMANDS for usage, _ in rows for part in usage.split(" · ")}


class HelpOverviewTests(unittest.TestCase):
    def test_the_overview_names_every_command_of_the_parser_and_no_other(self):
        sub = next(a for a in cli.build_parser()._actions if isinstance(a, argparse._SubParsersAction))
        visible = {c.dest for c in sub._choices_actions if c.help != argparse.SUPPRESS} - {"help"}
        self.assertEqual(sorted(visible - named()), [], "commands the overview leaves out")
        self.assertEqual(sorted(named() - visible), [], "words the overview names that are no command")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["--help"]), 0)
        for _, rows in cli.COMMANDS:
            for usage, _ in rows:
                self.assertIn(f"dev {usage}", out.getvalue())

    def test_the_overview_names_the_session_coordination_verbs_and_progress_note(self):
        rows = {usage.split()[0]: usage for _, group in cli.COMMANDS for usage, _ in group}
        for verb in ("ls", "tell", "ask", "answer", "claim", "escalate"):
            self.assertRegex(rows["session"], rf"[ |]{verb}\b", verb)
        self.assertRegex(rows["progress"], r"[\[|]note\b")


if __name__ == "__main__":
    unittest.main()
