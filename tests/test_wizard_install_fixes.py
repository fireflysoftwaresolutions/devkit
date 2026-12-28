# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""The setup wizard (`dev setup`) where it used to go wrong: it asked every question and installed everything before
`dev install` refused the checkout; it said "Nothing has changed" after the installer had moved the checkout to a
newer release; and it said "devkit is ready" though parts of `dev install` had failed. The fake Mac of
tests/test_setup_flow.py: every command the wizard runs is scripted, nothing real runs.
Run: python3 -m unittest tests.test_wizard_install_fixes"""
import contextlib
import io
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402

_hermetic.activate()
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from devkit import core, setup, tui, ui, wizard  # noqa: E402
import test_setup_flow as flow  # noqa: E402  (the fake Mac and the interactive front end's runner)

ENTER, DOWN, CTRL_C = flow.ENTER, flow.DOWN, b"\x03"
REFUSAL = ("~/Development/fireflysoftwaresolutions/devkit has uncommitted changes to 1 tracked file(s) (VERSION), so "
           "its HEAD is not what is on disk. Commit them (then `bin/dev ci --run`) or discard them, and run `dev "
           "install` again.")


def setUpModule():
    tui.set_color(False)


def tearDownModule():
    tui.set_color()


class RefusingMac(flow.Mac):
    """A Mac whose checkout `dev install --check-pin` refuses (the survey's "pin": the refusal)."""

    def survey(self):
        return dict(super().survey(), pin=REFUSAL)


class PinCheckTests(unittest.TestCase):
    """The wizard runs the check `dev install` makes before it pins the checkout, when it starts: a checkout it would
    refuse stops the setup before the questions, with the reason and its fix, and nothing changes."""

    def test_the_check_is_dev_install_check_pin_and_its_refusal_line(self):
        ran = []

        def exec_(rc, said):
            def run(argv, on_line=None, log=None, env=None, timeout=None):
                ran.append([str(a) for a in argv])
                for line in said:
                    on_line(line)
                return wizard._Exit(rc)
            return run
        with mock.patch.object(wizard, "_exec", exec_(1, ["▸ dev install --check-pin", f"  ✗ {REFUSAL}"])):
            self.assertEqual(wizard.pin_refusal(), REFUSAL)
        self.assertEqual(ran[0][-2:], ["install", "--check-pin"])
        with mock.patch.object(wizard, "_exec", exec_(0, ["  ✓ dev install accepts it: release v26.12.1"])):
            self.assertEqual(wizard.pin_refusal(), "")
        with mock.patch.object(wizard, "_exec", exec_(2, ["dev: error: unrecognized arguments: --check-pin"])):
            self.assertEqual(wizard.pin_refusal(), "")  # a devkit without the check: dev install says it later

    def test_a_refused_checkout_stops_the_wizard_before_its_questions(self):
        mac = RefusingMac()
        r = flow.run_wizard(mac, flow.RECOMMENDED, cols=400)
        self.assertEqual(r.rc, 1, r.text)
        self.assertEqual(mac.titles(), [])
        self.assertEqual([e for e in mac.events if e[0] == "exec"], [])
        self.assertIsNone(r.cfg)
        self.assertIn("✗ dev install would refuse this checkout, so the setup did not start.", r.text)
        self.assertIn(REFUSAL, r.text)
        self.assertIn("Nothing has changed on this Mac.", r.text)

    def test_a_refused_checkout_stops_the_line_prompts_before_their_questions(self):
        mac = RefusingMac()
        with tempfile.TemporaryDirectory() as tmp, mac.patched(Path(tmp)), \
                mock.patch.object(wizard, "detect", mac.survey), \
                mock.patch.object(core, "gh_user", lambda: {"login": "ana-dev", "name": "Ana Dev", "id": 1}), \
                mock.patch("builtins.input", side_effect=AssertionError("a question was asked")), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            rc = wizard._run_lines(assume_yes=True, skip_packages=True)
        text = ui.ANSI_RE.sub("", out.getvalue())
        self.assertEqual(rc, 1, text)
        self.assertIn("dev install would refuse this checkout", text)
        self.assertIn(REFUSAL, text)
        self.assertNotIn("Workspace", text)
        self.assertEqual([e for e in mac.events if e[0] == "exec"], [])


class MovedCheckoutTests(unittest.TestCase):
    """install.sh moved the checkout from 26.12.0 to the newest release (DEVKIT_MOVED_FROM) and the hooks still run
    26.12.0: a setup that quits or fails says so and names the command that finishes the update, never that nothing
    changed."""

    def moved(self, due=True):
        stack = contextlib.ExitStack()
        stack.enter_context(mock.patch.dict(os.environ, {"DEVKIT_MOVED_FROM": "26.12.0"}))
        stack.enter_context(mock.patch.object(setup, "install_due", lambda home: (
            "devkit 26.12.0 is installed, not the checkout's version" if due else "")))
        stack.enter_context(mock.patch.object(core, "install_record", lambda: {"version": "26.12.0"}))
        return stack

    def finish(self) -> str:
        return f"{core.tilde(core.source_home() / 'bin' / 'dev')} install"

    def test_quitting_at_the_review_says_the_agents_still_run_the_older_release(self):
        with self.moved():
            r = flow.run_wizard(flow.Mac(), ENTER + ENTER + DOWN + DOWN + ENTER, cols=300)  # Quit without changes
        self.assertEqual(r.rc, 1, r.text)
        self.assertIn("your agents still run devkit 26.12.0", r.text)
        self.assertIn(f"To finish the update, run {self.finish()}", r.text)
        self.assertNotIn("Nothing changed", r.text)

    def test_the_quit_question_says_it_too(self):
        with self.moved():
            mac = flow.Mac()
            flow.run_wizard(mac, ENTER + CTRL_C, cols=300)
        help_text = mac.prompt("Quit the setup?")[3].help
        self.assertNotIn("Nothing has changed on this Mac", help_text)
        self.assertIn("your agents still run devkit 26.12.0", help_text)

    def test_a_failed_setup_names_the_command_that_finishes_the_update(self):
        mac = flow.Mac()
        mac.outcome["install"] = wizard._Exit(1, ["fatal: not a tree object"])
        with self.moved():
            r = flow.run_wizard(mac, flow.RECOMMENDED + DOWN + ENTER, cols=300)  # Finish
        summary = r.text[r.text.rindex("devkit is not ready yet"):]
        self.assertIn("your agents still run devkit 26.12.0", summary)
        self.assertIn(self.finish(), summary)
        with self.moved(due=False):  # the update finished: nothing to say
            r = flow.run_wizard(flow.Mac(), ENTER + ENTER + DOWN + DOWN + ENTER, cols=300)
        self.assertIn("Nothing changed", r.text)
        self.assertNotIn("still run", r.text)


def install_said(*parts):
    """`dev install` that prints each (part, ✗ message) under its part's header, then ends with problems (3)."""
    def install(on_line):
        for part, msg in parts:
            on_line(f"▸ {part}")
            on_line(f"  {ui.FAIL} {msg}")
        return wizard._Exit(setup.INSTALL_PROBLEMS)
    return install


class InstallProblemsTests(unittest.TestCase):
    """dev install went on past parts that failed (its ✗ lines): the summary shows them, and never says devkit is
    ready when a part devkit needs (anything but the optional tools, Docker, docs, launchd and Claude Desktop) failed."""

    def test_a_required_part_that_failed_means_devkit_is_not_ready(self):
        mac = flow.Mac()
        mac.outcome["install"] = install_said(("Handoff repository (acme/handoff → ~/Development/.handoff)",
                                               "gh repo create acme/handoff failed: HTTP 422"),
                                              ("Docker on Colima", "colima is not installed"))
        r = flow.run_wizard(mac, flow.RECOMMENDED + DOWN + ENTER, cols=300)  # Finish
        summary = r.text[r.text.rindex("devkit is "):]
        self.assertTrue(summary.startswith("devkit is not ready yet. 1 step failed."), summary[:120])
        self.assertNotIn("devkit is ready", r.text)
        self.assertEqual((r.rc, r.state("configure")), (1, "failed"))
        self.assertIn("Handoff repository, Docker on Colima did not finish", r.step("configure")["reason"])

    def test_claude_desktops_outcome_shows_when_a_required_part_failed(self):
        def install(on_line):  # the extension was opened for install; the handoff repository part failed after it
            for line in (f"▸ {setup.DESKTOP_STEP}", f"  {ui.OK} opened ~/.local/share/devkit/desktop/devkit.mcpb in "
                                                     "Claude Desktop: click Install",
                         "▸ Handoff repository (acme/handoff → ~/Development/.handoff)",
                         f"  {ui.FAIL} gh repo create acme/handoff failed: HTTP 422"):
                on_line(line)
            return wizard._Exit(setup.INSTALL_PROBLEMS)
        mac = flow.Mac()
        mac.outcome["install"] = install
        r = flow.run_wizard(mac, flow.RECOMMENDED + DOWN + ENTER, cols=300)  # Finish
        summary = r.text[r.text.rindex("devkit is not ready yet"):]
        self.assertRegex(summary, r"✓ Claude Desktop extension +opened ~/\.local/share/devkit/desktop/devkit\.mcpb in "
                                  r"Claude Desktop: click Install")

    def test_optional_parts_that_failed_show_a_warning_that_names_them(self):
        mac = flow.Mac()
        mac.outcome["install"] = install_said(*[(t, "did not finish") for t in setup.OPTIONAL_PARTS])
        r = flow.run_wizard(mac, flow.RECOMMENDED, cols=300)
        summary = r.text[r.text.rindex("devkit is ready"):]
        names = [setup.part_name(t) for t in setup.OPTIONAL_PARTS]
        self.assertRegex(summary, r"! Set up devkit +" + re.escape(", ".join(names[:4]) + " did not finish +1 more: "
                                                                     "dev doctor"))
        self.assertNotIn("✓ Set up devkit", summary)
        self.assertEqual((r.rc, r.state("configure")), (0, "done"))


if __name__ == "__main__":
    unittest.main()
