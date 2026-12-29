# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# codexrpc.CodexRPC leaves nothing open: a `codex app-server` that fails to start, one that never answers, and one
# closed after it answered end with their process reaped and both pipes closed. A leak shows as a ResourceWarning
# ("unclosed file", "subprocess ... is still running") once the object is collected, which these tests record and
# refuse. Each `codex` is a stand-in program in the test's own temporary folder, first on PATH.
#
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_codexrpc_close
import gc
import os
import shutil
import sys
import tempfile
import time
import unittest
import warnings
from pathlib import Path
from unittest import mock

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402  (activates the run's sandbox before devkit is first imported)

from devkit import codexrpc, policy  # noqa: E402

# An app-server that answers every request with an empty result, as `codex app-server` answers initialize.
ANSWERS = """\
import json, sys
for line in sys.stdin:
    msg = json.loads(line)
    if "id" in msg:
        sys.stdout.write(json.dumps({"id": msg["id"], "result": {}}) + "\\n")
        sys.stdout.flush()
"""


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:  # a child that ended but was never waited for is a zombie: it is gone for every purpose here
        return os.waitpid(pid, os.WNOHANG) == (0, 0)
    except ChildProcessError:
        return False


class CodexRPCCloseTests(unittest.TestCase):
    def setUp(self):
        # below a system temporary folder, the only place the run lets a test start a `codex` from (tests/_sandbox.py)
        self.bin = Path(tempfile.mkdtemp(prefix="codexrpc-close-", dir=_hermetic.home_base()))
        self.addCleanup(shutil.rmtree, self.bin, True)
        self.pidfile = self.bin / "pid"
        path = mock.patch.dict(os.environ, {"PATH": f"{self.bin}{os.pathsep}{os.environ.get('PATH', '')}"})
        path.start()
        self.addCleanup(path.stop)

    def codex(self, body: str, python: bool = False) -> None:
        f = self.bin / "codex"
        if python:
            f.write_text(f"#!{sys.executable}\nimport os\nopen({str(self.pidfile)!r}, 'w').write(str(os.getpid()))\n"
                         + body)
        else:
            f.write_text(f"#!/bin/sh\necho $$ > '{self.pidfile}'\n{body}\n")
        f.chmod(0o755)

    def leaks(self, run) -> list:
        # run(), then collect what it left: the ResourceWarnings that come with it, as their messages
        with warnings.catch_warnings(record=True) as seen:
            warnings.simplefilter("always")
            run()
            gc.collect()
        return [str(w.message) for w in seen if issubclass(w.category, ResourceWarning)]

    def test_an_app_server_that_exits_at_once_leaves_no_pipe_or_process_open(self):
        # `codex` exits before it answers initialize: the constructor raises CodexError, and the process it started is
        # waited for and its two pipes are closed, so collecting it warns of nothing.
        self.codex("exit 1")

        def start():
            with self.assertRaises(codexrpc.CodexError):
                codexrpc.CodexRPC(timeout=5)
        self.assertEqual(self.leaks(start), [])

    def test_an_app_server_that_never_answers_is_stopped_when_the_start_times_out(self):
        # `codex` reads its input and never answers: the start times out, and the process is stopped then, not left
        # running for its own 60 seconds, with nothing left open.
        self.codex("exec sleep 60")

        def start():
            with self.assertRaises(codexrpc.CodexError):
                codexrpc.CodexRPC(timeout=1)
        self.assertEqual(self.leaks(start), [])
        pid = int(self.pidfile.read_text())
        self.assertFalse(alive(pid), f"codex app-server {pid} still runs after the failed start")

    def test_a_closed_rpc_leaves_no_pipe_open(self):
        # An app-server that answered initialize, closed as every caller closes it (the `with` block): its process
        # has ended and collecting the object warns of no unclosed file.
        self.codex(ANSWERS, python=True)

        def use():
            with codexrpc.CodexRPC(timeout=10) as rpc:
                self.assertEqual(rpc.call("config/read"), {})
        self.assertEqual(self.leaks(use), [])
        pid = int(self.pidfile.read_text())
        deadline = time.monotonic() + 5
        while alive(pid) and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertFalse(alive(pid))

    def test_the_codex_drift_check_reports_an_app_server_that_will_not_start_and_leaks_nothing(self):
        # policy.diff_codex, which the scheduled `dev sync` runs: the failed start is one drift row naming the app
        # server, and nothing of the process is left open (the warning devkit's own suite printed at policy.py).
        self.codex("exit 1")
        rows = []
        self.assertEqual(self.leaks(lambda: rows.extend(policy.diff_codex())), [])
        self.assertEqual([(r.target, r.key, r.desired) for r in rows], [("codex", "app-server", "reachable")])


if __name__ == "__main__":
    unittest.main()
