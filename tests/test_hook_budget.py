# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# Every hook run has a time budget: its event's limit in the agent's settings less a margin. The work that keeps
# devkit correct (a call's token and lane route, a member's binding, the gates that send a turn back) runs first and
# whatever the time; a member's binding may spend the budget on its lock wait before any bookkeeping, and one a busy
# lock still drops is recorded and bound by the session's next hook; bookkeeping that the next hook does again is
# skipped once half the budget is spent, and logged once. Each run records its time and its session.
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_hook_budget
import contextlib
import io
import json
import os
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

from devkit import audit, bugs, hooks, state  # noqa: E402
from devkit import progress as pg  # noqa: E402
from test_budget import _held, _limits  # noqa: E402
from test_bugs_detect import BugState  # noqa: E402
from test_language_neutral_hooks import HookCase  # noqa: E402
from test_progress import TempState, launch  # noqa: E402


class SkippedBookkeepingTests(HookCase):
    # the parts a hook may skip, each recorded when it runs; and the one log line of a run that skipped any
    def setUp(self):
        super().setUp()
        self.ran = []
        rec = self.ran.append
        for p in (mock.patch.object(pg, "reconcile_hook", lambda *a, **k: rec("reconcile") or []),
                  mock.patch("devkit.prompt.safe_refresh", lambda *a, **k: rec("prompt refresh")),
                  mock.patch("devkit.continuity.on_tool", lambda *a, **k: rec("continuity") or ""),
                  mock.patch("devkit.continuity.on_stop", lambda *a, **k: rec("continuity") or ""),
                  mock.patch.object(pg, "on_tool_done", lambda *a, **k: rec("messages") or None),
                  mock.patch.object(pg, "bind", lambda *a, **k: rec("bind") or False),
                  mock.patch.object(hooks, "_spawn_sync", lambda *a, **k: None)):
            p.start()
            self.addCleanup(p.stop)

    def budget_lines(self):
        log = self.root / "logs" / "hooks.log"
        return [x for x in (log.read_text().splitlines() if log.exists() else []) if "time budget" in x]

    def post_tool(self):
        self.hook("post-tool", {"session_id": "s1", "agent_id": "a1", "hook_event_name": "PostToolUse",
                                "tool_name": "Read", "tool_use_id": "toolu_r1", "cwd": str(self.root),
                                "tool_input": {"file_path": str(self.root / "x")}, "tool_response": {}})

    def test_bookkeeping_runs_with_time_to_spare_and_is_skipped_once_none_is_left_while_a_member_still_binds(self):
        with _limits(post_tool=10):
            self.post_tool()
        self.assertEqual(sorted(self.ran), ["bind", "continuity", "messages", "prompt refresh", "reconcile"])
        self.assertEqual(self.budget_lines(), [])
        self.ran.clear()
        with _limits(post_tool=0):
            self.post_tool()
        self.assertEqual(self.ran, ["reconcile", "bind"])  # a member's lane state and binding run whatever the time
        lines = self.budget_lines()
        self.assertEqual(len(lines), 1, lines)  # one line for the run, naming each part it skipped
        for part in ("prompt refresh", "continuity", "messages"):
            self.assertIn(part, lines[0])

    def test_a_prompt_starts_its_turn_before_the_reconciler_and_without_it_when_no_time_is_left(self):
        state.replace(hooks._session_file("claude", "s1"), {"agent": "claude", "session": "s1",
                                                            "started": time.time() - 600})
        rec = self.ran.append
        payload = {"session_id": "s1", "hook_event_name": "UserPromptSubmit", "prompt": "add the export",
                   "cwd": str(self.root)}
        with mock.patch.object(pg, "on_prompt", lambda *a, **k: rec("turn") or ""), \
                mock.patch.object(hooks, "_peer_overlaps", lambda *a: rec("overlaps") or ""), \
                mock.patch.object(hooks, "_presentation_due", lambda *a: rec("reminder") or []):
            with _limits(prompt=10):
                self.hook("prompt", payload)
            self.assertLess(self.ran.index("turn"), self.ran.index("reconcile"))
            self.ran.clear()
            with _limits(prompt=0):
                self.hook("prompt", payload)
        self.assertIn("turn", self.ran)
        for part in ("reconcile", "overlaps", "reminder"):
            self.assertNotIn(part, self.ran)

    def stop(self, gate=None):
        state.replace(hooks._session_file("claude", "s1"),
                      {"agent": "claude", "session": "s1", "started": time.time() - 600, "top": "",
                       "turn_started": time.time() - 60, "turn_class": "dev"})
        checked = []
        out = io.StringIO()
        payload = {"session_id": "s1", "cwd": str(self.root), "hook_event_name": "Stop",
                   "last_assistant_message": "done", "stop_hook_active": False}
        with mock.patch("sys.stdin", io.StringIO(json.dumps(payload))), contextlib.redirect_stdout(out), \
                mock.patch("devkit.scope.decide", lambda *a: True), \
                mock.patch("devkit.skillguard.on_stop", lambda *a: None), \
                mock.patch("devkit.canary.check", lambda *a: checked.append("canary")), \
                mock.patch.object(hooks, "_stub_gate", lambda data, sess: gate), \
                mock.patch.object(hooks, "_test_gate", lambda data, sess: None), \
                mock.patch.object(hooks, "_watch_reasons", lambda *a: []), \
                mock.patch.object(hooks, "_handoff_nudge", lambda *a: None), \
                _limits(stop=0):
            hooks.run("stop", "claude")
        return (json.loads(out.getvalue()) if out.getvalue().strip() else {}), checked

    def test_with_no_time_left_stop_still_sends_the_turn_back(self):
        out, checked = self.stop(gate="devkit: unfinished stubs in your change")
        self.assertEqual(out.get("decision"), "block", out)
        self.assertIn("unfinished stubs", out.get("reason", ""))
        self.assertEqual(checked, [])  # the status canary waits for a turn with time to spare
        self.assertNotIn("prompt refresh", self.ran)

    def test_with_no_time_left_the_turn_ends_without_continuity(self):
        out, _ = self.stop()
        self.assertNotIn("decision", out)
        self.assertIsNone((state.read(hooks._session_file("claude", "s1")) or {}).get("turn_started"))
        self.assertNotIn("continuity", self.ran)


class PreToolOrderTests(unittest.TestCase):
    # shell calls through the real PreToolUse hook. A member's: its lane's state (the reconciler, which decides whether
    # a stopped lane passes admission again), its binding, route and call token, whatever the time. The main
    # session's: its call token first, the reconciler after it, as bookkeeping
    def setUp(self):
        self.state = TempState().__enter__()
        self.addCleanup(self.state.__exit__, None, None, None)
        pg.start("Export", plan=["api=30m"])
        pg.assign("api", "Tank", why="the api")
        launch("a_tank", "devkit:tank", "Tank: api")
        self.call = {"session_id": "s1", "agent_id": "a_tank", "agent_type": "devkit:tank", "tool_name": "Bash",
                     "tool_use_id": "toolu_order1", "permission_mode": "bypassPermissions", "cwd": str(ROOT),
                     "hook_event_name": "PreToolUse", "tool_input": {"command": 'dev progress note "working"'}}
        self.main = {k: v for k, v in self.call.items() if k not in ("agent_id", "agent_type")}
        self.main.update(tool_use_id="toolu_main1", tool_input={"command": "git status --short"})
        self.order = []
        for name, label in (("bind", "bind"), ("reconcile_hook", "reconcile"), ("call_opened", "ledger")):
            real = getattr(pg, name)

            def spy(*a, _real=real, _label=label, **k):
                self.order.append(_label)
                return _real(*a, **k)
            p = mock.patch.object(pg, name, spy)
            p.start()
            self.addCleanup(p.stop)

    def pre_tool(self, call):
        out = io.StringIO()
        with mock.patch("sys.stdin", io.StringIO(json.dumps(call))), contextlib.redirect_stdout(out):
            hooks.run("pre-tool", "claude")
        spec = (json.loads(out.getvalue()) if out.getvalue().strip() else {}).get("hookSpecificOutput") or {}
        return (spec.get("updatedInput") or {}).get("command", "")

    def test_with_no_time_left_a_member_still_reconciles_and_binds_and_the_main_session_skips_the_reconciler(self):
        with _limits(pre_tool=0):
            command = self.pre_tool(self.call)
            self.assertIn("DEVKIT_FROM_AGENT=a_tank", command)
            self.assertRegex(pg.call_entry(self.call).get("token_sha256") or "", r"^[0-9a-f]{64}$")
            self.assertEqual([x for x in self.order if x != "ledger"], ["reconcile", "bind"])
            self.order.clear()
            self.pre_tool(self.main)
        self.assertEqual(self.order, ["ledger"])  # its call token still; the reconciler waits for a hook with time

    def test_a_main_session_call_is_reconciled_after_its_call_token(self):
        with _limits(pre_tool=15):
            self.pre_tool(self.main)
        self.assertEqual(self.order, ["ledger", "reconcile"])


class DroppedBindTests(unittest.TestCase):
    # a member launched but not bound yet: its first hook binds it through Claude Code's meta file of its launch
    def setUp(self):
        self.state = TempState().__enter__()
        self.addCleanup(self.state.__exit__, None, None, None)
        self.root = Path(self.state.tmp.name)
        pg.start("Export", plan=["api=30m"])
        pg.assign("api", "Tank", why="the api")
        pg.note_agent_launch("claude", {"session_id": "s1", "tool_use_id": "toolu_a_tank",
                                        "tool_input": {"description": "Tank: api", "subagent_type": "devkit:tank"}})
        pg.on_subagent("claude", {"session_id": "s1", "agent_id": "a_tank", "agent_type": "devkit:tank"}, True)
        transcript = self.root / "main.jsonl"
        transcript.write_text("")
        meta = self.root / "main" / "subagents" / "agent-a_tank.meta.json"
        meta.parent.mkdir(parents=True)
        meta.write_text(json.dumps({"toolUseId": "toolu_a_tank", "description": "Tank: api",
                                    "agentType": "devkit:tank"}))
        self.call = {"session_id": "s1", "agent_id": "a_tank", "agent_type": "devkit:tank", "tool_name": "Bash",
                     "tool_use_id": "toolu_drop1", "permission_mode": "bypassPermissions", "cwd": str(ROOT),
                     "transcript_path": str(transcript), "hook_event_name": "PreToolUse",
                     "tool_input": {"command": "git status --short"}}
        self.times = self.root / "hook-times"
        p = mock.patch.object(bugs, "HOOK_TIMES", self.times)
        p.start()
        self.addCleanup(p.stop)

    def bound(self):
        subs = (state.read(pg.session_path("claude", "s1")) or {}).get("subagents") or {}
        return (subs.get("a_tank") or {}).get("launch")

    def run_hook(self, event, payload):
        with mock.patch("sys.stdin", io.StringIO(json.dumps(payload))), contextlib.redirect_stdout(io.StringIO()):
            hooks.run(event, "claude")

    def test_a_binding_the_busy_session_drops_ends_in_the_budget_and_the_next_hook_binds_it(self):
        self.assertIsNone(self.bound())
        with _limits(pre_tool=1.5, post_tool=10), _held(pg.session_path("claude", "s1")):
            t0 = time.monotonic()
            self.run_hook("pre-tool", self.call)
            took = time.monotonic() - t0
        self.assertLess(took, 1.5)  # its limit: the binding waited for the budget, not for 2 s a wait
        self.assertIsNone(self.bound())
        self.assertEqual([r.get("target") for r in audit.records(1, action="crew.bind-dropped")], ["a_tank"])
        recs = [json.loads(x) for f in self.times.glob("*.jsonl") for x in f.read_text().splitlines()]
        self.assertEqual([r.get("dropped") for r in recs], [["bind"]])
        # the session's next hook, the lock free again: the tech lead's own call binds the member
        main = {k: v for k, v in self.call.items() if k not in ("agent_id", "agent_type")}
        with _limits(post_tool=10):
            self.run_hook("post-tool", dict(main, tool_use_id="toolu_main1", hook_event_name="PostToolUse",
                                            tool_response={}))
        self.assertEqual(self.bound(), "toolu_a_tank")
        self.assertFalse(hooks._binds_dir("claude", "s1").exists())  # done: nothing left to bind again


class BindRecordSafetyTests(unittest.TestCase):
    # the session's dropped-binding records: only devkit's own, read whole in a real folder, are acted on
    def setUp(self):
        from devkit import budget
        self.state = TempState().__enter__()
        self.addCleanup(self.state.__exit__, None, None, None)
        self.addCleanup(budget.stop)
        self.root = Path(self.state.tmp.name)
        budget.start(8.0)
        self.bound = []
        p = mock.patch.object(pg, "bind", lambda *a, **k: self.bound.append(a) or False)
        p.start()
        self.addCleanup(p.stop)

    def test_a_record_that_does_not_parse_is_set_aside_never_deleted(self):
        d = hooks._binds_dir("claude", "s1")
        d.mkdir(parents=True, mode=0o700)
        (d / "a_tank.json").write_text("{not json")
        hooks._retry_binds("claude")
        hooks._retry_binds("claude")  # and the next hook does not read it again
        self.assertEqual([(f.name, f.read_text()) for f in d.iterdir()], [("a_tank.json.unreadable", "{not json")])
        self.assertEqual(self.bound, [])

    def test_a_binds_folder_that_is_a_link_is_neither_read_written_nor_emptied(self):
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        record = elsewhere / "a_tank.json"
        record.write_text(json.dumps({"session_id": "s1", "agent_id": "a_tank", "ts": time.time()}))
        d = hooks._binds_dir("claude", "s1")
        d.parent.mkdir(parents=True, exist_ok=True)
        d.symlink_to(elsewhere)
        hooks._retry_binds("claude")
        hooks._bind_dropped("pre-tool", "claude", {"session_id": "s1", "agent_id": "a_neo"}, state.StateHeld("busy"))
        self.assertEqual(sorted(f.name for f in elsewhere.iterdir()), ["a_tank.json"])
        self.assertEqual(self.bound, [])


class HookRunTimeTests(BugState, HookCase):
    def setUp(self):
        super().setUp()
        self.bug_state()
        self.times = self.root / "timing" / "hooks"
        p = mock.patch.object(bugs, "HOOK_TIMES", self.times)
        p.start()
        self.addCleanup(p.stop)

    def records(self):
        return [json.loads(x) for f in sorted(self.times.glob("*.jsonl")) for x in f.read_text().splitlines()]

    def test_a_hook_run_records_its_duration_and_session(self):
        self.hook("post-tool", {"session_id": "s1", "hook_event_name": "PostToolUse", "tool_name": "Read",
                                "tool_use_id": "toolu_t1", "cwd": str(self.root),
                                "tool_input": {"file_path": "x"}, "tool_response": {}})
        recs = self.records()
        self.assertEqual([(r["event"], r["agent"], r["session"]) for r in recs], [("post-tool", "claude", "s1")])
        self.assertGreaterEqual(recs[0]["secs"], 0)
        self.assertTrue(self.times.joinpath(time.strftime("%Y-%m-%d") + ".jsonl").exists())

    def test_the_start_mark_names_the_session_while_the_hook_runs(self):
        seen = []

        def handler(agent):
            hooks._stdin_json()
            marks = list((bugs.BUGS / "hooks-running").glob("*.json"))
            seen.extend(json.loads(m.read_text()).get("session") for m in marks)
        with mock.patch.dict(hooks.HANDLERS, {"prompt": handler}):
            self.hook("prompt", {"session_id": "s1", "hook_event_name": "UserPromptSubmit", "prompt": "hi",
                                 "cwd": str(self.root)})
        self.assertEqual(seen, ["s1"])  # a run killed at its limit is then tied to its session


if __name__ == "__main__":
    unittest.main()
