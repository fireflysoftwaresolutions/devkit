# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""The callers that read a crew lane's files per checkout: `dev commit` (gitx._commit_lane) and the edit advice
(hooks._scope_advice). A lane whose steps count in two checkouts holds each step's files only in that step's
checkout (progress.lane_scope and lane_home with the checkout), as `dev crew owner` reads it (progress.scope_holders).
Run: python3 -m unittest tests.test_crew_lanes_callers"""
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)
from devkit import gitx, hooks  # noqa: E402
from devkit import progress as pg  # noqa: E402
from test_progress import TempState, launch, member_call, repo_with_worktrees  # noqa: E402


class TwoCheckoutLaneTests(unittest.TestCase):
    # Tank's lane runs "ui", whose scope was given in worktree A, and "api", given in worktree B (a record with two
    # build steps in one lane, as a run saved before one step per lane could hold, and as a reviewer's lane holds two
    # reviews): every glob counted in the first step's checkout, so dev commit in A took lib/** files there
    def setUp(self):
        state = TempState().__enter__()
        self.addCleanup(state.__exit__, None, None, None)
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        t0 = time.time() - 3600
        self.main, self.wta, self.wtb = repo_with_worktrees(d.name, Path(d.name) / "wtA", Path(d.name) / "wtB")
        pg.start("Fix", plan=["ui=30m", "api=30m"], now=t0)
        pg.assign("ui", "Tank", scope=f"{self.wta}/ui/**", cwd=str(self.wta), why="test", now=t0)
        pg.assign("api", "Tank", scope=f"{self.wtb}/lib/**", cwd=str(self.wtb), why="test", now=t0)
        launch("a_tank", "devkit:tank", "Tank: ui", at=t0 + 60)
        run = pg.load_run("claude", "s1")
        api = next(s for s in run["plan"] if s["name"] == "api")
        api.update(owner="a_tank", state="running", started=t0 + 120, taken=t0 + 120)
        api.pop("intent", None)
        pg.run_path("claude", "s1").write_text(json.dumps(run))

    def test_dev_commit_in_each_checkout_takes_only_the_files_of_the_step_that_counts_there(self):
        with member_call("a_tank", "dev commit"):
            a = gitx._commit_lane(SimpleNamespace(top=str(self.wta)))
            b = gitx._commit_lane(SimpleNamespace(top=str(self.wtb)))
        self.assertEqual((a[1], b[1]), ([["ui/**"]], [["lib/**"]]))
        self.assertEqual([gitx._own("ui/x.ts", str(self.wta), a[1], a[2]), gitx._own("lib/x.py", str(self.wta), a[1], a[2]),
                          gitx._own("lib/x.py", str(self.wtb), b[1], b[2]), gitx._own("ui/x.ts", str(self.wtb), b[1], b[2])],
                         [True, False, True, False])

    def test_the_edit_advice_reads_each_steps_scope_in_its_own_checkout(self):
        def advice(path):
            return hooks._scope_advice("claude", {"session_id": "s1", "agent_id": "a_tank", "tool_name": "Edit",
                                                  "cwd": str(self.main), "tool_input": {"file_path": str(path)}})
        self.assertEqual((advice(self.wta / "ui" / "x.ts"), advice(self.wtb / "lib" / "x.py")), ([], []))
        self.assertIn("outside", " ".join(advice(self.wta / "lib" / "x.py")))
        self.assertIn("outside", " ".join(advice(self.wtb / "ui" / "x.ts")))


if __name__ == "__main__":
    unittest.main()
