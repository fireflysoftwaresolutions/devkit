# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
#
# `dev install` loads the scheduled jobs through launchctl. launchd unloads a job in the background, so a job loaded
# again at once can be refused ("Bootstrap failed: 5: Input/output error"), and it then stayed unloaded until the next
# install. launchctl is a stand-in that behaves so. Tests carry comments, not docstrings (`dev test prove` leaves out
# tests with one). Run: python3 -m unittest tests.test_jobs_load
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import _hermetic  # noqa: E402

_hermetic.activate()
sys.path.insert(0, str(ROOT / "lib"))

from devkit import audit, core, jobs  # noqa: E402
import _sandbox  # noqa: E402

# `launchctl` whose jobs are files in $T/loaded; an unloaded job goes away after `leaving` more questions about it, and
# a load is refused while it is still there, or `refuse` times
LAUNCHCTL = """#!/bin/sh
T="{root}"
echo "$1" >> "$T/calls"
case "$1" in
  print) j="$T/loaded/$(basename "$2")"
    if [ -s "$j" ]; then n=$(cat "$j"); if [ "$n" -le 1 ]; then rm -f "$j"; else echo $((n - 1)) > "$j"; fi; exit 0; fi
    [ -e "$j" ] ;;
  bootout) j="$T/loaded/$(basename "$2")"; [ -e "$j" ] || exit 3
    if [ {leaving} -gt 0 ]; then echo {leaving} > "$j"; else rm -f "$j"; fi ;;
  bootstrap) j="$T/loaded/$(basename "$3" .plist)"
    n=$(cat "$T/refuse"); if [ "$n" -gt 0 ]; then echo $((n - 1)) > "$T/refuse"; fi
    if [ -e "$j" ] || [ "$n" -gt 0 ]; then echo "Bootstrap failed: 5: Input/output error" >&2; exit 5; fi
    touch "$j" ;;
esac
"""


class LoadingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "loaded").mkdir()
        (self.root / "bin").mkdir()
        env = _sandbox.env(stubs=[self.root / "bin"])
        for p in (mock.patch.object(jobs, "AGENTS_DIR", self.root / "agents"),
                  mock.patch.object(jobs, "LOGS", self.root / "logs"), mock.patch.dict(core.GIT_ENV, env),
                  mock.patch.object(audit, "AUDIT", self.root / "audit"),
                  mock.patch.object(jobs, "RETRY_WAIT", 0.01, create=True),
                  mock.patch.object(jobs, "jobs", lambda: {"tidy": {"enabled": True, "cmd": ["gc"], "at": "04:00"}})):
            p.start()
            self.addCleanup(p.stop)

    def launchctl(self, leaving=0, refuse=0):
        f = self.root / "bin" / "launchctl"
        f.write_text(LAUNCHCTL.format(root=self.root, leaving=leaving))
        f.chmod(0o755)
        (self.root / "refuse").write_text(f"{refuse}\n")

    def install_again(self):
        # the job is loaded, and its plist changes, as every update changes the copy it runs
        (self.root / "loaded" / "com.devkit.job.tidy").touch()
        [row] = jobs.install(quiet=True)
        return row

    def test_a_job_that_is_still_leaving_is_loaded_once_it_left(self):
        self.launchctl(leaving=4)
        self.assertEqual(self.install_again()[0], "loaded")
        self.assertTrue((self.root / "loaded" / "com.devkit.job.tidy").exists())

    def test_a_load_launchd_refuses_is_tried_again(self):
        self.launchctl(refuse=2)
        self.assertEqual(self.install_again()[0], "loaded")

    # what stays unloaded is said as it is, with launchd's reason, how often it was tried and what to run
    def test_a_job_that_stays_unloaded_says_so(self):
        self.launchctl(refuse=99)
        state, name, detail = self.install_again()
        self.assertEqual((state, name), ("failed", "tidy"))
        for words in ("not loaded", "Input/output error", f"{jobs.LOAD_TRIES} tries", "dev jobs install"):
            self.assertIn(words, detail)
        self.assertEqual((self.root / "calls").read_text().split().count("bootstrap"), jobs.LOAD_TRIES)

    # launchd never lets the old job go: it still runs, as it was before, and "it does not run" would be false
    def test_a_job_that_never_leaves_is_said_to_run_as_before(self):
        self.launchctl(leaving=10 ** 6)
        state, name, detail = self.install_again()
        self.assertEqual((state, name), ("failed", "tidy"))
        self.assertNotIn("not loaded", detail)
        self.assertNotIn("does not run", detail)
        self.assertIn("still loaded as it was before", detail)
        self.assertIn("dev jobs install", detail)


if __name__ == "__main__":
    unittest.main()
