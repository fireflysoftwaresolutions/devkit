# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# Claude Desktop's Code tab and the nested-session rule. Claude.app starts each Code-tab conversation's Claude Code
# through its helper (Contents/Helpers/disclaimer), from a program path with a space in it. Since devkit reads that
# path whole (core.is_agent_process), a new Code-tab session records its own Claude Code process; a session that
# started before still holds Claude.app's pid until it restarts. A new session must not read as started by that older
# one (its prompts would no longer count as the developer's), while a session started from any session's shell stays
# nested.
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_progress_desktop -v (and with /usr/bin/python3, for Python 3.9)
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)
from devkit import core  # noqa: E402
from devkit import progress as pg  # noqa: E402
from test_progress import TempState  # noqa: E402

APP = "/Applications/Claude.app/Contents/MacOS/Claude"  # the application the developer opened; launchd started it
CODE_TAB = ("/Users/ana/Library/Application Support/Claude/claude-code-fixed/a/claude.app/Contents/MacOS/claude "
            "--output-format stream-json --verbose --input-format stream-json --permission-prompt-tool=stdio")
HELPER = f"/Applications/Claude.app/Contents/Helpers/disclaimer --pgroup -- {CODE_TAB}"
SHELL = "/bin/zsh -c source /Users/ana/.claude/shell-snapshots/snapshot-zsh-1.sh && eval 'claude -p review'"
P_APP, P_HELPER, P_OLD_TAB, P_SHELL, P_CHILD, P_HELPER_B, P_NEW_TAB = 501, 601, 602, 603, 604, 701, 702
PATHS = {P_APP: APP, P_OLD_TAB: CODE_TAB.split(" --")[0], P_NEW_TAB: CODE_TAB.split(" --")[0],
         P_HELPER: "/Applications/Claude.app/Contents/Helpers/disclaimer",
         P_HELPER_B: "/Applications/Claude.app/Contents/Helpers/disclaimer", P_SHELL: "/bin/zsh",
         P_CHILD: "/Users/ana/.local/share/claude/versions/2.1.346"}
LINES = {P_APP: APP, P_HELPER: HELPER, P_OLD_TAB: CODE_TAB, P_SHELL: SHELL, P_HELPER_B: HELPER, P_NEW_TAB: CODE_TAB}
TREE = {P_HELPER: P_APP, P_OLD_TAB: P_HELPER, P_SHELL: P_OLD_TAB, P_CHILD: P_SHELL,  # the older tab and its `claude -p`
        P_HELPER_B: P_APP, P_NEW_TAB: P_HELPER_B, P_APP: 1}  # a new tab


def parents_of(pid):
    above = []
    while TREE.get(pid, 1) > 1:
        pid = TREE[pid]
        above.append(pid)
    return above, {p: LINES[p] for p in above if p in LINES}


def agent_process(line, pid=None):
    # the Code tab's Claude Code is an agent (devkit reads its program from the kernel); the other made-up processes
    # are read by their command line alone, never by a real process that has their pid on this Mac
    return line.startswith(CODE_TAB.split(" --")[0]) or REAL_AGENT(line)


REAL_AGENT = core.agent_process


class DesktopSessionTests(unittest.TestCase):
    def setUp(self):
        state = TempState().__enter__()
        self.addCleanup(state.__exit__, None, None, None)
        for p in (mock.patch.object(pg, "_parents_of", parents_of), mock.patch.object(pg, "_exe_path", PATHS.get),
                  mock.patch.object(pg, "_terminal_of", lambda pid: ""), mock.patch.object(pg, "_ancestor_pids",
                                                                                         lambda: [99999, 1]),
                  mock.patch.object(pg, "_pid_running", lambda pid: True),
                  mock.patch.object(core, "agent_process", agent_process)):
            p.start()
            self.addCleanup(p.stop)
        pg.SESSIONS.mkdir(parents=True, exist_ok=True)
        self.old = self.record("old", P_APP)  # started before the update: it holds Claude.app's pid

    def record(self, sid, pid, surface="claude-desktop"):
        rec = {"agent": "claude", "session": sid, "pid": pid, "surface": surface}
        (pg.SESSIONS / f"claude-{sid}.json").write_text(json.dumps(rec))
        return rec

    def test_a_new_code_tab_session_is_not_nested_below_an_older_one_that_holds_the_app(self):
        new = self.record("new", P_NEW_TAB)
        self.assertFalse(pg.nested(new))
        self.assertFalse(pg.headless(new))

    def test_a_session_started_from_the_older_sessions_shell_stays_nested(self):
        self.assertTrue(pg.nested(self.record("child", P_CHILD)))

    def test_a_session_started_from_a_new_code_tab_sessions_shell_is_nested(self):
        # the Code tab's own Claude Code is in an app bundle too, but launchd did not start it: it is no host
        (pg.SESSIONS / "claude-old.json").unlink()  # the new tab is the only session above
        self.record("new", P_NEW_TAB)
        TREE.update({P_SHELL + 100: P_NEW_TAB, P_CHILD + 100: P_SHELL + 100})
        LINES[P_SHELL + 100] = SHELL
        self.addCleanup(lambda: [TREE.pop(P_SHELL + 100), TREE.pop(P_CHILD + 100), LINES.pop(P_SHELL + 100)])
        self.assertTrue(pg.nested(self.record("child", P_CHILD + 100)))


if __name__ == "__main__":
    unittest.main()
