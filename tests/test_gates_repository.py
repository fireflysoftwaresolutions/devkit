# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
#
# gates._same_repository: a member's stop asks it for each folder its proof commands ran in. A measured SubagentStop
# ran `git rev-parse --git-common-dir` 132 times for 5 folders (6.3 s at load 10), asking the stop's folder twice on
# every call. Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_gates_repository
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)
from devkit import gates  # noqa: E402


def git(*args):
    subprocess.run(["git", "-c", "user.email=a@example.com", "-c", "user.name=A", *args], check=True,
                   capture_output=True)


class SameRepositoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.repo, self.other, self.worktree = root / "api", root / "web", root / "api-fix"
        for r in (self.repo, self.other):
            git("init", "-q", "-b", "main", str(r))
            git("-C", str(r), "commit", "-q", "--allow-empty", "-m", "start")
        git("-C", str(self.repo), "worktree", "add", "-q", "-b", "fix/x", str(self.worktree))
        self.sub = self.repo / "lib"
        self.sub.mkdir()
        clear = getattr(getattr(gates, "_common_dir", None), "cache_clear", None)
        if clear:
            clear()
            self.addCleanup(clear)

    # each folder asks git for its repository once, however many proof commands ran there
    def test_each_folder_asks_git_once_and_the_answers_stay_right(self):
        asked, real = [], gates.core.gitout

        def counted(folder, *args, **kwargs):
            if args[:2] == ("rev-parse", "--git-common-dir"):
                asked.append(os.path.realpath(folder))
            return real(folder, *args, **kwargs)
        with mock.patch.object(gates.core, "gitout", counted):
            for _ in range(10):
                self.assertTrue(gates._same_repository(str(self.sub), str(self.repo)))
                self.assertTrue(gates._same_repository(str(self.worktree), str(self.repo)))
                self.assertFalse(gates._same_repository(str(self.other), str(self.repo)))
        self.assertEqual(sorted(asked), sorted(str(p) for p in (self.sub, self.repo, self.worktree, self.other)))


if __name__ == "__main__":
    unittest.main()
