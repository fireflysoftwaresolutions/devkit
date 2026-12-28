# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""`dev install` where it used to go wrong: the check that says whether it would pin a checkout (`dev install
--check-pin`), a release pinned again without network, a Claude Desktop part that fails on its own, Claude Desktop in
~/Applications, what `dev install --yes` asks (nothing), its output, and `dev doctor` on a checkout the hooks do not
run yet. A temporary HOME and devkit-like checkout (tests/test_pinned_install.py's Sandbox); no network.
Run: python3 -m unittest tests.test_setup_install_fixes"""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402

_hermetic.activate()
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from devkit import cli, completion, core, desktop, hooks, prompt, registry, setup, ui  # noqa: E402
import test_desktop_open as dopen  # noqa: E402  (setup_desktop with a made-up Claude.app and a stand-in open)
import test_pinned_install as pinned  # noqa: E402  (the pinned-install sandbox)
import test_setup_flow as flow  # noqa: E402  (run_install with its steps replaced)

commit, git = pinned.commit, pinned.git


def plain(text: str) -> str:
    return ui.ANSI_RE.sub("", text)


class _Terminal(io.StringIO):
    def isatty(self):
        return True


class PinCheckTests(pinned.Sandbox):
    """`dev install --check-pin`: the check `dev install` makes before it pins the checkout, and nothing else. The
    installer and the wizard run it before the sign-in and the questions."""

    def test_the_check_accepts_a_release_and_pins_nothing(self):
        ok, says = setup.check_pin(self.src)
        self.assertTrue(ok, says)
        self.assertIn("release v26.11.3, the same commit on origin", says)
        self.assertFalse(core.pin_root().exists())
        self.assertEqual(core.install_record(), {})

    def test_the_check_refuses_what_dev_install_refuses_with_its_fix(self):
        (self.src / "lib" / "devkit" / "rules.py").write_text("DENY = False\n")
        ok, says = setup.check_pin(self.src)
        self.assertFalse(ok)
        self.assertIn("uncommitted changes to 1 tracked file(s) (lib/devkit/rules.py)", says)
        self.assertIn("Commit them (then `bin/dev ci --run`) or discard them", says)
        git(self.src, "checkout", "--", "lib/devkit/rules.py")
        commit(self.src, "26.11.4", **{"lib/devkit/rules.py": "DENY = 'maybe'\n"})  # neither a release nor tested
        ok, says = setup.check_pin(self.src)
        self.assertFalse(ok)
        self.assertIn("is not verified", says)
        self.assertIn("bin/dev ci --run", says)
        self.assertIn("checkout v26.11.3", says)
        self.assertFalse(core.pin_root().exists())

    def test_dev_install_check_pin_says_it_and_changes_nothing(self):
        def check():
            with mock.patch.object(core, "source_home", lambda: self.src), \
                    mock.patch.object(hooks, "confirm_restart", side_effect=AssertionError("it asked to restart")), \
                    contextlib.redirect_stdout(io.StringIO()) as out:
                rc = cli.cmd_install(cli.build_parser().parse_args(["install", "--check-pin"]))
            return rc, plain(out.getvalue())
        rc, out = check()
        self.assertEqual(rc, 0, out)
        self.assertIn("✓ dev install accepts", out)
        self.assertIn("release v26.11.3", out)
        (self.src / "VERSION").write_text("mine\n")
        rc, out = check()
        self.assertEqual(rc, 1, out)
        self.assertIn("✗ ", out)
        self.assertIn("uncommitted changes to 1 tracked file(s) (VERSION)", out)
        self.assertEqual((core.pin_root().exists(), core.install_record()), (False, {}))


class OfflineTests(pinned.Sandbox):
    """Without network origin cannot confirm the release tag: a commit and tree pinned before as that release keep
    their recorded verification; anything else is refused as before."""

    def offline(self):
        """origin out of reach, as github.com is for a Mac without network"""
        away = self.origin.with_name("origin-away")
        self.origin.rename(away)
        self.addCleanup(lambda: away.rename(self.origin) if away.exists() else None)

    def test_offline_a_release_pinned_before_is_pinned_again_from_its_record(self):
        first = self.install()  # online: origin confirms v26.11.3 on this commit
        unverified = commit(self.src, "26.11.4") or self.head()
        git(self.src, "tag", "v26.11.4")  # a tag only this checkout has
        setup.pin(self.src, unverified_why="trying a fix")
        self.offline()
        with self.assertRaises(setup.PinError) as e:  # recorded as unverified: never a release
            setup.pin(self.src)
        self.assertIn("origin could not confirm the tag v26.11.4", str(e.exception))
        git(self.src, "checkout", "-q", "--detach", "v26.11.3")
        info = setup.pin(self.src)
        self.assertEqual(info["verified"]["how"], "release")
        self.assertIn("release v26.11.3, confirmed on origin when it was pinned", info["verified"]["detail"])
        self.assertIn("origin could not be reached now", info["verified"]["detail"])
        self.assertEqual(Path(info["path"]), first)
        self.assertNotEqual(unverified, self.head())

    def test_offline_a_release_never_pinned_here_is_still_refused(self):
        self.install()
        commit(self.origin, "26.11.5", tag=True)
        git(self.src, "fetch", "-q", "--tags")
        git(self.src, "checkout", "-q", "--detach", "v26.11.5")
        self.offline()
        with self.assertRaises(setup.PinError) as e:
            setup.pin(self.src)
        self.assertIn("origin could not confirm the tag v26.11.5", str(e.exception))
        self.assertIn("connect to the network", str(e.exception))


class DesktopFailureTests(dopen._Desktop):
    """Claude Desktop's part fails on its own: the extension that cannot be built is one problem of the install,
    which still finishes (and dev update does not reinstall every time)."""

    def test_an_extension_that_cannot_be_built_is_a_problem_of_its_own_part(self):
        for error, said in ((OSError(28, "No space left on device"), "No space left on device"),
                            (zipfile.BadZipFile("File is not a zip file"), "File is not a zip file")):
            with self.subTest(error=type(error).__name__), mock.patch.object(desktop, "pack", side_effect=error):
                setup.FAILED.clear()
                text = self.install()
                self.assertIn(f"✗ could not build the extension: {said}", text)
                self.assertEqual([t for t, _ in setup.FAILED], [setup.DESKTOP_STEP])

    def test_a_desktop_part_that_raises_leaves_the_install_finished_with_problems(self):
        flow.agent_session(self)
        with flow.installing(fail=("setup_desktop",)) as _, mock.patch("sys.stdout", io.StringIO()) as out:
            rc = setup.run_install(as_pinned=True)
        self.assertEqual(rc, setup.INSTALL_PROBLEMS, out.getvalue())
        self.assertIn("✗ desktop: setup_desktop broke", out.getvalue())


class HomeApplicationsTests(dopen._Desktop):
    def test_claude_desktop_in_the_home_applications_folder_counts_as_installed(self):
        home = self.root / "home"
        app = home / "Applications" / "Claude.app"
        (app / "Contents").mkdir(parents=True)
        log = self.stand_ins('echo "$@" >> LOG')
        with mock.patch.object(setup, "CLAUDE_APP", self.root / "absent" / "Claude.app"), \
                mock.patch.object(setup, "HOME", home):
            text = self.install(person=True)
            self.assertEqual(setup.claude_app(), app)
        self.assertNotIn("not installed", text)
        self.assertEqual(log.read_text().split(), ["-a", str(app), str(self.bundle)])


class InstallAsksNothingWithYesTests(unittest.TestCase):
    """`dev install --yes` (and dev update, which runs it) asks nothing, also in the developer's terminal: the commit
    template takes the saved answer, else the wizard's default (yes); the prompt and zsh helpers stay as they are."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.repos = []
        for name in ("acme-api", "acme-web"):
            repo = self.root / name
            repo.mkdir()
            git(repo, "init", "-q")
            self.repos.append(repo)
        for p in (mock.patch.object(setup, "STATE", self.root / "state"),
                  mock.patch.dict(core.GIT_ENV, pinned.ISOLATED),
                  mock.patch.object(core, "set_by_developer", lambda *a, **k: True),
                  mock.patch.object(setup, "_QUIET", [False]),
                  mock.patch("sys.stdin", _Terminal()),
                  mock.patch("builtins.input", side_effect=AssertionError("dev install --yes asked a question"))):
            p.start()
            self.addCleanup(p.stop)

    def template(self, repo) -> str:
        return subprocess.run(["git", "-C", str(repo), "config", "--local", "--get", "commit.template"],
                              capture_output=True, text=True, env=pinned.GIT_ENV).stdout.strip()

    def test_install_with_yes_runs_its_git_prompt_and_shell_parts_without_a_question(self):
        steps = [n for n in flow.INSTALL_STEPS if n not in ("setup_git", "install_prompt", "install_shell")]
        with contextlib.ExitStack() as stack:
            for name in steps:
                stack.enter_context(mock.patch.object(setup, name))
            for p in (mock.patch.object(setup, "_choose_copy", lambda *a, **k: setup.DEVKIT_HOME),
                      mock.patch.object(setup, "_setup_git"), mock.patch.object(core, "older_copy_skip", lambda w: None),
                      mock.patch.object(registry, "discover", lambda: ([str(r) for r in self.repos], [], [])),
                      mock.patch.object(prompt, "mode", lambda: None),
                      mock.patch.object(completion, "helpers_mode", lambda: None),
                      mock.patch.object(core, "is_current_pin", lambda: False),
                      mock.patch.object(setup, "prune_pins", list), mock.patch.object(setup, "pinned_copies", list),
                      mock.patch.object(setup, "agent_on", lambda a: True),
                      mock.patch.object(hooks, "confirm_restart", lambda **k: True)):
                stack.enter_context(p)
            out = stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            rc = setup.run_install(as_pinned=True, assume_yes=True)
        text = plain(out.getvalue())
        self.assertEqual(rc, 0, text)
        self.assertEqual({self.template(r) for r in self.repos}, {str(setup.commit_template_copy())})
        self.assertEqual(setup.commit_template_answer(), "yes")
        self.assertIn("not set up yet: dev setup prompt adds it to your prompt", text)
        self.assertIn("not set up yet: dev setup shell turns on the fzf pickers", text)

    def test_a_saved_no_stays_no_with_yes(self):
        setup.record_commit_template("no")
        with contextlib.redirect_stdout(io.StringIO()):
            res = setup.offer_commit_template(repos=self.repos, assume_yes=True)
        self.assertEqual((res["answer"], [self.template(r) for r in self.repos]), ("no", ["", ""]))


class InstallOutputTests(pinned.Sandbox):
    def test_the_second_half_of_install_does_not_repeat_the_pinned_copy_header(self):
        copy = self.install()
        with mock.patch.object(setup, "DEVKIT_HOME", copy), mock.patch.object(setup, "_QUIET", [False]), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(setup._choose_copy(as_pinned=True), copy)
        text = plain(out.getvalue())
        self.assertIn("running from", text)
        self.assertNotIn("Pinned copy of devkit", text)

    def test_missing_documentation_tools_are_a_warning_that_names_them(self):
        from devkit import docs
        with mock.patch.object(core, "have", lambda t: t == "lychee"), mock.patch.object(setup, "_QUIET", [False]), \
                mock.patch.object(docs, "ensure_vale", side_effect=AssertionError("no Vale to sync")), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            setup.setup_docs_tools()
        lines = [ln.strip() for ln in plain(out.getvalue()).splitlines() if ln.strip()]
        self.assertEqual(lines[1], "! not installed: markdownlint-cli2, vale. dev docs check skips them; "
                                   "dev install --only tools installs them")
        self.assertNotIn("✓", out.getvalue())

    def test_the_handoff_step_shows_no_empty_repository_name(self):
        with mock.patch.object(core, "handoff_repo", lambda: ""), mock.patch.object(setup, "_QUIET", [False]), \
                mock.patch.object(setup, "FAILED", []), contextlib.redirect_stdout(io.StringIO()) as out:
            setup.setup_handoff()
        header = plain(out.getvalue()).strip().splitlines()[0]
        self.assertEqual(header, f"▸ Handoff repository ({core.tilde(setup.HANDOFF)})")


class CheckoutAheadTests(pinned.Sandbox):
    """dev doctor on a Mac where the installer moved the release checkout and its install did not run: the hooks
    still run the older release, which the doctor names with the command that finishes the update."""

    def test_doctor_names_a_release_checkout_the_hooks_do_not_run_yet(self):
        self.install()
        name = "the checkout's release is installed"
        git(self.src, "commit", "-q", "--allow-empty", "-m", "work on a branch")
        self.assertNotIn(name, self.checks())  # a branch is the developer's own work in progress
        commit(self.origin, "26.11.4", tag=True)
        git(self.src, "fetch", "-q", "--tags")
        git(self.src, "checkout", "-q", "--detach", "v26.11.4")
        ok, detail, fix = self.checks()[name]
        self.assertFalse(ok)
        self.assertIn("is at v26.11.4", detail)
        self.assertIn("the hooks run devkit 26.11.3", detail)
        self.assertEqual(fix, f"{core.tilde(self.src / 'bin' / 'dev')} install")


if __name__ == "__main__":
    unittest.main()
