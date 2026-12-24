# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""Who takes a decision, topics the developer closed, a change of ground, promises, and growing scope.
Run: python3 -m unittest tests.test_flow_decisions"""
import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)
from devkit import cli, crew, hooks, topics, work  # noqa: E402
from devkit import progress as pg  # noqa: E402
from test_flow_stages import FlowScenario  # noqa: E402
from test_progress import launch  # noqa: E402

OPTIONS = ["A: skip the line", "B: reject the file"]


def dev(*argv):
    """`dev …` through the real parser and handler -> (exit code, stdout, stderr)."""
    a = cli.build_parser().parse_args(list(argv))
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = a.fn(a) or 0
    return rc, out.getvalue(), err.getvalue()


class DecisionScenario(FlowScenario):
    def feature(self, *plan):
        return pg.start("Invoice export", plan=list(plan) or ["api=30m [backend]"], size="feature", mode="auto",
                        now=self.m(0))

    def ask(self, kind="", question="Skip empty lines or reject the file?", at=1, **kw):
        return pg.crew_decision(question, options=OPTIONS, recommend="A", kind=kind, now=self.m(at), **kw)


class ClassTests(DecisionScenario):
    def test_auto_takes_what_is_technical_and_what_it_must_tell(self):
        self.feature()
        self.assertEqual([self.ask(k)["state"] for k in ("take", "tell")], ["decided", "decided"])

    def test_auto_leaves_taste_and_the_developers_own_decisions_waiting(self):
        self.feature()
        self.assertEqual([self.ask(k)["state"] for k in ("show", "mine")], ["pending", "pending"])

    def test_switching_to_auto_takes_neither_of_them(self):
        self.feature()
        pg.set_mode("guided", now=self.m(1))
        for k in ("take", "show", "mine"):
            self.ask(k)
        pg.set_mode("auto", now=self.m(2))
        self.assertEqual([d["state"] for d in self.run_()["decisions"]], ["decided", "pending", "pending"])

    def test_a_decision_without_a_class_is_refused_with_the_command_that_works(self):
        self.feature()
        rc, _, err = dev("crew", "ask", "--decision", "Skip empty lines?", "--options", "A: skip | B: reject",
                         "--recommend", "A")
        self.assertEqual(rc, 2)
        self.assertIn("--class take|tell|show|mine", err)
        self.assertEqual(self.run_()["decisions"], [])
        rc, out, err = dev("crew", "ask", "--decision", "Skip empty lines?", "--options", "A: skip | B: reject",
                           "--recommend", "A", "--class", "take")
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.run_()["decisions"][0]["class"], "take")

    def test_the_reason_of_a_decision_brings_no_closed_topic_back(self):
        self.feature()
        with mock.patch.object(work, "_commit", lambda *a, **k: None):
            topics.close("acme/api", "a pilot", ["pilot"], "no pilot")
        with self.assertRaisesRegex(pg.StepError, "C1"):
            self.ask("take", why="a pilot would tell us")

    def test_a_fix_and_a_run_without_a_size_need_no_class(self):
        pg.start("Typo", plan=["fix=5m"], size="fix", mode="auto", now=self.m(0))
        self.assertEqual(self.ask()["state"], "decided")
        pg.start("Export", plan=["api=5m"], replace=True, why="new", now=self.m(2))
        self.assertEqual(self.ask()["state"], "decided")

    def test_the_developers_decision_still_waits_after_the_member_who_asked_ended(self):
        self.feature()
        pg.assign("api", "Tank", now=self.m(0))
        launch("a_tank", "devkit:tank", "Tank: api", at=self.m(1))
        d = self.ask("mine", from_agent="a_tank", at=2)
        self.end("a_tank", "api", self.m(3))
        run = self.run_()
        for s in run["plan"]:
            s.pop("waiting", None)
        self.assertEqual([x["id"] for x in pg.pending_decisions(run)], [d["id"]])

    def test_a_decision_to_tell_is_in_the_next_update_and_only_there(self):
        self.feature("api=30m [backend]", "docs=10m after api [docs]")
        pg.note("reading", now=self.m(1))
        self.ask("tell", question="Export voided invoices too?", at=2)
        self.ask("take", question="Name the module export?", at=2)
        first = pg.render_update(pg.note("still on it", now=self.m(3)), "b", self.m(3))
        second = pg.render_update(pg.note("still on it", now=self.m(4)), "b", self.m(4))
        self.assertIn("Decided for you: D1 · Export voided invoices too? → A: skip the line", first)
        self.assertNotIn("Name the module", first)
        self.assertNotIn("Decided for you", second)


class TopicTests(DecisionScenario):
    def setUp(self):
        super().setUp()
        m = mock.patch.object(work, "_commit", lambda *a, **k: None)  # the test's handoff is no git repository
        m.start()
        self.addCleanup(m.stop)

    def test_a_closed_topic_is_not_asked_again_in_a_new_run(self):
        self.feature()
        topics.close("acme/api", "a pilot", ["pilot", "piloto"], "no pilot, we launch to everyone")
        pg.start("Lockers, second week", plan=["api=30m [backend]"], size="feature", replace=True, why="next",
                 now=self.m(1))
        with self.assertRaisesRegex(pg.StepError, "C1.*no pilot, we launch to everyone"):
            self.ask("mine", question="¿Hacemos un piloto con diez clientes?")
        self.assertEqual(self.run_()["decisions"], [])

    def test_an_option_that_brings_the_topic_back_is_refused_too(self):
        self.feature()
        topics.close("acme/api", "a pilot", ["pilot"], "no pilot")
        with self.assertRaisesRegex(pg.StepError, "C1"):
            pg.crew_decision("How do we launch?", options=["A: to everyone", "B: a Pilot first"], recommend="A",
                             kind="mine", now=self.m(1))

    def test_a_topic_is_found_however_the_words_are_typed(self):
        topics.close("acme/api", "a pilot", ["prueba piloto", "pilot"], "no pilot")
        for q in ("Enable pilot_mode?", "¿Hacemos una prueba\npiloto?", "A PILOT-first launch?",
                  "¿Una prueba pilóto?"):
            self.assertIsNotNone(topics.match("acme/api", q), q)

    def test_a_topic_made_of_signs_or_of_words_without_spaces(self):
        self.feature()
        topics.close("acme/api", "C++", ["C++"], "no C++")
        self.assertEqual(self.ask("take")["state"], "decided", "the letters of the options are no topic")
        self.assertIsNotNone(topics.match("acme/api", "Rewrite it in C++?"))
        self.assertIsNone(topics.match("acme/api", "Rewrite it in C?"))
        topics.close("acme/api", "a trial", ["試験"], "no")
        self.assertIsNotNone(topics.match("acme/api", "最初に試験をしますか"))
        topics.close("acme/api", "the framework", [".NET"], "no")
        self.assertIsNone(topics.match("acme/api", "What is the net price?"))
        self.assertIsNotNone(topics.match("acme/api", "Write it in .NET?"))
        topics.close("acme/api", "the tag", ["launch"], "no")
        self.assertIsNotNone(topics.match("acme/api", "Use #launch as the channel?"))
        with self.assertRaisesRegex(ValueError, "word"):
            topics.close("acme/api", "signs", ["+++"], "no")

    def test_the_dialog_reads_what_the_developer_sees_and_no_field_names(self):
        self.feature()
        topics.close("acme/api", "the options screen", ["options"], "no")
        ask = {"session_id": "s1", "tool_name": "AskUserQuestion",
               "tool_input": {"questions": [{"question": "Blue\nor green?", "options": [{"label": "Blue"}]}]}}
        self.assertEqual(hooks._closed_topic_advice("claude", ask), [])
        ask["tool_input"]["questions"][0]["options"][0]["description"] = "as the\noptions screen has it"
        self.assertEqual(len(hooks._closed_topic_advice("claude", ask)), 1)

    def test_a_word_that_only_contains_the_topic_is_another_word(self):
        topics.close("acme/api", "tax", ["tax"], "done")
        self.assertIsNone(topics.match("acme/api", "Which taxonomy do we use?"))
        self.assertEqual(topics.match("acme/api", "Which TAX applies?")["id"], "C1")

    def test_another_project_may_ask(self):
        topics.close("acme/api", "a pilot", ["pilot"], "no pilot")
        self.assertIsNone(topics.match("acme/billing", "A pilot first?"))

    def test_only_a_reason_opens_it_again_and_the_record_stays(self):
        topics.close("acme/api", "a pilot", ["pilot"], "no pilot")
        with self.assertRaises(ValueError):
            topics.reopen("acme/api", "C1", "")
        topics.reopen("acme/api", "C1", "the developer asked for it on Monday")
        self.assertIsNone(topics.match("acme/api", "A pilot first?"))
        self.assertIn("no pilot", topics.path("acme/api").read_text())
        self.assertEqual(topics.close("acme/api", "rent", ["rent"], "no")["id"], "C2")

    def test_the_question_dialog_gets_the_same_warning(self):
        self.feature()
        topics.close("acme/api", "a pilot", ["pilot"], "no pilot")
        data = {"session_id": "s1", "tool_name": "AskUserQuestion",
                "tool_input": {"questions": [{"question": "Pilot first?", "options": [{"label": "Yes"}]}]}}
        self.assertIn("C1", " ".join(hooks._closed_topic_advice("claude", data)))
        data["tool_input"]["questions"][0]["question"] = "Blue or green?"
        self.assertEqual(hooks._closed_topic_advice("claude", data), [])


class GroundTests(DecisionScenario):
    def setUp(self):
        super().setUp()
        self.doc = Path(pg.SESSIONS).parent / "decisions.md"
        self.doc.write_text("# Decisions\n")
        self.feature("api=30m [backend]", "ui=30m [frontend]", "notes=10m [docs]")
        for step, who, aid in (("api", "Tank", "a_tank"), ("ui", "Trinity", "a_trinity")):
            pg.assign(step, who, now=self.m(0))
            launch(aid, f"devkit:{who.lower()}", f"{who}: {step}", at=self.m(1))

    def told(self, aid):
        return [m["text"] for m in self.run_()["messages"] if m["to"] == aid and "no simulators" in m["text"]]

    def test_each_working_lane_hears_it_once_after_the_document_changed(self):
        pg.set_decisions_doc(str(self.doc), now=self.m(2))
        self.doc.write_text("# Decisions\n- no simulators\n")
        self.assertEqual(len(pg.change_ground("no simulators: say not connected", now=self.m(3))), 2)
        self.assertEqual([len(self.told(a)) for a in ("a_tank", "a_trinity")], [1, 1])
        with self.assertRaisesRegex(pg.StepError, "decisions document"):
            pg.change_ground("no simulators: say not connected", now=self.m(4))
        self.assertEqual(len(self.told("a_tank")), 1)

    def test_nobody_is_told_before_the_document_changes_even_when_it_was_touched(self):
        pg.set_decisions_doc(str(self.doc), now=self.m(2))
        self.doc.touch()
        with self.assertRaisesRegex(pg.StepError, "write it there first"):
            pg.change_ground("no simulators", now=self.m(3))
        self.assertEqual(self.told("a_tank"), [])

    def test_only_the_lanes_of_the_steps_it_touches_hear_it(self):
        pg.set_decisions_doc(str(self.doc), now=self.m(2))
        self.doc.write_text("changed")
        pg.change_ground("no simulators", steps="ui", now=self.m(3))
        self.assertEqual((self.told("a_tank"), len(self.told("a_trinity"))), ([], 1))

    def test_a_later_brief_names_the_document(self):
        pg.set_decisions_doc(str(self.doc), now=self.m(2))
        self.assertIn(str(self.doc), crew.brief_text(crew.member("ghost"), "Write the notes"))


class PromiseTests(DecisionScenario):
    def setUp(self):
        super().setUp()
        self.sent = []
        p = mock.patch.object(pg, "notify", lambda title, text, **k: self.sent.append((title, text)))
        p.start()
        self.addCleanup(p.stop)

    def test_the_developer_hears_it_once_when_the_checked_step_ends(self):
        self.feature("api=30m [backend]", "docs=10m after api [docs]")
        pg.promise("the export is ready to try", "api", now=self.m(0))
        pg.note("half of it runs", now=self.m(1))
        self.assertEqual(self.sent, [])
        run = pg.step("api built", check="✓ 12 tests pass", which="api", now=self.m(2))
        self.assertEqual([t for _, t in self.sent], ["the export is ready to try"])
        self.assertIn("Ready, as you asked: the export is ready to try", pg.render_update(run, "b", self.m(2)))
        pg.reopen("api", "a bug", now=self.m(3))
        pg.step("api built", check="✓ 13 tests pass", which="api", now=self.m(4))
        self.assertEqual(len(self.sent), 1)

    def test_nothing_is_promised_on_a_step_closed_without_evidence(self):
        self.feature()
        pg.promise("the export is ready to try", "api", now=self.m(0))
        pg.step("api built", check="⚠ not run", which="api", now=self.m(2))
        self.assertEqual(self.sent, [])

    def test_a_replaced_run_keeps_what_the_developer_asked_to_hear(self):
        self.feature("api=30m [backend]")
        pg.promise("the export is ready to try", "api", now=self.m(0))
        pg.start("Export", plan=["api=30m [backend]", "ui=10m [frontend]"], replace=True, why="more",
                                      now=self.m(1))
        pg.step("api built", check="✓ 12 tests pass", which="api", now=self.m(2))
        self.assertEqual([t for _, t in self.sent], ["the export is ready to try"])

    def test_a_promise_waits_for_the_review_of_its_step(self):
        self.feature("api=30m [backend]", "look=10m after api [review]")
        self.assertEqual(pg.promise("the export is ready", "api", now=self.m(0))["step"], "look")
        pg.step("api built", check="✓ 12 tests pass", which="api", now=self.m(2))
        self.assertEqual(self.sent, [])


class GrowthTests(DecisionScenario):
    def test_growing_by_half_gives_a_new_estimate_in_the_next_update_once(self):
        pg.start("Invoice export", plan=[f"part {i}=30m [backend]" for i in range(6)], size="feature",
                 estimate="3h", now=self.m(0))
        for i in range(2):
            run = pg.add_step(f"extra {i}=30m [backend]", now=self.m(1))
        self.assertNotIn("Scope", pg.render_update(run, "b", self.m(1)))
        run = pg.add_step("extra 2=1h [backend]", now=self.m(2))
        self.assertEqual(run["estimate"], 300)
        self.assertIn("Scope: grew from 6 to 9 steps, so the estimate goes from 3h00m to 5h00m",
                      pg.render_update(run, "b", self.m(2)))
        pg.note("on it", now=self.m(3))
        self.assertNotIn("Scope", pg.render_update(pg.note("on it", now=self.m(4)), "b", self.m(4)))

    def test_a_run_without_a_plan_counts_from_its_first_steps(self):
        pg.start("Export", size="feature", estimate="1h", now=self.m(0))
        pg.add_step(["a=5m", "b=5m", "c=5m", "d=5m"], now=self.m(1))
        run = pg.add_step(["e=5m", "f=5m", "g=5m"], now=self.m(2))
        self.assertIn("Scope: grew from 4 to 7", pg.render_update(run, "b", self.m(2)))

    def test_a_run_that_started_without_a_plan_did_not_grow(self):
        pg.start("Export", size="feature", now=self.m(0))
        run = pg.add_step(["a=5m", "b=5m", "c=5m"], now=self.m(1))
        self.assertNotIn("Scope", pg.render_update(run, "b", self.m(1)))

    def test_a_review_added_to_a_small_run_is_not_growth(self):
        self.feature("api=30m [backend]", "ui=30m [frontend]")
        run = pg.add_step("look=10m after api [review]", now=self.m(1))
        self.assertNotIn("Scope", pg.render_update(run, "b", self.m(1)))

    def test_a_fix_never_mentions_scope(self):
        pg.start("Typo", plan=["fix=5m [backend]"], size="fix", estimate="5m", now=self.m(0))
        run = pg.add_step(["a=5m", "b=5m", "c=5m"], now=self.m(1))
        self.assertNotIn("Scope", pg.render_update(run, "b", self.m(1)))


if __name__ == "__main__":
    unittest.main()
