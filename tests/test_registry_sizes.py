# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
#
# The disk sizes of projects and worktrees (registry.sizes, the size cache). A pass that ran du on 123 paths took 318 s:
# a scheduled job killed at its time limit kept nothing, because every size was stored after the last one. Tests carry
# comments, not docstrings (`dev test prove` leaves out tests with one). Run: python3 -m unittest
# tests.test_registry_sizes
import argparse
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _hermetic  # noqa: E402

_hermetic.activate()

from devkit import audit, cli, core, gc, registry, work  # noqa: E402

HOUR, DAY = 3600, 86400


class SizeCase(unittest.TestCase):
    # a project with one worktree, in a temporary state and handoff folder; the size cache holds what `cached` says
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        state, handoff = root / "state", root / "handoff"
        self.main, self.worktree = root / "Development" / "acme" / "api", root / "Development" / ".worktrees" / "fix"
        for folder in (self.main, self.worktree):
            folder.mkdir(parents=True)
        self.cache = state / "cache" / "sizes.json"
        project = {"id": "acme/api", "owner": "acme", "name": "api", "path": str(self.main), "remote": "",
                   "github": None, "git": True, "canonical": str(self.main), "canonical_ok": True, "main": {},
                   "default_branch": "main", "prs_open": [], "note": "projects/acme/api.md", "last_activity": 0,
                   "worktrees": [{"path": str(self.worktree), "branch": "fix/x", "last_activity": 0}]}
        for patch in (mock.patch.object(core, "STATE", state), mock.patch.object(registry, "STATE", state),
                      mock.patch.object(core, "HANDOFF", handoff), mock.patch.object(registry, "HANDOFF", handoff),
                      mock.patch.object(work, "HANDOFF", handoff), mock.patch.object(audit, "AUDIT", state / "audit"),
                      mock.patch.object(core, "NOTES", handoff / "projects"),
                      mock.patch.object(registry, "NOTES", handoff / "projects"),
                      mock.patch.object(registry, "INITIATIVES", handoff / "initiatives"),
                      mock.patch.object(registry, "discover", side_effect=lambda: ([self.main], [], [])),
                      mock.patch.object(registry, "inspect_repo", lambda m, **kw: json.loads(json.dumps(project))),
                      mock.patch.object(registry, "_main_active", return_value=False),
                      mock.patch.object(registry, "live_sessions", return_value=[]),
                      mock.patch.object(core, "github_user", return_value="ana"),
                      mock.patch("devkit.providers.cached", return_value={}),
                      mock.patch("devkit.ui.warn")):
            patch.start()
            self.addCleanup(patch.stop)

    def cached(self, **ages):
        # the size cache: {path: [KB, measured at]}, each path measured `ages[name]` seconds ago
        now = time.time()
        paths = {"main": str(self.main), "worktree": str(self.worktree)}
        self.cache.parent.mkdir(parents=True, exist_ok=True)
        self.cache.write_text(json.dumps({paths[k]: [100, now - age] for k, age in ages.items()}))

    def stored(self) -> dict:
        return {k: v[0] for k, v in json.loads(self.cache.read_text()).items()} if self.cache.exists() else {}


class SizeStoreTests(SizeCase):
    # a run stopped halfway (the job's time limit) keeps the sizes it had measured
    def test_a_size_is_kept_as_soon_as_it_is_measured(self):
        with mock.patch.object(core, "du_kb", side_effect=[7, SystemExit("killed at the job's time limit")]):
            with self.assertRaises(SystemExit):
                registry.sizes([str(self.main), str(self.worktree)])
        self.assertEqual(self.stored(), {str(self.main): 7})


class DailySizeTests(SizeCase):
    # what a scheduled job asks for: only the sizes older than a day are measured again, the others are kept
    def test_a_map_measures_only_the_sizes_past_the_age_it_is_given(self):
        self.cached(main=2 * HOUR, worktree=2 * DAY)
        with mock.patch.object(core, "du_kb", return_value=7) as du:
            reg = registry.build(with_prs=False, with_sizes=True, size_max_age=registry.SIZE_MAX_AGE)
        self.assertEqual([c.args[0] for c in du.call_args_list], [str(self.worktree)])
        [p] = [p for p in reg["projects"] if p["id"] == "acme/api"]
        self.assertEqual((p["size_kb"], p["worktrees"][0]["size_kb"]), (100, 7))


class JobSizeTests(SizeCase):
    # the hourly scheduled sync measures only the sizes older than a day: one measured two hours ago is kept
    def test_the_scheduled_sync_measures_only_sizes_older_than_a_day(self):
        self.cached(main=2 * HOUR, worktree=2 * DAY)
        args = argparse.Namespace(session=None, finish=False, offline=False, scheduled=True, no_push=False,
                                  quiet=True, renew=None, delay=0, flush_at=0)
        with mock.patch.object(core, "du_kb", return_value=7) as du:
            reg = cli._sync_map(args)
        self.assertEqual([c.args[0] for c in du.call_args_list], [str(self.worktree)])
        [p] = [p for p in reg["projects"] if p["id"] == "acme/api"]
        self.assertEqual((p["size_kb"], p["worktrees"][0]["size_kb"]), (100, 7))

    # the nightly gc reuses the sizes the sync measured that day instead of measuring every project again
    def test_gc_reuses_the_sizes_measured_that_day(self):
        self.cached(main=2 * HOUR, worktree=5 * HOUR)
        args = argparse.Namespace(apply=False, verbose=False, yes=False, auto_only=False)
        with mock.patch.object(core, "du_kb", return_value=7) as du, \
                mock.patch.object(gc, "plan", return_value={"actions": [], "notes": [], "reclaimable_kb": 0}), \
                mock.patch("builtins.print"):
            self.assertEqual(cli._gc_unattended(args), 0)
        self.assertEqual(du.call_count, 0)


if __name__ == "__main__":
    unittest.main()
