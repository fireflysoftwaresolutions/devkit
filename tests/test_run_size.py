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


if __name__ == "__main__":
    unittest.main()
