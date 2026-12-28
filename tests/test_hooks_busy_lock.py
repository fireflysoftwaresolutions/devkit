# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# A hook that finds the session's lock busy (state.StateHeld: another devkit process held the session's records past
# the hook's wait) fails open: it files no devkit bug for it, since a busy lock is no defect of devkit, and what it
# could not write is kept for the session's next hook wherever losing it changes the crew's work: a crew launch's
# record (without it the member it starts works read-only and takes no step), a member's start (it binds at the next
# hook), and the files a read-only lane's shell call changed. Progress state, the audit trail and devkit's bug
# registry in a temporary folder (test_progress.TempState through HookCase).
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_hooks_busy_lock -v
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

_hermetic.activate()  # run alone, this module gets the suite's temporary home too

from devkit import bugs, state  # noqa: E402
from devkit import progress as pg  # noqa: E402
from test_budget import _held, _limits  # noqa: E402
from test_language_neutral_hooks import HookCase  # noqa: E402
from test_progress import TempState, launch  # noqa: E402


def lock_bugs() -> list:
    # the devkit bugs recorded for a busy session lock: hook occurrences whose error is the lock's
    f = bugs.BUGS / "occurrences.jsonl"
    rows = [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []
    return [r for r in rows if r.get("exc_class") in ("StateHeld", "StateBusy")]


def owner(step: str) -> str:
    return next(s.get("owner") for s in pg.load_run("claude", "s1")["plan"] if s["name"] == step)


class BusyLaunchCase(HookCase):
    # the tech lead launches the Backend engineer for its step while another devkit process holds the session's lock
    def setUp(self):
        super().setUp()
        pg.start("Export", plan=["api=30m"])
        pg.assign("api", "Tank", why="the api")
        self.call = {"session_id": "s1", "tool_name": "Agent", "tool_use_id": "toolu_a_tank", "cwd": str(ROOT),
                     "hook_event_name": "PreToolUse", "permission_mode": "bypassPermissions",
                     "tool_input": {"description": "Tank: api", "subagent_type": "devkit:tank",
                                    "prompt": "Build the api."}}

    def launch_while_busy(self):
        with _limits(pre_tool=1.5), _held(pg.session_path("claude", "s1")):
            self.hook("pre-tool", self.call)


class BusyLaunchTests(BusyLaunchCase):
    def test_a_launch_the_busy_lock_kept_out_binds_its_member_exactly_to_its_step(self):
        self.launch_while_busy()
        # the lock is free again: the member starts, and the launch's result names it
        pg.on_subagent("claude", {"session_id": "s1", "agent_id": "a_tank", "agent_type": "devkit:tank"}, True)
        pg.launch_result("claude", {"session_id": "s1", "tool_use_id": "toolu_a_tank",
                                    "tool_response": {"agentId": "a_tank"}})
        lane = (pg.load_run("claude", "s1").get("agents") or {}).get("a_tank") or {}
        self.assertEqual((lane.get("binding"), lane.get("launch")), ("exact", "toolu_a_tank"))
        self.assertEqual(owner("api"), "a_tank")
        self.assertEqual(pg.lane_tools(pg.load_run("claude", "s1"), "a_tank"), "all")

    def test_a_launch_that_finds_the_lock_busy_files_no_devkit_bug(self):
        self.launch_while_busy()
        self.assertEqual(lock_bugs(), [])


class BusyStartTests(HookCase):
    # the member's SubagentStart finds the session's lock busy (the launch was recorded before)
    def setUp(self):
        super().setUp()
        pg.start("Export", plan=["api=30m"])
        pg.assign("api", "Tank", why="the api")
        pg.note_agent_launch("claude", {"session_id": "s1", "tool_use_id": "toolu_a_tank",
                                        "tool_input": {"description": "Tank: api", "subagent_type": "devkit:tank"}})
        transcript = self.root / "main.jsonl"
        transcript.write_text("")
        self.start = {"session_id": "s1", "agent_id": "a_tank", "agent_type": "devkit:tank", "cwd": str(ROOT),
                      "transcript_path": str(transcript), "hook_event_name": "SubagentStart"}
        self.meta = self.root / "main" / "subagents" / "agent-a_tank.meta.json"

    def test_a_start_that_finds_the_lock_busy_files_no_bug_and_the_next_hook_starts_the_members_lane(self):
        with _limits(subagent_start=1.5), _held(pg.session_path("claude", "s1")):
            self.hook("subagent-start", self.start)
        self.assertEqual(lock_bugs(), [])
        self.assertNotIn("a_tank", pg.load_run("claude", "s1").get("agents") or {})  # nothing half-applied
        # Claude Code writes its record of the launch once the SubagentStart hooks return
        self.meta.parent.mkdir(parents=True)
        self.meta.write_text(json.dumps({"toolUseId": "toolu_a_tank", "description": "Tank: api",
                                         "agentType": "devkit:tank"}))
        # the session's next hook, the lock free again: the tech lead's own call
        with _limits(post_tool=10):
            self.hook("post-tool", {"session_id": "s1", "tool_name": "Bash", "tool_use_id": "toolu_main1",
                                    "cwd": str(ROOT), "hook_event_name": "PostToolUse",
                                    "tool_input": {"command": "git status --short"}, "tool_response": {}})
        lane = (pg.load_run("claude", "s1").get("agents") or {}).get("a_tank") or {}
        self.assertEqual((lane.get("state"), lane.get("binding")), ("running", "exact"))
        self.assertEqual(owner("api"), "a_tank")


class BusyScopeWriteTests(unittest.TestCase):
    # the Code reviewer works review-only; its shell call changed lib/x.py, which its own command names, while another
    # devkit process held the session's lock (hooks._check_writes hands the files to progress.scope_written)
    def setUp(self):
        self.state = TempState().__enter__()
        self.addCleanup(self.state.__exit__, None, None, None)
        pg.start("Work", plan="audit docs=10m; review=10m after audit docs")
        pg.assign("audit docs", "Neo", scope="docs/audit.md", why="test")
        pg.assign("review", "Seraph")
        launch("a_neo", "devkit:neo", "Neo: audit docs")
        launch("a_seraph", "devkit:seraph", "Seraph: review")
        self.t0 = time.time()
        pg.call_opened("claude", {"session_id": "s1", "tool_use_id": "toolu_seraph_sh", "agent_id": "a_seraph",
                                  "tool_input": {"command": "sed -i '' 's/a/b/' lib/x.py"}}, now=self.t0)

    def test_a_write_found_while_the_lock_is_busy_is_held_against_the_lane_at_the_next_hook(self):
        try:
            with mock.patch.object(state, "WAIT", 0.05), _held(pg.session_path("claude", "s1")):
                pg.scope_written("claude", "s1", "a_seraph", ["lib/x.py"], now=self.t0 + 30)
            raised = None
        except state.StateHeld as e:  # the hook then files it as a devkit bug, and the write is lost
            raised = e
        self.assertIsNone(raised)
        self.assertNotIn("scope_writes", pg.load_run("claude", "s1")["agents"]["a_seraph"])  # not applied yet
        pg.reconcile_hook("claude", {"session_id": "s1"})
        pg.reconcile_hook("claude", {"session_id": "s1"})  # applied once
        writes = pg.load_run("claude", "s1")["agents"]["a_seraph"].get("scope_writes") or {}
        self.assertEqual((writes.get("paths"), writes.get("certainty")), (["lib/x.py"], "certain"))
        told = [m["text"] for m in pg.load_run("claude", "s1").get("messages") or []
                if m.get("to") == "main" and "lib/x.py" in m["text"]]
        self.assertEqual(len(told), 1, told)


if __name__ == "__main__":
    unittest.main()
