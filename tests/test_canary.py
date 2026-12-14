# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
#
# The instruction canary's role check (the developer, M346; lesson L-fy2lfvacp64): a final message names crew members
# as `<role> (<Name>)`, the role in any language, never the Matrix name alone. The check reads the structure (the
# roster's name inside parentheses right after other words), never a list of role words. The status block's header
# and Crew line are prose too; code spans, code blocks and links are not. The main member is checked like every
# other (the developer's decision): "Tech lead (Morpheus)", and reports end with "Needs from the tech lead:".
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_canary
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS.parent / "lib"))
sys.path.insert(0, str(TESTS))

import _sandbox  # noqa: E402

from devkit import canary, crew  # noqa: E402

ROSTER = crew.load(team=False)  # devkit's own roster, never the team's changes in the developer's handoff repository


def bare(text):
    return canary.bare_names(text, ROSTER)


class RoleFormTests(unittest.TestCase):
    def test_a_name_standing_alone_in_prose_is_found(self):
        self.assertEqual(bare("The Keymaker has fixed the parser, and Tank reviewed it."), ["The Keymaker", "Tank"])

    def test_the_role_form_passes_in_any_language(self):
        for text in ("Security engineer (The Keymaker) has fixed the parser.",
                     "El ingeniero de backend (Tank) lo revisó.",
                     "バックエンドエンジニア（Tank）が確認しました。",
                     "the Backend engineer (Tank)'s 47ea30b changed the curve"):
            self.assertEqual(bare(text), [], text)

    def test_parentheses_without_a_role_before_them_do_not_pass(self):
        self.assertEqual(bare("(Tank) reviewed it; ask (Sati, Trinity) next."), ["Tank", "Sati", "Trinity"])

    def test_the_article_and_its_lowercase_form_count_as_the_name(self):
        self.assertEqual(bare("I asked the Keymaker, then Oracle answered."), ["The Keymaker", "The Oracle"])
        self.assertEqual(bare("Business analyst (the Oracle) answered."), [])

    def test_the_status_block_header_and_crew_line_are_prose(self):
        member = "**[Firefly> DevKit · Kid]** devkit · `main` · tooling\n- **Done:** x\n- **Next:** y"
        self.assertEqual(bare(member), ["Kid"])
        self.assertEqual(bare("**[Firefly> DevKit · DevEx engineer (Kid)]** devkit · `main` · tooling"), [])
        crew_line = "- **Crew:** Link ✓ release branch · Code reviewer (Seraph) ▸ review of the merge"
        self.assertEqual(bare(crew_line), ["Link"])

    def test_code_spans_code_blocks_links_and_paths_are_not_prose(self):
        text = ("Run `dev crew brief link \"…\"` and `Tank`.\n```bash\ndev crew ask --to Tank \"…\"\n```\n"
                "See https://example.com/Tank and /tmp/kid-approvals/Tank.md or tests/test_link.py.")
        self.assertEqual(bare(text), [])

    def test_an_alias_counts_and_so_does_the_main_member(self):
        self.assertEqual(bare("the scout found it; Needs from Morpheus: nothing"), ["Sparks", "Morpheus"])
        self.assertEqual(bare("the scout found it; Needs from the tech lead: nothing"), ["Sparks"])

    def test_a_word_that_only_contains_a_name_is_not_one(self):
        self.assertEqual(bare("Tanks, Linked, Kidney, Neon and Sparkle are not crew names."), [])

    def test_a_name_that_opens_a_sentence_as_a_verb_is_not_the_member(self):
        # the names are English words: "Link the docs" and "Switch to main" are orders, not the Release engineer
        for text in ("Link the docs to the README.", "Done. Switch to main, then rebase.",
                     "- **Next:** Link it from the guide; Ghost is not needed."):
            with self.subTest(text=text):
                self.assertEqual(bare(text), ["Ghost"] if "Ghost" in text else [])
        # the member as the sentence's subject, or anywhere else in it, is still a bare name
        self.assertEqual(bare("Link released 26.11.4. Ask Switch to build it."), ["Link", "Switch"])


class RoleCheckTimeTests(unittest.TestCase):
    # the role check runs at every Stop: a final message built to be slow must not stall it (lesson L-g8lywzsgclv)
    # sizes where a pattern that rescans the text takes seconds and a one-pass one takes a few milliseconds; the
    # fastest of three runs, so a loaded machine does not fail it
    def fastest(self, call):
        best = None
        for _ in range(3):
            t0 = time.perf_counter()
            call()
            best = min(best or 1e9, time.perf_counter() - t0)
        return best

    def test_a_pathological_final_message_is_read_in_bounded_time(self):
        for text in ("x " + "`" * 8000, "a." * 40000, "Tank " * 8000, "Backend engineer (Tank) " * 3000,
                     "```a\n" * 40000):
            with self.subTest(text=text[:24]):
                self.assertLess(self.fastest(lambda: bare(text)), 0.5)

    def test_a_status_bullet_with_a_long_run_of_spaces_is_parsed_in_bounded_time(self):
        head = "**[Firefly> DevKit]** api · `main` · Export\n"
        for bullet in ("- done" + " " * 30000, "- ** done" + " " * 30000 + "x", "- **Done** " + " \t" * 15000):
            with self.subTest(bullet=bullet[:12]):
                self.assertLess(self.fastest(lambda: canary.parse_status(head + bullet)), 0.5)


class MemberHeaderTests(unittest.TestCase):
    # a member's header carries its role now, in the message's language: a long one is still the status block
    def test_a_header_with_a_long_role_in_another_language_is_the_status_block(self):
        text = ("**[Firefly> DevKit · Ingeniera de experiencia de desarrollo y herramientas (Kid)]** devkit · `main` · "
                "x\n- **Done:** x\n- **Check:** ✓ 3 tests\n- **Next:** y")
        self.assertTrue(canary.has_marker(text))
        self.assertEqual(canary.CREW_RE.match(text).group(1),
                         "Ingeniera de experiencia de desarrollo y herramientas (Kid)")
        self.assertEqual(bare(text), [])


class ReasonTests(unittest.TestCase):
    def test_the_reason_gives_each_name_its_role_form(self):
        why = canary.roles_reason(["Tank", "The Keymaker"], ROSTER)
        self.assertIn("Backend engineer (Tank)", why)
        self.assertIn("Security engineer (The Keymaker)", why)
        self.assertIn("code spans", why)


class CodexTranscriptTests(unittest.TestCase):
    # a Codex 0.167 rollout: the previous turn's final message, then a new turn (task_started) with no reply yet. The
    # new turn has no final message: the previous turn's reply is not this turn's
    def test_a_new_codex_turn_without_a_reply_has_no_final_message(self):
        recs = [{"type": "response_item", "payload": {"type": "message", "role": "assistant", "phase": "final_answer",
                                                      "content": [{"type": "output_text", "text": "Done earlier."}]}},
                {"type": "event_msg", "payload": {"type": "task_complete", "last_agent_message": "Done earlier."}},
                {"type": "event_msg", "payload": {"type": "task_started", "turn_id": "t2"}},
                {"type": "response_item", "payload": {"type": "message", "role": "user",
                                                      "content": [{"type": "input_text", "text": "and now?"}]}}]
        fd, path = tempfile.mkstemp(suffix=".jsonl")
        self.addCleanup(os.unlink, path)
        with os.fdopen(fd, "w") as fh:
            fh.write("".join(json.dumps(r) + "\n" for r in recs))
        self.assertIsNone(canary.last_assistant_text(path))
        with open(path, "a") as fh:
            fh.write(json.dumps({"type": "response_item", "payload": {
                "type": "message", "role": "assistant", "phase": "final_answer",
                "content": [{"type": "output_text", "text": "Now "}, {"type": "output_text", "text": "this."}]}}) + "\n")
        self.assertEqual(canary.last_assistant_text(path), "Now this.")


# A process of the canary log, for the race test: it points devkit's state at the test's folder, then appends one
# result, or prunes while holding its read open until the append is done or 1.5 s pass. Nothing here starts an agent.
LOG_CHILD = r"""
import json, sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
root, role = Path(sys.argv[2]), sys.argv[3]
from devkit import canary
canary.STATE, canary.LOG = root, root / "canary.jsonl"
if role == "prune":
    read = canary.records

    def records(days=7):
        got = read(days)
        (root / "read-done").touch()
        end = time.time() + 1.5
        while not (root / "appended").exists() and time.time() < end:
            time.sleep(0.01)
        return got
    canary.records = records
    canary.prune(90)
else:
    end = time.time() + 15
    while not (root / "read-done").exists() and time.time() < end:
        time.sleep(0.005)
    canary.record_corrected("codex", "0199a213-81c0", "acme/api", "the late result")
    (root / "appended").touch()
"""


class SharedStateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(os.path.realpath(self.tmp.name))
        saved = (canary.STATE, canary.LOG)
        canary.STATE, canary.LOG = self.root, self.root / "canary.jsonl"
        self.addCleanup(lambda: setattr(canary, "STATE", saved[0]) or setattr(canary, "LOG", saved[1]))

    def status(self) -> dict:
        return json.loads((self.root / "status" / "acme__api.json").read_text())

    def test_status_keeps_the_latest_of_each_session(self):
        # two sessions of one project: the file's top level is the latest of either (what dev status read before),
        # and each session keeps its own latest, so a second session never reads the first one's as its own
        canary.save_status("acme/api", "claude", "A: tests green", "main", "/dev/acme/api", session="4d1cffc7-1b2c")
        canary.save_status("acme/api", "codex", "B: release cut", "rel", "/wt/rel", session="0199a213-81c0")
        doc = self.status()
        self.assertEqual((doc["line"], doc["agent"], doc["session"]), ("B: release cut", "codex", "0199a213-81c0"))
        self.assertEqual({k: v["line"] for k, v in doc["sessions"].items()},
                         {"claude:4d1cffc7-1b2c": "A: tests green", "codex:0199a213-81c0": "B: release cut"})
        self.assertEqual(doc["sessions"]["codex:0199a213-81c0"]["branch"], "rel")
        canary.save_status("acme/api", "claude", "A: pushed", "main", session="4d1cffc7-1b2c")
        self.assertEqual(self.status()["sessions"]["claude:4d1cffc7-1b2c"]["line"], "A: pushed")
        for i in range(canary.STATUS_SESSIONS):  # the most recent sessions only
            canary.save_status("acme/api", "codex", f"thread {i}", "main", session=f"0199a300-{i:04d}")
        kept = self.status()["sessions"]
        self.assertEqual(len(kept), canary.STATUS_SESSIONS)
        self.assertNotIn("claude:4d1cffc7-1b2c", kept)

    def test_an_append_during_a_prune_is_kept(self):
        # another session's Stop hook appends its result while `dev sleep` prunes the log: the rewrite and the
        # appends share one lock, so the late line survives (before, the prune wrote back what it had read)
        old = [{"ts": round(time.time()) - 60, "agent": "claude", "ok": True, "project": "acme/api"}] * 3
        canary.LOG.write_text("".join(json.dumps(r) + "\n" for r in old))
        procs = [subprocess.Popen([sys.executable, "-c", LOG_CHILD, str(TESTS.parent / "lib"), str(self.root), role],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=_sandbox.env())
                 for role in ("prune", "append")]
        try:
            for p in procs:
                _, err = p.communicate(timeout=30)
                self.assertEqual(p.returncode, 0, err.decode()[-600:])
        finally:
            for p in procs:
                if p.poll() is None:
                    p.kill()
                    p.wait(5)
        lines = [json.loads(ln) for ln in canary.LOG.read_text().splitlines()]
        self.assertEqual(len(lines), 4, lines)
        self.assertEqual(lines[-1].get("status"), "the late result")


class EmptyFinalMessageTests(unittest.TestCase):
    # Since Claude Code 2.1.339, a Stop or SubagentStop input whose `last_assistant_message` is empty means the turn
    # ended with no text, and Codex declares the field required and nullable (null: no message). Then the turn has no
    # final message, and no rule scores the text it said before a tool call. Only a host that leaves the field out
    # (an older Claude Code) falls back to the transcript.
    TANK = ("**[Firefly> DevKit · Backend engineer (Tank)]** api · `main` · the API\n- **Done:** half way\n"
            "- **Check:** ✓ 3 tests pass\n- **Next:** the rest")

    def setUp(self):
        from test_progress import TempState
        self.state = TempState()
        self.state.__enter__()
        self.addCleanup(self.state.__exit__, None, None, None)
        self.root = Path(self.state.tmp.name)
        for name, value in (("LOG", self.root / "canary.jsonl"), ("STATE", self.root)):
            p = mock.patch.object(canary, name, value)
            p.start()
            self.addCleanup(p.stop)

    def transcript(self, said, prompt="Please fix the parser.", tool=("Bash", {"command": "ls"})):
        # a turn that said `said` before a tool call, then ran another tool and ended with no text
        tool = {"type": "tool_use", "id": "t1", "name": tool[0], "input": tool[1]}
        result = {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1",
                                                           "content": "ok"}]}}
        rows = [{"type": "user", "message": {"role": "user", "content": prompt}},
                {"type": "assistant", "message": {"content": [{"type": "text", "text": said}, tool]}}, result,
                {"type": "assistant", "message": {"content": [tool]}}, result]
        path = self.root / f"t{len(list(self.root.glob('t*.jsonl')))}.jsonl"
        path.write_text("".join(json.dumps(r) + "\n" for r in rows))
        return str(path)

    ABSENT = object()  # an older Claude Code: no last_assistant_message at all

    def payload(self, transcript, message, key="transcript_path"):
        data = {"session_id": "s1", key: transcript}
        if message is not self.ABSENT:
            data["last_assistant_message"] = message
        return data

    def logged(self):
        log = self.root / "canary.jsonl"
        return [json.loads(ln) for ln in log.read_text().splitlines()] if log.exists() else []

    def test_the_progress_rule_reads_the_empty_message_never_a_block_said_before_a_tool_call(self):
        from devkit import progress as pg
        pg.start("Hotfix", plan=["plan=10m", "api=20m"])
        line = pg.headline(pg.load_run("claude", "s1"))
        tr = self.transcript(f"**[Firefly> DevKit]** api · `main` · x\n- **Done:** x\n- **Progress:** {line}\n"
                             "- **Next:** y")
        # the turn ended with no text: no status block, so the reminder gives the run's line
        self.assertIn("- **Progress:** 0 of 2 steps", canary.progress_gate("claude", self.payload(tr, ""),
                                                                           {"turn_started": 1}))
        self.assertEqual(canary.progress_gate("claude", self.payload(tr, self.ABSENT), {"turn_started": 1}), "")

    def test_the_language_rule_does_not_score_text_said_before_a_tool_call(self):
        from test_language_samples import PROMPTS, REPLIES
        tr = self.transcript(REPLIES["en"], prompt=PROMPTS["es"][0])
        with mock.patch.dict(canary.core.CFG, {"language": "auto", "canary": {"enforce": True}}):
            self.assertEqual(canary.language_gate("claude", self.payload(tr, ""), {"turn_started": 1}), "")
            self.assertIn("reply in Spanish", canary.language_gate("claude", self.payload(tr, self.ABSENT),
                                                                   {"turn_started": 1}))

    def test_the_auto_mode_you_rule_does_not_score_text_said_before_a_tool_call(self):
        from devkit import progress as pg
        pg.start("Hotfix", plan=["plan=10m", "api=20m"], mode="auto")
        tr = self.transcript("**[Firefly> DevKit]** api · `main` · x\n- **Done:** x\n- **You:** decide D2: A or B\n"
                             "- **Next:** y")
        self.assertEqual(canary.you_gate("claude", self.payload(tr, ""), {"turn_started": 1}), "")
        self.assertIn("asks the developer to approve or decide",
                      canary.you_gate("claude", self.payload(tr, self.ABSENT), {"turn_started": 1}))

    def dev_folder(self) -> str:
        canary.DEV.mkdir(parents=True, exist_ok=True)
        cwd = tempfile.mkdtemp(dir=canary.DEV)
        self.addCleanup(shutil.rmtree, cwd, True)
        return cwd

    def test_a_turn_that_ended_with_no_text_is_a_miss_of_its_own_never_the_earlier_text(self):
        cwd = self.dev_folder()
        tr = self.transcript("Let me read the parser first.")
        for message in ("", None):  # Claude Code's empty field, Codex's null
            self.assertEqual(canary.check("claude", dict(self.payload(tr, message), cwd=cwd)), (False, None, ""),
                             repr(message))
        self.assertEqual(canary.check("claude", dict(self.payload(tr, self.ABSENT), cwd=cwd))[0], False)
        self.assertEqual([(r["ok"], r["excerpt"]) for r in self.logged()],
                         [(False, "(the turn ended with no text)")] * 2 + [(False, "Let me read the parser first.")])

    def test_the_stop_hook_records_a_turn_without_text_and_reminds_it_never_sends_it_back(self):
        from devkit import hooks, scope
        from devkit import progress as pg
        tr = self.transcript("**[Firefly> DevKit]** api · `main` · the parser\n- **Done:** said before a tool call")
        sf = pg.SESSIONS / "claude-s1.json"
        sf.write_text(json.dumps({"agent": "claude", "session": "s1", "started": time.time() - 600,
                                  "turn_started": time.time() - 60}))
        out = io.StringIO()
        data = dict(self.payload(tr, ""), cwd=self.dev_folder(), stop_hook_active=False)
        with mock.patch.object(scope, "decide", lambda data, sess: True), \
                mock.patch.object(hooks, "_session_file", lambda a, sid: pg.SESSIONS / f"{a}-{sid}.json"), \
                mock.patch.object(hooks, "STATE", self.root), \
                mock.patch.object(hooks, "_continuity", lambda *a, **k: None), \
                mock.patch.object(hooks, "_spawn_sync", lambda args: None), \
                mock.patch("sys.stdin", io.StringIO(json.dumps(data))), contextlib.redirect_stdout(out):
            hooks.stop("claude")
        self.assertNotIn("decision", json.loads(out.getvalue() or "{}"))  # never sent back
        self.assertNotIn("status", json.loads(sf.read_text()))  # the block said before a tool call is no status
        with mock.patch.object(hooks, "_session_file", lambda a, sid: pg.SESSIONS / f"{a}-{sid}.json"):
            due = hooks._presentation_due("claude", "s1")  # what the next prompt reminds
        self.assertEqual([n["rule"] for n in due], ["status"])
        self.assertIn("Your turn ended with no text, so it had no status block", due[0]["text"])

    def test_a_member_that_ended_with_no_text_has_no_report(self):
        tr = self.transcript(self.TANK)
        member = "agent_transcript_path"
        self.assertFalse(canary.check_subagent("claude", self.payload(tr, "", key=member), {}))
        self.assertTrue(canary.check_subagent("claude", self.payload(tr, self.ABSENT, key=member), {}))
        self.assertEqual([r["ok"] for r in self.logged()], [False, True])

    def test_a_member_that_ended_with_no_text_earns_no_pass_from_an_earlier_check_mark(self):
        from devkit import gates
        tr = self.transcript(self.TANK)
        for message, passed in (("", False), (self.ABSENT, True)):
            sess = {}
            data = dict(self.payload(tr, message, key="agent_transcript_path"), agent_id="a1")
            self.assertIsNone(gates.check("tank", data, sess, judge=lambda *a, **k: []))
            self.assertEqual("a1" in sess.get(gates.PASSED, {}), passed, repr(message))

    def test_the_role_rule_does_not_score_text_said_before_a_tool_call(self):
        from devkit import hooks
        tr = self.transcript("Tank fixed the parser; let me run the tests.")
        self.assertEqual(hooks._unroled(self.payload(tr, ""), "transcript_path"), [])
        self.assertEqual(hooks._unroled(self.payload(tr, self.ABSENT), "transcript_path"), ["Tank"])

    def test_a_status_block_said_before_a_tool_call_does_not_make_the_turn_development_work(self):
        from devkit import scope
        tr = self.transcript("**[Firefly> DevKit]** - · `-` · a recipe\n- **Done:** x", tool=("WebSearch", {"query": "x"}))
        self.assertFalse(scope.decide(self.payload(tr, ""), {}))
        self.assertTrue(scope.decide(self.payload(tr, self.ABSENT), {}))

    def test_a_reply_to_a_send_back_that_ended_with_no_text_keeps_the_last_status(self):
        from devkit import hooks, scope
        from devkit import progress as pg
        tr = self.transcript("**[Firefly> DevKit]** api · `main` · the parser\n- **Done:** fixed it")
        sf = pg.SESSIONS / "claude-s1.json"
        for message, status in (("", None), (self.ABSENT, "api · main ❯ the parser ❯ fixed it")):
            sf.write_text(json.dumps({"agent": "claude", "session": "s1", "started": time.time() - 600,
                                      "turn_started": time.time() - 60}))
            data = dict(self.payload(tr, message), cwd=str(self.root), stop_hook_active=True)
            with mock.patch.object(scope, "decide", lambda data, sess: True), \
                    mock.patch.object(hooks, "_session_file", lambda a, sid: pg.SESSIONS / f"{a}-{sid}.json"), \
                    mock.patch.object(hooks, "STATE", self.root), \
                    mock.patch.object(hooks, "_continuity", lambda *a, **k: None), \
                    mock.patch.object(hooks, "_spawn_sync", lambda args: None), \
                    mock.patch("sys.stdin", io.StringIO(json.dumps(data))), \
                    contextlib.redirect_stdout(io.StringIO()):
                hooks.stop("claude")
            self.assertEqual(json.loads(sf.read_text()).get("status"), status, repr(message))


if __name__ == "__main__":
    unittest.main()
