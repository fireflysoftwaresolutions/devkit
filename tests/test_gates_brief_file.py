# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# A long brief goes to its member through a file: the tech lead's launch prompt only says "read the whole brief at
# <path>", and the member's transcript starts with that short prompt. A `Waived proof: dev ci --run — <why>` line in
# the file is the tech lead's waiver all the same. The launch records it as it starts the member, from a file inside
# the session's scratchpad only, so the gate takes it from the launch record, which the member cannot write: neither a
# file outside the scratchpad (a link out of it included) nor a line written into the file after the launch counts.
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_gates_brief_file -v
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402

_hermetic.activate()
from devkit import core, gates  # noqa: E402
from devkit import progress as pg  # noqa: E402
from test_crew_gates import LINK, WAIVER, GateCase  # noqa: E402
from test_progress import TempState  # noqa: E402

KEY = "-Users-dev-Development-acme-api"  # Claude Code's folder for the project's sessions
LEAD = "Release engineer (Link)"  # the name devkit's launch records give a member the main session launched


class WaiverInTheBriefFileTests(GateCase):
    # The Release engineer's proof is `dev ci --run`, which its brief file forbids; it ran neither that nor anything
    # else that meets it
    def setUp(self):
        super().setUp()
        state = TempState().__enter__()
        self.addCleanup(state.__exit__, None, None, None)
        root = Path(self.tmp.name)
        claude_tmp = root / "claude-tmp"
        self.main = root / "claude-home" / "projects" / KEY / "s1.jsonl"  # the main session's transcript
        self.main.parent.mkdir(parents=True)
        self.main.write_text("")
        self.pad = claude_tmp / KEY / "s1" / "scratchpad"
        (self.pad / "briefs").mkdir(parents=True)
        for p in (mock.patch.object(pg, "claude_tmp", lambda: claude_tmp),
                  mock.patch.object(core, "STATE", root / "state")):  # where local CI evidence is written
            p.start()
            self.addCleanup(p.stop)
        (self.repo / ".gitlab-ci.yml").write_text("test:\n  script: make test\n")  # a repository with CI owes it
        self.tx.skill("communicating").bash('dev progress step "release branch ready" --check "dev test: 40 passed"')

    def brief_file(self, where, text=f"## Task\n\nShip the release branch.\n\n- {WAIVER}\n"):
        path = Path(where)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def launched(self, aid, path):
        # the tech lead's Agent call (PreToolUse, with the main session's transcript), its agent's start and the
        # call's result, as Claude Code runs them; the member's transcript starts with the short prompt
        prompt = f"Read the whole brief at {path} (everything after \"paste everything below as the prompt\")."
        pg.note_agent_launch("claude", {"session_id": "s1", "tool_use_id": f"toolu_{aid}",
                                        "transcript_path": str(self.main), "tool_input": {
                                            "description": "Link: release", "subagent_type": "devkit:link",
                                            "prompt": prompt}})
        pg.on_subagent("claude", {"session_id": "s1", "agent_id": aid, "agent_type": "devkit:link"}, True)
        pg.launch_result("claude", {"session_id": "s1", "tool_use_id": f"toolu_{aid}",
                                    "tool_response": {"agentId": aid}})
        self.tx.brief(prompt)

    def stop(self, aid):
        data = {"agent_id": aid, "session_id": "s1", "agent_transcript_path": self.tx.save(), "cwd": str(self.repo)}
        return gates.check("Link", data, {}, "owner/repo", roster={"members": [LINK]}, lead_name=LEAD)

    def test_a_waiver_in_the_brief_file_the_launch_names_meets_the_ci_proof(self):
        # the gate read only the short prompt, so the member was sent back for the run its brief forbids
        self.launched("a1", self.brief_file(self.pad / "briefs" / "link-release.launch.txt"))
        self.assertIsNone(self.stop("a1"))
        # a file outside the session's scratchpad, or a link in it to one outside, is never read
        outside = self.brief_file(Path(self.tmp.name) / "elsewhere" / "brief.txt")
        os.symlink(outside, self.pad / "briefs" / "linked.txt")
        for aid, path in (("a2", outside), ("a3", self.pad / "briefs" / "linked.txt")):
            with self.subTest(path=str(path)):
                self.launched(aid, path)
                self.assertEqual(self.stop(aid)["decision"], "block")
        # a waiver written into the brief file after the launch is not the one the tech lead launched with
        later = self.brief_file(self.pad / "briefs" / "later.txt", "## Task\n\nShip the release branch.\n")
        self.launched("a4", later)
        self.brief_file(later, later.read_text() + f"\n- {WAIVER}\n")
        self.assertEqual(self.stop("a4")["decision"], "block")

    def test_a_brief_file_named_after_five_other_paths_still_waives_the_ci_proof(self):
        # the limit of five files came before the scratchpad filter, so the files to change took every place and the
        # brief file was never read
        brief = self.brief_file(self.pad / "briefs" / "link-release.launch.txt")
        files = ", ".join(str(self.repo / "src" / f"{name}.py") for name in ("a", "b", "c", "d", "e"))
        prompt_launch(self, "a1", f"The files to change: {files}. Read the whole brief at {brief}.")
        self.assertIsNone(self.stop("a1"))

    def test_a_file_in_a_lanes_scratch_folder_waives_nothing(self):
        # every file inside the session's scratchpad counted, so a file a member wrote in its own scratch folder,
        # which the tech lead's prompt names, was taken for the tech lead's brief
        self.launched("a1", self.brief_file(self.pad / "tank-api" / "notes.txt"))
        self.assertEqual((self.stop("a1") or {}).get("decision"), "block")


def prompt_launch(case, aid, prompt):
    # the tech lead's Agent call with `prompt`, its agent's start and the call's result, as `launched` runs them
    pg.note_agent_launch("claude", {"session_id": "s1", "tool_use_id": f"toolu_{aid}",
                                    "transcript_path": str(case.main), "tool_input": {
                                        "description": "Link: release", "subagent_type": "devkit:link",
                                        "prompt": prompt}})
    pg.on_subagent("claude", {"session_id": "s1", "agent_id": aid, "agent_type": "devkit:link"}, True)
    pg.launch_result("claude", {"session_id": "s1", "tool_use_id": f"toolu_{aid}", "tool_response": {"agentId": aid}})
    case.tx.brief(prompt)


if __name__ == "__main__":
    unittest.main()
