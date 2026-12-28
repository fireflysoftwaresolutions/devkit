# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# lane_states, which every count and list of the crew at work reads (headline, crew_summary, slot_use, brief,
# working_agents), learns from every live run on this Mac whether each lane's member still works. The Stop hook asks
# for several of those views, and each one read and parsed every live run from disk again: seven parses of a 5.6 MB
# run with a thousand lanes in one hook, the hook's slowest part, until it ran out of time. A run file that has not
# changed since this process parsed it is not parsed again; one another process wrote since is.
# Progress state in a temporary folder (test_progress.TempState).
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_progress_live_runs -v
import sys
import unittest
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS.parent / "lib"))
sys.path.insert(0, str(TESTS))
import _hermetic  # noqa: E402

_hermetic.activate()  # run alone, this module gets the suite's temporary home too

from devkit import core, state  # noqa: E402
from devkit import progress as pg  # noqa: E402
from test_progress import TempState, launch  # noqa: E402


class LiveRunReadTests(unittest.TestCase):
    def setUp(self):
        self.state = TempState().__enter__()
        self.addCleanup(self.state.__exit__, None, None, None)
        pg.start("Feature", plan=["parser"])
        pg.assign("parser", "Neo")
        launch("a1", "devkit:neo", "Neo: parser")
        self.file = pg.run_path("claude", "s1")

    def test_lane_states_parses_an_unchanged_run_once_and_a_run_written_since_again(self):
        reads, real = [], core.read_json

        def counted(path, *a, **k):
            if Path(path) == self.file:
                reads.append(path)
            return real(path, *a, **k)
        run = pg.load_run("claude", "s1")
        with mock.patch.object(core, "read_json", counted):
            for _ in range(5):  # the views one Stop hook asks for
                self.assertEqual(pg.lane_states(run)["a1"]["state"], "working")
            once = len(reads)
            state.update(self.file, lambda d: d.update(note="written by another hook"))
            pg.lane_states(run)
        self.assertEqual((once, len(reads)), (1, 2))


if __name__ == "__main__":
    unittest.main()
