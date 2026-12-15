# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""The session and run records change only through devkit's state helper (lib/devkit/state.py): one lock per
session, a fresh read under it, an atomic replace, and a three-way patch for code that reads early and writes late.
Run: python3 -m unittest tests.test_state"""
import ast
import contextlib
import io
import json
import os
import random
import re
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parent
LIB = TESTS.parent / "lib"
sys.path.insert(0, str(LIB))

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)

from devkit import audit, canary, hooks, scope  # noqa: E402
from devkit import progress as pg  # noqa: E402

sys.path.insert(0, str(TESTS))
import _hermetic  # noqa: E402  (the stand-in agent the hooks run below)
from test_progress import boundary  # noqa: E402

# A SubagentStop hook in its own process, as Claude Code runs it: the session's record is read at the start, and the
# report check (made slow here) runs before the hook writes. Every process reads before any of them writes.
CHILD = r"""
import sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
root, aid = Path(sys.argv[2]), sys.argv[3]
from devkit import audit, canary, core, hooks, progress as pg
pg.RUNS, pg.SESSIONS, pg.TIMING = root / "runs", root / "sessions", root / "timing"
pg.PENDING = pg.TIMING / "pending"
audit.AUDIT, hooks.STATE = root / "audit", root
hooks._session_file = lambda agent, sid: pg.SESSIONS / f"{agent}-{sid}.json"
core.CFG["canary"] = {"enforce": True}
def slow_check(*a, **k):
    time.sleep(0.4)
    return False
canary.check_subagent = slow_check
(root / f"ready-{aid}").touch()
while not (root / "go").exists():
    time.sleep(0.005)
hooks.run("subagent-stop", "claude")
"""

# `dev crew ask` in its own process: it reads the run, adds the message (made slow here) and saves the run.
CHILD_ASK = r"""
import sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
root, n = Path(sys.argv[2]), sys.argv[3]
from devkit import audit, progress as pg
pg.RUNS, pg.SESSIONS, pg.TIMING = root / "runs", root / "sessions", root / "timing"
pg.PENDING = pg.TIMING / "pending"
audit.AUDIT = root / "audit"
post = pg._post
def slow_post(*a, **k):
    time.sleep(0.2)
    return post(*a, **k)
pg._post = slow_post
(root / f"ready-{n}").touch()
while not (root / "go").exists():
    time.sleep(0.005)
pg.crew_ask(f"question {n}", from_agent=f"a{n}")
"""


class Records(unittest.TestCase):
    # A temporary devkit state folder with one session, claude:s1.
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.p = [mock.patch.object(pg, "RUNS", self.root / "runs"),
                  mock.patch.object(pg, "SESSIONS", self.root / "sessions"),
                  mock.patch.object(pg, "TIMING", self.root / "timing"),
                  mock.patch.object(pg, "PENDING", self.root / "timing" / "pending"),
                  mock.patch.object(pg, "_publish", lambda: None),
                  mock.patch.object(audit, "AUDIT", self.root / "audit"),
                  mock.patch.object(canary, "LOG", self.root / "canary.jsonl"),
                  mock.patch.object(hooks, "STATE", self.root),
                  mock.patch.object(hooks, "_spawn_sync", lambda args: None),
                  mock.patch.object(hooks, "_session_file", lambda agent, sid: pg.SESSIONS / f"{agent}-{sid}.json"),
                  *boundary(self.root),  # Morpheus's calls, devkit's default configuration
                  mock.patch.dict(os.environ, {"DEVKIT_SESSION": "claude:s1", "DEVKIT_NO_NOTIFY": "1"})]
        for x in self.p:
            x.start()
        pg.SESSIONS.mkdir(parents=True)
        self.sf = pg.SESSIONS / "claude-s1.json"
        self.now = time.time()
        self.sf.write_text(json.dumps({"agent": "claude", "session": "s1", "started": self.now - 600,
                                       "project": "acme/api"}))

    def tearDown(self):
        for x in reversed(self.p):
            x.stop()
        self.tmp.cleanup()

    def record(self) -> dict:
        return json.loads(self.sf.read_text())

    def set_record(self, **kv):
        self.sf.write_text(json.dumps(dict(self.record(), **kv)))

    def stop_hook(self, meanwhile):
        # Stop for claude:s1, with `meanwhile` run right after Stop has read the record (a turn with no
        # development signal: no gates, so the hook only does its own bookkeeping)
        def decide(data, sess):
            meanwhile()
            return False
        with mock.patch.object(scope, "decide", decide), \
                mock.patch("sys.stdin", io.StringIO(json.dumps({"session_id": "s1"}))), \
                contextlib.redirect_stdout(io.StringIO()):
            hooks.stop("claude")

    def audited(self, action) -> list:
        return [r for r in audit.records(1, action)]

    def run_together(self, script, args, payloads=None) -> None:
        # one real process per argument, all started before any of them goes on (they wait for the "go" file), each
        # below a stand-in agent, as Claude Code starts its hooks (a hook with no agent above it acts as no session)
        env = {k: v for k, v in os.environ.items() if not k.startswith("DEVKIT_HOOK_CAPTURE")}
        env.update(DEVKIT_SESSION="claude:s1", DEVKIT_NO_NOTIFY="1")
        procs = []
        for i, arg in enumerate(args):
            argv = _hermetic.below_agent("claude", [sys.executable, "-c", script, LIB, self.root, arg],
                                         self.root / "agent-bin")
            p = subprocess.Popen(argv, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            p.stdin.write(json.dumps((payloads or [{}] * len(args))[i]).encode())
            p.stdin.close()
            procs.append(p)
        deadline = time.time() + 30
        while not all((self.root / f"ready-{a}").exists() for a in args) and time.time() < deadline:
            time.sleep(0.01)
        (self.root / "go").touch()
        for p in procs:
            p.wait(timeout=30)
            p.stdout.close()
            p.stderr.close()
        (self.root / "go").unlink()


class ConcurrentWriterTests(Records):
    def test_eight_hook_processes_each_add_their_key_and_all_eight_stay(self):
        aids = [f"a{i}" for i in range(8)]
        for aid in aids:  # each one a subagent that the Agent tool launched (its meta file names the launch)
            (self.root / f"agent-{aid}.jsonl").write_text("")
            (self.root / f"agent-{aid}.meta.json").write_text(json.dumps({"toolUseId": f"toolu_{aid}",
                                                                          "description": f"Neo: part {aid}"}))
        self.run_together(CHILD, aids, [{"session_id": "s1", "agent_id": aid, "agent_type": "general-purpose",
                                         "agent_transcript_path": str(self.root / f"agent-{aid}.jsonl"),
                                         "last_assistant_message": "Done, no status block."} for aid in aids])
        self.assertEqual(sorted(self.record().get("crew_pending") or {}), aids)  # today some are lost

    def test_eight_commands_that_add_a_message_to_the_run_keep_all_eight(self):
        pg.start("Release", plan=["build=10m"], now=self.now)
        self.run_together(CHILD_ASK, [str(i) for i in range(8)])
        msgs = pg.load_run("claude", "s1")["messages"]
        self.assertEqual(sorted(m["text"] for m in msgs), [f"question {i}" for i in range(8)])
        self.assertEqual(len({m["id"] for m in msgs}), 8)  # and each has its own id

    def test_a_subagent_start_between_stops_read_and_write_survives(self):
        self.set_record(turn_started=self.now - 60, launches={"toolu_a7": {
            "tool_use_id": "toolu_a7", "label": "Tank: state helper", "type": "general-purpose", "parent": "main",
            "ts": round(self.now, 1), "state": "pending", "agent_id": None}})
        main = self.root / "s1.jsonl"  # the agent's meta file names its launch: the start claims it
        main.write_text("")
        (self.root / "s1" / "subagents").mkdir(parents=True)
        (self.root / "s1" / "subagents" / "agent-a7.meta.json").write_text(json.dumps(
            {"toolUseId": "toolu_a7", "description": "Tank: state helper"}))
        self.stop_hook(lambda: pg.on_subagent("claude", {"session_id": "s1", "agent_id": "a7",
                                                         "agent_type": "general-purpose",
                                                         "transcript_path": str(main)}, True))
        rec = self.record()
        self.assertEqual((rec.get("subagents") or {}).get("a7", {}).get("label"), "Tank: state helper")
        self.assertEqual(rec["launches"]["toolu_a7"]["agent_id"], "a7")  # the claimed launch does not come back
        self.assertIsNone(rec["turn_started"])  # and Stop's own change is there too

    def test_a_session_that_ended_while_stop_ran_is_not_created_again(self):
        self.stop_hook(self.sf.unlink)  # SessionEnd removed the record meanwhile
        self.assertFalse(self.sf.exists())

    def test_a_half_written_record_is_never_written_over(self):
        half = '{"agent": "claude", "session": "s1", "subagents": {"a1": {"type": "Expl'
        self.sf.write_text(half)  # a writer that is not atomic was cut off here
        pg.on_prompt("claude", {"session_id": "s1", "prompt": "next"})
        self.stop_hook(lambda: None)
        self.assertEqual(self.sf.read_text(), half)
        self.assertTrue(self.audited("state.unreadable"))

    def test_a_progress_step_on_a_half_written_run_leaves_it_as_it_is(self):
        # Seraph M69 (2): `dev progress step` checked for a run with an unlocked read, which reads a half-written run
        # as missing, and then started a new run over it
        run = pg.run_path("claude", "s1")
        run.parent.mkdir(parents=True)
        half = '{"v": 2, "agent": "claude", "session": "s1", "goal": "Work", "plan": [{"name": "par'
        run.write_text(half)
        with self.assertRaises(ValueError):
            pg.step("parser done", check="12 tests pass")
        self.assertEqual(run.read_text(), half)
        self.assertTrue(self.audited("state.unreadable"))

    def test_a_temporary_file_left_where_a_writer_would_put_its_own_is_never_written_through(self):
        # Seraph M78 (2): each write uses a temporary file of its own, created new; a name planted in the record's
        # folder (here a link to another file) is neither followed nor reused
        from devkit import state
        victim = self.root / "victim.txt"
        victim.write_text("keep me")
        for name in (f".{self.sf.name}.tmp", f"{self.sf.name}.tmp", f".{self.sf.name}.{os.getpid()}.tmp",
                     f"{self.sf.stem}.tmp"):
            (self.sf.parent / name).symlink_to(victim)
        state.update(self.sf, lambda d: d.update(x=1))
        self.assertEqual(victim.read_text(), "keep me")
        self.assertEqual(self.record()["x"], 1)

    def test_a_hook_that_cannot_get_the_lock_drops_its_change_and_says_so(self):
        from devkit import state
        lock = self.root / "locks" / "rec-claude-s1.lock"  # one lock per session, for both of its records
        lock.parent.mkdir(parents=True)
        holder = subprocess.Popen([sys.executable, "-c", "import fcntl, os, sys\n"
                                   "fd = os.open(sys.argv[1], os.O_RDWR | os.O_CREAT, 0o600)\n"
                                   "fcntl.flock(fd, fcntl.LOCK_EX)\nprint('held', flush=True)\nsys.stdin.read()",
                                   str(lock)], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        try:
            self.assertEqual(holder.stdout.readline().strip(), b"held")
            before = self.sf.read_text()
            with mock.patch.object(state, "WAIT", 0.1):
                pg.on_prompt("claude", {"session_id": "s1", "prompt": "next"})  # fails open: no exception
            self.assertEqual(self.sf.read_text(), before)
            self.assertTrue(self.audited("state.busy"))
        finally:
            holder.stdin.close()
            holder.wait(timeout=10)
            holder.stdout.close()


class CanonicalDirectoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.parent = self.root / "messaging-v2" / "records"
        self.parent.mkdir(parents=True)
        self.path = self.parent / "record.json"
        self.path.write_text('{"value":"inside"}')
        self.outside = self.root / "outside"
        self.outside.mkdir()
        self.victim = self.outside / self.path.name
        self.victim.write_text('{"value":"outside"}')
        self.moved = self.parent.with_name("moved")

    def substitute(self):
        self.parent.rename(self.moved)
        self.parent.symlink_to(self.outside, target_is_directory=True)

    def test_write_creation_and_replace_do_not_follow_substituted_parent(self):
        from devkit import state
        for seam in ("create", "replace"):
            with self.subTest(seam=seam):
                original_open, original_replace = os.open, os.replace
                swapped = []

                def opening(path, flags, *args, **kwargs):
                    if seam == "create" and str(path).endswith(".tmp") and not swapped:
                        self.substitute()
                        swapped.append(True)
                    return original_open(path, flags, *args, **kwargs)

                def replacing(source, target, *args, **kwargs):
                    if seam == "replace" and not swapped:
                        self.substitute()
                        (self.outside / Path(source).name).write_text('{"value":"planted"}')
                        swapped.append(True)
                    return original_replace(source, target, *args, **kwargs)

                try:
                    with mock.patch.object(state.os, "open", side_effect=opening), \
                            mock.patch.object(state.os, "replace", side_effect=replacing):
                        state._write(self.path, {"value": "new"}, None, durable=True)
                except OSError:
                    pass  # Refusing a raced path is safe; touching the outside record is not.
                result = self.victim.read_text()
                self.parent.unlink()
                self.moved.rename(self.parent)
                self.victim.write_text('{"value":"outside"}')
                self.assertTrue(swapped)
                self.assertEqual(result, '{"value":"outside"}')

    def test_bounded_read_does_not_follow_substituted_parent(self):
        from devkit import state
        original, swapped = os.open, []

        def opening(path, flags, *args, **kwargs):
            if Path(path).name == self.path.name and not swapped:
                self.substitute()
                swapped.append(True)
            return original(path, flags, *args, **kwargs)

        with mock.patch.object(state.os, "open", side_effect=opening):
            self.assertEqual(state.load_bounded(self.path, 100), {"value": "inside"})
        self.assertTrue(swapped)

    def test_bounded_read_accepts_open_record_unlinked_by_atomic_replacement(self):
        from devkit import state
        original, links, descriptors = os.open, [], []
        replacement = self.parent / "replacement.json"
        replacement.write_text('{"value":"new"}')

        def opening(path, flags, *args, **kwargs):
            fd = original(path, flags, *args, **kwargs)
            if Path(path).name == self.path.name:
                os.replace(replacement, self.path)
                links.append(os.fstat(fd).st_nlink)
                descriptors.append(fd)
            return fd

        with mock.patch.object(state.os, "open", side_effect=opening):
            self.assertEqual(state.load_bounded(self.path, 100), {"value": "inside"})
        self.assertEqual(links, [0])
        for fd in descriptors:
            with self.assertRaises(OSError):
                os.fstat(fd)
        self.assertEqual(state.load_bounded(self.path, 100), {"value": "new"})

    def test_bounded_read_rejects_multiply_linked_record(self):
        from devkit import state
        self.path.unlink()
        os.link(self.victim, self.path)
        before = self.victim.stat()
        with self.assertRaisesRegex(state.StateBusy, "unsafe state record"):
            state.load_bounded(self.path, 100)
        self.assertEqual(self.victim.read_text(), '{"value":"outside"}')
        self.assertEqual(self.victim.stat().st_mode, before.st_mode)

    def test_hold_keeps_read_write_and_delete_on_the_locked_directory(self):
        from devkit import state
        with state.hold(self.path):
            self.substitute()
            self.assertEqual(state.load_bounded(self.path, 100), {"value": "inside"})
            state.replace(self.path, {"value": "new"}, durable=True)
            self.assertEqual(json.loads((self.moved / self.path.name).read_text()), {"value": "new"})
            state.remove(self.path)
        self.assertEqual(self.victim.read_text(), '{"value":"outside"}')
        self.assertFalse((self.moved / self.path.name).exists())

    def test_hardlinked_lock_is_rejected_without_changing_outside_mode(self):
        from devkit import state
        lock = state.lock_file(self.path)
        lock.parent.mkdir()
        before = stat.S_IMODE(self.victim.stat().st_mode)
        os.link(self.victim, lock)
        with self.assertRaises(state.StateBusy):
            with state.hold(self.path):
                self.fail("hardlinked lock acquired")
        self.assertEqual(stat.S_IMODE(self.victim.stat().st_mode), before)

    def test_lock_replaced_during_flock_is_rejected(self):
        from devkit import state
        lock, original = state.lock_file(self.path), state.fcntl.flock
        swapped = []

        def flock(fd, flags):
            if flags & state.fcntl.LOCK_EX and not swapped:
                lock.rename(lock.with_suffix(".old"))
                lock.write_text("new lock")
                swapped.append(True)
            return original(fd, flags)

        with mock.patch.object(state.fcntl, "flock", side_effect=flock):
            with self.assertRaises(state.StateBusy):
                with state.hold(self.path):
                    self.fail("replaced lock acquired")
        self.assertEqual(lock.read_text(), "new lock")

    def test_lock_validation_failure_closes_open_file(self):
        from devkit import state
        original, descriptors = os.open, []

        def opening(path, *args, **kwargs):
            fd = original(path, *args, **kwargs)
            if str(path).endswith(".lock"):
                descriptors.append(fd)
            return fd

        with mock.patch.object(state.os, "open", side_effect=opening), \
                mock.patch.object(state.os, "fchmod", side_effect=OSError("mode failed")):
            with self.assertRaises(OSError):
                state._acquire(state.lock_file(self.path), 0, "record")
        # Directory chmod can fail before the lock is opened; exercise lock validation directly too.
        original_chmod = os.fchmod
        def chmod(fd, mode):
            if stat.S_ISREG(os.fstat(fd).st_mode):
                raise OSError("lock mode failed")
            return original_chmod(fd, mode)
        with mock.patch.object(state.os, "open", side_effect=opening), \
                mock.patch.object(state.os, "fchmod", side_effect=chmod):
            with self.assertRaises(OSError):
                state._acquire(state.lock_file(self.path), 0, "record")
        self.assertTrue(descriptors)
        for fd in descriptors:
            with self.assertRaises(OSError):
                os.fstat(fd)

    def test_failed_replace_cleans_only_the_pinned_temporary_file(self):
        from devkit import state
        planted = []

        def replace(source, target, **kwargs):
            self.substitute()
            victim = self.outside / Path(source).name
            victim.write_text("keep temporary names outside too")
            planted.append(victim)
            raise OSError("replace interrupted")

        with mock.patch.object(state.os, "replace", side_effect=replace):
            with self.assertRaises(OSError):
                state._write(self.path, {"value": "new"}, None, durable=True)
        self.assertEqual(planted[0].read_text(), "keep temporary names outside too")
        self.assertEqual(sorted(p.name for p in self.moved.iterdir()), [self.path.name])

    def test_lock_open_and_default_update_stay_on_the_original_parent(self):
        from devkit import state
        original, swapped = os.open, []
        outside_locks = self.outside / "locks"
        outside_locks.mkdir()

        def opening(path, *args, **kwargs):
            if str(path).endswith(".lock") and not swapped:
                self.substitute()
                swapped.append(True)
            return original(path, *args, **kwargs)

        with mock.patch.object(state.os, "open", side_effect=opening):
            result = state.update(self.path, lambda doc: doc.update(value="new"))
        self.assertTrue(swapped)
        self.assertEqual(result, {"value": "new"})
        self.assertEqual(self.victim.read_text(), '{"value":"outside"}')
        self.assertEqual(list(outside_locks.iterdir()), [])
        self.assertEqual(json.loads((self.moved / self.path.name).read_text()), result)

    def test_private_directories_never_chmods_a_substituted_parent(self):
        from devkit import state
        original, swapped = os.fchmod, []
        before = stat.S_IMODE(self.outside.stat().st_mode)

        def chmod(fd, mode):
            info = os.fstat(fd)
            if info.st_ino == self.parent.stat().st_ino and not swapped:
                self.substitute()
                swapped.append(True)
            return original(fd, mode)

        with mock.patch.object(state.os, "fchmod", side_effect=chmod):
            state.private_directories(self.parent)
        self.assertTrue(swapped)
        self.assertEqual(stat.S_IMODE(self.outside.stat().st_mode), before)
        self.assertEqual(stat.S_IMODE(self.moved.stat().st_mode), 0o700)

    def test_directory_fsync_uses_the_directory_where_replace_committed(self):
        from devkit import state
        original, synced = os.fsync, []
        expected = self.parent.stat().st_ino

        def fsync(fd):
            info = os.fstat(fd)
            if stat.S_ISDIR(info.st_mode):
                synced.append(info.st_ino)
            else:
                self.substitute()
            return original(fd)

        with mock.patch.object(state.os, "fsync", side_effect=fsync):
            state._write(self.path, {"value": "new"}, None, durable=True)
        self.assertEqual(synced, [expected])
        self.assertEqual(self.victim.read_text(), '{"value":"outside"}')
        self.assertEqual(json.loads((self.moved / self.path.name).read_text()), {"value": "new"})

    def test_touch_keeps_content_and_timestamp_changes_on_the_locked_directory(self):
        from devkit import state
        before = self.victim.stat().st_mtime_ns
        with state.hold(self.path):
            self.substitute()
            state.touch(self.path, times=(1234567890, 1234567890))
        self.assertEqual((self.moved / self.path.name).read_text(), '{"value":"inside"}')
        self.assertEqual((self.moved / self.path.name).stat().st_mtime, 1234567890)
        self.assertEqual(self.victim.stat().st_mtime_ns, before)

    def test_touch_rejects_hardlinked_target_without_changing_outside_timestamp(self):
        from devkit import state
        self.path.unlink()
        os.link(self.victim, self.path)
        before = self.victim.stat().st_mtime_ns
        with self.assertRaises(state.StateBusy):
            state.touch(self.path, times=(1234567890, 1234567890))
        self.assertEqual(self.victim.stat().st_mtime_ns, before)


class LinkedHomeTests(unittest.TestCase):
    # a home folder reached through a symbolic link (a moved user folder, /Users/me -> /Volumes/Data/me): devkit's
    # state root is trusted as it resolves; a link below it is still refused
    def setUp(self):
        from devkit import core
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        real = Path(self.tmp.name) / "Volumes" / "Data" / "me"
        real.mkdir(parents=True)
        home = Path(self.tmp.name) / "Users" / "me"
        home.parent.mkdir(parents=True)
        home.symlink_to(real, target_is_directory=True)
        self.state_root = home / ".local" / "state" / "devkit"
        self.state_root.mkdir(parents=True)
        for obj, name, value in ((core, "STATE", self.state_root), (pg, "RUNS", self.state_root / "runs"),
                                 (pg, "SESSIONS", self.state_root / "sessions")):
            p = mock.patch.object(obj, name, value)
            p.start()
            self.addCleanup(p.stop)

    def test_a_link_above_the_state_root_is_trusted_and_one_below_it_refused(self):
        from devkit import state
        run = {"agent": "claude", "session": "s1", "started": 1.0, "state": "running", "goal": "linked home",
               "messages": [], "decisions": []}
        pg._save(run, touch_session=False)
        self.assertEqual("linked home", pg.load_run("claude", "s1")["goal"])
        outside = Path(self.tmp.name) / "outside"
        outside.mkdir()
        (self.state_root / "messaging-v2").rename(self.state_root / "moved")
        (self.state_root / "messaging-v2").symlink_to(outside, target_is_directory=True)
        with self.assertRaises(state.StateBusy):
            state.replace(self.state_root / "messaging-v2" / "runs" / "x.json", {"a": 1}, durable=True)
        self.assertEqual(list(outside.iterdir()), [])


class LockTests(Records):
    def test_a_writer_that_holds_the_lock_writes_again_without_waiting_and_other_threads_wait(self):
        from devkit import state
        caught = []

        def other_thread():
            try:
                state.update(self.sf, lambda d: d.update(other=1), wait=0.05)
            except state.StateBusy:
                caught.append("busy")
        t0 = time.monotonic()
        with state.hold(pg.run_path("claude", "s1")):  # the run's lock is the session's lock
            state.update(self.sf, lambda d: d.update(inner=1))
            state.update(self.sf, lambda d: d.update(inner=2))
            self.assertLess(time.monotonic() - t0, 0.1)
            t = threading.Thread(target=other_thread)
            t.start()
            t.join(5)
        self.assertEqual(caught, ["busy"])  # the dashboard server's threads are kept out too
        self.assertEqual(self.record()["inner"], 2)
        self.assertNotIn("other", self.record())

    def test_the_continuity_record_takes_the_sessions_lock(self):
        # STATE/continuity/<agent>-<sid>.json outlives the session record (spec "Continuity module contract",
        # Records): one lock still covers all three records of a session, so a hold on the run is a hold on it
        from devkit import state
        cont = self.root / "continuity" / "claude-s1.json"
        self.assertEqual(state.lock_file(cont), state.lock_file(self.sf))
        caught = []

        def other_thread():
            try:
                state.update(cont, lambda d: d.update(other=1), wait=0.05)
            except state.StateBusy:
                caught.append("busy")
        with state.hold(pg.run_path("claude", "s1")):
            t = threading.Thread(target=other_thread)
            t.start()
            t.join(5)
        self.assertEqual(caught, ["busy"])

    def test_a_write_leaves_only_the_record_private_to_its_owner(self):
        from devkit import state
        # the test sets the file mode it checks, on its own temporary files
        os.chmod(pg.SESSIONS, 0o755)  # nosemgrep: python.lang.security.audit.insecure-file-permissions.insecure-file-permissions
        state.update(self.sf, lambda d: d.update(x=1))
        self.assertEqual(stat.S_IMODE(self.sf.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(pg.SESSIONS.stat().st_mode), 0o700)
        self.assertEqual(sorted(p.name for p in pg.SESSIONS.iterdir()), ["claude-s1.json"])  # no temporary file

    def test_a_waiter_on_a_removed_lock_file_never_holds_it_beside_the_next_holder(self):
        # A record removed with its lock file: a waiter that opened the lock file just before keeps a file nobody
        # else sees, while the next writer creates and locks a new one. Holding both at once loses a write.
        from devkit import state
        path, real = self.root / "boxes" / "x.json", state.fcntl.flock
        state.update(path, lambda d: d.update(v=1))
        lock, other_holds, release, other = state.lock_file(path), threading.Event(), threading.Event(), []

        def next_holder():
            with state.hold(path, wait=5):
                other_holds.set()
                release.wait(5)

        def flock(fd, op):
            if op & state.fcntl.LOCK_EX and not other:  # between this waiter's open and its flock
                other.append(threading.Thread(target=next_holder))
                os.unlink(lock)
                other[0].start()
                other_holds.wait(5)
            return real(fd, op)
        both = False
        with mock.patch.object(state.fcntl, "flock", flock):
            try:
                with state.hold(path, wait=0.3):
                    both = other_holds.is_set()
            except state.StateBusy:
                pass
        release.set()
        other[0].join(5)
        self.assertTrue(other_holds.is_set())
        self.assertFalse(both, "two holders of one record's lock")

    def test_a_lock_held_past_the_wait_raises_its_own_error(self):
        # callers tell a retry (another process holds the lock) from a repair (an unsafe or unparsable record) by
        # the error's class, never by its words
        from devkit import state
        path, caught = self.root / "boxes" / "x.json", []
        state.update(path, lambda d: d.update(v=1))

        def other_thread():
            try:
                state.update(path, lambda d: d.update(other=1), wait=0.05)
            except state.StateBusy as e:
                caught.append(type(e).__name__)
        with state.hold(path):
            t = threading.Thread(target=other_thread)
            t.start()
            t.join(5)
        with mock.patch.object(state, "_names", lambda lock, fd: False):  # a lock file that keeps changing
            try:
                with state.hold(path, wait=0):
                    self.fail("held a lock file the path no longer names")
            except state.StateBusy as e:
                caught.append(type(e).__name__)
        self.assertEqual(caught, ["StateHeld", "StateHeld"])
        path.write_text("{not json")
        with self.assertRaises(state.StateBusy) as cm:
            state.update(path, lambda d: d.update(v=2))
        self.assertNotEqual(type(cm.exception).__name__, "StateHeld")  # a record that does not parse is a repair

    def test_a_lock_file_that_keeps_changing_ends_the_wait_busy(self):
        # every flock lands on a file the path no longer names: the retries stop at the wait, as a busy lock does
        from devkit import state
        path, calls = self.root / "boxes" / "x.json", []

        def never(lock, fd):
            calls.append(1)
            if len(calls) > 2000:
                raise AssertionError("the wait never ended")
            return False
        with mock.patch.object(state, "_names", never):
            with self.assertRaises(state.StateBusy):
                with state.hold(path, wait=0):
                    self.fail("held a lock file the path no longer names")

    def test_removing_a_record_with_its_lock_inside_an_outer_hold_keeps_the_lock_until_that_hold_ends(self):
        from devkit import state
        path, caught = self.root / "boxes" / "x.json", []
        state.update(path, lambda d: d.update(v=1))

        def other_thread():
            try:
                state.update(path, lambda d: d.update(other=1), wait=0.05)
            except state.StateBusy:
                caught.append("busy")
        with state.hold(path):
            state.remove(path, with_lock=True)
            t = threading.Thread(target=other_thread)
            t.start()
            t.join(5)
            self.assertFalse(path.exists())
        self.assertEqual(caught, ["busy"])  # the outer holder still keeps every other writer out

    def test_removing_a_sessions_record_with_its_lock_keeps_the_lock_its_run_still_uses(self):
        from devkit import state
        run = pg.run_path("claude", "s1")
        state.update(run, lambda d: d.update(goal="g"))
        lock = state.lock_file(self.sf)
        state.remove(self.sf, with_lock=True)
        self.assertFalse(self.sf.exists())
        self.assertTrue(lock.exists())
        state.remove(run, with_lock=True)
        self.assertFalse(lock.exists())


def _value(rng, depth):
    # a random JSON value: null, a number, a string, a list, or (above depth 3, never) a dict of such values
    pick = rng.randrange(5 if depth < 3 else 4)
    if pick == 0:
        return None
    if pick == 1:
        return rng.randrange(5)
    if pick == 2:
        return f"s{rng.randrange(4)}"
    if pick == 3:
        return [rng.randrange(3) for _ in range(rng.randrange(3))]
    return {f"k{i}": _value(rng, depth + 1) for i in range(rng.randrange(4))}


def _mutate(rng, doc, keys):
    # a copy of doc with some of `keys` (top-level) set to new values or deleted, and a nested change or two
    out = json.loads(json.dumps(doc))
    for k in keys:
        r = rng.random()
        if r < 0.3:
            out.pop(k, None)
        elif r < 0.6 and isinstance(out.get(k), dict) and out[k]:
            sub = rng.choice(sorted(out[k]))
            out[k][sub] = _value(rng, 2)
        else:
            out[k] = _value(rng, 1)
    return out


class PatchTests(unittest.TestCase):
    # patch's merge, on random records with a fixed seed (deterministic): the properties hold for every case
    def test_with_no_other_writer_the_result_is_what_the_writer_made(self):
        from devkit import state
        rng = random.Random(7)
        for _ in range(300):
            before = {f"k{i}": _value(rng, 0) for i in range(rng.randrange(6))}
            after = _mutate(rng, before, [f"k{i}" for i in range(7) if rng.random() < 0.5])
            fresh = json.loads(json.dumps(before))
            self.assertEqual(state.apply(fresh, state.diff(before, after)), [])
            self.assertEqual(fresh, after, (before, after))

    def test_changes_to_different_keys_by_two_writers_both_stay(self):
        from devkit import state
        rng = random.Random(11)
        for _ in range(300):
            names = [f"k{i}" for i in range(8)]
            before = {k: _value(rng, 0) for k in names if rng.random() < 0.7}
            mine = [k for k in names if rng.random() < 0.5]
            theirs = [k for k in names if k not in mine]
            after, fresh = _mutate(rng, before, mine), _mutate(rng, before, theirs)
            want = {**{k: v for k, v in fresh.items() if k not in mine},
                    **{k: v for k, v in after.items() if k in mine}}
            self.assertEqual(state.apply(fresh, state.diff(before, after)), [])
            self.assertEqual(fresh, want, (before, after))

    def test_a_list_changed_on_both_sides_keeps_the_fresh_one_and_a_deleted_dict_stays_deleted(self):
        from devkit import state
        before = {"ci_events": [1], "subagents": {"a1": {"label": "Neo"}}}
        after = {"ci_events": [1, 2], "subagents": {"a1": {"label": "Neo", "seen": True}}}
        fresh = {"ci_events": [1, 3], "subagents": {}}  # another writer appended, and a SubagentStop removed a1
        conflicts = state.apply(fresh, state.diff(before, after))
        self.assertEqual(fresh, {"ci_events": [1, 3], "subagents": {}})
        self.assertEqual(sorted(conflicts), [("ci_events",), ("subagents", "a1", "seen")])


# --------------------------------------------------------------------------- nothing writes the records directly

# Expressions that name a session or run record (STATE/sessions, STATE/runs). Bare SESSIONS and RUNS are those
# folders only inside progress.py (work.SESSIONS is the handoff repository's session log).
RECORD = re.compile(r"""STATE\s*/\s*["'](sessions|runs)["']|\b(progress|pg)\.(SESSIONS|RUNS)\b|"""
                    r"""\b(run_path|_session_file|_sess|_register_session)\(""")
BARE = re.compile(r"(?<![\w.])(SESSIONS|RUNS)\b")
WRITE_MODE = re.compile(r"[wax+]")


def direct_writes(path: Path) -> list:
    """[(file, line, call)] for each write of a record path that does not go through state.py: write_text,
    write_bytes, open(…, "w"), json.dump, os.replace or os.rename, write_if_changed. Paths are followed through
    the names they are assigned to and the paths built from them (path / "x", path.with_suffix(…))."""
    text = path.read_text()
    bare = path.name == "progress.py"
    out = []
    lines = text.splitlines(keepends=True)  # split once: ast.get_source_segment re-splits the file per call

    def segment(node) -> str:
        # the node's source text from the lines split once (columns are UTF-8 byte offsets, as in the ast)
        end = getattr(node, "end_lineno", None)
        if end is None:
            return ""
        first, last = node.lineno - 1, end - 1
        if first == last:
            return lines[first].encode()[node.col_offset:node.end_col_offset].decode(errors="replace")
        part = [lines[first].encode()[node.col_offset:].decode(errors="replace")]
        part += lines[first + 1:last]
        part.append(lines[last].encode()[:node.end_col_offset].decode(errors="replace"))
        return "".join(part)

    def record_path(node, names) -> bool:
        src = segment(node)
        if RECORD.search(src) or (bare and BARE.search(src)):
            return True
        if isinstance(node, ast.Name):
            return node.id in names
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            return record_path(node.left, names)
        if isinstance(node, ast.Attribute):
            return record_path(node.value, names)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and \
                node.func.attr in ("with_suffix", "with_name", "with_stem"):
            return record_path(node.func.value, names)
        return False

    for fn in (n for n in ast.walk(ast.parse(text)) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))):
        names = set()
        for n in sorted((n for n in ast.walk(fn) if hasattr(n, "lineno")), key=lambda n: (n.lineno, n.col_offset)):
            pairs = [(t, n.value) for t in n.targets] if isinstance(n, ast.Assign) else \
                [(i.optional_vars, i.context_expr) for i in n.items if i.optional_vars is not None] \
                if isinstance(n, ast.With) else []
            for target, value in pairs:
                bound = {x.id for x in ast.walk(target) if isinstance(x, ast.Name)}
                names = (names | bound) if record_path(value, names) else (names - bound)
            if not isinstance(n, ast.Call):
                continue
            f, a, hit = n.func, n.args, None
            mod = f.value.id if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) else ""
            name = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""
            if name in ("write_text", "write_bytes") and isinstance(f, ast.Attribute) and record_path(f.value, names):
                hit = name
            elif mod == "os" and name in ("replace", "rename") and len(a) > 1 and record_path(a[1], names):
                hit = "os." + name
            elif mod == "json" and name == "dump" and len(a) > 1 and record_path(a[1], names):
                hit = "json.dump"
            elif name == "write_if_changed" and a and record_path(a[0], names):
                hit = name
            elif name == "open" and isinstance(f, ast.Name) and len(a) > 1 and record_path(a[0], names) and \
                    isinstance(a[1], ast.Constant) and WRITE_MODE.search(str(a[1].value)):
                hit = "open"
            elif name == "open" and isinstance(f, ast.Attribute) and record_path(f.value, names) and a and \
                    isinstance(a[0], ast.Constant) and WRITE_MODE.search(str(a[0].value)):
                hit = ".open"
            if hit:
                out.append(f"{path.name}:{n.lineno} {hit}")
    return out


_WATCH = {"on": False, "hits": []}


def _audit_hook(event, args):
    # While the check runs: a write-mode open or a rename of a record (sessions/*.json, runs/*.json, or a temporary
    # file next to one) whose nearest devkit frame is not state.py. Writes made by test code itself are fixtures.
    if not _WATCH["on"] or event not in ("open", "os.rename"):
        return
    try:
        if event == "open":
            target, mode, flags = args
            if isinstance(target, int) or not (
                    (isinstance(mode, str) and WRITE_MODE.search(mode)) or
                    (flags or 0) & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND)):
                return
        else:
            target = args[1]
        p = Path(os.fsdecode(os.fspath(target)))
        if p.parent.name not in ("sessions", "runs") or not p.name.endswith((".json", ".tmp")):
            return
        f = sys._getframe(1)
        while f and not f.f_code.co_filename.startswith(str(LIB / "devkit")):
            f = f.f_back
        if f and not f.f_code.co_filename.endswith("state.py"):
            _WATCH["hits"].append(f"{Path(f.f_code.co_filename).name}:{f.f_lineno} {f.f_code.co_name} → {p.name}")
    except Exception:
        pass


sys.addaudithook(_audit_hook)


class OnlyStateWritesTests(unittest.TestCase):
    def test_no_module_writes_a_session_or_run_record_directly(self):
        hits = [h for f in sorted((LIB / "devkit").glob("*.py")) if f.name != "state.py" for h in direct_writes(f)]
        self.assertEqual(hits, [], "write the session and run records through lib/devkit/state.py "
                                   "(update, patch or replace), never directly")

    def test_the_hooks_and_commands_write_records_only_through_state(self):
        # the suites that drive the hooks, dev progress, dev crew, dispatch and the CI watch, run under an audit
        # hook that sees every file write
        pkg = (__package__ + ".") if __package__ else ""
        suite = unittest.defaultTestLoader.loadTestsFromNames(
            [pkg + m for m in ("test_progress", "test_raci", "test_dispatch", "test_ciwatch", "test_closing_reminder",
                               "test_crew", "test_plan_dag", "test_session_graph")])
        result = unittest.TestResult()
        _WATCH.update(on=True, hits=[])
        try:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                suite.run(result)
        finally:
            _WATCH["on"] = False
        self.assertGreater(result.testsRun, 100)
        self.assertEqual(sorted(set(_WATCH["hits"])), [],
                         f"{len(result.failures) + len(result.errors)} of those tests failed")


if __name__ == "__main__":
    unittest.main()
