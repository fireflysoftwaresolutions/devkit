# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# `dev sync` when a file it writes cannot be written: a folder of the handoff repository that is read-only, or a full
# disk. registry.write_outputs writes every other note and map, says which file it could not write and why, and the
# sync goes on to commit and push what this Mac already has, instead of stopping at the first such file with a crash.
# A real handoff repository in a temporary folder with devkit's state, notes and work items there too; nothing is
# pushed and no background sync starts.
#
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_sync_unwritable
import argparse
import contextlib
import errno
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE / "lib"))
sys.path.insert(0, str(TREE / "tests"))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)

from devkit import audit, cli, core, registry, work  # noqa: E402
from devkit.core import git  # noqa: E402
from test_work import TwoMacs, _git  # noqa: E402


@unittest.skipIf(os.geteuid() == 0, "root writes every folder")
class UnwritableOutputTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(core.real(tmp.name))
        state, self.handoff = root / "state", root / "handoff"
        from devkit import canary
        for patch in (mock.patch.object(core, "STATE", state), mock.patch.object(registry, "STATE", state),
                      mock.patch.object(core, "HANDOFF", self.handoff),
                      mock.patch.object(registry, "HANDOFF", self.handoff),
                      mock.patch.object(core, "NOTES", self.handoff / "projects"),
                      mock.patch.object(registry, "NOTES", self.handoff / "projects"),
                      mock.patch.object(registry, "INITIATIVES", self.handoff / "initiatives"),
                      mock.patch.object(work, "HANDOFF", self.handoff),
                      mock.patch.object(work, "ITEMS", self.handoff / "items"),
                      mock.patch.object(work, "SESSIONS", self.handoff / "sessions"),
                      mock.patch.object(work, "request_sync", lambda *a, **k: False),
                      mock.patch.object(audit, "AUDIT", state / "audit"),
                      mock.patch.object(canary, "summary_line", return_value="Claude 9/10 (90%)")):
            patch.start()
            self.addCleanup(patch.stop)
        git(root, "init", "-q", "-b", "main", str(self.handoff))
        for pid in ("acme/weave", "beta/loom"):  # two notes, in folders of their own
            note = self.handoff / "projects" / f"{pid}.md"
            note.parent.mkdir(parents=True)
            note.write_text(f"# {pid}\n")
        self.locked = self.handoff / "projects" / "beta"

    def reg(self) -> dict:
        projects = registry.note_only_projects(set())
        for p in projects:
            p["last_activity"] = 1794900000 - 7200
        return {"host": "mbp", "generated": 1794900000.0, "issues": [], "projects": projects, "sessions": []}

    def write(self, reg: dict):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            changed = registry.write_outputs(reg)
        return changed, err.getvalue()

    def test_a_note_in_a_read_only_folder_leaves_the_other_files_written_and_is_named(self):
        # beta/loom's folder is read-only: acme/weave's note, the task list and the projects map are written all the
        # same, and the warning names the note it could not write and why.
        reg = self.reg()
        self.locked.chmod(0o555)
        self.addCleanup(self.locked.chmod, 0o755)
        changed, said = self.write(reg)
        self.assertIn("projects/acme/weave.md", changed)
        self.assertIn("TASKS.md", changed)
        self.assertIn("PROJECTS.md", changed)
        self.assertNotIn("projects/beta/loom.md", changed)
        self.assertIn(registry.TASKS_START, (self.handoff / "projects" / "acme" / "weave.md").read_text())
        self.assertEqual((self.locked / "loom.md").read_text(), "# beta/loom\n")
        self.assertIn("projects/beta/loom.md", said)
        self.assertIn("Permission denied", said)

    def test_a_full_disk_stops_no_sync_and_says_so(self):
        # No file can be written (the disk is full): write_outputs returns what it wrote (nothing) instead of raising,
        # and says how many files could not be written and why.
        reg = self.reg()

        def full(*a, **k):
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
        with mock.patch.object(core, "replace_text", full):
            changed, said = self.write(reg)
        self.assertEqual([c for c in changed if c != ".gitignore"], [])
        self.assertIn("No space left on device", said)
        self.assertRegex(said, r"\b[4-9] file\(s\)|\b\d\d+ file\(s\)")


def left_lock(root: Path) -> Path:
    # the index lock of a git that is still writing, or that was killed a moment ago: git refuses every add and commit
    lock = root / ".git" / "index.lock"
    lock.write_text("")
    return lock


class CommitFailureTests(unittest.TestCase):
    # The handoff commit itself fails (git cannot write its index: a full disk, another git's lock). It said nothing to
    # commit, so the sync printed its line and recorded nothing while the changes stayed on this Mac uncommitted.
    def test_a_handoff_commit_that_git_refuses_is_said_and_recorded(self):
        with TwoMacs() as macs:
            note = macs.here / "projects" / "acme" / "api.md"
            note.parent.mkdir(parents=True)
            note.write_text("# acme/api\n")
            left_lock(macs.here)
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                cli.commit_push(quiet=False, urgent=True)
            self.assertIn("could not be committed", err.getvalue())
            self.assertIn("index.lock", err.getvalue())
            record = core.read_json(work.push_failed_file(), {})
            self.assertIn("could not be committed", record.get("error", ""))
            self.assertIn("??", _git(macs.here, "status", "--porcelain"))  # the change waits for the next sync

    def test_a_quiet_sync_records_the_failed_commit_without_a_word(self):
        with TwoMacs() as macs:
            (macs.here / "TASKS.md").write_text("# Tasks\n")
            left_lock(macs.here)
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                cli.commit_push(quiet=True, urgent=True)
            self.assertEqual(err.getvalue(), "")
            self.assertIn("could not be committed", core.read_json(work.push_failed_file(), {}).get("error", ""))


class LastSyncRecordTests(unittest.TestCase):
    # After it committed and pushed, the sync records when it ran (STATE/last-sync.json). A state folder that cannot
    # take that file (read-only, a full disk) ended a complete sync in a crash.
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        from devkit import dashboard
        for patch in (mock.patch.object(core, "STATE", root / "state"), mock.patch.object(cli, "STATE", root / "state"),
                      mock.patch.object(core, "HANDOFF", root / "handoff"),
                      mock.patch.object(registry, "STATE", root / "state"),
                      mock.patch.object(registry, "HANDOFF", root / "handoff"),
                      mock.patch.object(core, "CONFIG_FILE", root / "config.json"),
                      mock.patch.object(core, "active_cwds", return_value=[]),
                      mock.patch.object(registry, "build", lambda **kw: {"projects": [], "sessions": [],
                                                                          "issues": []}),
                      mock.patch.object(registry, "write_outputs", lambda reg: []),
                      mock.patch.object(dashboard, "write", lambda reg: None),
                      mock.patch.object(work, "write_presence", lambda sessions: None),
                      mock.patch.object(cli, "_sync_handoff", lambda a: "pushed")):
            patch.start()
            self.addCleanup(patch.stop)
        (root / "state").mkdir()
        self.record = root / "state" / "last-sync.json"

    def test_a_sync_whose_record_cannot_be_written_still_ends_well(self):
        self.record.mkdir()  # a folder in its place: the write fails as on a read-only folder or a full disk
        a = argparse.Namespace(session=None, finish=False, offline=True, scheduled=False, no_push=False, quiet=True,
                               renew=None, delay=0, flush_at=0)
        self.assertEqual(cli.cmd_sync(a), 0)


class CrashWithoutStorageTests(unittest.TestCase):
    # A `dev` command crashes while devkit cannot store the report (its state folder is read-only, the disk is full):
    # the developer read only that the report could not be stored, never what went wrong.
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        from devkit import bugs
        self.bugs = bugs
        for p in (mock.patch.object(bugs, "BUGS", self.root / "bugs"),
                  mock.patch.object(bugs, "CRASHES", self.root / "crashes"),
                  mock.patch.object(bugs, "install_channel", lambda: "release")):
            p.start()
            self.addCleanup(p.stop)
        self.root.chmod(0o500)  # nothing can be created below it
        self.addCleanup(self.root.chmod, 0o700)

    def crash(self, exc) -> str:
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(self.bugs.handle_crash(["sync"], exc), 70)
        return err.getvalue()

    def test_the_crash_says_what_failed_when_no_report_can_be_stored(self):
        said = self.crash(PermissionError(errno.EACCES, os.strerror(errno.EACCES), "/Users/ana/state/last-sync.json"))
        self.assertIn("PermissionError", said)
        self.assertIn("dev sync", said)
        self.assertIn("Permission denied", said)
        self.assertIn("last-sync.json", said)
        self.assertNotIn("Traceback", said)

    def test_the_crash_never_shows_the_raw_message_of_an_error_that_is_no_os_error(self):
        said = self.crash(KeyError("'api_password' is not in the map"))
        self.assertIn("KeyError", said)
        self.assertNotIn("password", said)


if __name__ == "__main__":
    unittest.main()
