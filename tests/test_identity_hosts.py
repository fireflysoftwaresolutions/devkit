# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# Who runs a call, on the process shapes the hosts really have. Claude Desktop's Code tab runs Claude Code from a
# program path with a space in it (…/Library/Application Support/Claude/claude-code-fixed/a/claude.app/Contents/MacOS/
# claude), and `ps` prints a process's arguments joined by spaces, so that path is several words. devkit must still
# read the agent there: the PreToolUse hook pins each call's token to the agent process it finds, and a call whose
# agent it cannot find names nobody for a state change (caller.token-unpinned). The sessions run in agent hosts of
# their own, with real processes (tests/test_acceptance_crew_sessions.py).
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_identity_hosts -v (and with /usr/bin/python3, for Python 3.9)
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import _hermetic  # noqa: E402

_hermetic.activate()
sys.path.insert(0, str(ROOT / "lib"))

from devkit import core  # noqa: E402
from test_acceptance_crew_sessions import S1, Crew, Host, Session  # noqa: E402
from test_pre_tool_hook import TANK as TANK_ID, PreToolCase  # noqa: E402

# Claude Desktop 19.9903's Code tab, below the user's home, and the arguments it starts Claude Code with
DESKTOP = Path("Library", "Application Support", "Claude", "claude-code-fixed", "a", "claude.app", "Contents", "MacOS",
               "claude")
DESKTOP_ARGS = ("--output-format stream-json --verbose --input-format stream-json --effort=high "
                "--model=claude-opus-5-5 --permission-prompt-tool=stdio")
MEMBER = "a5f247ce6e1693117"  # a crew member's agent id, as Claude Code gives it


def executable(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\nexit 1\n")
    path.chmod(0o755)
    return path


class AgentProgramTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(os.path.realpath(tmp.name))

    def test_a_program_path_with_spaces_is_read_whole_as_the_agent(self):
        desktop = executable(self.root / DESKTOP)
        versions = executable(self.root / "Ana Maria" / ".local" / "share" / "claude" / "versions" / "2.1.346")
        node = executable(self.root / "Ana Maria" / ".nvm" / "versions" / "node" / "v24.1.0" / "bin" / "node")
        npx = self.root / "Ana Maria" / ".npm" / "_npx" / "9f" / "node_modules" / ".bin" / "codex"
        for line in (f"{desktop} {DESKTOP_ARGS}",  # the Code tab
                     f"{versions} --resume",  # a terminal claude in a home folder with a space
                     f"{node} {npx} exec review"):  # an npx codex there
            with self.subTest(line=line[len(str(self.root)):][:60]):
                self.assertTrue(core.is_agent_process(line))

    def test_the_rest_of_a_command_line_is_never_read_as_its_program(self):
        python = executable(self.root / "bin" / "python3")
        desktop = executable(self.root / DESKTOP)
        missing = self.root / "gone" / "python3"
        for line in (f"{python} tools/claude",  # an existing program runs a script named claude
                     f"{python} {self.root}/Library/Application Support/Claude/x/claude",
                     # Claude Desktop's helper that starts the Code tab: the agent's path is its argument
                     f"/Applications/Claude.app/Contents/Helpers/disclaimer --pgroup -- {desktop} {DESKTOP_ARGS}",
                     f"{missing} -c x/claude",  # an option ends a program path
                     f"{self.root}/Library/Application Support/Claude/old/claude {DESKTOP_ARGS}"):  # no such file
            with self.subTest(line=line[len(str(self.root)):][:60]):
                self.assertFalse(core.is_agent_process(line))
        # the first word alone still decides when it names an agent, as before
        self.assertTrue(core.is_agent_process(f"{self.root}/no-such/claude --resume"))
        self.assertTrue(core.is_agent_process(f"{desktop} {DESKTOP_ARGS}"))


class DesktopCodeTabTests(Crew):
    # A Claude Desktop Code-tab conversation: Claude Code runs from the app's own copy, whose path has a space
    def desktop(self, sid=S1) -> Session:
        program = executable(self.home / DESKTOP)
        self.hosts["desktop"] = Host(self, str(program), self.env)
        s = Session(self, self.hosts["desktop"], "claude", sid, self.api)
        s.start()
        return s

    def test_the_tech_lead_starts_and_changes_a_run(self):
        s = self.desktop()
        s.ok("progress", "start", "Invoice export", "--plan", "api=30m [backend]; ui=30m [frontend]")
        s.ok("progress", "add", "docs=10m")
        self.assertEqual([st["name"] for st in s.run_doc()["plan"]], ["api", "ui", "docs"])
        self.assertEqual(self.audit("caller.token-unpinned"), [])

    def test_a_crew_member_records_its_step_and_asks_for_a_decision(self):
        self.config(max_parallel=2, reserve=0)
        s = self.desktop()
        self.staff(s, "Invoice export", "api=30m [backend]; ui=30m [frontend]",
                   (MEMBER, "tank", "Tank", "api", "backend"))
        s.ok("progress", "note", "the CSV writer streams", member=MEMBER, member_type="devkit:tank")
        s.ok("crew", "ask", "--decision", "Which export format?", "--options", "A: CSV | B: XLSX", "--recommend", "A",
             member=MEMBER, member_type="devkit:tank")
        s.ok("progress", "step", "the API streams CSV", "--check", "✓ 12 tests pass", member=MEMBER,
             member_type="devkit:tank")
        self.assertEqual(s.step_state("api"), "done")
        self.assertEqual([d.get("question") for d in s.run_doc().get("decisions") or []], ["Which export format?"])
        self.assertEqual(self.audit("caller.token-unpinned"), [])


class MemberWaitTests(PreToolCase):
    # A crew member asks the tech lead to run a command only the tech lead may run, quoting it, and waits for the
    # answer in the same foreground call. While that call is open, the tech lead runs the command: it is the tech
    # lead's, never the member's whose open call holds the same words
    def test_the_tech_leads_command_is_its_own_while_a_member_waits_quoting_it(self):
        for agent in ("claude", "codex"):
            with self.subTest(agent=agent):
                if agent == "codex":
                    self.codex_policy("never")  # Codex stamps every call where it never asks
                s = self.lead_on(agent)
                s.ok("progress", "add", "ci-redirect=10m")
                ask = ('dev crew ask "Please run dev progress begin ci-redirect for the release" && '
                       'dev watch --wait --for me --timeout 0.05')
                c = s.begin(ask, member=TANK_ID, member_type="tank" if agent == "codex" else "devkit:tank")
                env = dict(s.exports, **({"CODEX_THREAD_ID": s.sid} if agent == "codex" else {}))
                waiting = s.host.send(["/bin/bash", "-c", c["ran"]], s.repo, env=env)
                s.ok("progress", "begin", "ci-redirect")
                r = s.host.wait(waiting)
                c.update(rc=r["rc"], out=r["out"], err=r["err"])
                s.finish(c)
                self.assertEqual(s.step_state("ci-redirect"), "running")
                self.assertEqual(self.audit("caller.refused"), [])
                self.assertIn("Please run dev progress begin ci-redirect for the release",
                              [m.get("text") for m in s.messages() if m.get("to") == "main"])


if __name__ == "__main__":
    unittest.main()
