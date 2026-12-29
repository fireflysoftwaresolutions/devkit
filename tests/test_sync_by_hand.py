# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# `dev sync` run by a person, when its handoff commit or push fails: the remote refuses every push, or another git
# holds the index lock. The sync printed its check mark, exited 0 and recorded the run as a success in
# last-sync.json (the home screen's "synced X ago"), while the changes stayed on this Mac. It now ends with a
# warning line instead of the check mark and exits 1, and last-sync.json keeps the last sync that worked. A later
# push that succeeds in a run whose commit failed keeps the record of that failure, which dev status reads.
#
# End to end: bin/dev in its own process, with a home folder, a handoff repository and its bare remote in a
# temporary folder (tests/_sandbox.env puts the suite's stand-ins first), no network, no background sync and no
# notification. Tests carry comments, not docstrings.
# Run: python3 -m unittest tests.test_sync_by_hand
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE / "tests"))
import _sandbox  # noqa: E402  (the environment of a devkit child: the suite's stand-ins first on PATH)

DEV = TREE / "bin" / "dev"
WARNING = "not all handoff changes reached the remote (the warning above says why); the next dev sync tries again"
NOT_COMMITTED = "the handoff changes were not committed (the warning above says why); the next dev sync tries again"
REFUSE = "#!/bin/sh\necho 'refused by the test' >&2\nexit 1\n"
HOLD = ("import sys\n"  # a git at work: it keeps the index lock open until its stdin closes
        "f = open(sys.argv[1])\n"
        "print('open', flush=True)\n"
        "sys.stdin.read()\n")


class ByHandSyncCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(os.path.realpath(tmp.name))
        self.home = root / "home"
        self.handoff = self.home / "Development" / ".handoff"
        self.remote = root / "remote" / "handoff.git"
        self.state = self.home / ".local" / "state" / "devkit"
        (root / "tmp").mkdir()
        self.home.mkdir()
        (self.home / ".gitconfig").write_text("[user]\n\tname = Ada\n\temail = ada@example.com\n"
                                              "[init]\n\tdefaultBranch = main\n")
        self.env = _sandbox.env(base={
            "HOME": str(self.home), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8",
            "TMPDIR": str(root / "tmp"), "CLAUDE_CODE_TMPDIR": str(root / "tmp"), "TERM": "dumb", "NO_COLOR": "1",
            "COLUMNS": "200", "DEVKIT_NO_AUTOSYNC": "1", "DEVKIT_NO_NOTIFY": "1",
            # what the run puts there (dev test prove's import recorder) reaches the sync it starts
            **({"PYTHONPATH": os.environ["PYTHONPATH"]} if os.environ.get("PYTHONPATH") else {})})
        self.git(root, "init", "-q", "--bare", str(self.remote))
        self.git(root, "clone", "-q", str(self.remote), str(self.handoff))
        (self.handoff / "README.md").write_text("# handoff\n")
        self.git(self.handoff, "add", "-A")
        self.git(self.handoff, "commit", "-q", "-m", "start")
        self.git(self.handoff, "push", "-q", "-u", "origin", "main")
        project = self.home / "Development" / "acme" / "widget"
        self.git(root, "init", "-q", str(project))
        (project / "a.txt").write_text("a\n")
        self.git(project, "add", "-A")
        self.git(project, "commit", "-q", "-m", "start")
        rc, out = self.sync()
        self.assertEqual(rc, 0, out)  # a sync that works, recorded in last-sync.json
        self.last = (self.state / "last-sync.json").read_bytes()

    def git(self, where, *args) -> str:
        p = subprocess.run(["git", "-C", str(where), *args], env=self.env, capture_output=True, text=True,
                           timeout=60)
        self.assertEqual(p.returncode, 0, f"git {' '.join(args)}: {p.stderr}")
        return p.stdout.strip()

    def sync(self):
        p = subprocess.run([sys.executable, str(DEV), "sync"], env=self.env, cwd=str(self.home),
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=240)
        return p.returncode, " ".join((p.stdout + p.stderr).split())

    def untracked(self) -> str:
        # the handoff checkout's state, every untracked file named (a new folder is not shown as itself)
        return self.git(self.handoff, "status", "--porcelain", "--untracked-files=all")

    def remote_head(self) -> str:
        return self.git(self.remote, "rev-parse", "main")

    def refuse_pushes(self):
        hook = self.remote / "hooks" / "pre-receive"
        hook.write_text(REFUSE)
        hook.chmod(0o755)
        self.addCleanup(lambda: hook.unlink() if hook.exists() else None)
        return hook

    def hold_index_lock(self):
        lock = self.handoff / ".git" / "index.lock"
        lock.write_text("")
        holder = subprocess.Popen([sys.executable, "-c", HOLD, str(lock)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True)

        def release():
            holder.stdin.close()
            holder.wait(timeout=10)
            holder.stdout.close()
            if lock.exists():
                lock.unlink()
        self.addCleanup(release)
        self.assertEqual(holder.stdout.readline(), "open\n")
        return lock

    def plan(self, name: str) -> Path:
        f = self.handoff / "plans" / name
        f.parent.mkdir(exist_ok=True)
        f.write_text(f"# {name}\n")
        return f

    def assert_failed_run(self, rc, out, said=WARNING):
        self.assertEqual(rc, 1, out)
        self.assertIn(said, out)
        self.assertNotIn("✓ synced", out)
        self.assertEqual((self.state / "last-sync.json").read_bytes(), self.last)  # "synced X ago" stays true


class ByHandSyncFailureTests(ByHandSyncCase):
    def test_a_push_the_remote_refuses_ends_the_sync_with_a_warning_and_exit_1(self):
        self.refuse_pushes()
        before = self.remote_head()
        self.plan("x.md")
        rc, out = self.sync()
        self.assert_failed_run(rc, out)
        self.assertIn("handoff push failed: remote: refused by the test", out)
        self.assertEqual(self.remote_head(), before)

    def test_a_commit_another_git_blocks_ends_the_sync_with_a_warning_and_exit_1(self):
        self.hold_index_lock()
        self.plan("y.md")
        rc, out = self.sync()
        self.assert_failed_run(rc, out, NOT_COMMITTED)
        self.assertIn("File exists. They stay on this Mac", out)  # git's own period, and no second one
        self.assertIn("?? plans/y.md", self.untracked())

    def test_a_push_after_a_failed_commit_keeps_the_record_of_that_commit(self):
        # The earlier sync's push was refused, so its commit waits; this one's push of it succeeds, but its own
        # commit fails on another git's index lock. The record of that failure stays, for dev status to show.
        hook = self.refuse_pushes()
        self.plan("x.md")
        self.assertEqual(self.sync()[0], 1)
        hook.unlink()
        self.hold_index_lock()
        self.plan("y.md")
        rc, out = self.sync()
        self.assert_failed_run(rc, out, NOT_COMMITTED)
        self.assertIn("plans/x.md", self.git(self.remote, "ls-tree", "-r", "--name-only", "main"))
        failed = self.state / "handoff-push-failed.json"
        self.assertTrue(failed.exists(), "the push removed the record of the commit that failed")
        self.assertIn("could not be committed", json.loads(failed.read_text())["error"])
        self.assertIn("?? plans/y.md", self.untracked())


class ByHandSyncStaleLockTests(ByHandSyncCase):
    def test_the_stale_lock_a_sync_removes_is_said_to_be_found_by_dev_sync(self):
        # A killed git's index lock, an hour old: the sync removes it and says that dev sync found it, not one of
        # the reads the sync makes before it commits.
        lock = self.handoff / ".git" / "index.lock"
        lock.write_text("")
        then = time.time() - 3600
        os.utime(lock, (then, then))
        self.plan("z.md")
        rc, out = self.sync()
        self.assertEqual(rc, 0, out)
        self.assertIn("removed .git/index.lock", out)
        self.assertIn("(dev sync found it)", out)
        self.assertNotIn("a read found it", out)
        self.assertFalse(lock.exists())
        self.assertIn("plans/z.md", self.git(self.remote, "ls-tree", "-r", "--name-only", "main"))


if __name__ == "__main__":
    unittest.main()
