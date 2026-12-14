# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# What a hook pays for a large crew run: an idle run is never parsed to learn its age, the moot check reads the plan
# once per run, a moot question is told and closed once, message delivery gives way to the hook's budget, a process
# reads an unchanged run once, and settled messages leave the live run for its archive.
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_run_size
import json
import os
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parent
sys.path.insert(0, str(ROOT / "lib"))
sys.path.insert(0, str(TESTS))
import _hermetic  # noqa: E402

_hermetic.activate()  # a probe that imports this module by path gets the suite's temporary home too

from devkit import core  # noqa: E402
from devkit import progress as pg  # noqa: E402
from test_progress import TempState  # noqa: E402


def _reads_of(paths):
    # count core.read_json calls on `paths` while the patch is active -> (patch, list of the paths read)
    seen, real = [], core.read_json

    def read_json(path, *a, **k):
        if str(path) in {str(p) for p in paths}:
            seen.append(str(path))
        return real(path, *a, **k)
    return mock.patch.object(core, "read_json", read_json), seen


class IdleRunTests(unittest.TestCase):
    # run files of other sessions on this Mac: a fresh one, and one idle for days
    def setUp(self):
        self.state = TempState().__enter__()
        self.addCleanup(self.state.__exit__, None, None, None)
        pg.RUNS.mkdir(parents=True, exist_ok=True)
        lane = {"state": "running", "label": "Tank: api"}
        self.fresh = pg.RUNS / "codex-fresh.json"
        self.fresh.write_text(json.dumps({"agent": "codex", "session": "fresh", "goal": "Export", "state": "running",
                                          "started": time.time(), "agents": {"a_tank": lane}}))
        self.idle = pg.RUNS / "codex-idle.json"
        self.idle.write_text(json.dumps({"agent": "codex", "session": "idle", "goal": "Old", "state": "running",
                                         "started": time.time() - 9 * 86400, "agents": {"a_tank": lane}}))
        old = time.time() - 6 * 86400
        os.utime(self.idle, (old, old))

    def test_an_idle_run_is_not_parsed_to_learn_its_age(self):
        patch, seen = _reads_of([self.idle])
        with patch:
            live = pg.active_runs()
            listed = pg.runs_listing("codex", "a_tank", "other")
        self.assertEqual([r["session"] for r in live], ["fresh"])
        self.assertEqual(listed, ["fresh"])
        self.assertEqual(seen, [])  # its modification time already says it is not live


class _Counted(list):
    # a plan that counts the passes over it
    passes = 0

    def __iter__(self):
        type(self).passes += 1
        return super().__iter__()


class MootIndexTests(unittest.TestCase):
    # a long run: 40 ended lanes, each with 15 questions to the tech lead, and 60 steps, a few of them still open
    def run_(self):
        agents = {f"a{i}": {"state": "done" if i % 4 else "running"} for i in range(40)}
        plan = [{"name": f"s{j}", "owner": f"a{j % 40}", "state": "running" if j % 9 == 0 else "done"}
                for j in range(60)]
        msgs = [{"id": f"M{n}", "to": "main", "from": f"a{n % 40}", "kind": "question", "text": "?"}
                for n in range(600)]
        return {"agent": "claude", "agents": agents, "plan": plan, "messages": msgs}

    def test_open_questions_read_the_plan_once_with_the_same_answer(self):
        run = self.run_()
        # by hand: a question waits while its lane runs, or its lane has ended but owns a running step
        owners = {s["owner"] for s in run["plan"] if s["state"] == "running"}
        expected = [m["id"] for m in run["messages"]
                    if run["agents"][m["from"]]["state"] == "running" or m["from"] in owners]
        _Counted.passes = 0
        run["plan"] = _Counted(run["plan"])
        got = [m["id"] for m in pg._open_questions(run)]
        self.assertEqual(got, expected)
        self.assertLessEqual(_Counted.passes, 2)  # one pass to index the steps, not one per question


class MootOnceTests(unittest.TestCase):
    # a member asked the tech lead, then its lane ended with its step: nobody waits on the question any more
    def setUp(self):
        from test_progress import launch
        self.state = TempState().__enter__()
        self.addCleanup(self.state.__exit__, None, None, None)
        pg.start("Export", plan=["api=30m"])
        pg.assign("api", "Tank", why="the api")
        launch("a_tank", "devkit:tank", "Tank: api")
        # longer than its preview, as most were: shown only in part, it is not read on delivery and is due again
        pg.crew_ask("Which schema version should the export use for the invoices of last month? " * 4,
                    from_agent="a_tank")
        with pg._tx("claude", "s1"):
            run = pg.load_run("claude", "s1")
            run["agents"]["a_tank"]["state"] = "done"
            run["plan"][0]["state"] = "done"
            pg._save(run)

    def moot_records(self):
        from devkit import audit
        return audit.records(1, action="crew.message-moot")

    def test_a_moot_question_is_told_and_closed_once(self):
        from devkit import watch
        first = watch.mail("claude", "s1", "main")
        self.assertIn("moot", first)
        self.assertEqual(len(self.moot_records()), 1)
        with pg._tx("claude", "s1"):  # a minute and more goes by: an unread message would be due again
            run = pg.load_run("claude", "s1")
            for m in run["messages"]:
                if m.get("notification_at"):
                    m["notification_at"] -= 120
            pg._save(run)
        before = os.stat(pg.run_path("claude", "s1")).st_ino
        self.assertNotIn("moot", watch.mail("claude", "s1", "main"))
        self.assertEqual(len(self.moot_records()), 1)  # one record, not one a minute
        self.assertEqual(os.stat(pg.run_path("claude", "s1")).st_ino, before)  # and no rewrite of the run
        q = next(m for m in pg.load_run("claude", "s1")["messages"] if m.get("from") == "a_tank")
        self.assertTrue(q.get("closed"))
        self.assertTrue(str(q.get("reason") or "").startswith("moot"), q.get("reason"))


class DeliveryBudgetTests(unittest.TestCase):
    # a member's report waits for the tech lead; the hook delivering it may have no time left
    def setUp(self):
        from devkit import budget
        from test_progress import launch
        self.state = TempState().__enter__()
        self.addCleanup(self.state.__exit__, None, None, None)
        self.addCleanup(budget.stop)
        pg.start("Export", plan=["api=30m"])
        pg.assign("api", "Tank", why="the api")
        launch("a_tank", "devkit:tank", "Tank: api")
        pg.crew_ask("The export endpoint is done and its tests pass. " * 5, from_agent="a_tank", kind="notice")

    def due(self):
        return [m["id"] for m in pg._take_messages("claude", "s1", "main", mark=False)]

    def test_message_delivery_waits_for_a_hook_with_time_to_spare(self):
        from devkit import budget
        budget.start(0.0)
        self.assertEqual(pg._mail("claude", "s1", "main"), "")
        self.assertEqual(pg._take_messages("claude", "s1", "main"), [])
        budget.stop()
        self.assertEqual(self.due(), ["M1"])  # still due: the next hook with time delivers it
        self.assertIn("M1", pg._mail("claude", "s1", "main"))
        self.assertEqual(self.due(), [])

    def test_a_frame_out_of_time_is_not_taken_and_comes_back(self):
        from devkit import budget, watch
        with watch.context_notifications():
            shown = watch.mail("claude", "s1", "main")
            self.assertIn("M1", shown)
            budget.start(0.0)  # the hook's time ran out while the frame went out
            watch.confirm_context_notifications(shown)
        budget.stop()
        self.assertEqual(self.due(), ["M1"])  # shown once more later, never lost


class LoadOnceTests(unittest.TestCase):
    # a run with a message in the canonical store
    def setUp(self):
        from test_progress import launch
        self.state = TempState().__enter__()
        self.addCleanup(self.state.__exit__, None, None, None)
        pg.start("Export", plan=["api=30m"])
        pg.assign("api", "Tank", why="the api")
        launch("a_tank", "devkit:tank", "Tank: api")
        pg.crew_ask("The export endpoint is done.", from_agent="a_tank", kind="notice")

    def test_a_process_reads_an_unchanged_run_once_and_each_caller_gets_its_own_copy(self):
        from devkit import audit, state
        reads, real = [], state.load_bounded

        def load_bounded(path, *a, **k):
            reads.append(Path(path).name)
            return real(path, *a, **k)
        pg._READ.clear()  # a new process: nothing read yet
        with mock.patch.object(state, "load_bounded", load_bounded):
            first = pg.load_run("claude", "s1")
            first["goal"] = "changed by its caller"  # a writer changes what it loaded
            for _ in range(5):
                again = pg.load_run("claude", "s1")
                self.assertEqual(again["goal"], "Export")
                audit._context()
            self.assertEqual(len(reads), 2)  # the run file and its message store, once each
            with pg._tx("claude", "s1"):
                run = pg.load_run("claude", "s1")
                run["goal"] = "Export v2"
                pg._save(run)
            self.assertEqual(pg.load_run("claude", "s1")["goal"], "Export v2")  # a saved run is read again
        self.assertEqual(len(reads), 4)


class SettledArchiveTests(unittest.TestCase):
    # three days ago a member sent five reports, which the tech lead read, and a question still open; today, one more
    # report the tech lead read
    def setUp(self):
        from test_progress import launch
        self.state = TempState().__enter__()
        self.addCleanup(self.state.__exit__, None, None, None)
        pg.start("Export", plan=["api=30m"])
        pg.assign("api", "Tank", why="the api")
        launch("a_tank", "devkit:tank", "Tank: api")
        old = time.time() - 3 * 86400
        self.reports = [pg.crew_ask(f"Report {i}: the export handles {i} more cases. " * 6, from_agent="a_tank",
                                    kind="notice", now=old + i)["id"] for i in range(5)]
        self.question = pg.crew_ask("Which schema version should the export use?", from_agent="a_tank",
                                    now=old + 10)["id"]
        self.today = pg.crew_ask("Report: the export is reviewed. " * 6, from_agent="a_tank", kind="notice")["id"]
        self.read(self.reports + [self.today])

    def read(self, ids):
        with pg._tx("claude", "s1"):  # the tech lead acknowledged them (dev crew ack)
            run = pg.load_run("claude", "s1")
            for m in run["messages"]:
                if m["id"] in ids:
                    m.setdefault("receipts", {})["main"] = {"digest": m["body_sha256"], "generation": 1}
            pg._save(run)

    def stored_ids(self):
        from devkit import messaging
        run_file = json.loads(pg.run_path("claude", "s1").read_text())
        store = json.loads(pg._message_path(messaging.run_id(run_file)).read_text())
        return [m["id"] for m in run_file["messages"]], [m["id"] for m in store["messages"]]

    def test_messages_settled_for_a_day_leave_the_live_run_and_stay_readable(self):
        live = [m["id"] for m in pg.load_run("claude", "s1")["messages"]]
        self.assertEqual(live, [self.question, self.today])  # an open question and a fresh report stay
        self.assertEqual(self.stored_ids(), (live, live))  # in the run file and the message store alike
        run = pg.load_run("claude", "s1")
        self.assertEqual([m["id"] for m in pg.settled_messages(run)], self.reports)
        self.assertIn("Report 2", pg.crew_read(self.reports[2])["text"])  # read in full as before
        self.assertEqual({m["id"] for m in pg.crew_inbox(all_=True)}, set(self.reports + [self.question, self.today]))
        nxt = pg.crew_ask("Report: done.", from_agent="a_tank", kind="notice")["id"]
        self.assertNotIn(nxt, self.reports + [self.question, self.today])

    def test_the_newest_message_stays_live_so_an_older_devkit_never_reuses_an_id(self):
        self.read([self.question])  # say the question was read and answered too, all three days ago
        with pg._tx("claude", "s1"):
            run = pg.load_run("claude", "s1")
            for m in run["messages"]:
                if m["id"] == self.question:
                    m["answered"] = True
                m["ts"] = m["created_at"] = time.time() - 3 * 86400
                m.pop("notification_at", None)
            pg._save(run)
        live = [m["id"] for m in pg.load_run("claude", "s1")["messages"]]
        self.assertEqual(live, [self.today])  # the highest id: an older copy numbers its next message after it


if __name__ == "__main__":
    unittest.main()
