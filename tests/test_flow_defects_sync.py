# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
#
# `dev sync` says what it did not do: a folder of the handoff repository that is a git repository of its own is not
# backed up, a sync that found another one running did nothing. And what the scheduled one measures: a pass over every
# project's size takes minutes and holds the sync's lock, so a size measured that day is used again.
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_flow_defects_sync
import argparse
import contextlib
import io
import json
import os
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE / "lib"))
sys.path.insert(0, str(TREE / "tests"))

import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)

from devkit import cli, core, dashboard, registry, work  # noqa: E402
from test_work import TwoMacs, _git  # noqa: E402

HOUR, DAY = 3600, 86400


def arguments(**kw) -> argparse.Namespace:
    # the arguments of a `dev sync` a person runs, unless told otherwise
    base = dict(session=None, finish=False, offline=False, scheduled=False, no_push=False, quiet=False,
                renew=None, delay=0, flush_at=0)
    base.update(kw)
    return argparse.Namespace(**base)


@contextlib.contextmanager
def scheduled_job():
    # what the scheduled sync does beside the map and the handoff: agent CLIs, a cleanup, the bug registry's network
    with mock.patch("devkit.providers.status", return_value={}), mock.patch("devkit.bugs.sync"), \
            mock.patch.object(cli.gc, "plan", return_value={"actions": []}), \
            mock.patch.object(cli.gc, "apply", return_value=[]):
        yield


class SyncCase(unittest.TestCase):
    # the handoff repository with a remote, and a map with no projects
    def setUp(self):
        self.mac = TwoMacs()
        self.mac.__enter__()
        self.addCleanup(self.mac.__exit__, None, None, None)
        self.state = self.mac.base / "state"
        for patch in (mock.patch.object(cli, "STATE", self.state), mock.patch.object(registry, "STATE", self.state),
                      mock.patch.object(registry, "build", lambda **kw: {"projects": [], "sessions": [], "issues": []}),
                      mock.patch.object(registry, "write_outputs", lambda reg: []),
                      mock.patch.object(dashboard, "write", lambda reg: None),
                      mock.patch.object(work, "write_presence", lambda sessions: None)):
            patch.start()
            self.addCleanup(patch.stop)

    def sync(self, **kw):
        # -> (exit code, what it printed)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = cli.cmd_sync(arguments(**kw))
        return rc, " ".join(out.getvalue().split())


class NestedRepositoryTests(SyncCase):
    FOLDER = "plans/acme/prototype"

    def nested(self, commit=True):
        inner = self.mac.here / self.FOLDER
        inner.mkdir(parents=True)
        (inner / "README.md").write_text("# Prototype\n")
        _git(inner, "init", "-q", "-b", "main")
        if commit:
            _git(inner, "add", "-A")
            _git(inner, "-c", "user.name=Ana Dev", "-c", "user.email=ana@example.com", "commit", "-qm", "prototype")
        return inner

    def pushed(self) -> str:
        return _git(self.mac.here, "ls-tree", "-r", "origin/main")

    def test_a_nested_repository_is_named_and_never_committed_as_an_empty_link(self):
        for commit in (True, False):  # git refuses to add one with no commit, and with it every other change
            with self.subTest(commit=commit):
                inner = self.nested(commit)
                note = self.mac.here / f"plans/acme/plan-{commit}.md"
                note.write_text("# Plan\n")
                rc, out = self.sync()
                self.assertNotIn("160000", self.pushed())
                self.assertIn(note.name, self.pushed())  # what can be backed up is
                self.assertEqual(rc, 1, out)
                self.assertIn(f"{self.FOLDER} is a git repository of its own", out)
                self.assertIn("not backed up", out)
                self.assertTrue((inner / "README.md").exists())
                self.assertTrue((inner / ".git").exists())
                inner.rename(self.mac.base / f"moved-{commit}")
        self.assertEqual(self.sync()[0], 0)  # moved out: nothing is left to say

    def test_a_link_an_earlier_sync_committed_is_named_with_the_command_that_repairs_it(self):
        inner = self.nested()
        _git(self.mac.here, "add", "-A")
        _git(self.mac.here, "commit", "-qm", "sync")
        rc, out = self.sync()
        self.assertEqual(rc, 1, out)
        self.assertIn(f"rm --cached {self.FOLDER}", out)
        # the repair the message gives backs the files up
        (inner / ".git").rename(self.mac.base / "prototype.git")
        _git(self.mac.here, "rm", "-q", "--cached", self.FOLDER)
        rc, out = self.sync()
        self.assertEqual(rc, 0, out)
        self.assertIn(f"{self.FOLDER}/README.md", self.pushed())

    def test_a_nested_repository_alone_is_no_change_that_waits_for_a_push(self):
        # counted as waiting, it would start a push again and again that can never send it
        self.nested()
        self.assertFalse(cli._waiting(self.mac.here))


class BusySyncTests(SyncCase):
    def test_a_sync_that_finds_another_running_says_who_it_is_and_that_it_did_nothing(self):
        seen = []

        def build(**kw):  # the scheduled sync is at work here: a person runs `dev sync` meanwhile
            if not seen:
                seen.append(None)
                seen[0] = self.sync()
            return {"projects": [], "sessions": [], "issues": []}

        real = core.Lock
        with mock.patch.object(registry, "build", build), \
                mock.patch.object(core, "Lock", lambda name, wait=0: real(name, 0)), scheduled_job():
            self.assertEqual(self.sync(scheduled=True, no_push=True, quiet=True)[0], 0)
        rc, out = seen[0]
        self.assertEqual(rc, 1, out)
        self.assertIn(f"the scheduled sync (process {os.getpid()}", out)
        self.assertIn("this one did nothing", out)
        self.assertIn("run `dev sync` again", out)

    def test_a_background_sync_that_finds_another_running_is_no_failure(self):
        with core.Lock("sync") as held:
            self.assertTrue(held)
            with mock.patch.object(cli, "_SYNC_WAIT", (0, 0), create=True):
                self.assertEqual(self.sync(delay=1, quiet=True)[0], 0)

    def test_a_record_of_a_sync_that_died_names_nobody(self):
        (self.state / "locks").mkdir(parents=True)
        (self.state / "locks" / "sync.json").write_text(json.dumps({"pid": 2 ** 30, "what": "the scheduled sync",
                                                                    "since": time.time() - 60}))
        with core.Lock("sync"), mock.patch.object(cli, "_SYNC_WAIT", (0, 0), create=True):
            rc, out = self.sync()
        self.assertEqual(rc, 1, out)
        self.assertIn("another devkit process holds the sync", out)


class SizeTests(unittest.TestCase):
    # what a sync measures (du): `cached` is the size cache, one project and one worktree, each measured some time ago
    def setUp(self):
        self.mac = TwoMacs()
        self.mac.__enter__()
        self.addCleanup(self.mac.__exit__, None, None, None)
        base = self.mac.base.resolve()
        state = base / "state"
        self.main, self.worktree = base / "acme" / "api", base / "worktrees" / "fix"
        for folder in (self.main, self.worktree, state / "cache"):
            folder.mkdir(parents=True)
        project = {"id": "acme/api", "owner": "acme", "name": "api", "path": str(self.main), "remote": "",
                   "github": None, "git": True, "canonical": str(self.main), "canonical_ok": True, "main": {},
                   "default_branch": "main", "prs_open": [], "note": "projects/acme/api.md", "last_activity": 0,
                   "worktrees": [{"path": str(self.worktree), "branch": "fix/x", "last_activity": 0}]}
        now = time.time()
        (state / "cache" / "sizes.json").write_text(json.dumps({str(self.main): [100, now - 2 * HOUR],
                                                                str(self.worktree): [100, now - 2 * DAY]}))
        for patch in (mock.patch.object(registry, "STATE", state), mock.patch.object(cli, "STATE", state),
                      mock.patch.object(registry, "HANDOFF", self.mac.here),
                      mock.patch.object(registry, "NOTES", self.mac.here / "projects"),
                      mock.patch.object(core, "NOTES", self.mac.here / "projects"),
                      mock.patch.object(registry, "INITIATIVES", self.mac.here / "initiatives"),
                      mock.patch.object(core, "active_cwds", return_value=[]),
                      mock.patch.object(registry, "discover", side_effect=lambda: ([self.main], [], [])),
                      mock.patch.object(registry, "inspect_repo", lambda m, **kw: json.loads(json.dumps(project))),
                      mock.patch.object(registry, "live_sessions", return_value=[]),
                      mock.patch.object(registry, "write_outputs", lambda reg: []),
                      mock.patch.object(dashboard, "write", lambda reg: None),
                      mock.patch.object(work, "write_presence", lambda sessions: None),
                      mock.patch.object(core, "github_user", return_value="ana"),
                      mock.patch("devkit.providers.cached", return_value={})):
            patch.start()
            self.addCleanup(patch.stop)

    def measured(self, call) -> list:
        with mock.patch.object(core, "du_kb", return_value=7) as du:
            call()
        return [c.args[0] for c in du.call_args_list]

    def test_the_scheduled_sync_measures_only_the_sizes_older_than_a_day(self):
        with scheduled_job():
            measured = self.measured(lambda: cli.cmd_sync(arguments(scheduled=True, no_push=True, quiet=True)))
        self.assertEqual(measured, [str(self.worktree)])

    def test_a_sync_run_by_hand_measures_no_size(self):
        self.assertEqual(self.measured(lambda: cli.cmd_sync(arguments(no_push=True, quiet=True))), [])

    def test_the_nightly_cleanup_uses_the_sizes_measured_that_day(self):
        args = argparse.Namespace(apply=False, verbose=False, yes=False, auto_only=False)
        plan = {"actions": [], "notes": [], "reclaimable_kb": 0}
        with mock.patch.object(cli.gc, "plan", return_value=plan), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(self.measured(lambda: cli._gc_unattended(args)), [str(self.worktree)])


if __name__ == "__main__":
    unittest.main()
