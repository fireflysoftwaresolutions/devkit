# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
#
# What `dev install` leaves when it does not go well: a copy it cannot write, two installs at once, a killed one, a
# step that failed, a session that still runs an old copy. Everything runs in the sandbox of test_pinned_install: a
# temporary HOME and a temporary devkit-like repository with a release tag. Tests carry comments, not docstrings
# (`dev test prove` leaves out tests with one). Run: python3 -m unittest tests.test_install_safety
import contextlib
import io
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _hermetic  # noqa: E402

_hermetic.activate()

from devkit import approvals, core, setup  # noqa: E402
import _sandbox  # noqa: E402  (the suite's net against this Mac's codex, claude, brew and gh)
import test_pinned_install as pinned  # noqa: E402  (its sandbox)
import test_setup_flow as flow  # noqa: E402  (the names of the install's steps)


class InstallCase(pinned.Sandbox):
    # `dev install` from the checkout, up to where it starts itself again from the copy it pinned -> (exit code or
    # None when it got there, what it printed)
    def run_install(self, **kw):
        with mock.patch.object(core, "source_home", lambda: self.src), \
                mock.patch("os.execv", side_effect=pinned.Execd), contextlib.redirect_stdout(io.StringIO()) as out:
            try:
                rc = setup.run_install(**kw)
            except pinned.Execd:
                rc = None
        return rc, out.getvalue()


class PinFailureTests(InstallCase):
    # a copy that cannot be written (a full disk, a folder without permission) refuses the install with the system's
    # reason; the installed copy and its record stay as they were. It ended in devkit's crash report.
    def test_a_copy_that_cannot_be_written_is_refused_with_its_reason_and_changes_nothing(self):
        before = self.install()
        record = core.install_record()
        pinned.commit(self.src, "26.11.4")
        pinned.git(self.src, "tag", "v26.11.4")
        pinned.git(self.src, "push", "-q", "origin", "v26.11.4")
        # nosemgrep: python.lang.security.audit.insecure-file-permissions.insecure-file-permissions
        os.chmod(core.pin_root(), 0o555)
        try:
            rc, out = self.run_install()
        finally:
            # nosemgrep: python.lang.security.audit.insecure-file-permissions.insecure-file-permissions
            os.chmod(core.pin_root(), 0o755)
        self.assertEqual(rc, 1)
        self.assertIn("Permission denied", out)
        self.assertIn(f"{before.name} stays installed", out)
        self.assertEqual(core.install_record(), record)
        self.assertEqual(setup.verify_pin(before), [])

    # the copy the hooks run is being replaced and the new one cannot be moved into its place: the old one comes back
    def test_a_replacement_that_fails_puts_the_running_copy_back(self):
        copy = self.install()
        # nosemgrep: python.lang.security.audit.insecure-file-permissions.insecure-file-permissions
        os.chmod(copy / "README.md", 0o644)
        (copy / "README.md").write_text("changed\n")  # so the copy is rebuilt from git
        rename = os.rename

        def full(src, dst, *a, **k):
            if Path(dst) == copy and ".tmp-" in str(src):
                raise OSError(28, "No space left on device")
            return rename(src, dst, *a, **k)
        with mock.patch("os.rename", full):
            rc, out = self.run_install()
        self.assertEqual(rc, 1)
        self.assertIn("No space left on device", out)
        self.assertTrue((copy / "bin" / "dev").is_file())
        self.assertEqual([d.name for d in core.pin_root().iterdir()], [copy.name])

    # installing the same release again leaves the folder that running hooks read from alone: no moment without it
    def test_an_intact_copy_of_the_same_commit_is_not_replaced(self):
        copy = self.install()
        inode = copy.stat().st_ino
        self.assertEqual(self.install(), copy)
        self.assertEqual(copy.stat().st_ino, inode)
        self.assertEqual([d.name for d in core.pin_root().iterdir()], [copy.name])

    # a rollback to a version no longer on this Mac says how to get it, not only that it is missing
    def test_a_rollback_to_a_version_without_a_copy_says_how_to_install_it(self):
        self.install()
        rc, out = self.run_install(version="26.11.2")
        self.assertEqual(rc, 1)
        self.assertIn("no pinned copy of 26.11.2", out)
        self.assertIn("checkout v26.11.2", out)


class OneInstallTests(InstallCase):
    # a second install while one runs changes nothing and says so: both wrote the same copy, settings and links
    def test_a_second_install_while_one_runs_is_refused(self):
        with core.Lock(setup.INSTALL_LOCK) as held, mock.patch.object(setup, "INSTALL_WAIT", 0):
            self.assertTrue(held)
            rc, out = self.run_install()
        self.assertEqual(rc, 1)
        self.assertIn("another dev install is running", out)
        self.assertFalse(core.pin_root().exists())
        self.assertIsNone(self.run_install()[0])  # once it ended, the install goes on


class RunningSessionPinTests(InstallCase):
    # a session keeps the hooks it started with, which name the copy of that day: removing it leaves every hook of the
    # session failing. The record names the version; after a compaction only the process's start tells the copy
    def session(self, **kw):
        pid = os.getpid()
        rec = {"agent": "claude", "session": "s1", "pid": pid, "pid_start": approvals.pid_start(pid), **kw}
        (self.state / "sessions").mkdir(parents=True, exist_ok=True)
        (self.state / "sessions" / "claude-s1.json").write_text(json.dumps(rec))

    def copies(self, n):
        out = []
        for i in range(n):
            pinned.commit(self.src, f"26.11.{4 + i}")
            out.append(self.install(why="prune test"))
        return out

    def test_the_copy_a_running_session_started_with_is_kept(self):
        copies = self.copies(6)
        self.session(devkit="26.11.4")
        self.assertEqual(setup.prune_pins(), [copies[1].name, copies[2].name][::-1])
        self.assertTrue(copies[0].is_dir())

    def test_the_copy_installed_when_the_sessions_process_started_is_kept(self):
        copies = self.copies(6)
        made = [json.loads((c / core.PIN_MANIFEST).read_text())["created"] for c in copies]
        self.session(devkit="26.11.9", pid_started=(made[1] + made[2]) / 2)
        self.assertEqual(sorted(setup.prune_pins()), sorted([copies[0].name, copies[2].name]))
        self.assertTrue(copies[1].is_dir())

    def test_a_session_that_ended_keeps_no_copy(self):
        self.copies(6)
        self.session(devkit="26.11.4", pid=2 ** 22 + 7)
        self.assertEqual(len(setup.prune_pins()), 3)


class LastWordsTests(InstallCase):
    # the second half of an install, in the copy it pinned, with its steps replaced by `steps` ({name: function})
    def finish(self, **steps):
        copy = self.install()
        names = dict.fromkeys(flow.INSTALL_STEPS, lambda **k: None)
        with contextlib.ExitStack() as stack:
            for name, fn in {**names, **steps}.items():
                stack.enter_context(mock.patch.object(setup, name, fn))
            for mod in (setup, core):
                stack.enter_context(mock.patch.object(mod, "DEVKIT_HOME", copy))
            stack.enter_context(mock.patch.object(core, "VERSION", "26.11.3"))
            return self.run_install(as_pinned=True)

    # a ✗ line in the middle of the output was the only sign of a failure: the command ended with 0 and no word of it
    def test_a_part_that_failed_without_stopping_is_named_at_the_end_and_in_the_exit_code(self):
        def skills():
            setup.step("Skills")
            setup.fail("clone example/skills: Could not resolve host")
        rc, out = self.finish(install_skills=skills)
        self.assertEqual(rc, setup.INSTALL_PROBLEMS)
        end = out[out.index("Pinned copies") if "Pinned copies" in out else 0:]
        self.assertIn("devkit 26.11.3 is installed, but 1 part needs you:", end)
        self.assertIn("- Skills: clone example/skills: Could not resolve host", end)

    def test_a_clean_install_says_so_and_leaves_nothing_due(self):
        rc, out = self.finish()
        self.assertEqual(rc, 0, out)
        self.assertIn("devkit 26.11.3 is installed.\n", out)
        self.assertEqual(setup.install_due(self.src), "")

    # an install stopped before its last step (a kill, a required step that failed) stays due: the checkout is at the
    # newest release then, which is all `dev update` looked at
    def test_an_install_stopped_halfway_is_due_until_one_finishes(self):
        class Killed(BaseException):
            pass

        def killed(**k):
            raise Killed
        with self.assertRaises(Killed):
            self.finish(setup_claude=killed)
        self.assertIn("stopped before its last step", setup.install_due(self.src))
        rows = {name: ok for name, ok, _, _ in setup.pin_checks()}
        self.assertIs(rows["the last install finished"], False)

        def broken(**k):
            raise RuntimeError("settings.json cannot be written")
        rc, out = self.finish(setup_claude=broken)
        self.assertEqual(rc, 1)
        self.assertIn("devkit 26.11.3 did not finish installing.\n    Reason: claude: settings.json cannot be written",
                      out)
        self.assertIn("stopped before its last step", setup.install_due(self.src))
        self.finish()
        self.assertEqual(setup.install_due(self.src), "")
        self.assertNotIn("the last install finished", [name for name, *_ in setup.pin_checks()])

    # after a rollback the checkout is still at the newer release: the update has an install to do
    def test_a_rollback_leaves_the_checkouts_release_due(self):
        self.finish()
        pinned.commit(self.src, "26.11.4")
        self.assertIn("devkit 26.11.3 is installed, not the checkout's version", setup.install_due(self.src))

    # the list of sessions to restart was only printed before the first change, pages above the end
    def test_the_end_names_the_running_sessions_that_have_older_hooks(self):
        (self.state / "sessions").mkdir(parents=True)
        for sid, version in (("old1", "26.11.2"), ("new1", "26.11.3")):
            (self.state / "sessions" / f"claude-{sid}.json").write_text(json.dumps(
                {"agent": "claude", "session": sid, "pid": os.getpid(), "pid_start": approvals.pid_start(os.getpid()),
                 "project": f"acme/{sid}", "devkit": version}))
        _, out = self.finish()
        end = out[out.index("devkit 26.11.3 is installed"):]
        self.assertIn("1 running session started on another devkit", end)
        self.assertIn("acme/old1", end)
        self.assertNotIn("acme/new1", end)


class GitHubRowTests(unittest.TestCase):
    # `dev doctor` crashed at its GitHub row, and ran none of its other checks, when gh answered in fewer than two lines
    def test_the_account_line_is_read_from_any_answer_of_gh(self):
        full = "github.com\n  ✓ Logged in to github.com account ada (keyring)\n  - Active account: true\n"
        self.assertEqual(setup._gh_account(full), "✓ Logged in to github.com account ada (keyring)")
        self.assertEqual(setup._gh_account("Logged in to github.com as ada\n"), "Logged in to github.com as ada")
        self.assertEqual(setup._gh_account(""), "")


class ClaudeServerTests(InstallCase):
    # `claude` that keeps its servers in ~/.claude.json, as the real one does, and refuses to add what REFUSE names
    CLAUDE = """import json, os, sys
f = os.path.expanduser("~/.claude.json")
doc = json.load(open(f))
args = sys.argv[1:]
with open(os.path.expanduser("~/calls"), "a") as log:
    log.write(" ".join(args[:2]) + "\\n")
if args[1] == "get":
    sys.exit(0 if args[2] in doc["mcpServers"] else 1)
if args[1] == "remove":
    doc["mcpServers"].pop(args[-1])
if args[1].startswith("add"):
    text = " ".join(args)
    if os.path.exists(os.path.expanduser("~/refuse")) and open(os.path.expanduser("~/refuse")).read().strip() in text:
        sys.exit("npm could not be reached")
    name = args[args.index("user") + 1]
    cut = args.index("--")
    doc["mcpServers"][name] = {"type": "stdio", "command": args[cut + 1], "args": args[cut + 2:], "env": {}}
json.dump(doc, open(f, "w"))
"""
    OLD = {"command": "npx", "args": ["-y", "locker-map@1.0.0"]}
    NEW = {"command": "npx", "args": ["-y", "locker-map@2.0.0"]}

    def setUp(self):
        super().setUp()
        bin_ = self.root / "stubs"
        bin_.mkdir()
        (bin_ / "claude").write_text(f"#!{sys.executable}\n" + self.CLAUDE)
        (bin_ / "claude").chmod(0o755)
        env = _sandbox.env(stubs=[bin_], HOME=str(self.home))
        for p in (mock.patch.dict(os.environ, env), mock.patch.dict(core.GIT_ENV, env)):  # GIT_ENV: what core.sh gives
            p.start()
            self.addCleanup(p.stop)
        self.file = self.home / ".claude.json"
        self.file.write_text(json.dumps({"mcpServers": {"locker-map": {"type": "stdio", "env": {}, **self.OLD}}}))

    def register(self, spec):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            setup._claude_mcp("locker-map", spec)
        return out.getvalue(), json.loads(self.file.read_text())["mcpServers"].get("locker-map", {}).get("args")

    # every update removed and added each server, though nothing about it had changed
    def test_a_server_that_did_not_change_is_left_alone(self):
        _, args = self.register(self.OLD)
        self.assertEqual(args, self.OLD["args"])
        self.assertFalse((self.home / "calls").exists())

    def test_a_server_whose_new_version_cannot_be_added_comes_back_as_it_was(self):
        (self.home / "refuse").write_text("locker-map@2.0.0")
        out, args = self.register(self.NEW)
        self.assertIn("the one from before is back", out)
        self.assertEqual(args, self.OLD["args"])
        (self.home / "refuse").unlink()
        self.assertEqual(self.register(self.NEW)[1], self.NEW["args"])


if __name__ == "__main__":
    unittest.main()
