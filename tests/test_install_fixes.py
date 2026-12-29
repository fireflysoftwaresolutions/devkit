# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""install.sh where it used to go wrong: a GitHub sign-in another host's token kept failing, a checkout `dev install`
refuses only after the whole setup, a Python Homebrew did not link, a disk too full for the log, an update the
wizard did not finish, and the polish around them. Each runs install.sh as tests/test_install.py does: through a
pipe or in a terminal of its own, with stub brew, gh, uname and sysctl, a temporary HOME and a local repository.
Run: python3 -m unittest tests.test_install_fixes -t ."""
import json
import os
import resource
import shlex
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402

_hermetic.activate()
import test_install as inst  # noqa: E402  (the stub Mac install.sh runs on, and its terminal helpers)

DEVKIT = "~/Development/fireflysoftwaresolutions/devkit"


class _Mac(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.m = inst.Machine(Path(tmp.name))
        self.m.signed_in.touch()

    def terminal(self, *args, keys=(), **env):
        """install.sh through a pipe in a terminal of its own (tests/test_install.py's TerminalTests)."""
        return inst.TerminalTests.terminal(self, *args, keys=keys, **env)

    def stub(self, name: str, body: str):
        (self.m.stubs / name).write_text(body)
        (self.m.stubs / name).chmod(0o755)

    def gh_calls(self, words: str) -> list:
        return [c for c in self.m.calls() if c.startswith("gh " + words)]


class GitHubHostTests(_Mac):
    """`gh auth status` with no host fails when any account on any host has a problem (an expired GitHub Enterprise
    token, an older second account): the installer asks about github.com's active account only."""

    def test_another_hosts_expired_token_does_not_stop_an_install_without_a_terminal(self):
        rc, out = self.m.pipe("--skip-packages", STUB_GH_OTHER_HOST="expired")
        self.assertEqual(rc, 0, out)
        self.assertIn("✓ Signed in to GitHub as ada", out)
        self.assertNotIn("no terminal to sign in from", out)
        self.assertEqual(len(self.m.setups()), 1)

    def test_a_github_cli_without_active_still_asks_about_github_com_only(self):
        rc, out = self.m.pipe("--skip-packages", STUB_GH_OTHER_HOST="expired", STUB_GH_OLD="1")
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(self.m.setups()), 1)

    @unittest.skipUnless(sys.platform == "darwin" or sys.platform.startswith("linux"), "needs a pseudo-terminal")
    def test_a_finished_browser_sign_in_is_not_asked_again_for_another_hosts_token(self):
        self.m.signed_in.unlink()
        rc, out = self.terminal(keys=[(inst.WELCOME, b"\r"), (inst.RETRY, b"q\r")], STUB_GH_OTHER_HOST="expired")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("You are not signed in to GitHub", out)
        self.assertEqual(len(self.gh_calls("auth login -h")), 1)
        self.assertEqual(len(self.m.setups()), 1)


class PinCheckTests(_Mac):
    """A checkout `dev install` would refuse (local changes, a commit that is neither a release nor tested, a
    DEVKIT_REF branch) stops before the GitHub sign-in and the wizard, with the reason and its fix, instead of
    failing at the end of the whole setup."""

    REFUSAL = (f"  ✗ {DEVKIT} has uncommitted changes to 1 tracked file(s) (VERSION), so its HEAD is not what is on "
               "disk. Commit them (then `bin/dev ci --run`) or discard them, and run `dev install` again.")

    def test_a_checkout_dev_install_would_refuse_stops_before_the_sign_in_and_the_wizard(self):
        rc, out = self.m.pipe(STUB_PIN_RC="1", STUB_PIN_SAYS=self.REFUSAL)
        self.assertEqual(rc, 1, out)
        self.assertIn("✗ dev install would refuse this checkout, so the setup stops here.", out)
        self.assertIn("Reason: " + self.REFUSAL.split("✗ ", 1)[1], out)
        self.assertIn(f"{DEVKIT}/install.sh", out.split("Reason:")[1])
        self.assertNotIn("4 of 5", out)
        self.assertEqual((self.gh_calls("auth"), self.m.setups()), ([], []))
        # a devkit too old to know the check (its option is unknown: exit 2) goes on to the wizard as before
        rc, out = self.m.pipe(STUB_PIN_RC="2", STUB_PIN_SAYS="dev: error: unrecognized arguments: --check-pin")
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(self.m.setups()), 1)


class PythonLinkTests(_Mac):
    def test_a_python_that_homebrew_did_not_link_stops_with_brew_link(self):
        (self.m.prefix / "bin" / "python3").unlink()  # brew install python exits 0, but python3 is not linked
        rc, out = self.m.pipe("--no-setup")
        self.assertEqual(rc, 1, out)
        self.assertIn("✗ Step 2 of 5 did not finish: Install the developer tools", out)
        self.assertIn("Reason: Python is not linked: Homebrew installed Python", " ".join(out.split()))
        self.assertIn("brew link python", out)
        self.assertNotIn("No such file or directory", out)
        self.assertNotIn("3 of 5", out)
        self.assertFalse(self.m.devkit.exists())


def _full_disk():
    """In the child: no file may grow by a single byte, as on a full disk; the write fails instead of killing it."""
    signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))


class FullDiskTests(_Mac):
    def test_a_disk_too_full_for_the_log_still_shows_each_step_and_its_reason(self):
        # the stand-ins log their calls to /dev/null, which a full disk does not refuse: their own failed writes
        # would put text in the answers install.sh reads from them, which this Mac's uname and brew never do
        p = subprocess.run(["/bin/bash", "-s", "--", "--no-setup"], input=inst.INSTALL.read_bytes(),
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=self.m.env(STUB_LOG=os.devnull),
                           cwd=str(self.m.root), start_new_session=True, preexec_fn=_full_disk, timeout=60)
        out = p.stdout.decode("utf-8", "replace")
        self.assertEqual(p.returncode, 1, out)
        self.assertIn("Step 1 of 5 · Check this Mac", out)
        self.assertIn("! The install log could not be written", out)
        self.assertIn("✗ Step 3 of 5 did not finish: Download devkit", out)  # the clone cannot write its files either
        reason = next(ln for ln in out.splitlines() if ln.strip().startswith("Reason:"))
        self.assertNotIn("gave no reason", reason)  # git's own error line, kept without the log


class MovedCheckoutTests(_Mac):
    """An existing install at an older release: the installer moves the checkout to the newest release, and the
    hooks keep the older pinned copy until `dev install` runs. When the wizard does not get there, the installer's
    last words say so and name the command that finishes the update."""

    def setUp(self):
        super().setUp()
        self.m.devkit.parent.mkdir(parents=True)
        inst.git(self.m.root, "clone", "-q", "--branch", "v26.11.2", str(self.m.remote), str(self.m.devkit))
        self.record(inst.git(self.m.devkit, "rev-parse", "HEAD"), "26.11.2")

    def record(self, commit: str, version: str):
        f = self.m.home / ".local" / "share" / "devkit" / "install.json"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"name": f"{version}-{commit[:7]}", "version": version, "commit": commit,
                                 "path": str(f.parent / "releases" / f"{version}-{commit[:7]}"), "finished": True}))

    def test_a_wizard_that_stopped_after_the_move_names_how_to_finish(self):
        rc, out = self.m.pipe(STUB_SETUP_RC="1")
        self.assertEqual(rc, 1, out)
        self.assertEqual(self.m.release(), "v26.11.10")
        (setup,) = self.m.setups()
        self.assertEqual(setup["moved_from"], "26.11.2")
        last = out.split("Step 5 of 5 · Choose your agents and tools")[1]
        self.assertIn("your agents still run devkit 26.11.2", last)
        self.assertIn(f"To finish the update, run:  {DEVKIT}/bin/dev install", last)

    def test_no_setup_after_the_move_names_how_to_finish_until_the_install_ran(self):
        rc, out = self.m.pipe("--no-setup")
        self.assertEqual(rc, 0, out)
        self.assertIn("your agents still run devkit 26.11.2", out)
        self.assertIn(f"{DEVKIT}/bin/dev install", out)
        inst.git(self.m.devkit, "checkout", "-q", "v26.11.9")
        self.record(inst.git(self.m.devkit, "rev-parse", "HEAD"), "26.11.9")
        rc, out = self.m.pipe("--no-setup")  # moves 26.11.9 → 26.11.10 again; the record names 26.11.9
        self.assertIn("your agents still run devkit 26.11.9", out)
        self.record(inst.git(self.m.devkit, "rev-parse", "HEAD"), "26.11.10")
        rc, out = self.m.pipe("--no-setup")  # nothing moved, nothing left
        self.assertEqual(rc, 0, out)
        self.assertNotIn("still run", out)


class ExistingCheckoutNoteTests(_Mac):
    def setUp(self):
        super().setUp()
        self.m.devkit.parent.mkdir(parents=True)

    def test_a_checkout_at_a_commit_that_is_not_a_release_names_the_release_to_check_out(self):
        inst.git(self.m.root, "clone", "-q", str(self.m.remote), str(self.m.devkit))
        inst.git(self.m.devkit, "checkout", "-q", "--detach", "HEAD")  # 26.12.0-dev: no release tag
        rc, out = self.m.pipe("--no-setup")
        self.assertEqual(rc, 0, out)
        self.assertIn(f"git -C {DEVKIT} checkout v26.11.10", out)

    def test_devkit_ref_on_a_branch_checkout_is_named_as_not_used(self):
        inst.git(self.m.root, "clone", "-q", str(self.m.remote), str(self.m.devkit))
        rc, out = self.m.pipe("--no-setup", DEVKIT_REF="v26.11.9")
        self.assertEqual(rc, 0, out)
        self.assertIn("is on branch main, so DEVKIT_REF=v26.11.9 is not used: left as it is", out)
        self.assertEqual(inst.git(self.m.devkit, "branch", "--show-current"), "main")


class ArgumentTests(_Mac):
    def test_run_it_again_keeps_each_argument_whole(self):
        rc, out = self.m.pipe("--skip-packages", "--profile", "my work", STUB_SETUP_RC="3")
        self.assertEqual(rc, 1, out)
        (setup,) = self.m.setups()
        self.assertEqual(setup["argv"][:4], ["setup", "--skip-packages", "--profile", "my work"])
        again = out.split("Fix: run the installer again; finished steps are not repeated:")[1].splitlines()[1].strip()
        self.assertEqual(shlex.split(again), [f"{DEVKIT}/install.sh", "--skip-packages", "--profile", "my work"])


# Homebrew's installer, as curl downloads it: it says whether it would ask for Enter (NONINTERACTIVE unset), then puts
# back the brew the test hid
CURL_HOMEBREW = """#!/bin/sh
echo "curl $*" >> "$STUB_LOG"
echo 'echo "homebrew installer (noninteractive: ${NONINTERACTIVE:-no})" >> "$STUB_LOG"'
echo 'mv "$STUB_HIDDEN_BREW" "$STUB_BREW_AT"'
"""


@unittest.skipUnless(sys.platform == "darwin" or sys.platform.startswith("linux"), "needs a pseudo-terminal")
class TerminalPolishTests(_Mac):
    def test_a_rosetta_terminal_is_refused_before_the_welcome_waits(self):
        rc, out = self.terminal(keys=[(inst.WELCOME, b"\r")], STUB_ARCH="x86_64", STUB_ROSETTA="1")
        self.assertEqual(rc, 1, out)
        self.assertIn("This terminal runs under Rosetta", out)
        self.assertNotIn(inst.WELCOME, out)
        self.assertEqual([c for c in self.m.calls() if not c.startswith(("uname ", "sysctl "))], [])

    def test_yes_in_a_terminal_leaves_the_setup_to_say_it_asks_nothing(self):
        rc, out = self.terminal("--yes", "--skip-packages")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("The setup opens full screen", out)  # it asks nothing: the setup's own notice says so
        self.assertEqual(out.rstrip().splitlines()[-1], "  Step 5 of 5 · Choose your agents and tools")

    def test_yes_in_a_terminal_installs_homebrew_with_the_password_asked_once_and_no_return_to_press(self):
        at = self.m.brew_paths[0]
        env = self.m.move_brew(at)
        hidden = at.with_name("brew.hidden")
        at.rename(hidden)
        self.stub("curl", CURL_HOMEBREW)
        rc, out = self.terminal("--yes", "--no-setup", STUB_HIDDEN_BREW=str(hidden), STUB_BREW_AT=str(at), **env)
        self.assertEqual(rc, 0, out)
        calls = [c for c in self.m.calls() if c.startswith(("sudo", "homebrew installer"))]
        self.assertEqual(calls.count("sudo -v"), 1, calls)  # the password, asked once (sudo -n -v never asks)
        self.assertLess(calls.index("sudo -v"), calls.index("homebrew installer (noninteractive: 1)"))


if __name__ == "__main__":
    unittest.main()
