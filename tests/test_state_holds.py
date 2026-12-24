# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# What keeps a session's lock short while many lanes work: a hook that changes nothing neither takes the lock nor
# writes, the message store is written only when what it is read for changed, and no writer loses another's change.
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_state_holds -v
import multiprocessing
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

for _d in ("lib", "tests"):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / _d))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)
from devkit import core, messaging, state  # noqa: E402
from devkit import progress as pg  # noqa: E402
from test_progress import TempState, launch  # noqa: E402


def lane_writes(aid, rounds):
    # one lane's own process: notes and questions, as its commands write them
    for i in range(rounds):
        pg.note(f"{aid} note {i}", from_agent=aid)
        pg.crew_ask(f"{aid} question {i}", from_agent=aid)


class HoldCase(unittest.TestCase):
    def setUp(self):
        self.state = TempState().__enter__()
        self.addCleanup(self.state.__exit__, None, None, None)
        pg.start("Lockers", plan=["doors=20m", "codes=20m"])
        pg.assign("doors", "Tank", why="test")
        launch("a_tank", "devkit:tank", "Tank: doors")
        self.run_file = pg.run_path("claude", "s1")

    def run_(self):
        return pg.load_run("claude", "s1")

    def store(self):
        return pg._message_path(self.run_()["run_id"])

    def lane_hook(self):
        return pg.bind("claude", {"session_id": "s1", "agent_id": "a_tank", "agent_type": "devkit:tank"})


class QuietHookTests(HoldCase):
    def test_a_working_lanes_hook_goes_on_while_another_process_holds_the_session(self):
        held, done = threading.Event(), threading.Event()

        def other():
            with state.hold(self.run_file):
                held.set()
                done.wait(20)
        t = threading.Thread(target=other)
        t.start()
        self.addCleanup(t.join)
        self.addCleanup(done.set)
        held.wait(20)
        with mock.patch.object(state, "WAIT", 0.2):
            self.assertIsNone(self.lane_hook())  # StateHeld, had it asked for the lock

    def test_a_step_that_waits_for_the_lane_is_still_taken_at_its_next_hook(self):
        pg.step("doors built", which="doors", check="✓ 9 tests pass", from_agent="a_tank")
        run = self.run_()
        run["plan"][1].update(state="pending", owner="main", label="Tank", intent={"member": "Tank", "lane": None, "ts": 1})
        pg._save(run)
        self.lane_hook()
        self.assertEqual(self.run_()["plan"][1]["owner"], "a_tank")

    def test_an_event_that_changes_nothing_writes_nothing(self):
        before = pg._signature(self.run_file)
        pg._run_event("claude", "s1", lambda run: None)
        self.assertEqual(pg._signature(self.run_file), before)
        pg._run_event("claude", "s1", lambda run: run["agents"]["a_tank"].update(last_seen=1))
        self.assertEqual(self.run_()["agents"]["a_tank"]["last_seen"], 1)


class MessageStoreTests(HoldCase):
    def setUp(self):
        super().setUp()
        self.m = pg.crew_ask("Which size comes first?", from_agent="a_tank")

    def test_a_note_leaves_the_message_store_as_it_is(self):
        before = pg._signature(self.store())
        pg.note("doors half done", from_agent="a_tank")
        self.assertEqual(pg._signature(self.store()), before)
        self.assertEqual(self.run_()["agents"]["a_tank"]["updates"][-1]["text"], "doors half done")

    def test_a_receipt_only_the_store_has_survives_the_next_notes(self):
        page = pg.crew_read(self.m["ref"])
        pg.crew_ack(self.m["ref"], digest=page["digest"], generation=page["generation"])
        pg.note("doors half done", from_agent="a_tank")
        pg.crew_ask("And the colour?", from_agent="a_tank")
        kept = next(m for m in self.run_()["messages"] if m["id"] == self.m["id"])
        self.assertIn("main", kept["receipts"])

    def test_a_store_that_went_missing_is_written_again(self):
        self.store().unlink()
        pg.note("doors half done", from_agent="a_tank")
        self.assertIn("Which size comes first?", self.store().read_text())

    def test_a_run_that_moves_to_a_new_session_id_moves_its_store_too(self):
        run = self.run_()
        run["session"] = "s2"
        pg._save(run)
        self.assertEqual(state.load_bounded(pg._message_path(run["run_id"]), None)["session"], "s2")


class CapacityTests(unittest.TestCase):
    def test_a_record_past_the_limit_is_refused_however_marshal_measures_it(self):
        with mock.patch.object(messaging, "STORE_MAX", 6000):
            messaging.check_capacity({"messages": [{"text": "\x01" * 900}]})  # 5,400 characters of JSON escapes
            for doc in ({"messages": [{"text": "\x01" * 1100}]}, {"messages": [None] * 1300},
                        {"messages": ["door"] * 1000}, {"messages": [1e-300 / 3] * 260}):
                with self.assertRaises(messaging.MessageError):
                    messaging.check_capacity(doc)

    def test_a_record_nested_past_the_limit_still_reads_as_corrupt(self):
        import json
        import tempfile
        deep = "{}"
        for _ in range(core.JSON_MAX_DEPTH):  # the empty record above them makes one level more than the limit
            deep = '{"x": %s}' % deep
        with tempfile.TemporaryDirectory() as d:
            p = Path(d).resolve() / "messaging-v2" / "deep.json"
            p.parent.mkdir(mode=0o700)
            p.write_text(deep)
            p.chmod(0o600)
            with self.assertRaises(state.StateCorrupt):
                state.load_bounded(p, None)
            p.write_text(json.dumps(json.loads(deep)["x"]))  # one level less
            self.assertIn("x", state.load_bounded(p, None))


class ManyWritersTests(HoldCase):
    def test_ten_lanes_that_write_at_once_lose_nothing(self):
        for i in range(10):
            launch(f"a{i}", "devkit:tank", f"Tank: part {i}")
        ctx = multiprocessing.get_context("fork")
        with mock.patch.object(state, "WAIT", 60), mock.patch.object(state, "SAY_BUSY", False):
            workers = [ctx.Process(target=lane_writes, args=(f"a{i}", 3)) for i in range(10)]
            for w in workers:
                w.start()
            for w in workers:
                w.join(120)
        self.assertEqual([w.exitcode for w in workers], [0] * 10)
        run = self.run_()
        self.assertEqual(sorted(u["text"] for i in range(10) for u in run["agents"][f"a{i}"]["updates"]),
                         sorted(f"a{i} note {n}" for i in range(10) for n in range(3)))
        asked = [m for m in run["messages"] if " question " in m["text"]]
        self.assertEqual((len(asked), len({m["id"] for m in asked})), (30, 30))


if __name__ == "__main__":
    unittest.main()
