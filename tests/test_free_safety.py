# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# `dev free`, `dev du` and the unattended cleanup (`dev gc --apply`, the nightly gc job, the scheduled sync) under
# the conditions a full Mac brings: two cleanups at once, a disk with no space left, a folder that went away or that
# the account may not delete, a removal that succeeds for one worktree of an item and is refused for another, and a
# temp folder that a process still uses. Every test builds its own repositories, home, state and temp folders
# (tests/test_disk.py's and tests/test_gc.py's sandboxes) and fakes the tools devkit runs, so nothing on this Mac is
# read or deleted. Tests carry comments, not docstrings.
import argparse
import contextlib
import errno
import io
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)

from test_disk import Sandbox, du_ns, git, item, run, write  # noqa: E402
from test_gc import DAY, GcCase  # noqa: E402
from devkit import core, disk, gc, registry  # noqa: E402

def full(*args, **kwargs):
    # what a write on a full disk raises: a new error each time, as the system gives
    raise OSError(errno.ENOSPC, "No space left on device")


def free(*items, answer="y", **kw):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        rc = disk.free([str(i) for i in items], ask=lambda prompt: answer, **kw)
    return rc, " ".join(out.getvalue().split())


# --------------------------------------------------------------------------- two cleanups at once


class CleanupLockTests(GcCase):
    # dev free holds the "free" lock from its question to its last deletion. The unattended cleanup (dev gc --apply,
    # the nightly gc job, the scheduled sync's cleanup) takes the same lock, so it deletes nothing while dev free runs.
    def test_the_unattended_cleanup_deletes_nothing_while_dev_free_holds_the_lock(self):
        self.land(*self.feature("fix/picked", "fix: keep the picked thing"))
        wt = self.worktree("fix/picked")
        pl = self.plan()
        self.assertTrue(self.actions(pl, "remove-worktree"))
        with mock.patch.object(gc, "FREE_WAIT", 0), core.Lock("free") as held:
            self.assertTrue(held)
            results = gc.apply(pl, remote=True)
        self.assertTrue(wt.is_dir(), results)
        self.assertNotEqual(self.local("fix/picked"), "")
        self.assertEqual([ok for ok, _ in results], [False])
        self.assertIn("dev free", results[0][1])


class CleanupLockFileTests(unittest.TestCase):
    # The free lock's file cannot be made (a read-only locks folder, a full disk): the unattended cleanup deletes
    # nothing and says why, and the scheduled dev sync that runs it goes on to write and push the handoff repository.
    # The error escaped gc.apply, so that sync ended before it wrote or pushed anything.
    def test_the_unattended_cleanup_says_why_when_the_lock_file_cannot_be_made(self):
        with tempfile.TemporaryDirectory() as tmp:
            locks = Path(tmp) / "state" / "locks"
            locks.mkdir(parents=True)
            locks.chmod(0o555)
            try:
                with mock.patch.object(core, "STATE", Path(tmp) / "state"):
                    results = gc.apply({"actions": []}, remote=False)
            except core.LockUnavailable as e:
                self.fail(f"the cleanup let the lock error escape: {e}")
            finally:
                locks.chmod(0o755)
        self.assertEqual([ok for ok, _ in results], [False], results)
        self.assertIn("nothing was cleaned up: devkit cannot open its lock file", results[0][1])
        self.assertIn("make ", results[0][1])  # and how to repair it


class FreeLockMessageTests(Sandbox):
    # The refusal names every command that takes the lock, so the person knows what to wait for.
    def test_dev_free_says_a_cleanup_may_hold_the_lock(self):
        with mock.patch.object(disk, "LOCK_WAIT", 0), core.Lock("free"):
            rc, _, err = run(disk.cmd_free, argparse.Namespace(items=["1"], safe=False, yes=True))
        self.assertEqual(rc, 1)
        self.assertIn("dev free or another cleanup is running", err)
        for command in ("dev gc --apply", "the nightly gc job", "dev wt rm", "dev pr merge", "dev release"):
            self.assertIn(command, err)


# --------------------------------------------------------------------------- a full disk


class FullDiskTests(Sandbox):
    def setUp(self):
        super().setUp()
        # measure_now measures Claude Code's temp root too: the sandbox's, never this Mac's
        patch = mock.patch.dict(os.environ, {"CLAUDE_CODE_TMPDIR": str(self.root / "tmp")})
        patch.start()
        self.addCleanup(patch.stop)

    @contextlib.contextmanager
    def full_disk(self):
        # no new file can be made (tempfile.mkstemp, under every atomic write) and nothing devkit keeps in its state
        # folder can be written
        real = Path.write_text

        def write_text(path, *a, **k):
            if str(path).startswith(str(self.state)):
                full()
            return real(path, *a, **k)
        with mock.patch("tempfile.mkstemp", side_effect=full), mock.patch.object(Path, "write_text", write_text):
            yield

    # On a full disk, dev du --refresh still shows what fills it and the plan, and says it could not save them; the
    # older plan it had saved goes, so a number the person reads on this screen never frees an item of that one.
    def test_a_measurement_devkit_cannot_save_is_shown_and_no_older_plan_is_acted_on(self):
        write(self.home / ".cache" / "uv" / "x", 20)
        old = self.measure()
        disk.save(old)
        disk.mark_seen(old)
        self.assertEqual([i["key"] for i in old["plan"]], ["cache:uv"])
        write(self.home / ".npm" / "_cacache" / "index", 40)  # the new plan's item 1 is the npm cache
        with mock.patch.object(registry, "build", return_value={"projects": []}), self.full_disk():
            rc, out, err = run(disk.cmd_du, du_ns(refresh=True))
        self.assertEqual(rc, 0, err)
        text = " ".join(out.split())
        self.assertIn("1 40 KB npm cache", text)
        self.assertIn("could not save this measurement: No space left on device", " ".join(err.split()))
        self.log.write_text("")
        with mock.patch.object(registry, "build", return_value={"projects": []}):
            rc, said = free(1, yes=True)
        self.assertEqual(rc, 1, said)
        self.assertIn("nothing was deleted", said)
        self.assertEqual(self.calls(), [])

    # On a full disk dev free still frees the item the person saw: it measures again (dev du could not save its
    # measurement), finds the plan it remembered as seen, deletes, and only then fails to save, which it says.
    def test_dev_free_on_a_full_disk_frees_the_item_the_person_saw(self):
        write(self.home / ".npm" / "_cacache" / "index", 40)
        rep = self.measure()
        disk.save(rep)
        disk.mark_seen(rep)
        disk.cache_file().unlink()  # what dev du --refresh leaves when it cannot save
        with mock.patch.object(registry, "build", return_value={"projects": []}), self.full_disk():
            rc, said = free(1, yes=True)
        self.assertEqual(rc, 0, said)
        self.assertIn("npm cache clean --force", self.calls())
        self.assertIn("could not save this measurement: No space left on device", said)

    # A dev free whose items are all refused on a full disk says why and exits, instead of failing as a devkit bug
    # when it records the run.
    def test_dev_free_on_a_full_disk_reports_its_refusal(self):
        write(self.home / ".npm" / "_cacache" / "index", 40)
        rep = self.measure()
        disk.save(rep)
        disk.mark_seen(rep)
        self.procs = ["npm install"]
        with self.full_disk():
            rc, said = free(item(rep, "cache")["n"], yes=True)
        self.assertEqual(rc, 1, said)
        self.assertIn("Not freed: npm cache is in use", said)
        self.assertIn("could not save", said)


# --------------------------------------------------------------------------- what dev free says it did


class PartialFreeTests(Sandbox):
    def two_worktrees(self):
        r = self.repo()
        a = self.worktree(r, r.parent / "kit-a", "feat/a")
        b = self.worktree(r, r.parent / "kit-b", "feat/b")
        for wt in (a, b):
            write(wt / "node_modules" / "x.js", 20)
        rep = self.measure(self.project("acme/kit-consulting", r, [self.wt(a, "canonical", "feat/a"),
                                                                    self.wt(b, "canonical", "feat/b")]))
        disk.save(rep)
        disk.mark_seen(rep)
        return r, a, b, item(rep, "worktrees")

    # One worktree of an item goes and another is refused: the removal is in the activity log with what went with it
    # (its local branch), its space counts, and each refusal reads as its own sentence.
    def test_a_worktree_removed_beside_a_refused_one_is_recorded_and_counted(self):
        r, a, b, it = self.two_worktrees()
        self.assertEqual(it["safety"], "safe")
        (b / "notes.txt").write_text("new work\n")
        rc, said = free(it["n"])
        self.assertEqual(rc, 1, said)
        self.assertFalse(a.exists())
        self.assertTrue((b / "notes.txt").exists())
        log = "".join(f.read_text() for f in (self.root / "handoff-log").glob("*.md"))
        self.assertIn(f"removed worktree {core.tilde(a)}", log)
        self.assertIn("local branch deleted", log)
        self.assertIn("Freed", said)
        self.assertIn("kit-b has 1 changed file. Commit or discard it first.", said)

    # A build folder that went away between the plan and dev free is named as gone, not as no longer ignored.
    def test_a_build_folder_gone_since_the_plan_is_named_as_gone(self):
        r = self.repo()
        write(r / "dist" / "big.js", 60)
        rep = self.measure(self.project("acme/kit-consulting", r))
        disk.save(rep)
        disk.mark_seen(rep)
        shutil.rmtree(r / "dist")
        rc, said = free(item(rep, "build")["n"])
        self.assertEqual(rc, 1, said)
        self.assertIn("dist is no longer there", said)
        self.assertNotIn("no longer ignores", said)

    # A build folder the account may not delete in full: dev free says which file and why, counts what it deleted,
    # and never says that nothing was deleted when part of it went.
    def test_a_build_folder_dev_free_cannot_delete_in_full_says_why(self):
        r = self.repo()
        write(r / "dist" / "big.js", 60)
        locked = r / "dist" / "locked"
        write(locked / "keep.js", 8)
        locked.chmod(0o555)
        try:
            rep = self.measure(self.project("acme/kit-consulting", r))
            disk.save(rep)
            disk.mark_seen(rep)
            rc, said = free(item(rep, "build")["n"])
        finally:
            locked.chmod(0o755)
        self.assertEqual(rc, 1, said)
        self.assertFalse((r / "dist" / "big.js").exists())
        self.assertTrue((locked / "keep.js").exists())
        self.assertIn("Permission denied", said)
        self.assertIn("keep.js", said)
        self.assertNotIn("nothing was deleted", said)

    # dev free --safe when no item of the plan is safe says so, rather than that the items were freed already.
    def test_free_safe_with_no_safe_item_says_so(self):
        r = self.repo()
        write(r / "dist" / "big.js", 60)
        rep = self.measure(self.project("acme/kit-consulting", r))
        disk.save(rep)
        disk.mark_seen(rep)
        self.assertEqual([i["safety"] for i in rep["plan"]], ["check first"])
        rc, said = free(safe_all=True, yes=True)
        self.assertEqual(rc, 0, said)
        self.assertIn("No item of the plan is marked safe", said)
        self.assertNotIn("freed already", said)
        self.assertTrue((r / "dist" / "big.js").exists())

    # A cache its tool is using is refused with the program that uses it, so the person knows what to close.
    def test_a_cache_in_use_names_the_program_that_uses_it(self):
        write(self.home / ".npm" / "_cacache" / "index", 40)
        rep = self.measure()
        disk.save(rep)
        disk.mark_seen(rep)
        self.procs = ["/bin/zsh", "npm exec chrome-devtools-mcp@1.16.0 --no-usage-statistics"]
        rc, said = free(item(rep, "cache")["n"])
        self.assertEqual(rc, 1, said)
        self.assertIn("npm cache is in use by npm exec chrome-devtools-mcp@1.16.0", said)
        self.assertNotIn("/bin/zsh", said)


class UnwritableActivityLogTests(Sandbox):
    # The activity log in the handoff repository (log/<month>.md) cannot be written: a read-only handoff folder, a
    # full disk. dev free had deleted the worktree when the log line raised, so it crashed (exit 70, a devkit bug
    # filed) and never reached the items after it. The removal stays in the audit log, dev free says once that the
    # activity log missed it, and the later items are freed.
    def test_dev_free_goes_on_after_a_removal_the_activity_log_cannot_take(self):
        r = self.repo()
        wt = self.worktree(r, r.parent / "kit-a", "feat/a")
        write(wt / "node_modules" / "x.js", 60)
        write(self.home / ".npm" / "_cacache" / "index", 20)
        rep = self.measure(self.project("acme/kit-consulting", r, [self.wt(wt, "canonical", "feat/a")]))
        disk.save(rep)
        disk.mark_seen(rep)
        worktrees, cache = item(rep, "worktrees"), item(rep, "cache")
        self.assertLess(worktrees["n"], cache["n"])  # the worktree goes first, the cache after it
        logdir = self.root / "handoff-log"
        logdir.mkdir()
        logdir.chmod(0o555)
        try:
            rc, said = free(worktrees["n"], cache["n"])
        except OSError as e:
            self.fail(f"dev free crashed on the activity log: {e!r}")
        finally:
            logdir.chmod(0o755)
        self.assertEqual(rc, 0, said)
        self.assertFalse(wt.exists())
        self.assertIn("npm cache clean --force", self.calls())
        self.assertEqual(list(logdir.iterdir()), [])
        self.assertTrue(any(f"removed worktree {core.tilde(wt)}" in " ".join(map(str, rec)) for rec in self.audited),
                        self.audited)
        self.assertEqual(said.count("could not write the activity log"), 1, said)


class BranchWordsTests(Sandbox):
    # A merged worktree's item says what happens to its branch: one on the remote stays there; one on no remote (main
    # took its changes by content or by a squash) goes with the worktree, as gc.remove_worktree deletes it.
    def test_the_item_says_which_branches_stay_on_the_remote_and_which_go(self):
        r = self.repo()
        pushed = self.worktree(r, r.parent / "kit-pushed", "feat/pushed")
        local = r.parent / "kit-local"
        git(r, "worktree", "add", "-q", "-b", "fix/local", str(local), "origin/main")  # never pushed
        for wt in (pushed, local):
            write(wt / "node_modules" / "x.js", 20)
        for wts, said in (([self.wt(pushed, "canonical", "feat/pushed")], "Its branch stays on the remote."),
                          ([self.wt(local, "canonical", "fix/local")], "Its branch goes too: main has its changes."),
                          ([self.wt(pushed, "canonical", "feat/pushed"), self.wt(local, "canonical", "fix/local")],
                           "1 of their branches stays on the remote; the other goes too: main has its changes.")):
            with self.subTest(said=said):
                rep = self.measure(self.project("acme/kit-consulting", r, wts))
                self.assertIn(said, item(rep, "worktrees")["risk"])


# --------------------------------------------------------------------------- dependencies and caches in a checkout


class DependencyItemTests(Sandbox):
    # The dependency folders and caches a tool fills again (gc.tool_owned) are a safe item of each checkout, as the
    # disk guide says; generic build output stays its own check-first item, and dev free --safe leaves it.
    def test_dependencies_and_caches_a_tool_fills_again_are_a_safe_item(self):
        r = self.repo()
        (r / ".git" / "info" / "exclude").write_text("__pycache__/\n")
        write(r / "node_modules" / "react" / "index.js", 30)
        write(r / "__pycache__" / "m.pyc", 20)
        write(r / "dist" / "big.js", 60)
        rep = self.measure(self.project("acme/kit-consulting", r))
        disk.save(rep)
        disk.mark_seen(rep)
        builds = sorted(((i["safety"], sorted(i["targets"][0]["folders"]), i["what"]) for i in rep["plan"]))
        self.assertEqual(builds, [
            ("check first", ["dist"], "Build output in kit-consulting's main checkout"),
            ("safe", ["__pycache__", "node_modules"], "Dependencies and caches in kit-consulting's main checkout")])
        rc, said = free(safe_all=True, yes=True)
        self.assertEqual(rc, 0, said)
        self.assertFalse((r / "node_modules").exists())
        self.assertFalse((r / "__pycache__").exists())
        self.assertTrue((r / "dist" / "big.js").exists())
        self.assertEqual(git(r, "status", "--porcelain"), "")


# --------------------------------------------------------------------------- the unattended cleanup


class CleanupHonestyTests(GcCase):
    # The nightly job prunes the dependency folders of a worktree idle for a week. A folder it cannot delete in full
    # is reported as kept, with the reason, never as pruned.
    def test_a_dependency_folder_the_cleanup_cannot_delete_is_reported_as_kept(self):
        (self.repo / ".git" / "info" / "exclude").write_text("node_modules/\n")
        self.feature("feat/wip", "feat: add the unfinished thing", push=True)
        wt = self.worktree("feat/wip")
        locked = wt / "node_modules" / "pkg"
        locked.mkdir(parents=True)
        (locked / "index.js").write_text("module.exports = 1\n")
        locked.chmod(0o555)
        try:
            results = gc.apply(self.plan(idle=8 * DAY), only_auto=True, remote=True)
        finally:
            locked.chmod(0o755)
        [(ok, msg)] = [r for r in results if "node_modules" in r[1]]
        self.assertFalse(ok, msg)
        self.assertIn("Permission denied", msg)
        self.assertTrue((locked / "index.js").exists())


class TempPurgeTests(unittest.TestCase):
    # The cleanup purges entries of Claude Code's temp root and ~/Development/.tmp untouched for gc.temp_days, but
    # keeps the folder of a project where a process works. Processes always work in / and in the home folder.
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(core.real(self.tmp.name))
        self.claude = root / f"claude-{os.getuid()}"
        self.claude.mkdir()
        self.cwds = ["/", "/Users/ana", "/Users/ana/Development/acme/live/src"]
        for patch in (mock.patch.dict(os.environ, {"CLAUDE_CODE_TMPDIR": str(root)}),
                      mock.patch.object(core, "TMP_ROOT", root / "dev-tmp"),
                      mock.patch.object(core, "active_cwds", lambda: self.cwds),
                      mock.patch.dict(core.CFG["gc"], {"temp_days": 7}),
                      mock.patch.object(gc, "LOGDIR", root / "handoff-log")):
            patch.start()
            self.addCleanup(patch.stop)
        for name in ("state_records", "visual_pictures", "vale_configs", "codex_sessions"):  # other folders' records
            patch = mock.patch.object(gc, name, lambda *a, **k: [])
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(self.tmp.cleanup)

    def entry(self, name, days, files=1):
        e = self.claude / name
        e.mkdir()
        when = time.time() - days * DAY
        for i in range(files):
            (e / f"f{i}.txt").write_text("x\n")
            os.utime(e / f"f{i}.txt", (when, when))
        os.utime(e, (when, when))
        return e

    def purged(self, pl):
        return {os.path.basename(a["path"]) for a in pl["actions"] if a["kind"] == "purge-temp"}

    def test_an_old_entry_goes_and_the_folder_of_a_project_a_process_works_in_stays(self):
        self.entry("-Users-ana-Development-acme-old", days=10)
        self.entry("-Users-ana-Development-acme-new", days=0)
        self.entry("-Users-ana-Development-acme-live", days=10)
        pl = gc.plan({"projects": []}, with_sizes=False)
        self.assertEqual(self.purged(pl), {"-Users-ana-Development-acme-old"})

    # An entry with more files than the age check reads is never taken for old: a recent file may be past them.
    def test_an_entry_too_big_to_read_whole_is_not_taken_for_old(self):
        self.cwds = []
        e = self.entry("-Users-ana-Development-acme-big", days=10, files=2100)
        (e / "z").mkdir()
        (e / "z" / "today.txt").write_text("new\n")
        os.utime(e / "z", (time.time() - 10 * DAY,) * 2)
        os.utime(e, (time.time() - 10 * DAY,) * 2)
        self.assertEqual(self.purged(gc.plan({"projects": []}, with_sizes=False)), set())

    # An entry written to between the plan and the cleanup (a session came back to it) stays.
    def test_an_entry_used_again_after_the_plan_stays(self):
        self.cwds = []
        e = self.entry("-Users-ana-Development-acme-old", days=10)
        pl = gc.plan({"projects": []}, with_sizes=False)
        self.assertEqual(self.purged(pl), {e.name})
        (e / "f0.txt").write_text("used again\n")
        with mock.patch.dict(core.CFG["gc"], {"docker": False}):
            results = gc.apply(pl, remote=False)
        self.assertTrue((e / "f0.txt").exists(), results)
        self.assertTrue(any(not ok and e.name in msg for ok, msg in results), results)


if __name__ == "__main__":
    unittest.main()
