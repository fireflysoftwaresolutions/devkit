# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""Run inside every devkit process of the installer's end-to-end tests (tests/test_installer_e2e.py), by the
fixture's own bin/dev, before devkit's command line starts. Standard library only, Python 3.9.

It replaces two facts of this Mac that a test cannot set otherwise, and only where devkit reads them:

- DEVKIT_E2E_PARENTS (JSON): the parent processes, nearest first, as core._ancestry, core.proc_args and
  core.exe_path answer for them. Each entry is [pid, command line, kernel argv or null, kernel executable or null];
  null is what the kernel answers for a process it does not let this user read (a root-owned /usr/bin/login, as
  Ghostty and iTerm2 start the shell under). The pids are made up and never real processes. Without it, the test
  run's own parents would decide, and an agent that runs the suite is one of them.
- DEVKIT_E2E_CLAUDE_APP: the Claude Desktop app devkit looks for (setup.CLAUDE_APP), a folder the test made.
"""
import json
import os
from pathlib import Path


def apply():
    from devkit import core
    spec = os.environ.get("DEVKIT_E2E_PARENTS")
    if spec:
        chain = [tuple(x) for x in json.loads(spec)]
        known = {int(pid): (argv, exe) for pid, _line, argv, exe in chain}
        real_args, real_exe = core.proc_args, core.exe_path

        def ancestry(pids=False):
            return [(int(pid), line) if pids else line for pid, line, _argv, _exe in chain]

        def proc_args(pid):
            if pid not in known:
                return real_args(pid)
            argv = known[pid][0]
            return (known[pid][1] or argv[0], list(argv)) if argv else None

        def exe_path(pid):
            return (known[pid][1] or "") if pid in known else real_exe(pid)
        core._ancestry, core.proc_args, core.exe_path = ancestry, proc_args, exe_path
    app = os.environ.get("DEVKIT_E2E_CLAUDE_APP")
    if app:
        from devkit import setup
        setup.CLAUDE_APP = Path(app)
