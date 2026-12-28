#!/usr/bin/env python3
# Crew members who work in one checkout share one git index. `dev commit` in a crew lane commits only the staged files
# inside the lane's step scope and leaves the other staged files exactly as they were, for their owner (lesson
# L-g1ha6djvhfp: a fix commit carried the Technical writer's staged files). The main session and `dev commit <paths>`
# behave as before. Every test works on a temporary repository with devkit's state in a temp folder, git's global and
# system config switched off, and fixed commit dates.

import argparse
import contextlib
import io
import json
import os
import shlex
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)

from devkit import core, gitx, progress  # noqa: E402

ISOLATE = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "Ana Dev",
           "GIT_AUTHOR_EMAIL": "ana@example.com", "GIT_COMMITTER_NAME": "Ana Dev",
           "GIT_COMMITTER_EMAIL": "ana@example.com", "GIT_AUTHOR_DATE": "2026-11-08T12:00:00Z",
           "GIT_COMMITTER_DATE": "2026-11-08T12:00:00Z"}
SID = "s-lanes"
KEY, GHOST, HELPER = "a-keymaker", "a-ghost", "a-helper"  # the lanes' agent ids
BRANCH = "fix/commit-lanes"
CAUSE = "the reader read its rules file again on every call"  # a fix commit names its root cause


def _parser():
    ap = argparse.ArgumentParser(prog="dev")
    sp = ap.add_subparsers(dest="cmd")

    def add(name, fn, help_):
        p = sp.add_parser(name, help=help_)
        p.set_defaults(fn=fn)
        return p

    gitx.register(add)
    return ap


PARSER = _parser()


def git(cwd, *args):
    rc, out, err = core.sh(["git", "-C", str(cwd), *args], timeout=60)
    if rc != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {err or out}")
    return out


class Lanes(unittest.TestCase):
    # One checkout on a fix branch; a run in which the Security engineer's lane owns lib/** and the Technical writer's
    # lane owns plugin/commands/**, and an ad-hoc helper has no scope.
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        state = self.root / "state"
        self.saved = (core.STATE, core.HANDOFF, progress.RUNS, progress.SESSIONS, progress.CALLS,
                      {k: core.GIT_ENV.get(k) for k in [*ISOLATE, "GIT_INDEX_FILE"]}, os.getcwd())
        core.STATE = state
        core.HANDOFF = self.root / "handoff"
        progress.RUNS, progress.SESSIONS, progress.CALLS = state / "runs", state / "sessions", state / "calls"
        core.GIT_ENV.update(ISOLATE)
        core.GIT_ENV.pop("GIT_INDEX_FILE", None)
        env = {k: v for k, v in os.environ.items() if k not in ("DEVKIT_FROM_AGENT", "GIT_INDEX_FILE")}
        env["DEVKIT_SESSION"] = f"claude:{SID}"
        self.env = mock.patch.dict(os.environ, env, clear=True)
        self.env.start()
        self.repo = self.root / "widget"
        git(self.root, "init", "-q", "-b", "main", str(self.repo))
        for rel, text in (("README.md", "# widget\n"), ("lib/rules.py", "RULES = 1\n"), ("lib/old.py", "OLD = 1\n"),
                          ("plugin/commands/ship.md", "# Ship\n")):
            self.write(rel, text)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "chore: start")
        git(self.repo, "switch", "-q", "-c", BRANCH)
        progress.RUNS.mkdir(parents=True)
        run = {"v": 2, "agent": "claude", "session": SID, "goal": "Hotfix", "state": "running", "intervals": [],
               "plan": [{"name": "rules", "owner": KEY, "state": "running", "scope": ["lib/**"]},
                        {"name": "docs", "owner": GHOST, "state": "running", "scope": ["plugin/commands/**"]}],
               "agents": {KEY: {"persona": "The Keymaker", "state": "running", "parent": "main"},
                          GHOST: {"persona": "Ghost", "state": "running", "parent": "main"},
                          HELPER: {"label": "general-purpose", "state": "running", "parent": "main"}}}
        (progress.RUNS / f"claude-{SID}.json").write_text(json.dumps(run))
        os.chdir(self.repo)

    def tearDown(self):
        self.env.stop()
        core.STATE, core.HANDOFF, progress.RUNS, progress.SESSIONS, progress.CALLS, env, cwd = self.saved
        for k, v in env.items():
            if v is None:
                core.GIT_ENV.pop(k, None)
            else:
                core.GIT_ENV[k] = v
        os.chdir(cwd)
        self.tmp.cleanup()

    def write(self, rel, text):
        p = self.repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    def dev(self, who, *argv):
        """`dev <argv>` as the shell call of `who` (a lane's agent id, or main): the call ledger holds it while it
        runs, as the hooks record it, and DEVKIT_FROM_AGENT is not set (`dev commit` is not a routed lane call)."""
        argv = [str(x) for x in argv]
        calls = progress.CALLS / SID
        calls.mkdir(parents=True, exist_ok=True)
        entry = calls / "toolu_1.json"
        entry.write_text(json.dumps({"tool_use_id": "toolu_1", "caller": who, "ts": time.time(), "ttl": 3600,
                                     "cmd": "dev " + " ".join(shlex.quote(x) for x in argv)}))
        out, err = io.StringIO(), io.StringIO()
        try:
            with mock.patch.object(sys, "argv", ["dev", *argv]), contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
                a = PARSER.parse_args(argv)
                rc = a.fn(a)
        finally:
            entry.unlink()
        return rc, out.getvalue(), err.getvalue()

    def committed(self):
        """HEAD's changes as {(status, path)}."""
        out = git(self.repo, "show", "--name-status", "--no-renames", "--format=", "HEAD")
        return {tuple(ln.split("\t", 1)) for ln in out.splitlines() if ln.strip()}

    def staged(self):
        return git(self.repo, "diff", "--cached", "--name-only").splitlines()

    def entries(self, *paths):
        """The shared index's entries for these paths (mode, blob, stage, path)."""
        return git(self.repo, "ls-files", "-s", "--", *paths)

    def ghost_stages(self):
        """The Technical writer stages a changed and a new file of their step."""
        self.write("plugin/commands/ship.md", "# Ship\n\nPush once.\n")
        self.write("plugin/commands/new.md", "# New\n")
        git(self.repo, "add", "plugin/commands/ship.md", "plugin/commands/new.md")
        return self.entries("plugin/commands/ship.md", "plugin/commands/new.md")


class LaneCommitTests(Lanes):
    def test_a_lane_commits_only_its_staged_files_and_the_other_lane_keeps_its_own_staged(self):
        theirs = self.ghost_stages()
        self.write("lib/rules.py", "RULES = 2\n")
        git(self.repo, "add", "lib/rules.py")
        git(self.repo, "rm", "-q", "lib/old.py")
        self.write("lib/rules.py", "RULES = 3  # not staged yet\n")
        rc, out, err = self.dev(KEY, "commit", "-m", "fix(rules): read the rules once", "--cause", CAUSE)
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.committed(), {("M", "lib/rules.py"), ("D", "lib/old.py")})
        self.assertEqual(git(self.repo, "show", "HEAD:lib/rules.py"), "RULES = 2")  # what was staged, not the edit
        self.assertEqual(sorted(self.staged()), ["plugin/commands/new.md", "plugin/commands/ship.md"])
        self.assertEqual(self.entries("plugin/commands/ship.md", "plugin/commands/new.md"), theirs)
        self.assertIn("plugin/commands/ship.md", out)
        self.assertIn("plugin/commands/new.md", out)

    def test_a_hook_that_restages_a_lane_file_leaves_no_staged_revert_in_the_shared_index(self):
        hook = self.repo / ".git" / "hooks" / "pre-commit"
        hook.write_text("#!/bin/sh\nprintf 'RULES = 9\\n' > lib/rules.py\ngit add lib/rules.py\n")
        hook.chmod(0o755)
        theirs = self.ghost_stages()
        self.write("lib/rules.py", "RULES = 2\n")
        git(self.repo, "add", "lib/rules.py")
        rc, out, err = self.dev(KEY, "commit", "-m", "fix(rules): read the rules once", "--cause", CAUSE)
        self.assertEqual(rc, 0, err)
        self.assertEqual(git(self.repo, "show", "HEAD:lib/rules.py"), "RULES = 9")  # the hook's fix was committed
        self.assertEqual(sorted(self.staged()), ["plugin/commands/new.md", "plugin/commands/ship.md"])
        self.assertEqual(self.entries("plugin/commands/ship.md", "plugin/commands/new.md"), theirs)

    def test_a_lane_with_nothing_of_its_own_staged_is_refused_and_nothing_moves(self):
        theirs = self.ghost_stages()
        head = git(self.repo, "rev-parse", "HEAD")
        with mock.patch.dict(os.environ, {"DEVKIT_FROM_AGENT": KEY}):
            rc, out, err = self.dev(KEY, "commit", "-m", "fix(rules): read the rules once", "--cause", CAUSE)
        self.assertEqual(rc, 2, out + err)
        self.assertIn("lib/**", err)  # the scope it looked in
        self.assertIn("plugin/commands/ship.md", err)  # what it left, and why
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), head)
        self.assertEqual(self.entries("plugin/commands/ship.md", "plugin/commands/new.md"), theirs)

    def test_a_lane_without_a_scope_is_refused_and_told_to_name_its_paths(self):
        self.ghost_stages()
        head = git(self.repo, "rev-parse", "HEAD")
        rc, out, err = self.dev(HELPER, "commit", "-m", "fix(rules): read the rules once", "--cause", CAUSE)
        self.assertEqual(rc, 2, out + err)
        self.assertIn("<paths>", err)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), head)
        self.assertEqual(sorted(self.staged()), ["plugin/commands/new.md", "plugin/commands/ship.md"])

    def test_all_in_a_lane_stages_only_the_tracked_changes_inside_its_scope(self):
        self.write("plugin/commands/ship.md", "# Ship\n\nDraft.\n")  # the Technical writer's unstaged work
        self.write("lib/rules.py", "RULES = 2\n")
        rc, out, err = self.dev(KEY, "commit", "-a", "-m", "fix(rules): read the rules once", "--cause", CAUSE)
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.committed(), {("M", "lib/rules.py")})
        self.assertEqual(self.staged(), [])  # their change was not staged for them
        self.assertEqual(git(self.repo, "diff", "--name-only"), "plugin/commands/ship.md")

    def lanes_took_their_steps(self, **ghost):
        """The lanes hold their steps' files, as a run records them once a lane takes its step (progress._take_step);
        `ghost`: more of the Technical writer's lane (its state, its last activity)."""
        f = progress.RUNS / f"claude-{SID}.json"
        run = json.loads(f.read_text())
        run["agents"][KEY]["scope"] = ["lib/**"]
        run["agents"][GHOST].update(scope=["plugin/commands/**"], **ghost)
        f.write_text(json.dumps(run))

    def staged_by_both(self):
        """The Technical writer stages its files; the main session stages the README."""
        theirs = self.ghost_stages()
        self.write("README.md", "# widget\n\nTwo lanes.\n")
        git(self.repo, "add", "README.md")
        return theirs

    # The main session committed the whole shared index, so a commit there took the staged files of a lane still at
    # work. While a lane works, its staged files stay staged for it: the commit names them and their owner, and naming
    # the paths is the way to commit them on purpose.
    def test_the_main_session_leaves_a_working_lanes_staged_files_unless_it_names_them_or_the_lane_ended(self):
        self.lanes_took_their_steps()
        theirs = self.staged_by_both()
        head = git(self.repo, "rev-parse", "HEAD")
        for argv in (("commit", "-m", "docs: describe the two lanes"), ("commit", "-a", "-m", "docs: describe it")):
            with self.subTest(argv=argv):
                rc, out, err = self.dev("main", *argv)
                self.assertEqual(rc, 2, out + err)
                for path in ("plugin/commands/ship.md", "plugin/commands/new.md"):
                    self.assertIn(path, err)
                self.assertIn("Ghost", err)
                self.assertIn("<paths>", err)
                self.assertEqual(git(self.repo, "rev-parse", "HEAD"), head)
                self.assertEqual(self.entries("plugin/commands/ship.md", "plugin/commands/new.md"), theirs)
        rc, out, err = self.dev("main", "commit", "-m", "docs: describe the two lanes", "README.md")
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.committed(), {("M", "README.md")})
        self.assertEqual(self.entries("plugin/commands/ship.md", "plugin/commands/new.md"), theirs)
        rc, out, err = self.dev("main", "commit", "-m", "docs: add the ship command", "plugin/commands/ship.md",
                                "plugin/commands/new.md")
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.committed(), {("M", "plugin/commands/ship.md"), ("A", "plugin/commands/new.md")})
        # once the lane ended or went stale, its files are nobody's: the main session commits them as before
        for ghost in ({"state": "done"}, {"started": time.time() - 7 * 86400, "last_seen": time.time() - 7 * 86400}):
            with self.subTest(ghost=sorted(ghost)):
                git(self.repo, "reset", "-q", "--hard", head)
                self.lanes_took_their_steps(**ghost)
                self.staged_by_both()
                rc, out, err = self.dev("main", "commit", "-m", "docs: describe the two lanes")
                self.assertEqual(rc, 0, err)
                self.assertEqual(self.committed(), {("M", "README.md"), ("M", "plugin/commands/ship.md"),
                                                    ("A", "plugin/commands/new.md")})
                self.assertEqual(self.staged(), [])

    # A commit while the checkout is in the middle of a revert, cherry-pick, merge or rebase finishes it: git drops
    # REVERT_HEAD after any commit, makes a merge commit while MERGE_HEAD is there, and puts the commit inside the
    # rebase. dev commit cannot tell who started it, so it refuses and leaves it, and what it staged, as it was.
    def test_a_commit_refuses_while_a_revert_cherry_pick_or_merge_is_in_progress_and_leaves_it(self):
        git(self.repo, "switch", "-q", "-c", "side")
        self.write("plugin/commands/side.md", "# Side\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "docs: add the side page")
        git(self.repo, "switch", "-q", "-c", "pick", BRANCH)
        self.write("plugin/commands/ship.md", "# Ship\n\nPick.\n")
        git(self.repo, "commit", "-q", "-am", "docs: say pick")
        git(self.repo, "switch", "-q", BRANCH)
        self.write("plugin/commands/ship.md", "# Ship\n\nPush once.\n")
        git(self.repo, "commit", "-q", "-am", "docs: say push once")
        ops = {"revert": (["revert", "--no-commit", "HEAD"], "REVERT_HEAD"),
               "cherry-pick": (["cherry-pick", "pick"], "CHERRY_PICK_HEAD"),  # stops on the ship.md conflict
               "merge": (["merge", "--no-commit", "--no-ff", "-q", "side"], "MERGE_HEAD")}
        commits = {"a lane": (KEY, []), "named paths": (KEY, ["lib/rules.py"]), "the main session": ("main", [])}
        head = git(self.repo, "rev-parse", "HEAD")
        for op, (start, marker) in ops.items():
            for how, (who, paths) in commits.items():
                with self.subTest(op=op, commit=how):
                    core.sh(["git", "-C", str(self.repo), *start], timeout=60)  # the Technical writer's lane
                    self.assertTrue((self.repo / ".git" / marker).exists(), f"git {op} left no {marker}")
                    self.write("lib/rules.py", "RULES = 2\n")
                    git(self.repo, "add", "lib/rules.py")
                    staged = git(self.repo, "ls-files", "-s")
                    try:
                        rc, out, err = self.dev(who, "commit", "-m", "fix(rules): read the rules once", "--cause",
                                                CAUSE, *paths)
                        self.assertEqual(rc, 2, out + err)
                        self.assertIn(f"{op} in progress", err)
                        self.assertIn(f"git {op} --continue", err)  # how its owner finishes it
                        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), head)
                        self.assertTrue((self.repo / ".git" / marker).exists(), f"{marker} was removed")
                        self.assertEqual(git(self.repo, "ls-files", "-s"), staged)  # nothing staged or unstaged
                    finally:
                        core.sh(["git", "-C", str(self.repo), op, "--abort"], timeout=60)
                        git(self.repo, "reset", "-q", "--hard", head)

    def test_a_commit_or_a_wip_save_refuses_while_a_rebase_is_stopped(self):
        git(self.repo, "switch", "-q", "main")
        self.write("README.md", "# widget\n\nMain.\n")
        git(self.repo, "commit", "-q", "-am", "docs: main's readme")
        git(self.repo, "switch", "-q", BRANCH)
        self.write("README.md", "# widget\n\nBranch.\n")
        git(self.repo, "commit", "-q", "-am", "docs: the branch's readme")
        rc, _, _ = core.sh(["git", "-C", str(self.repo), "rebase", "main"], timeout=60)
        self.assertNotEqual(rc, 0)  # stopped on the README conflict
        stopped = git(self.repo, "rev-parse", "HEAD")
        self.write("lib/rules.py", "RULES = 2\n")
        git(self.repo, "add", "lib/rules.py")
        for argv in (["commit", "-m", "fix(rules): read the rules once", "--cause", CAUSE], ["commit", "--wip"]):
            with self.subTest(argv=argv[:2]):
                rc, out, err = self.dev(KEY, *argv)
                self.assertEqual(rc, 2, out + err)
                self.assertIn("rebase in progress", err)
                self.assertIn("dev rebase --continue", err)
                self.assertEqual(git(self.repo, "rev-parse", "HEAD"), stopped)
                self.assertTrue((self.repo / ".git" / "rebase-merge").is_dir())

    def test_named_paths_in_a_lane_commit_exactly_those_paths_as_before(self):
        # unchanged behavior, kept by the change: named paths are committed even outside the lane's scope
        theirs = self.ghost_stages()
        self.write("lib/rules.py", "RULES = 2\n")
        self.write("README.md", "# widget\n\nNamed.\n")
        rc, out, err = self.dev(KEY, "commit", "-m", "fix(rules): read the rules once", "--cause", CAUSE, "lib/rules.py",
                                 "README.md")
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.committed(), {("M", "lib/rules.py"), ("M", "README.md")})
        self.assertEqual(self.entries("plugin/commands/ship.md", "plugin/commands/new.md"), theirs)

    def test_a_commit_two_lanes_typed_alike_is_refused_with_what_to_do_and_nothing_moves(self):
        # the open calls of two members hold this very command and no lane mark says whose it is: devkit acts as
        # neither, and says so as a refusal with the way out, not as a crash of its own
        theirs = self.ghost_stages()
        self.write("lib/rules.py", "RULES = 2\n")
        git(self.repo, "add", "lib/rules.py")
        head = git(self.repo, "rev-parse", "HEAD")
        argv = ["commit", "-m", "fix(rules): read the rules once", "--cause", CAUSE]
        twin = progress.CALLS / SID / "toolu_2.json"
        twin.parent.mkdir(parents=True, exist_ok=True)
        twin.write_text(json.dumps({"tool_use_id": "toolu_2", "caller": GHOST, "ts": time.time(), "ttl": 3600,
                                    "cmd": "dev " + " ".join(shlex.quote(x) for x in argv)}))
        rc, out, err = self.dev(KEY, *argv)
        self.assertEqual(rc, 2, out + err)
        self.assertIn("Keymaker", err)
        self.assertIn("Ghost", err)
        self.assertIn("as a command of its own", err)
        self.assertNotIn("<paths>", err)  # the form that checks no lane's scope is no way out for an unknown caller
        self.assertIn("dev crew owner", err)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), head)
        self.assertEqual(self.entries("plugin/commands/ship.md", "plugin/commands/new.md"), theirs)
        self.assertIn("lib/rules.py", self.staged())

    def test_a_lane_whose_scope_names_another_worktree_owns_no_file_of_this_checkout(self):
        # two members own lib/** in two checkouts (scopes given as worktree paths): the Security engineer's in the
        # worktree, the Technical writer's in the main checkout. A commit the Security engineer runs in the main
        # checkout takes none of the Technical writer's staged files there, as `dev crew owner` holds them hers
        wt = self.root / "widget-wt"
        git(self.repo, "worktree", "add", "-q", "-b", "fix/other", str(wt))
        f = progress.RUNS / f"claude-{SID}.json"
        run = json.loads(f.read_text())
        run["plan"] = [{"name": "rules", "owner": KEY, "state": "running", "scope": ["lib/**"], "checkout": str(wt)},
                       {"name": "docs", "owner": GHOST, "state": "running", "scope": ["lib/**"],
                        "checkout": str(self.repo)}]
        f.write_text(json.dumps(run))
        self.write("lib/rules.py", "RULES = 2\n")
        git(self.repo, "add", "lib/rules.py")
        theirs = self.entries("lib/rules.py")
        head = git(self.repo, "rev-parse", "HEAD")
        rc, out, err = self.dev(KEY, "commit", "-m", "fix(rules): read the rules once", "--cause", CAUSE)
        self.assertEqual(rc, 2, out + err)
        self.assertIn(f"counts in {core.tilde(str(wt))}", err)  # where its files are, and so where to commit
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), head)
        self.assertEqual(self.entries("lib/rules.py"), theirs)
        (wt / "lib" / "rules.py").write_text("RULES = 3\n")
        git(wt, "add", "lib/rules.py")
        os.chdir(wt)
        rc, out, err = self.dev(KEY, "commit", "-m", "fix(rules): read the rules once", "--cause", CAUSE)
        self.assertEqual(rc, 0, err)
        self.assertEqual(git(wt, "show", "--name-only", "--format=", "HEAD"), "lib/rules.py")


class NamedDeletionTests(Lanes):
    # `dev commit <paths>` stages each named path with git add, which refuses a path git rm already took out of the
    # working tree and the index ("pathspec did not match any files"), so the deletion could not be committed by name:
    # the one form a lane without a file scope is told to use
    def test_a_lane_without_a_scope_commits_a_file_it_removed_with_git_rm_by_naming_it(self):
        theirs = self.ghost_stages()
        git(self.repo, "rm", "-q", "lib/old.py")
        rc, out, err = self.dev(HELPER, "commit", "-m", "refactor(lib): drop the old module", "lib/old.py")
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.committed(), {("D", "lib/old.py")})
        self.assertEqual(self.entries("plugin/commands/ship.md", "plugin/commands/new.md"), theirs)

    def test_named_paths_commit_a_removed_file_with_a_changed_and_a_new_one(self):
        git(self.repo, "rm", "-q", "lib/old.py")
        self.write("lib/rules.py", "RULES = 2\n")
        self.write("lib/new.py", "NEW = 1\n")
        rc, out, err = self.dev("main", "commit", "-m", "refactor(lib): replace the old module", "lib/old.py",
                                "lib/rules.py", "lib/new.py")
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.committed(), {("D", "lib/old.py"), ("M", "lib/rules.py"), ("A", "lib/new.py")})


if __name__ == "__main__":
    unittest.main()
