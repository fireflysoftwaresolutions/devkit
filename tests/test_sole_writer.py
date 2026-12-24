# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# A file that changed during a review-only member's shell call and that no call names: the member's, for certain, when its
# call can write and no other agent was at work, and an unknown writer's when its call only reads, somebody else could
# have written it, or devkit cannot tell. Through Claude Code's hooks, in a real repository, with real transcripts and
# session records.
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_sole_writer -v
import json
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path

for _d in ("lib", "tests"):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / _d))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)
from devkit import progress as pg  # noqa: E402
from test_hooks_wiring import WiringCase  # noqa: E402
from test_progress import gates_passed, launch  # noqa: E402

REPORT = ("**[Firefly> DevKit · Code reviewer (Seraph)]** api · `main` · review\n- **Done:** read the diff\n"
          "- **Check:** ✓ read the diff, 12 tests pass\n- **Next:** the tech lead merges it.")


class SoleWriterTests(WiringCase):
    def setUp(self):
        super().setUp()
        self.run_in_repo()
        pg.assign("review", "Seraph", activity="review")
        self.main = self.root / "main.jsonl"
        self.said = []
        self.background("Agent", "a_seraph", description="Seraph: review", subagent_type="devkit:seraph")
        launch("a_seraph", "devkit:seraph", "Seraph: review")
        self.record("s1", top=str(self.repo), transcript=str(self.main))

    def record(self, sid, **fields):
        f = pg.session_path("claude", sid)
        have = json.loads(f.read_text()) if f.exists() else {}
        f.write_text(json.dumps({**have, "agent": "claude", "session": sid, **fields}))

    def background(self, tool, task, path=None, **inp):
        # a background launch in a transcript, as Claude Code writes it: the call, then its answer with the task's id
        n = f"toolu_bg{len(self.said)}"
        answer = "Async agent launched" if tool == "Agent" else f"Command running in background with ID: {task}."
        result = {"isAsync": True, "agentId": task} if tool == "Agent" else {"backgroundTaskId": task}
        lines = [{"type": "assistant", "message": {"role": "assistant", "content": [
                     {"type": "tool_use", "id": n, "name": tool, "input": dict(inp, run_in_background=True)}]}},
                 {"type": "user", "toolUseResult": result, "message": {"role": "user", "content": [
                     {"type": "tool_result", "tool_use_id": n, "content": answer}]}}]
        self.said += lines
        with (path or self.main).open("a") as fh:
            fh.write("".join(json.dumps(x) + "\n" for x in lines))

    def shell(self, command, tid, aid=None, end=None):
        # a shell call through the hooks: opened, and closed by the hook event `end`
        call = self.tool("Bash", {"command": command}, aid=aid, tid=tid, cwd=self.repo)
        self.hook("pre-tool", call)
        if end:
            self.hook("post-tool" if end == "PostToolUse" else "post-tool-failure",
                      dict(call, hook_event_name=end, tool_response={"stdout": "ok"}))
        return call

    def reviewed(self, during=lambda: None, command="python3 -m unittest"):
        # a file its command does not name changes during the reviewer's call -> (its certain files, the files of an
        # unknown writer)
        call = self.shell(command, "toolu_review", aid="a_seraph")
        during()
        (self.repo / "out.txt").write_text("written by the test run\n")
        self.hook("post-tool", dict(call, hook_event_name="PostToolUse", tool_response={"stdout": "ok"}))
        run = pg.load_run("claude", "s1")
        return ((run["agents"]["a_seraph"].get("scope_writes") or {}).get("certain") or [],
                list(run.get("unknown_writes") or {}))

    def lane(self, state="running", **fields):
        # another member's lane of the run, and where Claude Code keeps its transcript
        run = pg.load_run("claude", "s1")
        run["agents"]["a_neo"] = {"state": state, "persona": "Neo", "label": "Neo: parser", "parent": "main",
                                  "started": time.time() - 900, "binding": "exact", **fields}
        pg._save(run)
        path = self.main.with_suffix("") / "subagents" / "agent-a_neo.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"type": "user", "message": {"role": "user", "content": "the brief"}}) + "\n")
        return path

    def test_a_write_while_no_other_agent_was_at_work_ends_the_review_unverified_and_says_why(self):
        self.assertEqual(self.reviewed(), (["out.txt"], []))
        told = [m["text"] for m in pg.load_run("claude", "s1")["messages"] if "out.txt" in m["text"]]
        self.assertEqual(len(told), 1, told)
        self.assertIn("no other agent was at work", told[0])
        self.assertNotIn("nobody else could have written it", told[0])
        self.assertIn("no other agent session is open in this checkout", told[0])
        gates_passed("a_seraph")
        pg.on_subagent("claude", {"session_id": "s1", "agent_id": "a_seraph", "agent_type": "devkit:seraph",
                                  "last_assistant_message": REPORT}, False)
        self.assertEqual(next(s for s in pg.load_run("claude", "s1")["plan"] if s["name"] == "review")["state"],
                         "unverified")

    def test_a_file_saved_by_hand_while_the_reviewer_only_reads_has_an_unknown_writer(self):
        self.assertEqual(self.reviewed(command="git log --oneline"), ([], ["out.txt"]))

    def test_the_notice_names_the_commands_that_clear_a_file_the_developer_edited_by_hand(self):
        self.reviewed()
        told = next(m["text"] for m in pg.load_run("claude", "s1")["messages"] if "out.txt" in m["text"])
        self.assertIn('dev progress reopen "review" --why "the developer edited out.txt by hand"', told)
        gates_passed("a_seraph")
        stop = {"session_id": "s1", "agent_type": "devkit:seraph", "last_assistant_message": REPORT}
        pg.on_subagent("claude", dict(stop, agent_id="a_seraph"), False)
        pg.reopen("review", "the developer edited out.txt by hand")
        launch("a_again", "devkit:seraph", "Seraph: review")
        gates_passed("a_again")
        pg.on_subagent("claude", dict(stop, agent_id="a_again"), False)
        self.assertEqual(next(s for s in pg.load_run("claude", "s1")["plan"] if s["name"] == "review")["state"], "done")

    def test_the_tech_leads_wait_and_a_member_that_ended_long_ago_could_not_have_written_it(self):
        self.background("Bash", "b1", command="dev watch --wait")
        self.lane("done", finished=time.time() - 600)
        self.shell("git status --short", "toolu_read")
        self.assertEqual(self.reviewed(), (["out.txt"], []))

    def test_another_working_lane_could_have_written_it(self):
        self.lane()
        self.assertEqual(self.reviewed(), ([], ["out.txt"]))

    def test_a_lane_that_ended_during_the_call_could_have_written_it(self):
        self.lane()

        def ends():
            run = pg.load_run("claude", "s1")
            run["agents"]["a_neo"].update(state="done", finished=time.time())
            pg._save(run)
        self.assertEqual(self.reviewed(ends), ([], ["out.txt"]))

    def test_a_command_an_ended_member_left_running_could_have_written_it(self):
        path = self.lane("done", finished=time.time() - 600)
        self.background("Bash", "b7", path=path, command="npm run build -- --watch")
        self.assertEqual(self.reviewed(), ([], ["out.txt"]))

    def test_an_ended_member_whose_transcript_cannot_be_read_leaves_the_writer_unknown(self):
        self.lane("done", finished=time.time() - 600).unlink()
        self.assertEqual(self.reviewed(), ([], ["out.txt"]))

    def test_the_tech_leads_open_call_could_have_written_it(self):
        self.shell("make report", "toolu_main")
        self.assertEqual(self.reviewed(), ([], ["out.txt"]))

    def test_the_tech_leads_call_that_ran_meanwhile_could_have_written_it(self):
        self.assertEqual(self.reviewed(lambda: self.shell("make report", "toolu_main", end="PostToolUse")),
                         ([], ["out.txt"]))

    def test_the_tech_leads_failed_call_may_have_left_a_process_that_writes(self):
        self.shell("make report", "toolu_main", end="PostToolUseFailure")
        self.assertEqual(self.reviewed(), ([], ["out.txt"]))

    def test_a_process_the_tech_leads_ended_call_detached_could_have_written_it(self):
        self.shell("npm run dev > /dev/null 2>&1 &", "toolu_main", end="PostToolUse")
        self.assertEqual(self.reviewed(), ([], ["out.txt"]))

    def test_the_tech_leads_background_command_could_have_written_it(self):
        self.background("Bash", "b2", command="npm run dev")
        self.assertEqual(self.reviewed(), ([], ["out.txt"]))

    def test_a_tech_leads_transcript_that_cannot_be_read_leaves_the_writer_unknown(self):
        self.main.unlink()
        self.assertEqual(self.reviewed(), ([], ["out.txt"]))

    def test_a_launch_that_has_not_started_yet_leaves_the_writer_unknown(self):
        pg.note_agent_launch("claude", {"session_id": "s1", "tool_use_id": "toolu_new", "tool_input": {
            "description": "Neo: parser", "subagent_type": "devkit:neo"}})
        self.assertEqual(self.reviewed(), ([], ["out.txt"]))

    def test_another_session_open_in_the_checkout_could_have_written_it(self):
        self.record("s2", top=str(self.repo), pid=os.getpid())
        self.assertEqual(self.reviewed(), ([], ["out.txt"]))

    def test_a_session_whose_process_or_record_cannot_be_read_leaves_the_writer_unknown(self):
        self.record("s2", top=str(self.repo))  # no process recorded
        self.assertEqual(self.reviewed(), ([], ["out.txt"]))
        pg.session_path("claude", "s2").write_text("{cut")
        self.assertEqual(self.reviewed()[0], [])

    def test_sessions_that_ended_or_work_elsewhere_do_not_count(self):
        gone = subprocess.Popen(["/usr/bin/true"])
        gone.wait()
        self.record("s2", top=str(self.repo), pid=gone.pid)
        self.record("s3", top=str(self.repo), ended=time.time(), pid=os.getpid())
        self.record("s4", top=str(self.root / "elsewhere"), pid=os.getpid())
        self.assertEqual(self.reviewed(), (["out.txt"], []))


if __name__ == "__main__":
    unittest.main()
