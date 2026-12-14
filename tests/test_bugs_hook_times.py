# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# How long each hook run takes (bugs.hook_times): p50 and p95 per event over the days asked for, in `dev time`, and
# the day files of the hook times, kept as long as the timing ledger keeps its records.
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_bugs_hook_times
import contextlib
import io
import json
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

from devkit import bugs, cli  # noqa: E402
from devkit import progress as pg  # noqa: E402
from test_bugs_detect import BugState  # noqa: E402
from test_language_neutral_hooks import HookCase  # noqa: E402


def _limits(**seconds):
    # the hook settings' time limits by event (bugs._hook_limits)
    return mock.patch.object(bugs, "_hook_limits", lambda: {k.replace("_", "-"): v for k, v in seconds.items()})


class HookTimeTests(BugState, HookCase):
    def setUp(self):
        super().setUp()
        self.bug_state()
        self.times = self.root / "timing" / "hooks"
        p = mock.patch.object(bugs, "HOOK_TIMES", self.times)
        p.start()
        self.addCleanup(p.stop)

    def records(self):
        return [json.loads(x) for f in sorted(self.times.glob("*.jsonl")) for x in f.read_text().splitlines()]

    def test_hook_times_give_p50_and_p95_per_event(self):
        now = time.time()
        self.times.mkdir(parents=True)
        lines = [{"ts": now - 60, "event": "pre-tool", "agent": "claude", "session": "s1", "secs": n / 10}
                 for n in range(1, 21)]  # 0.1 s to 2.0 s
        lines.append({"ts": now - 60, "event": "stop", "agent": "codex", "session": "s2", "secs": 4.0,
                      "skipped": ["continuity"]})
        lines.append({"ts": now - 9 * 86400, "event": "stop", "agent": "codex", "session": "s2", "secs": 9.0})
        (self.times / time.strftime("%Y-%m-%d.jsonl")).write_text("".join(json.dumps(x) + "\n" for x in lines))
        with _limits(pre_tool=15, stop=10):
            got = bugs.hook_times(7, now=now)
        self.assertEqual(got["pre-tool"]["runs"], 20)
        self.assertAlmostEqual(got["pre-tool"]["p50"], 1.05)
        self.assertAlmostEqual(got["pre-tool"]["p95"], 1.9)  # nearest rank: the 19th of 20
        self.assertAlmostEqual(got["pre-tool"]["max"], 2.0)
        self.assertEqual(got["pre-tool"]["limit"], 15)
        self.assertEqual((got["stop"]["runs"], got["stop"]["max"], got["stop"]["skipped"]), (1, 4.0, 1))

    def test_dev_time_shows_the_hooks_p50_and_p95(self):
        self.times.mkdir(parents=True)
        lines = [{"ts": time.time() - 60, "event": "post-tool", "agent": "claude", "session": "s1", "secs": s}
                 for s in (0.25, 0.5, 0.75)]
        (self.times / time.strftime("%Y-%m-%d.jsonl")).write_text("".join(json.dumps(x) + "\n" for x in lines))
        out = io.StringIO()
        with contextlib.redirect_stdout(out), _limits(post_tool=10), mock.patch.object(pg, "active_runs", lambda: []):
            self.assertEqual(cli.main(["time"]), 0)
        row = next((x for x in out.getvalue().splitlines() if "post-tool" in x), "")
        self.assertRegex(row, r"post-tool\s+3\s+0\.50 s\s+0\.75 s\s+0\.75 s\s+10 s", out.getvalue())

    def test_hook_time_files_older_than_the_timing_ledger_are_removed(self):
        self.times.mkdir(parents=True)
        old = self.times / time.strftime("%Y-%m-%d.jsonl", time.localtime(time.time() - 100 * 86400))
        kept = self.times / time.strftime("%Y-%m-%d.jsonl", time.localtime(time.time() - 30 * 86400))
        for f in (old, kept):
            f.write_text(json.dumps({"ts": 1, "event": "stop", "secs": 1.0}) + "\n")
        bugs.hook_ended("stop", "s1", agent="claude", secs=0.4)  # the day's first record
        self.assertFalse(old.exists())
        self.assertTrue(kept.exists())
        self.assertEqual([r["secs"] for r in self.records() if r.get("session") == "s1"], [0.4])


if __name__ == "__main__":
    unittest.main()
