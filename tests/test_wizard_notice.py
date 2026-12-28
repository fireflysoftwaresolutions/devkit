# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""`dev setup`'s notice when it asks nothing: an agent started it, there is no terminal to answer from, or the person
passed --yes. The notice says so, gives the reason and the way out; when an agent is detected but a terminal is
attached, a 10-second countdown lets a person press Enter to answer the questions after all, or Ctrl+C to stop with
nothing changed (exit code 2). Commands are stubbed, configs go to temporary folders, and the pseudo-terminal runs use
a temporary HOME."""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402

_hermetic.activate()

from devkit import tui, wizard  # noqa: E402
from tests import test_wizard as tw  # noqa: E402

ENTER, CTRL_C = b"\r", b"\x03"


def flat(text: str) -> str:
    """The text with its wrapping undone: one space between words."""
    return " ".join(text.split())


def setUpModule():
    tui.set_color(False)


def tearDownModule():
    tui.set_color()


class NoticeTests(unittest.TestCase):
    """What the line front end says when it takes the defaults, for each reason."""

    def test_an_agent_run_says_why_nothing_is_asked_and_how_to_choose(self):
        rc, _, out, _ = tw.line_mode(yes=False, person=False)  # a terminal on stdin, but no person: an agent
        self.assertEqual(rc, 0)
        self.assertIn("! No questions this time: devkit takes the recommended answer to each.", flat(out))
        self.assertRegex(flat(out), r"Why: devkit was started by an agent( \([\w ]+\))?, not by you\.")
        self.assertIn("To choose yourself, run this in your own terminal:", flat(out))
        self.assertIn("      dev setup", out.splitlines())  # the command on its own line, whole
        self.assertNotIn("Going on in", out)  # no terminal on stdout to count down on
        self.assertNotIn("Press Enter to keep the value", out)  # nothing is asked, so no help for answering

    def test_yes_in_a_terminal_says_it_was_the_persons_choice(self):
        with mock.patch.object(tw._Stdin, "isatty", lambda self: True):
            rc, _, out, _ = tw.line_mode(yes=True)
        self.assertEqual(rc, 0)
        self.assertIn("! No questions: you passed --yes, so devkit takes the recommended answer to each, and keeps "
                      "the settings you saved before.", flat(out))
        self.assertNotIn("Why:", out)

    def test_without_a_terminal_it_says_there_is_none_and_where_to_choose(self):
        for yes in (False, True):  # with --yes too: install.sh adds it when it has no terminal
            with self.subTest(yes=yes), mock.patch.object(tw._Stdin, "isatty", lambda self: False):
                rc, _, out, _ = tw.line_mode(yes=yes)
                self.assertEqual(rc, 0)
                self.assertIn("! No questions: there is no terminal to answer from, so devkit takes the recommended "
                              "answer to each.", flat(out))
                self.assertIn("To choose yourself, run this in a terminal:", flat(out))
                self.assertIn("      dev setup", out.splitlines())

    def test_a_person_who_answers_gets_no_notice(self):
        rc, _, out, _ = tw.line_mode(yes=False, typed=lambda prompt: "")
        self.assertEqual(rc, 0)
        self.assertNotIn("No questions", out)

    def test_the_notice_names_the_agent_when_it_is_known(self):
        lines = wizard.unattended_notice("agent", "Codex", cols=80)
        self.assertIn("    Why: devkit was started by an agent (Codex), not by you.", lines)
        self.assertIn("    Why: devkit was started by an agent, not by you.", wizard.unattended_notice("agent", "",
                                                                                                         cols=80))

    def test_with_a_countdown_the_notice_says_enter_answers_here_and_ctrl_c_stops(self):
        text = flat("\n".join(wizard.unattended_notice("agent", "Claude Code", countdown=True, cols=80)))
        self.assertIn("Press Enter to answer the questions here, or Ctrl+C to stop.", text)
        self.assertIn("To choose later, run this in your own terminal: dev setup", text)

    def test_no_line_of_the_notice_runs_past_column_79(self):
        for reason in ("agent", "terminal", "yes"):
            for countdown in (False, True):
                with self.subTest(reason=reason, countdown=countdown):
                    lines = wizard.unattended_notice(reason, "Claude Code", countdown=countdown, cols=80)
                    self.assertEqual([x for x in lines if len(tui.strip(x)) > 79], [])


class AgentNameTests(unittest.TestCase):
    """The agent the notice names: from its environment, else from the programs that started devkit."""

    def test_from_the_environment(self):
        self.assertEqual(wizard.agent_name({"CLAUDECODE": "1"}, []), "Claude Code")
        self.assertEqual(wizard.agent_name({"CODEX_THREAD_ID": "t-1"}, []), "Codex")

    def test_from_the_parent_programs(self):
        for chain, name in ((["-zsh", "/opt/homebrew/bin/codex exec --json", "login -pf ada"], "Codex"),
                            (["node /usr/local/lib/node_modules/@openai/codex/bin/codex.js"], "Codex"),
                            (["/Users/ada/.local/share/claude/versions/2.1.0 --resume"], "Claude Code"),
                            (["/bin/zsh -l", "/Applications/Ghostty.app/Contents/MacOS/ghostty"], "")):
            with self.subTest(chain=chain):
                self.assertEqual(wizard.agent_name({}, chain), name)


class CountdownTests(unittest.TestCase):
    """The notice's last line, counting down in place once a second."""

    def test_it_counts_down_each_second_and_then_goes_on(self):
        term = tw.FakeTerm(b"")
        self.assertEqual(wizard._countdown(term, 3), "go")
        shown = term.out.getvalue().split("\r\x1b[K")
        self.assertEqual([tui.strip(x).strip() for x in shown if x.strip()],
                         ["Going on in 3 seconds.", "Going on in 2 seconds.", "Going on in 1 second.", "Going on."])

    def test_enter_answers_the_questions_and_ctrl_c_stops(self):
        for keys, outcome in ((ENTER, "ask"), (b"x" + ENTER, "ask"), (CTRL_C, "stop")):
            with self.subTest(keys=keys):
                self.assertEqual(wizard._countdown(tw.FakeTerm(keys), 10), outcome)

    def test_each_second_waits_for_a_key_until_it_is_over(self):
        waits = []

        class Reader:
            def ready(self, timeout=0):
                waits.append(round(timeout, 1))
                return False
        term = tw.FakeTerm(b"")
        term.reader = Reader()
        clock = iter(x * 0.5 for x in range(100))
        self.assertEqual(wizard._countdown(term, 2, clock=lambda: next(clock)), "go")
        self.assertEqual(waits, [1.0, 1.0])  # each second waits for a key, once, for the whole second


class _AgentPty(tw.Pty):
    """The wizard in a pseudo-terminal, started by an agent (core.set_by_developer says no)."""

    def __init__(self, home):
        driver = tw.DRIVER.replace("core.set_by_developer = lambda *a, **k: True",
                                   "core.set_by_developer = lambda *a, **k: False")
        assert driver != tw.DRIVER
        with mock.patch.object(tw, "DRIVER", driver):
            super().__init__(home)


@unittest.skipUnless(sys.platform == "darwin" or sys.platform.startswith("linux"), "needs a POSIX pseudo-terminal")
class CountdownTerminalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)

    def test_enter_during_the_countdown_opens_the_questions(self):
        t = _AgentPty(self.home)
        t.expect("Press Enter to answer the questions here")
        t.expect("Going on in 10 seconds.")
        t.send(ENTER)
        t.expect("How do you want to set up devkit?")
        t.send(CTRL_C)
        t.expect("Quit the setup?")
        t.send(CTRL_C)
        self.assertEqual(t.wait(), 1)
        self.assertIsNone(t.config())
        self.assertEqual(t.calls(), [])

    def test_ctrl_c_during_the_countdown_stops_with_nothing_changed(self):
        t = _AgentPty(self.home)
        t.expect("Going on in 10 seconds.")
        started = time.monotonic()
        t.send(CTRL_C)
        self.assertEqual(t.wait(), 2)
        self.assertLess(time.monotonic() - started, 8)  # it stopped then, not when the countdown ran out
        self.assertIn("Nothing changed. Run dev setup in your own terminal to choose.", t.text())
        self.assertIsNone(t.config())
        self.assertEqual(t.calls(), [])
        self.assertFalse((self.home / ".local" / "state" / "devkit" / "setup-run.json").exists())


if __name__ == "__main__":
    unittest.main()
