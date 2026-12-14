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


if __name__ == "__main__":
    unittest.main()
