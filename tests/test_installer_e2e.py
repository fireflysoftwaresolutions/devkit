# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""The installer end to end, as a person meets it: install.sh through a pipe (`curl … | bash`) or from a clone, the
real setup wizard in a pseudo-terminal that the test types into, and `dev update` from older releases.

Everything runs against this working tree's devkit, committed into a temporary repository with annotated release
tags (tests/_e2e.py), in a temporary HOME, under macOS's sandbox-exec (no Homebrew programs, launchctl, open, osascript
or security from this Mac, no writes to the real home folder, no network), with stand-ins for brew, gh, open, codex
and claude. The parent processes devkit sees are set per test (tests/_e2e_hook.py): a shell in Terminal, Ghostty or
iTerm2, or an agent.
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _e2e  # noqa: E402
from _e2e import NEXT, OLD, VERSION, Mac, Orphan, Parents, git  # noqa: E402

ASKS = "How do you want to set up devkit?"
# nothing is asked: an agent among the parents, or no terminal
NO_QUESTIONS = "No questions"
AGENT_NOTICE = "No questions this time: devkit takes the recommended answer to each."
COUNTDOWN = "Going on in 10 seconds."
_ORIGIN = {}


def setUpModule():
    if not _e2e.sandbox_available():
        return
    _ORIGIN["tmp"] = tempfile.TemporaryDirectory(prefix="devkit-e2e-")
    _ORIGIN["root"] = Path(os.path.realpath(_ORIGIN["tmp"].name))
    _ORIGIN["origin"] = _e2e.build_origin(_ORIGIN["root"])


def tearDownModule():
    # The release origin lives under this root: forget it with the root, so a module set up again (a run that names
    # tests one by one) builds its own instead of cloning a folder that is gone.
    _RELEASES.clear()
    if "tmp" in _ORIGIN:
        _writable(_ORIGIN["root"])
        _ORIGIN["tmp"].cleanup()


def _writable(root: Path):
    for d, _, _ in os.walk(root):  # pinned copies are read-only
        # the test's own temporary folders, so that they can be deleted
        os.chmod(d, 0o755)  # nosemgrep: python.lang.security.audit.insecure-file-permissions.insecure-file-permissions


@unittest.skipUnless(_e2e.sandbox_available(), "needs macOS's sandbox-exec")
class _Case(unittest.TestCase):
    origin_key = "origin"

    def setUp(self):
        self.m = Mac(Path(tempfile.mkdtemp(dir=str(_ORIGIN["root"]), prefix="mac-")), self.origin())
        self.terminals = []

    def origin(self) -> Path:
        return _ORIGIN["origin"]

    def tearDown(self):
        for t in self.terminals:
            t.close()

    def opened(self, t):
        self.terminals.append(t)
        return t

    def quit_wizard(self, t):
        """Ctrl+C in the wizard asks "Quit the setup?"; a second Ctrl+C quits."""
        t.type("ctrl-c")
        t.expect("Quit the setup?", timeout=30)
        t.type("ctrl-c")
        t.wait(60)

    def head(self) -> str:
        return git(self.m.devkit, "rev-parse", "HEAD")


# --------------------------------------------------------------------------- getting devkit

class BootstrapTests(_Case):
    """install.sh gets devkit (--no-setup: the wizard is not part of these)."""

    def test_through_a_pipe_without_a_terminal_it_downloads_the_newest_release(self):
        rc, out = self.m.pipe("--no-setup")
        self.assertEqual(rc, 0, out)
        self.assertIn(f"✓ Downloaded devkit {VERSION} to ~/Development/fireflysoftwaresolutions/devkit", out)
        self.assertEqual(self.m.at(), "v" + VERSION, out)
        self.assertNotIn("Press Enter", out)
        self.assertFalse(self.m.record(), out)  # --no-setup: nothing pinned

    def test_devkit_ref_at_a_tag_checks_out_that_release(self):
        rc, out = self.m.pipe("--no-setup", DEVKIT_REF="v" + OLD)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.m.at(), "v" + OLD, out)

    def test_devkit_ref_at_a_branch_checks_out_that_branch(self):
        rc, out = self.m.pipe("--no-setup", DEVKIT_REF="next")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.m.at(), "next", out)
        self.assertTrue((self.m.devkit / "NEXT.md").exists(), out)

    def test_help_lists_the_options_and_changes_nothing(self):
        rc, out = self.m.pipe("--help")
        self.assertEqual(rc, 0, out)
        for option in ("--yes", "--skip-packages", "--no-setup", "DEVKIT_REF"):
            self.assertIn(option, out)
        self.assertEqual(list(self.m.home.iterdir()), [], out)

    def test_from_a_clone_it_uses_that_clone(self):
        self.m.clone_at("v" + OLD)
        before = self.head()
        p = self.m.run("/bin/bash", self.m.devkit / "install.sh", "--no-setup")
        self.assertEqual(p.returncode, 0, p.stdout)
        self.assertEqual(self.head(), before, p.stdout)  # ./install.sh sets up the clone it is in, as it is
        self.assertNotIn("Downloaded devkit", p.stdout)

    def test_a_checkout_at_an_older_release_moves_to_the_newest(self):
        self.m.clone_at("v" + OLD)
        rc, out = self.m.pipe("--no-setup")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.m.at(), "v" + VERSION, out)

    def test_a_checkout_on_a_branch_is_left_alone(self):
        self.m.clone_at("v" + OLD)
        git(self.m.devkit, "checkout", "-q", "-b", "mine")
        rc, out = self.m.pipe("--no-setup")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.m.at(), "v" + OLD, out)  # still the commit of the older release
        self.assertEqual(git(self.m.devkit, "branch", "--show-current"), "mine", out)

    def test_a_checkout_with_local_changes_keeps_them(self):
        self.m.clone_at("v" + OLD)
        readme = self.m.devkit / "README.md"
        readme.write_text(readme.read_text() + "\nmy note\n")
        rc, out = self.m.pipe("--no-setup")
        self.assertEqual(self.m.at(), "v" + OLD, out)
        self.assertTrue(readme.read_text().endswith("my note\n"), out)

    def test_a_checkout_at_a_commit_that_is_no_release_is_left_alone(self):
        self.m.clone_at("origin/next")
        before = self.head()
        rc, out = self.m.pipe("--no-setup")
        self.assertEqual(self.head(), before, out)

    def test_an_unfinished_clone_is_replaced_by_the_newest_release(self):
        self.m.devkit.parent.mkdir(parents=True)
        # a clone cut short before its files were written: git's folder with the history, no files
        git(self.m.root, "clone", "-q", "--no-checkout", f"file://{self.origin()}", str(self.m.devkit))
        rc, out = self.m.pipe("--no-setup")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.m.at(), "v" + VERSION, out)
        self.assertTrue((self.m.devkit / "bin" / "dev").exists(), out)


# --------------------------------------------------------------------------- the welcome and GitHub

class WelcomeTests(_Case):
    """install.sh in a terminal: the welcome waits for Enter, and nothing changes before it."""

    def test_enter_at_the_welcome_starts(self):
        t = self.opened(self.m.installer_in_terminal("--no-setup"))
        t.expect("Press Enter")
        self.assertFalse(self.m.devkit.exists())
        t.type("enter")
        self.assertEqual(t.wait(180), 0, t.screen)
        self.assertEqual(self.m.at(), "v" + VERSION, t.screen)

    def test_ctrl_c_at_the_welcome_changes_nothing(self):
        t = self.opened(self.m.installer_in_terminal())
        t.expect("Press Enter")
        t.reading()
        t.type("ctrl-c")
        self.assertEqual(t.wait(30), 1, t.screen)
        self.assertIn("Nothing has changed", t.screen)
        self.assertEqual(list(self.m.home.iterdir()), [], t.screen)

    def test_yes_in_a_terminal_starts_without_the_welcome(self):
        t = self.opened(self.m.installer_in_terminal("--yes", "--no-setup"))
        self.assertEqual(t.wait(180), 0, t.screen)
        self.assertNotIn("Press Enter", t.screen)
        self.assertEqual(self.m.at(), "v" + VERSION, t.screen)


class GitHubTests(_Case):
    def test_not_signed_in_without_a_terminal_stops_before_the_wizard(self):
        rc, out = self.m.pipe()
        self.assertEqual(rc, 2, out)
        self.assertIn("no terminal to sign in from", out)
        self.assertNotIn("5 of 5", out)
        self.assertFalse(self.m.record(), out)
        self.assertFalse([c for c in self.m.calls() if c.startswith("gh auth login ")], out)

    def test_not_signed_in_in_a_terminal_signs_in_then_the_wizard_asks(self):
        t = self.opened(self.m.installer_in_terminal())
        t.expect("Press Enter")
        t.type("enter")
        t.expect("Signed in to GitHub as ada", timeout=180)
        t.expect(ASKS, timeout=120)
        self.quit_wizard(t)
        self.assertTrue(self.m.signed_in.exists())
        self.assertFalse(self.m.record(), t.screen)  # quit before Apply: nothing pinned

    def test_a_sign_in_that_fails_can_be_tried_again_then_quit(self):
        t = self.opened(self.m.installer_in_terminal(STUB_GH_LOGIN="fail"))
        t.expect("Press Enter")
        t.type("enter")
        t.expect("You are not signed in to GitHub", timeout=180)
        t.expect("Press Enter to try again")
        t.type("enter")
        t.expect("You are not signed in to GitHub", timeout=60)
        t.expect("type q")
        t.type("q", "enter")
        self.assertEqual(t.wait(30), 2, t.screen)
        self.assertIn("Stopped before the setup.", t.screen)
        self.assertIn("authorization denied", t.screen)  # gh's own reason
        self.assertEqual(len([c for c in self.m.calls() if c.startswith("gh auth login -h")]), 2, self.m.calls())
        self.assertFalse(self.m.record(), t.screen)


# --------------------------------------------------------------------------- the wizard asks a person

class WizardAsksTests(_Case):
    """`dev setup` in a person's terminal asks its questions; with an agent among its parents it takes the defaults.
    Ghostty and iTerm2 start the shell under a root-owned /usr/bin/login whose arguments the kernel keeps from the
    developer: that parent is no agent."""

    def setUp(self):
        super().setUp()
        self.m.signed_in.touch()
        self.m.clone_at("v" + VERSION)

    def setup_screen(self, parents) -> str:
        t = self.opened(self.m.terminal(sys.executable, "-I", "-S", self.m.devkit / "bin" / "dev", "setup",
                                        "--skip-packages", parents=parents))
        got = t.expect(ASKS, NO_QUESTIONS, timeout=120)
        if got == NO_QUESTIONS:  # the whole notice, down to its countdown
            t.expect(COUNTDOWN, timeout=30)
            self.assertNotIn(ASKS, t.screen)
            got = t.screen
        t.stop()
        return got

    def test_in_ghostty_the_wizard_asks(self):
        self.assertEqual(self.setup_screen(Parents.GHOSTTY), ASKS)

    def test_in_iterm2_the_wizard_asks(self):
        self.assertEqual(self.setup_screen(Parents.ITERM2), ASKS)

    def test_in_terminal_the_wizard_asks(self):
        self.assertEqual(self.setup_screen(Parents.TERMINAL), ASKS)

    def test_with_an_agent_in_a_ghostty_tab_nobody_is_asked(self):
        screen = self.setup_screen(Parents.AGENT_IN_GHOSTTY)
        self.assertIn(AGENT_NOTICE, screen)
        self.assertIn("Why: devkit was started by an agent (Claude Code), not by you.", screen)

    def test_a_parent_the_kernel_does_not_confirm_counts_as_an_agent(self):
        screen = self.setup_screen(Parents.UNCONFIRMED)
        self.assertIn(AGENT_NOTICE, screen)
        self.assertIn("Why: devkit was started by an agent", screen)

    def test_the_installer_in_ghostty_reaches_the_wizard_questions(self):
        """`curl … | bash` in Ghostty, end to end: the welcome, the steps, then the wizard's first question."""
        t = self.opened(self.m.installer_in_terminal("--skip-packages", parents=Parents.GHOSTTY))
        t.expect("Press Enter")
        t.type("enter")
        self.assertEqual(t.expect(ASKS, NO_QUESTIONS, timeout=240), ASKS)
        self.quit_wizard(t)
        self.assertFalse(self.m.record(), t.screen)

    def test_the_installer_run_again_after_a_needed_part_failed_offers_to_pick_up(self):
        """Without the skill sources (GitHub out of reach), the Skills part fails: the setup is not ready, and the
        next run offers to continue it rather than starting over."""
        p = self.m.dev("setup", "--yes", "--skip-packages", timeout=900)
        self.assertIn("devkit is not ready yet", p.stdout)
        self.assertIn("Skills", p.stdout)
        t = self.opened(self.m.installer_in_terminal(parents=Parents.TERMINAL))
        t.expect("Press Enter")
        t.type("enter")
        t.expect("Pick up where you left off?", timeout=240)
        t.stop()

    def test_an_unknown_option_goes_to_the_wizard(self):
        rc, out = self.m.pipe("--no-such-option")
        self.assertNotEqual(rc, 0, out)
        self.assertIn("--no-such-option", out.split("5 of 5", 1)[-1], out)  # the wizard's own refusal

    def test_the_installer_run_again_on_a_mac_set_up_offers_keep_and_customize(self):
        self.m.seed_skills()
        p = self.m.dev("setup", "--yes", "--skip-packages", timeout=900)
        self.assertEqual(p.returncode, 0, p.stdout)
        self.assertIn("devkit is ready", p.stdout)
        t = self.opened(self.m.installer_in_terminal(parents=Parents.TERMINAL))
        t.expect("Press Enter")
        t.type("enter")
        t.expect("How do you want to continue?", timeout=240)
        t.expect("Keep current setup")
        t.expect("Customize")
        self.quit_wizard(t)


class AgentCountdownTests(_Case):
    """With an agent among its parents, `dev setup` asks nothing: in a terminal it says so and counts down ten seconds,
    in which a person at the keyboard can still answer (Enter) or stop (Ctrl+C); without a terminal nothing waits."""

    def setUp(self):
        super().setUp()
        self.m.signed_in.touch()
        self.m.clone_at("v" + VERSION)

    def agent_setup(self):
        t = self.opened(self.m.terminal(sys.executable, "-I", "-S", self.m.devkit / "bin" / "dev", "setup",
                                        "--skip-packages", parents=Parents.AGENT_IN_GHOSTTY))
        t.expect(AGENT_NOTICE, timeout=120)
        t.expect(COUNTDOWN, timeout=30)
        return t

    def test_enter_during_the_countdown_opens_the_first_question(self):
        t = self.agent_setup()
        t.type("enter")
        t.expect(ASKS, timeout=60)
        self.quit_wizard(t)
        self.assertFalse(self.m.record(), t.screen)

    def test_ctrl_c_during_the_countdown_stops_with_nothing_changed(self):
        t = self.agent_setup()
        t.type("ctrl-c")
        self.assertEqual(t.wait(60), 2, t.screen)
        self.assertIn("Nothing changed. Run dev setup in your own terminal to choose.", t.screen)
        self.assertNotIn(ASKS, t.screen)
        self.assertNotIn("Going on.", t.screen)
        self.assertFalse(self.m.record(), t.screen)
        self.assertFalse([f for f in self.m.changed() if f.endswith("config.json")], self.m.changed())

    def test_without_a_terminal_the_notice_says_why_and_nothing_waits(self):
        p = self.m.dev("setup", "--skip-packages", parents=Parents.AGENT_IN_GHOSTTY, timeout=900)
        self.assertIn(AGENT_NOTICE, p.stdout)
        self.assertIn("Why: devkit was started by an agent (Claude Code), not by you.", p.stdout)
        self.assertNotIn("Going on in", p.stdout)
        self.assertNotIn("Press Enter to answer the questions here", p.stdout)
        self.assertIn("devkit is not ready yet", p.stdout)  # it went on with the setup (no skill sources here)


# --------------------------------------------------------------------------- the whole setup

class UnattendedSetupTests(_Case):
    def test_yes_through_a_pipe_sets_up_with_every_default(self):
        """`curl … | bash -s -- --yes --skip-packages`: no question, devkit pinned, no package installed."""
        self.m.signed_in.touch()
        rc, out = self.m.pipe("--yes", "--skip-packages", timeout=900)
        self.assertNotIn("devkit bug", out)
        self.assertNotIn(ASKS, out)
        rec = self.m.record()
        self.assertEqual(rec.get("version"), VERSION, out)
        self.assertTrue(Path(rec["path"]).is_dir(), out)
        self.assertFalse([c for c in self.m.calls() if c.startswith("brew install")], out)


class DesktopTests(_Case):
    def test_a_person_running_the_wizard_gets_claude_desktop_opened_on_the_extension(self):
        """The Configure step's `dev install` runs without stdin; Claude Desktop must still open the bundle when a
        person runs the wizard (here through the stand-in `open`)."""
        self.m.signed_in.touch()
        self.m.clone_at("v" + VERSION)
        self.m.seed_skills()
        self.m.app.mkdir(parents=True)
        t = self.opened(self.m.terminal(sys.executable, "-I", "-S", self.m.devkit / "bin" / "dev", "setup",
                                        "--skip-packages", parents=Parents.TERMINAL))
        t.expect(ASKS, timeout=120)
        t.type("enter")  # Recommended setup
        t.expect("Which coding agents", timeout=60)
        t.type("enter")  # the recommended answer: Claude Code, the agent installed here
        t.expect("Stacks you work in", timeout=60)
        t.type("enter")
        t.expect("Apply this plan?", timeout=60)
        t.type("enter")  # Apply
        self.assertEqual(t.expect("devkit is ready", "devkit is not ready yet", timeout=600), "devkit is ready",
                         t.screen[-3000:])
        t.stop()
        opens = [c for c in self.m.calls() if c.startswith("open ")]
        self.assertEqual(len(opens), 1, f"{self.m.calls()}\n{t.screen[-3000:]}")
        self.assertTrue(opens[0].startswith(f"open -a {self.m.app} ") and opens[0].endswith(".mcpb"), opens)
        self.assertIn("opened", t.screen.split("Claude Desktop", 1)[-1])


# --------------------------------------------------------------------------- dev update

class UpdateTests(_Case):
    """`dev update` on a checkout of the fixture (vOLD, vVERSION, branch next)."""

    def test_a_checkout_with_local_changes_is_not_updated(self):
        self.m.clone_at("v" + OLD)
        readme = self.m.devkit / "README.md"
        readme.write_text(readme.read_text() + "\nmy note\n")
        p = self.m.dev("update", "--yes")
        self.assertEqual(p.returncode, 1, p.stdout)
        self.assertIn("has local changes, so nothing was updated", p.stdout)
        self.assertEqual(self.m.at(), "v" + OLD)

    def test_a_checkout_on_a_branch_pulls_it(self):
        self.m.clone_at("v" + VERSION)
        git(self.m.devkit, "checkout", "-q", "-b", "next", "--track", "origin/next")
        git(self.m.devkit, "reset", "-q", "--hard", "HEAD~1")
        p = self.m.dev("update", "--yes", timeout=900)
        self.assertIn("next:", p.stdout)
        self.assertEqual(self.head(), git(self.origin(), "rev-parse", "next"), p.stdout)


_RELEASES = {}


def _release_origin() -> Path:
    if "origin" not in _RELEASES:
        _RELEASES["origin"] = _e2e.build_release_origin(_ORIGIN["root"])
    return _RELEASES["origin"]


@unittest.skipUnless((_e2e.ROOT / ".git").exists(), "needs this checkout's git history: the older releases it installs "
                                                    "first are its tags, which an exported tree does not have")
class UpdateFromOlderReleasesTests(_Case):
    """A Mac set up with a real older release runs plain `dev update` in a terminal, as a person does: the checkout
    moves to the newest release (this working tree, as v<NEXT>), a new pinned copy is made, the hooks name it, and a
    second `dev update` changes nothing. The older releases have no end-to-end hook, so they run in a terminal whose
    only parent is launchd (tests/_e2e.Orphan)."""

    def origin(self) -> Path:
        return _release_origin()

    def update_from(self, tag: str):
        self.m.clone_at(tag)
        p = self.m.dev("install", "--yes", timeout=900)
        old = self.m.record()
        self.assertTrue(old.get("path"), p.stdout)
        dev = self.m.home / ".local" / "bin" / "dev"
        t = self.opened(Orphan(self.m.argv(dev, "update"), self.m.env(), self.m.home))
        t.wait(300)  # a question nobody answers ends the test here
        new = self.m.record()
        self.assertEqual(self.m.at(), "v" + NEXT, t.screen)
        self.assertEqual(new.get("version"), NEXT, t.screen)
        self.assertNotEqual(new["path"], old["path"], t.screen)
        self.assertTrue(Path(new["path"]).is_dir(), t.screen)
        hooks = (self.m.home / ".claude" / "settings.json").read_text()
        self.assertIn(new["path"], hooks, t.screen)
        self.assertNotIn(old["path"], hooks, t.screen)
        again = self.opened(Orphan(self.m.argv(dev, "update"), self.m.env(), self.m.home))
        self.assertEqual(again.wait(300), 0, again.screen)
        self.assertIn("already at the newest release", again.screen)
        self.assertEqual(self.m.record(), new, again.screen)

    def test_from_26_11_27(self):
        self.update_from("v26.11.27")

    def test_from_26_11_28(self):
        self.update_from("v26.11.28")

    def test_from_26_12_0(self):
        self.update_from("v26.12.0")


if __name__ == "__main__":
    unittest.main()
