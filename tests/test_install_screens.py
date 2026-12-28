# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""What install.sh shows, as a person reads it: the wordmark or its plain words, the welcome's plan with the same step
names as the step headers, the GitHub sign-in's numbered steps, and the failure, stop and last words with their fix
on a line of its own; the colors that read on a light terminal; and the admin sign-in that --yes caches for Homebrew,
cleared again when the installer cached it. Each run uses tests/test_install.py's temporary Mac (stand-ins for brew,
gh, git's remote and sudo), never this Mac's own."""
import fcntl
import os
import pty
import re
import select
import struct
import subprocess
import sys
import tempfile
import termios
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from tests import test_install as ti  # noqa: E402

TAGLINE = "Every repo in its place. Every agent on the same page."
WORDMARK = ["    ██                  ██      ▀▀   ▄▄", "▄█▀▀██  ▄█▀▀█▄  ██  ██  ██ ▄█▀  ██  ▀██▀▀",
            "██  ██  ██▀▀▀▀  ▀█  █▀  ██▀█▄   ██   ██", "▀█▄▄██  ▀█▄▄▄▄   ▀██▀   ██  ██  ██   ▀█▄▄"]
STEPS = ["  Step 1 of 5 · Check this Mac", "  Step 2 of 5 · Install the developer tools", "  Step 3 of 5 · Download devkit",
         "  Step 4 of 5 · Sign in to GitHub", "  Step 5 of 5 · Choose your agents and tools"]
WELCOME = "Press Enter to start, or Ctrl+C to stop."
HERE = "~/Development/fireflysoftwaresolutions/devkit/install.sh"


def flat(text: str) -> str:
    return " ".join(text.split())


class _Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.m = ti.Machine(Path(self.tmp.name))
        self.m.signed_in.touch()

    def terminal(self, *args, keys=(), cols=80, **env):
        """install.sh through a pipe in a pseudo-terminal `cols` wide -> (exit code, the raw output with its escapes).
        `keys`: [(text, bytes)], each typed once the screen shows its text."""
        master, slave = pty.openpty()
        fcntl.ioctl(master, termios.TIOCSWINSZ, struct.pack("HHHH", 24, cols, 0, 0))
        proc = subprocess.Popen(["/bin/bash", "-s", "--", *args], stdin=subprocess.PIPE, stdout=slave, stderr=slave,
                                env=self.m.env(**env), cwd=str(self.m.root), start_new_session=True,
                                preexec_fn=ti._take_terminal)
        os.close(slave)
        self.addCleanup(lambda: proc.poll() is None and ti.stop_session(proc))
        proc.stdin.write(ti.INSTALL.read_bytes())
        proc.stdin.close()
        keys, out, seen, deadline = list(keys), b"", 0, time.monotonic() + 60
        while time.monotonic() < deadline:
            ready = select.select([master], [], [], 0.2)[0]
            try:
                chunk = os.read(master, 65536) if ready else b""
            except OSError:
                break
            out += chunk
            screen = ti.ESCAPES.sub("", out.decode("utf-8", "replace"))
            if keys and keys[0][0] in screen[seen:]:
                text, typed = keys.pop(0)
                seen = screen.index(text, seen) + len(text)
                os.write(master, typed)
            if not chunk and proc.poll() is not None:
                break
        os.close(master)
        return proc.wait(10), out.decode("utf-8", "replace").replace("\r\n", "\n")

    @staticmethod
    def screen(raw: str) -> str:
        return ti.ESCAPES.sub("", raw)

    def no_homebrew(self, installer_fails=False):
        """No Homebrew yet: the installer downloads Homebrew's, a stand-in that puts brew in place (or fails)."""
        at = self.m.brew_paths[0]
        env = self.m.move_brew(at)
        hidden = at.with_name("brew.hidden")
        at.rename(hidden)
        curl = ti.CURL_HOMEBREW if not installer_fails else (
            '#!/bin/sh\necho "curl $*" >> "$STUB_LOG"\n'
            'echo \'echo "homebrew installer" >> "$STUB_LOG"; echo "Error: Homebrew needs Xcode" >&2; exit 1\'\n')
        (self.m.stubs / "curl").write_text(curl)
        (self.m.stubs / "curl").chmod(0o755)
        return dict(env, STUB_HIDDEN_BREW=str(hidden), STUB_BREW_AT=str(at))


class PlainScreenTests(_Case):
    """Through a pipe with no terminal (CI, a log): words only, one line per event."""

    def test_the_banner_is_plain_words_with_no_block_art(self):
        rc, out = self.m.pipe("--no-setup")
        self.assertEqual(rc, 0, out)
        self.assertEqual(out.splitlines()[:2], ["devkit installer", TAGLINE])
        self.assertFalse(re.search("[▀▄█]", out))

    def test_each_step_header_has_its_number_and_the_name_the_welcome_lists(self):
        rc, out = self.m.pipe("--skip-packages")
        self.assertEqual(rc, 0, out)
        self.assertEqual([ln for ln in out.splitlines() if " of 5 " in ln and "Step" in ln], STEPS)

    def test_without_a_terminal_the_installer_adds_no_line_of_its_own_before_the_setup(self):
        rc, out = self.m.pipe("--skip-packages")
        self.assertEqual(rc, 0, out)
        self.assertEqual(out.rstrip().splitlines()[-1], STEPS[4])  # the wizard's own notice says why it asks nothing

    def test_a_failed_step_names_its_step_the_reason_and_the_fix(self):
        rc, out = self.m.pipe("--yes", DEVKIT_REPO=f"file://{self.m.root}/missing")
        self.assertEqual(rc, 1, out)
        lines = out.splitlines()
        self.assertIn("  ✗ Step 3 of 5 did not finish: Download devkit", lines)
        self.assertRegex(flat(out), r"Reason: devkit did not download: fatal: '.*missing' does not appear to be a git "
                                    r"repository")
        self.assertIn("Fix: run the same command you started with again; finished steps are not repeated.", flat(out))
        self.assertIn("    Full output: ~/.local/state/devkit/logs/install.log", lines)
        self.assertIn("    If it fails the same way, send that file to your devkit contact.", lines)

    def test_a_long_reason_wraps_at_the_text_width_and_stops_at_3_lines(self):
        (self.m.prefix / "bin" / "python3").unlink()
        brew = self.m.stubs / "brew"
        brew.write_text(brew.read_text().replace(
            'echo "brew $*" >> "$STUB_LOG"',
            'echo "brew $*" >> "$STUB_LOG"\nif [ "$1" = install ]; then echo "Error: ' + "word " * 80 + '" >&2; '
            'exit 1; fi'))
        rc, out = self.m.pipe("--no-setup")
        self.assertEqual(rc, 1, out)
        lines = out.splitlines()
        at = next(i for i, ln in enumerate(lines) if ln.startswith("    Reason: "))
        reason = lines[at:next(i for i in range(at, len(lines)) if lines[i].startswith("    Fix: "))]
        self.assertEqual(len(reason), 3, reason)
        self.assertEqual([ln for ln in reason if len(ln) > 79 or not ln.startswith("    ")], [])

    def test_no_github_and_no_terminal_gives_the_two_commands_on_their_own_lines(self):
        self.m.signed_in.unlink()
        rc, out = self.m.pipe()
        self.assertEqual(rc, 2, out)
        lines = out.splitlines()
        self.assertIn("! Not finished: the GitHub CLI is not signed in, and there is no terminal to sign in from.",
                      flat(out))
        self.assertIn("      gh auth login -h github.com -p https -w -s repo,read:org,workflow,gist", lines)
        self.assertIn("      " + HERE, lines)
        self.assertIn("    In CI, set GH_TOKEN instead of the first command.", lines)

    def test_no_setup_says_how_to_set_it_up(self):
        rc, out = self.m.pipe("--no-setup")
        self.assertEqual(rc, 0, out)
        lines = out.splitlines()
        self.assertIn("  ! devkit is downloaded; nothing else is set up yet (--no-setup).", lines)
        self.assertEqual(lines[lines.index("    To set it up, run:") + 1], "      " + HERE)

    def test_a_setup_that_could_not_start_says_why_and_how_to_run_it_again(self):
        rc, out = self.m.pipe("--skip-packages", STUB_SETUP_RC="3")
        self.assertEqual(rc, 1, out)
        lines = out.splitlines()
        self.assertIn("  ✗ The setup could not start.", lines)
        self.assertIn("    Reason: dev setup stopped with exit code 3 before its own summary.", lines)
        self.assertIn("    Fix: run the installer again; finished steps are not repeated:", lines)
        self.assertIn(f"      {HERE} --skip-packages", lines)


@unittest.skipUnless(sys.platform == "darwin" or sys.platform.startswith("linux"), "needs a POSIX pseudo-terminal")
class TerminalScreenTests(_Case):
    def test_the_welcome_shows_the_wordmark_and_the_plan_by_the_step_names(self):
        rc, raw = self.terminal(keys=[(WELCOME, b"\x03")])
        self.assertEqual(rc, 1, raw)
        welcome = self.screen(raw).split(WELCOME)[0]
        lines = welcome.splitlines()
        for row in WORDMARK:
            self.assertIn("  " + row, lines)
        for line in ("  " + TAGLINE, "  devkit installer", "    1  Check this Mac",
                     "    2  Install the developer tools: Homebrew, git, Python and the GitHub CLI",
                     "    3  Download devkit to ~/Development/fireflysoftwaresolutions/devkit",
                     "    4  Sign in to GitHub, in your browser", "    5  Choose your agents and tools, then install them",
                     "  In step 5 you choose and review everything before it is installed.", "  Nothing has changed yet."):
            self.assertIn(line, lines)
        self.assertIn("This sets up devkit on this Mac in five steps. It takes 15 to 30 minutes, most of it installing "
                      "on its own.", flat(welcome))

    def test_a_rerun_welcome_marks_the_done_steps_at_the_right_edge(self):
        ti.git(self.m.root, "clone", "-q", "--branch", "v26.11.10", str(self.m.remote), str(self.m.devkit))
        env = self.m.move_brew(self.m.brew_paths[0])
        rc, raw = self.terminal(keys=[(WELCOME, b"\x03")], **env)
        self.assertEqual(rc, 1, raw)
        lines = self.screen(raw).splitlines()
        for n, name in (("1", "Check this Mac"), ("2", "Install the developer tools"), ("3", "Download devkit")):
            row = next(ln for ln in lines if ln.startswith(f"    {n}  {name}"))
            self.assertEqual((len(row), row.split()[-1]), (79, "done"), row)
        self.assertIn("This goes on with your setup. Steps 1 to 3 are done, so it takes a minute before the setup "
                      "opens.", flat(self.screen(raw)))
        self.assertFalse([ln for ln in lines if ln.startswith(("    4  ", "    5  ")) and ln.endswith("done")])

    def test_on_256_colors_with_an_unknown_theme_the_spark_reads_on_white_and_on_black(self):
        rc, raw = self.terminal(keys=[(WELCOME, b"\x03")])
        self.assertEqual(rc, 1, raw)
        self.assertIn("\x1b[1;38;5;130m▀▀", raw)
        self.assertNotIn("38;2;255;179;74", raw)  # the dark amber, 2.0:1 on white
        self.assertNotIn("\x1b[33m", raw)  # the terminal's yellow, 3.0:1 on Terminal.app's white

    def test_truecolor_on_a_dark_theme_keeps_the_brand_amber(self):
        rc, raw = self.terminal(keys=[(WELCOME, b"\x03")], COLORTERM="truecolor", COLORFGBG="15;0")
        self.assertEqual(rc, 1, raw)
        self.assertIn("\x1b[1;38;2;255;179;74m▀▀", raw)

    def test_the_theme_the_installer_knows_reaches_the_setup(self):
        for env, theme in (({"COLORFGBG": "0;15"}, "light"), ({"DEVKIT_THEME": "dark"}, "dark"),
                           ({"DEVKIT_THEME": "Light"}, "light"), ({}, "")):  # any case, as the setup reads it
            with self.subTest(env=env):
                self.m.setup_log.unlink() if self.m.setup_log.exists() else None
                rc, raw = self.terminal("--yes", "--skip-packages", **env)
                self.assertEqual(rc, 0, raw)
                self.assertEqual(self.m.setups()[-1]["theme"], theme)

    def test_devkit_plain_prints_no_block_art_in_a_terminal(self):
        rc, raw = self.terminal(keys=[(WELCOME, b"\x03")], DEVKIT_PLAIN="1")
        self.assertEqual(rc, 1, raw)
        self.assertFalse(re.search("[▀▄█]", raw))
        self.assertEqual(self.screen(raw).lstrip("\n").splitlines()[:2], ["devkit installer", TAGLINE])

    def test_github_sign_in_gives_numbered_steps_and_frames_the_github_clis_lines(self):
        self.m.signed_in.unlink()
        rc, raw = self.terminal("--skip-packages", keys=[(WELCOME, b"\r")])
        self.assertEqual(rc, 0, raw)
        lines = self.screen(raw).splitlines()
        for line in ("  1. Press Enter when the GitHub CLI asks; your browser opens GitHub.",
                     '  2. Paste the one-time code. It is on the line that starts with "First copy",',
                     "     and it is copied for you.",
                     "  Then come back here. This waits up to 10 minutes; Ctrl+C stops it."):
            self.assertIn(line, lines)
        self.assertIn("3. Choose Authorize. If your company's organization is listed, authorize it too.",
                      flat(self.screen(raw)))
        top = next(i for i, ln in enumerate(lines) if ln.startswith("  GitHub CLI ─"))
        self.assertEqual(len(lines[top]), 79)
        self.assertEqual(lines[top + 1], "! First copy your one-time code: 4F2A-9C1D")  # gh's own line, as gh wrote it
        bottom = next(i for i in range(top + 1, len(lines)) if lines[i].startswith("  ──"))
        self.assertIn("  ✓ Signed in to GitHub as ada", lines[bottom + 1:bottom + 2])

    def test_quit_after_a_failed_sign_in_says_how_to_go_on_later(self):
        self.m.signed_in.unlink()
        rc, raw = self.terminal(keys=[(WELCOME, b"\r"), (ti.RETRY, b"q\r")], STUB_GH_LOGIN="fail-once")
        self.assertEqual(rc, 2, raw)
        lines = self.screen(raw).splitlines()
        self.assertIn("  ! Stopped before the setup. devkit is downloaded; nothing else is set up.", lines)
        self.assertEqual(lines[lines.index("    To go on later, run:") + 1], "      " + HERE)
        self.assertIn("devkit needs GitHub for your project notes, so the setup cannot go on without it.",
                      flat(self.screen(raw)))

    def test_a_slow_install_says_what_runs_on_a_static_line(self):
        (self.m.prefix / "bin" / "python3").unlink()
        brew = self.m.stubs / "brew"
        brew.write_text(brew.read_text().replace('echo "brew $*" >> "$STUB_LOG"',
                                                 'echo "brew $*" >> "$STUB_LOG"\n'
                                                 'if [ "$1" = install ]; then exec sleep 30; fi'))
        rc, raw = self.terminal(keys=[(WELCOME, b"\r"), ("Installing Python (a few minutes)", b"\x03")])
        self.assertEqual(rc, 130, raw)
        self.assertNotIn("⠹", raw)  # no spinner glyph that never turns
        lines = self.screen(raw).splitlines()
        self.assertIn("  ! Stopped during step 2 of 5, Install the developer tools. Nothing is broken.", lines)
        self.assertIn("To go on, run the same command you started with again; finished steps are not repeated.",
                      flat(self.screen(raw)))


@unittest.skipUnless(sys.platform == "darwin" or sys.platform.startswith("linux"), "needs a POSIX pseudo-terminal")
class AdminSignInTests(_Case):
    """--yes in a terminal asks for the admin password once, before Homebrew's installer, and caches it; the installer
    clears that cache again right after Homebrew's installer, so no later step (the setup, brew bundle, npm's install
    scripts, the agents' installers) runs as root on it. A sign-in the person cached before stays theirs."""

    def sudo_and_installer(self) -> list:
        return [c for c in self.m.calls() if c.startswith(("sudo ", "homebrew installer", "PATH sudo"))]

    def test_a_sign_in_the_installer_cached_is_cleared_after_homebrews_installer(self):
        rc, raw = self.terminal("--yes", "--no-setup", **self.no_homebrew())
        self.assertEqual(rc, 0, self.screen(raw))
        calls = self.sudo_and_installer()
        self.assertEqual(calls[:4], ["sudo -n -v", "sudo -v", "homebrew installer (analytics: 1)", "sudo -k"], calls)
        self.assertNotIn("PATH sudo", "\n".join(calls))  # the sudo first on PATH never gets the password

    def test_a_sign_in_cached_before_the_installer_started_stays(self):
        rc, raw = self.terminal("--yes", "--no-setup", STUB_SUDO_CACHED="1", **self.no_homebrew())
        self.assertEqual(rc, 0, self.screen(raw))
        calls = self.sudo_and_installer()
        self.assertEqual(calls[:3], ["sudo -n -v", "sudo -v", "homebrew installer (analytics: 1)"], calls)
        self.assertNotIn("sudo -k", calls)

    def test_the_cache_is_cleared_when_homebrews_installer_fails_too(self):
        rc, raw = self.terminal("--yes", "--no-setup", **self.no_homebrew(installer_fails=True))
        self.assertEqual(rc, 1, self.screen(raw))
        calls = self.sudo_and_installer()
        self.assertEqual(calls[:4], ["sudo -n -v", "sudo -v", "homebrew installer", "sudo -k"], calls)


# A sudo that keeps its sign-in as a file, as the real one keeps a timestamp: -n -v succeeds only when it exists,
# -v asks for the password on the terminal and creates it, -k removes it.
STATEFUL_SUDO = r"""#!/bin/sh
echo "sudo $*" >> "$STUB_LOG"
case "$*" in
  "-n -v") [ -f "$SUDO_STATE" ] ;;
  "-v")
    [ -f "$SUDO_STATE" ] && exit 0
    printf 'Password:' >/dev/tty
    IFS= read -r pw || exit 1
    touch "$SUDO_STATE" ;;
  "-k") rm -f "$SUDO_STATE" ;;
  *) exit 1 ;;
esac
"""


class AdminSignInOnExitTests(_Case):
    """The sign-in the installer cached is cleared when the installer ends before Homebrew's installer returns (Ctrl+C
    while it runs) or after the password but before it runs (its download fails): the exit handler clears it, so no
    later command in that terminal runs as root on it."""

    def setUp(self):
        super().setUp()
        self.ticket = self.m.root / "sudo-ticket"
        (self.m.stubs / "sudo-stateful").write_text(STATEFUL_SUDO)
        (self.m.stubs / "sudo-stateful").chmod(0o755)

    def env(self, curl: str) -> dict:
        env = self.no_homebrew()
        (self.m.stubs / "curl").write_text(curl)
        env.update(DEVKIT_TEST_SUDO=str(self.m.stubs / "sudo-stateful"), SUDO_STATE=str(self.ticket))
        return env

    def test_ctrl_c_while_homebrews_installer_runs_clears_the_sign_in(self):
        hang = ('#!/bin/sh\necho "curl $*" >> "$STUB_LOG"\n'
                "echo 'echo \"homebrew installer\" >> \"$STUB_LOG\"; echo BREWRUNNING; sleep 30'\n")
        rc, raw = self.terminal("--yes", "--no-setup", keys=[("Password:", b"pw\n"), ("BREWRUNNING", b"\x03")],
                                **self.env(hang))
        self.assertNotEqual(rc, 0, self.screen(raw))
        self.assertIn("homebrew installer", self.m.calls())
        self.assertFalse(self.ticket.exists(), self.m.calls())
        self.assertIn("sudo -k", self.m.calls())

    def test_a_failed_download_of_homebrews_installer_clears_the_sign_in(self):
        fails = '#!/bin/sh\necho "curl $*" >> "$STUB_LOG"\necho "curl: (6) Could not resolve host" >&2\nexit 6\n'
        rc, raw = self.terminal("--yes", "--no-setup", keys=[("Password:", b"pw\n")], **self.env(fails))
        self.assertEqual(rc, 1, self.screen(raw))
        self.assertIn("sudo -v", self.m.calls())
        self.assertFalse(self.ticket.exists(), self.m.calls())


if __name__ == "__main__":
    unittest.main()
