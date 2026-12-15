# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""The projects map's git reads (registry.GitReads): a read whose answer depends only on a repository's refs, HEADs,
config and objects is answered from a cache while none of them changed, and read again from git as soon as one did;
a working tree's state (git status) is read every time, and a refresh reads everything again. Temporary repositories
with a local bare origin; devkit's state and handoff repository in a temp folder; no process works anywhere and
nothing reaches GitHub. Run: python3 -m unittest tests.test_registry_reads -v"""
import contextlib
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)

from devkit import audit, core, registry, work  # noqa: E402

ISOLATE = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "Ana Dev",
           "GIT_AUTHOR_EMAIL": "ana@example.com", "GIT_COMMITTER_NAME": "Ana Dev",
           "GIT_COMMITTER_EMAIL": "ana@example.com"}


def git(cwd, *args):
    rc, out, err = core.sh(["git", "-C", str(cwd), *args], timeout=60)
    if rc != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {err or out}")
    return out


class RepoSandbox(unittest.TestCase):
    # The repository `widget` on main, pushed to a bare origin.
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(core.real(tmp.name))
        state, handoff = self.root / "state", self.root / "handoff"
        for patch in (mock.patch.object(core, "STATE", state), mock.patch.object(registry, "STATE", state),
                      mock.patch.object(core, "HANDOFF", handoff), mock.patch.object(registry, "HANDOFF", handoff),
                      mock.patch.object(core, "NOTES", handoff / "projects"),
                      mock.patch.object(registry, "NOTES", handoff / "projects"),
                      mock.patch.object(work, "HANDOFF", handoff), mock.patch.object(work, "ITEMS", handoff / "items"),
                      mock.patch.object(audit, "AUDIT", state / "audit"),
                      mock.patch.object(core, "CLAUDE_HOME", self.root / ".claude"),
                      mock.patch.dict(core.GIT_ENV, ISOLATE),
                      mock.patch.object(core, "active_cwds", return_value=[])):
            patch.start()
            self.addCleanup(patch.stop)
        self.n = 0
        self.origin = self.root / "origin.git"
        git(self.root, "init", "-q", "--bare", "-b", "main", str(self.origin))
        self.repo = self.root / "widget"
        git(self.root, "init", "-q", "-b", "main", str(self.repo))
        git(self.repo, "remote", "add", "origin", str(self.origin))
        self.commit(self.repo, "chore: start the widget")
        git(self.repo, "push", "-q", "-u", "origin", "main")
        git(self.repo, "remote", "set-head", "origin", "main")

    def commit(self, where, msg):
        self.n += 1
        (where / f"f{self.n}.txt").write_text(msg + "\n")
        git(where, "add", "-A")
        git(where, "commit", "-q", "-m", msg)
        return git(where, "rev-parse", "HEAD")

    def worktree(self, branch):
        path = self.root / ("wt-" + branch.replace("/", "-"))
        git(self.repo, "worktree", "add", "-q", "-b", branch, str(path), "main")
        return path

    @contextlib.contextmanager
    def processes(self):
        """The git commands run inside the block, each as its arguments after `-C <folder>`."""
        ran, real = [], core.sh

        def spy(args, *a, **kw):
            args = [str(x) for x in args]
            if args[:1] == ["git"]:
                ran.append(args[3:] if args[1:2] == ["-C"] else args[1:])
            return real(args, *a, **kw)
        with mock.patch.object(core, "sh", spy):
            yield ran

    def read(self, *args, where=None):
        """One read through a fresh GitReads of the repository, saved as the projects map saves it."""
        reads = registry.GitReads(self.repo)
        got = reads.git(where or self.repo, *args)
        reads.save()
        return got


class CachedReadTests(RepoSandbox):
    def test_a_read_is_answered_from_the_cache_until_a_commit_moves_the_branch(self):
        first = self.read("rev-parse", "HEAD")
        with self.processes() as ran:
            again = self.read("rev-parse", "HEAD")
        self.assertEqual(again, first)
        self.assertEqual(ran, [])
        new = self.commit(self.repo, "feat: more")
        with self.processes() as ran:
            got = self.read("rev-parse", "HEAD")
        self.assertEqual(got, (0, new, ""))
        self.assertEqual(ran, [["rev-parse", "HEAD"]])

    def test_a_switch_in_a_worktree_makes_its_reads_fresh(self):
        wt = self.worktree("feat/search")
        self.assertEqual(self.read("branch", "--show-current", where=wt)[1], "feat/search")
        git(wt, "switch", "-q", "-c", "feat/filters")
        self.assertEqual(self.read("branch", "--show-current", where=wt)[1], "feat/filters")

    def test_a_fetch_that_moves_a_remote_branch_makes_the_reads_fresh(self):
        self.assertEqual(self.read("rev-list", "--count", "HEAD..origin/main")[1], "0")
        other = self.root / "other"
        git(self.root, "clone", "-q", str(self.origin), str(other))
        self.commit(other, "feat: from another clone")
        git(other, "push", "-q", "origin", "main")
        git(self.repo, "fetch", "-q", "origin")
        self.assertEqual(self.read("rev-list", "--count", "HEAD..origin/main")[1], "1")

    def test_a_branch_deleted_from_the_packed_refs_makes_the_reads_fresh(self):
        git(self.repo, "branch", "old")
        git(self.repo, "pack-refs", "--all")
        self.assertEqual(self.read("rev-parse", "--verify", "-q", "refs/heads/old")[0], 0)
        git(self.repo, "branch", "-q", "-D", "old")
        self.assertEqual(self.read("rev-parse", "--verify", "-q", "refs/heads/old")[0], 1)

    def test_a_changed_remote_url_makes_the_config_read_fresh(self):
        self.assertEqual(self.read("config", "--get", "remote.origin.url")[1], str(self.origin))
        git(self.repo, "remote", "set-url", "origin", "https://github.com/acme/widget.git")
        self.assertEqual(self.read("config", "--get", "remote.origin.url")[1], "https://github.com/acme/widget.git")

    def test_a_branch_that_moves_while_the_reads_run_is_not_answered_from_them_later(self):
        reads = registry.GitReads(self.repo)
        reads.git(self.repo, "rev-parse", "HEAD")
        new = self.commit(self.repo, "feat: while the map was built")
        reads.save()
        self.assertEqual(self.read("rev-parse", "HEAD")[1], new)


class BuildTests(RepoSandbox):
    def layout(self):
        """A dev root holding one clone, acme/widget; the map's discovery reads it."""
        dev = self.root / "Development"
        git(self.root, "clone", "-q", str(self.origin), str(dev / "acme" / "widget"))
        for patch in (mock.patch.object(registry, "DEV", dev), mock.patch.object(registry, "LOCAL", dev / "_local"),
                      mock.patch.object(registry, "WT_ROOT", dev / ".worktrees")):
            patch.start()
            self.addCleanup(patch.stop)
        return dev

    def test_the_scan_of_working_folders_ends_before_the_map_runs_git_so_its_own_git_is_no_session(self):
        self.layout()
        started = threading.Event()
        during = []

        def scan():  # as lsof does, it sees every process that runs while it runs; once per process, as core keeps it
            if not during:
                during.append(started.wait(0.5))
            return []
        with self.processes() as ran, mock.patch.object(core, "active_cwds", scan), \
                mock.patch.object(core, "sh", self.watching(started)):
            registry.build(with_prs=False)
        self.assertEqual(during, [False])
        self.assertIn("status", [r[0] for r in ran])

    def watching(self, started):
        real = core.sh

        def sh(args, *a, **kw):
            if [str(x) for x in args[:1]] == ["git"]:
                started.set()
            return real(args, *a, **kw)
        return sh

    def test_a_map_drops_the_kept_answers_of_a_repository_no_longer_on_this_mac(self):
        dev = self.layout()
        cache = registry.STATE / "cache" / "git"
        cache.mkdir(parents=True)
        gone = cache / "0123456789abcdef01234567.json"
        gone.write_text('{"version": 1, "reads": {}}')
        os.utime(gone, (1_700_000_000, 1_700_000_000))
        reg = registry.build(with_prs=False)
        self.assertEqual([p["path"] for p in reg["projects"] if p.get("path")], [str(dev / "acme" / "widget")])
        self.assertFalse(gone.exists())
        self.assertEqual(len(list(cache.glob("*.json"))), 1)


class InspectionTests(RepoSandbox):
    def test_a_second_inspection_reads_only_the_working_trees_and_still_sees_an_edit(self):
        wt = self.worktree("feat/search")
        self.commit(wt, "feat: search")
        registry.inspect_repo(self.repo, with_prs=False)
        (self.repo / "f1.txt").write_text("edited after the first inspection\n")
        (wt / "notes.txt").write_text("new\n")
        with self.processes() as ran:
            p = registry.inspect_repo(self.repo, with_prs=False)
        self.assertEqual([r[0] for r in ran], ["status", "status"])
        self.assertEqual((p["main"]["modified"], p["main"]["untracked"]), (1, 0))
        w = p["worktrees"][0]
        self.assertEqual((w["branch"], w["modified"], w["untracked"], w["unpushed"]), ("feat/search", 0, 1, 1))
        self.assertEqual(w["last_commit"], "feat: search")

    def test_a_refresh_reads_every_answer_from_git_again_and_keeps_them_for_the_next_map(self):
        registry.inspect_repo(self.repo, with_prs=False)
        with self.processes() as ran:
            p = registry.inspect_repo(self.repo, with_prs=False, refresh_prs=True)
        self.assertIn("log", [r[0] for r in ran])
        self.assertIn("for-each-ref", [r[0] for r in ran])
        self.assertEqual(p["main"]["last_commit"], "chore: start the widget")
        with self.processes() as ran:
            registry.inspect_repo(self.repo, with_prs=False)
        self.assertEqual([r[0] for r in ran], ["status"])


if __name__ == "__main__":
    unittest.main()
