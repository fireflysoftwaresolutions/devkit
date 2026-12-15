# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""`dev ls` names every project so that no two rows read the same, within the terminal's width: a name too long for
its column keeps its repository name whole and shortens its owner. Each test builds its own projects map, handoff
and state folders in a temporary directory; no git call, nothing reads the developer's projects. Run:
python3 -m unittest tests.test_ls -v"""
import argparse
import contextlib
import io
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)

from devkit import cli, core, registry, ui, work  # noqa: E402

NAMESAKES = ("acme-industries-europe/devkit", "acme-industries-europe/kit-consulting",
             "fireflysoftwaresolutions/devkit", "fireflysoftwaresolutions/kit-consulting")


class LsNamesTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        handoff, state = self.root / "handoff", self.root / "state"
        handoff.mkdir()
        state.mkdir()
        for patch in (mock.patch.object(core, "HANDOFF", handoff), mock.patch.object(work, "HANDOFF", handoff),
                      mock.patch.object(core, "STATE", state), mock.patch.object(registry, "STATE", state)):
            patch.start()
            self.addCleanup(patch.stop)

    def project(self, pid, here=True, canonical_ok=True):
        owner, _, name = pid.rpartition("/")
        folder = self.root / pid.replace("/", "__")
        if here:
            folder.mkdir()
        co = {"branch": "main", "path": str(folder), "modified": 0, "untracked": 0, "ahead": 0, "behind": 0,
              "unpushed": 0, "last_commit": "fix: a thing", "last_commit_ts": 0} if here else {}
        return {"id": pid, "owner": owner, "name": name, "path": str(folder) if here else None, "local": here,
                "main": co, "worktrees": [], "canonical_ok": canonical_ok, "canonical": str(folder) if here else "",
                "stack": [], "commands": [], "prs_open": [], "prs_known": False,
                "last_activity": int(time.time()) - 300, "size_kb": None, "status_line": None, "remote": "",
                "default_branch": "main"}

    def ls(self, cols, projects, all_=False):
        out = io.StringIO()
        reg = {"projects": list(projects), "issues": [], "sessions": []}
        with contextlib.redirect_stdout(out), mock.patch.object(cli, "_reg", lambda **kw: reg), \
                mock.patch.object(ui, "width", return_value=cols):
            rc = cli.cmd_ls(argparse.Namespace(offline=True, names=False, all=all_, json=False))
        self.assertEqual(rc, 0)
        lines = out.getvalue().splitlines()
        for ln in lines:
            self.assertLessEqual(ui.visible_len(ln), cols, ln)
        return lines

    def name_cells(self, cols, projects):
        lines = self.ls(cols, projects)
        head = next(i for i, ln in enumerate(lines) if "NAME" in ln and "BRANCH" in ln)
        start, stop = lines[head].index("NAME"), lines[head].index("BRANCH")
        rows = [ln for ln in lines[head + 1:] if ln.strip()][:len(projects)]
        return [ln[start:stop].rstrip() for ln in rows]

    def test_long_names_lose_the_end_of_their_owner_so_every_row_reads_differently(self):
        cells = self.name_cells(80, [self.project(p) for p in NAMESAKES])
        self.assertEqual(len(set(cells)), 4, cells)
        self.assertEqual(sorted(c.rsplit("/", 1)[-1] for c in cells),
                         ["devkit", "devkit", "kit-consulting", "kit-consulting"])
        self.assertEqual(sorted(c[:3] for c in cells), ["acm", "acm", "fir", "fir"])

    def test_a_wide_terminal_shows_an_owner_and_name_alias_whole_without_repeating_the_name(self):
        cells = self.name_cells(120, [self.project(p) for p in NAMESAKES])
        self.assertEqual(sorted(cells), list(NAMESAKES))

    def test_a_shortened_name_outside_the_layout_keeps_its_mark(self):
        projects = [self.project(p, canonical_ok=p != NAMESAKES[1]) for p in NAMESAKES]
        cells = self.name_cells(80, projects)
        marked = [c for c in cells if c.endswith(" !")]
        self.assertEqual(len(marked), 1, cells)
        self.assertTrue(marked[0][:-2].endswith("/kit-consulting"), marked)
        self.assertEqual(len(set(cells)), 4, cells)

    def test_the_portfolio_list_shortens_names_by_their_owner_so_each_reads_differently(self):
        here = [self.project(p) for p in NAMESAKES + ("fireflysoftwaresolutions/kit-consulting-archive",)]
        away = [self.project(p, here=False) for p in ("acme-industries-europe/kit-consulting-archive",
                                                      "acme-industries-europe/planner")]
        lines = self.ls(80, here + away, all_=True)
        group = next(i for i, ln in enumerate(lines) if ln.strip().startswith("acme-industries-europe ·"))
        cells = []
        for ln in lines[group + 1:]:
            if not ln.startswith("    ") or ln.startswith("     "):
                break
            cells += [c.strip() for c in ln.split("  ") if c.strip()]
        self.assertEqual(len(cells), 2, cells)
        self.assertIn("planner", cells)
        archive = next(c for c in cells if c != "planner")
        self.assertTrue(archive.startswith("acm") and archive.endswith("/kit-consulting-archive"), cells)


if __name__ == "__main__":
    unittest.main()
