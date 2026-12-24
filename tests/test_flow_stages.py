# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""The size of a run, its stages, and the gate that product code waits for.
Run: python3 -m unittest tests.test_flow_stages"""
import json
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)
from devkit import asfound, coord, dispatch, flow, gates, raci, state  # noqa: E402
from devkit import progress as pg  # noqa: E402
from test_coord_scenarios import Scenario  # noqa: E402
from test_progress import launch, progress_cli_out  # noqa: E402

DESIGN = ["frame=10m [frame]", "research=10m [research]", "decide=10m [decide]", "design=30m [architecture]",
          "direction=10m [direction]", "contracts=20m after design [detail]", "align=10m after contracts [align]",
          "gate=10m after align [gate]"]


class FlowScenario(Scenario):
    existing = False  # the checkout of the run holds no code yet

    def setUp(self):
        super().setUp()
        p = mock.patch.object(asfound, "existing", lambda top: self.existing)
        p.start()
        self.addCleanup(p.stop)

    def step_(self, name):
        return next(s for s in self.run_()["plan"] if s["name"] == name)

    def product(self, *more):
        return pg.start("Parcel lockers", plan=DESIGN + list(more), size="product", now=self.m(0))

    def close_design(self, but=()):
        """Every stage before the gate ends, each closed by the tech lead with its evidence."""
        self.docs = Path(pg.SESSIONS).parent / "plans"
        self.docs.mkdir(exist_ok=True)
        (self.docs / "decisions.md").write_text("---\nkind: decisions\n---\n## Decided by the developer\n\n## Taken automatically\n")
        pg.set_decisions_doc(str(self.docs / "decisions.md"), now=self.m(0))
        for i, name in enumerate(("frame", "research", "decide", "design", "direction", "contracts", "align")):
            if name not in but:
                pg.step(f"{name} written", check="✓ the document is in the plans folder", which=name,
                        now=self.m(1 + i))

    def review_gate(self, check="✓ every question is settled", member="seraph", at=20, passed=True):
        pg.assign("gate", member.capitalize(), now=self.m(at))
        launch("a_gate", f"devkit:{member}", f"{member.capitalize()}: gate", at=self.m(at))
        if passed:  # the crew gates passed this report, as gates.check records it
            state.update(pg.session_path("claude", "s1"),
                         lambda s: s.setdefault(gates.PASSED, {}).update({"a_gate": self.m(at + 5)}))
        self.end("a_gate", "gate", self.m(at + 5), member=member, check=check)


class SizeTests(FlowScenario):
    def test_a_fix_has_no_stage_and_no_gate(self):
        run = pg.start("Fix the typo", plan=["fix=5m [backend]"], size="fix", now=self.m(0))
        self.assertEqual(flow.stage(run), "")
        self.assertEqual([s["name"] for s in pg.ready(run)], ["fix"])
        self.assertNotIn("stage", pg.headline(run, self.m(1)))

    def test_a_run_without_a_size_starts_product_code_as_before(self):
        run = pg.start("Export", plan=["api=30m [backend]"], now=self.m(0))
        self.assertEqual([s["name"] for s in pg.ready(run)], ["api"])

    def test_an_unknown_size_is_refused_with_the_three_sizes(self):
        with self.assertRaisesRegex(pg.StepError, "fix, feature or product"):
            pg.start("Export", plan=["api=30m [backend]"], size="huge", now=self.m(0))
        self.assertIsNone(self.run_())

    def test_a_risk_raises_the_size_one_step_and_product_stays(self):
        self.assertEqual(flow.sized("fix", "money"), ("feature", ["money"]))
        self.assertEqual(flow.sized("feature", "deletion,money"), ("product", ["deletion", "money"]))
        self.assertEqual(flow.sized("product", "money"), ("product", ["money"]))
        self.assertEqual(flow.sized("fix", ""), ("fix", []))

    def test_an_unknown_risk_is_refused_with_the_known_ones(self):
        with self.assertRaisesRegex(ValueError, "permissions"):
            flow.sized("fix", "weather")

    def test_growing_to_product_shuts_the_gate_at_once_and_keeps_the_reason(self):
        pg.start("Export", plan=["notes=5m [docs]", "api=30m after notes [backend]"], size="feature", now=self.m(0))
        pg.step("notes written", check="✓ read", which="notes", now=self.m(2))
        self.assertEqual([s["name"] for s in pg.ready(self.run_())], ["api"])
        pg.set_size("product", "it needs a new service", now=self.m(3))
        run = self.run_()
        self.assertEqual(pg.ready(run), [])
        self.assertEqual(run["size"], "product")
        self.assertEqual(run["history"][-1]["why"], "it needs a new service")

    def test_a_size_changes_only_with_a_reason(self):
        pg.start("Export", plan=["api=30m [backend]"], size="feature", now=self.m(0))
        with self.assertRaisesRegex(pg.StepError, "--why"):
            pg.set_size("product", " ")
        self.assertEqual(self.run_()["size"], "feature")


class GateTests(FlowScenario):
    def test_product_code_waits_for_the_gate_on_every_path_that_starts_a_step(self):
        self.product("api=1h [backend]")
        with self.assertRaisesRegex(pg.StepError, "architecture gate"):
            pg.begin("api", now=self.m(1))
        pg.assign("api", "Tank", scope="api/**", now=self.m(1))
        launch("a_tank", "devkit:tank", "Tank: api", at=self.m(2))
        self.assertEqual(self.held("api"), ("main", "pending"))
        self.assertEqual([s["name"] for s in dispatch.ready(self.run_(), self.m(3))["launch"]], [])

    def test_every_kind_that_writes_product_code_waits_and_the_others_start(self):
        for kind in ("backend", "frontend", "database", "feature", "mobile", "ai", "tooling", "sso", "i18n"):
            self.assertEqual(flow.waits({"size": "product", "plan": []}, {"name": "x", "activity": kind}),
                             [flow.GATE], kind)
        for kind in ("research", "requirements", "architecture", "ux", "review", "security", "debug", "docs"):
            self.assertEqual(flow.waits({"size": "product", "plan": []}, {"name": "x", "activity": kind}), [], kind)

    def test_the_gate_opens_after_an_independent_review_of_every_stage(self):
        self.product("api=1h [backend]")
        self.close_design()
        self.assertEqual(flow.waits(self.run_(), self.step_("api")), [flow.GATE])
        self.review_gate()
        self.assertEqual(self.step_("gate")["state"], "done")
        self.assertEqual(flow.waits(self.run_(), self.step_("api")), [])
        self.assertIn("api", [s["name"] for s in pg.ready(self.run_())])

    def test_a_gate_the_tech_lead_closes_stays_shut(self):
        self.product("api=1h [backend]")
        self.close_design()
        pg.step("gate read", check="✓ looks good", which="gate", now=self.m(20))
        self.assertEqual(self.step_("gate")["state"], "done")
        self.assertEqual(flow.waits(self.run_(), self.step_("api")), [flow.GATE])
        self.assertIn("nobody but the tech lead", " ".join(flow.missing(self.run_())))

    def test_a_review_the_crew_gates_did_not_pass_opens_nothing(self):
        self.product("api=1h [backend]")
        self.close_design()
        self.review_gate(passed=False)
        self.assertEqual(flow.waits(self.run_(), self.step_("api")), [flow.GATE])

    def test_an_open_difference_beside_the_decisions_keeps_the_gate_shut(self):
        self.product("api=1h [backend]")
        self.close_design()
        table = "---\nkind: differences\n---\n| Id | Where | Difference | Settled by |\n| --- | --- | --- | --- |\n"
        (self.docs / "differences.md").write_text(table + "| X1 | API and screens | two names | open |\n")
        self.review_gate()
        self.assertEqual(self.step_("gate")["state"], "unverified")
        self.assertIn("X1", self.step_("gate")["unverified_why"])
        (self.docs / "differences.md").write_text(table + "| X1 | API and screens | two names | the API's (A4) |\n")
        launch("a_gate2", "devkit:seraph", "Seraph: gate", at=self.m(30))
        state.update(pg.session_path("claude", "s1"),
                     lambda s: s.setdefault(gates.PASSED, {}).update({"a_gate2": self.m(35)}))
        self.end("a_gate2", "gate", self.m(35), member="seraph", check="✓ every question is settled")
        self.assertEqual(flow.waits(self.run_(), self.step_("api")), [])

    def test_a_product_without_a_decisions_document_waits(self):
        self.product("api=1h [backend]")
        self.assertIn("no decisions document", " ".join(flow.missing(self.run_())))

    def test_a_project_with_code_needs_its_map_and_the_answers_before_the_gate(self):
        self.existing = True
        self.product("api=1h [backend]")
        self.close_design()
        self.assertIn("no map of it", " ".join(flow.missing(self.run_())))
        found = self.docs / "map.md"
        table = "---\nkind: map\n---\n## What the code cannot say\n\n| Question | Answer | Source |\n| --- | --- | --- |\n"
        found.write_text(table + "| What must never break | | |\n")
        pg.set_map(str(found))
        self.review_gate()
        self.assertIn("What must never break: no answer", self.step_("gate")["unverified_why"])
        found.write_text(table + "| What must never break | unknown: ask the store managers on Monday | |\n")
        launch("a_gate2", "devkit:seraph", "Seraph: gate", at=self.m(30))
        state.update(pg.session_path("claude", "s1"),
                     lambda s: s.setdefault(gates.PASSED, {}).update({"a_gate2": self.m(35)}))
        self.end("a_gate2", "gate", self.m(35), member="seraph", check="✓ every question is settled")
        self.assertEqual(flow.waits(self.run_(), self.step_("api")), [])

    def test_a_gate_that_asked_for_changes_stays_shut(self):
        self.product("api=1h [backend]")
        self.close_design()
        self.review_gate(check="✗ the refund flow has no owner")
        self.assertEqual(flow.waits(self.run_(), self.step_("api")), [flow.GATE])

    def test_a_skipped_gate_stays_shut(self):
        self.product("api=1h [backend]")
        self.close_design()
        pg.reopen("gate", "no time", skip=True, now=self.m(20))
        self.assertEqual(flow.waits(self.run_(), self.step_("api")), [flow.GATE])

    def test_a_design_reopened_after_the_gate_shuts_it_again(self):
        self.product("api=1h [backend]", "ui=1h after api [frontend]")
        self.close_design()
        self.review_gate()
        pg.reopen("design", "the queue does not fit", now=self.m(30))
        self.assertEqual(flow.waits(self.run_(), self.step_("ui")), [flow.GATE])

    def test_a_plan_without_a_stage_names_it_as_missing(self):
        pg.start("Parcel lockers", plan=["design=30m [architecture]", "api=1h [backend]"], size="product",
                 now=self.m(0))
        said = " ".join(flow.missing(self.run_()))
        for word in ("Frame", "Decide", "Align", "Gate"):
            self.assertIn(word, said)

    def test_a_reason_starts_the_step_before_the_gate_and_is_kept(self):
        self.product("api=1h [backend]", "ui=1h [frontend]")
        pg.begin("api", why="the vendor demo is tomorrow", now=self.m(1))
        self.assertEqual(self.step_("api")["state"], "running")
        self.assertEqual(self.step_("api")["gate_waived"]["why"], "the vendor demo is tomorrow")
        self.assertIn("the vendor demo is tomorrow", [h["why"] for h in self.run_()["history"]])
        self.assertEqual(flow.waits(self.run_(), self.step_("ui")), [flow.GATE], "the reason is for one step")

    def test_a_reason_lets_a_member_take_the_step(self):
        self.product("api=1h [backend]")
        pg.assign("api", "Tank", scope="api/**", now=self.m(1))
        pg.waive_gate("api", "a throwaway spike", now=self.m(1))
        launch("a_tank", "devkit:tank", "Tank: api", at=self.m(2))
        self.assertEqual(self.held("api"), ("a_tank", "running"))

    def test_an_author_of_the_design_cannot_pass_the_gate(self):
        self.product("api=1h [backend]")
        pg.assign("design", "Seraph", why="nobody else is free", now=self.m(1))
        launch("a_author", "devkit:seraph", "Seraph: design", at=self.m(1))
        self.end("a_author", "design", self.m(2), member="seraph")
        pg.step("design read", check="✓ read", which="design", now=self.m(3))
        self.close_design(but=("design",))
        pg.assign("gate", "Architect", why="nobody else is free", now=self.m(20))
        run = self.run_()
        run["agents"]["a_gate"] = {"persona": "Seraph", "state": "done"}
        next(s for s in run["plan"] if s["name"] == "gate").update(state="done", owner="a_gate", closed_by="a_gate",
                                                                  taken=self.m(20), finished=self.m(25))
        self.assertIn("author of “design”", " ".join(flow.missing(run)))
        run["agents"]["a_gate"]["persona"] = "Keymaker"
        self.assertEqual(flow.missing(run), [])

    def test_force_closes_no_code_that_never_started(self):
        self.product("api=1h [backend]")
        with self.assertRaisesRegex(pg.StepError, "architecture gate"):
            pg.step("api built", check="✓ 3 tests pass", which="api", force=True, now=self.m(2))
        self.assertEqual(self.step_("api")["state"], "pending")

    def test_blocking_a_step_is_no_way_past_the_gate(self):
        self.product("api=1h [backend]")
        pg.step("waits for the supplier", which="api", kind="blocked", now=self.m(1))
        with self.assertRaisesRegex(pg.StepError, "architecture gate"):
            pg.begin("api", now=self.m(2))
        with self.assertRaisesRegex(pg.StepError, "architecture gate"):
            pg.step("api built", check="✓ 3 tests pass", which="api", force=True, now=self.m(2))
        with self.assertRaisesRegex(pg.StepError, "architecture gate"):
            pg.step("all done", kind="done", which="api", force=True, why="hurry", now=self.m(2))
        self.assertNotEqual(self.step_("api")["state"], "done")

    def test_the_gate_reads_the_design_as_it_ends_up(self):
        self.product("api=1h [backend]")
        self.close_design(but=("align", "contracts"))
        run = self.run_()
        seen = next(s for s in run["plan"] if s["name"] == "gate")
        for s in run["plan"]:
            if s["name"] in ("contracts", "align"):
                s.update(state="done", finished=self.m(9))
        run["agents"]["a_gate"] = {"persona": "Seraph", "state": "done"}
        seen.update(state="done", owner="a_gate", closed_by="a_gate", taken=self.m(5), finished=self.m(12))
        self.assertIn("before “contracts” was finished", " ".join(flow.missing(run)))
        seen["taken"] = self.m(10)
        self.assertEqual(flow.missing(run), [])

    def test_architecture_added_and_closed_after_the_gate_is_reviewed_too(self):
        self.product("api=1h [backend]")
        self.close_design()
        self.review_gate()
        pg.add_step("split the service=20m [architecture]", now=self.m(61))
        pg.step("split written", check="✓ in the record", which="split the service", now=self.m(70))
        self.assertEqual(flow.waits(self.run_(), self.step_("api")), [flow.GATE])
        pg.add_step("second look=20m after split the service [gate]", now=self.m(71))
        self.assertIn("“second look” is pending", " ".join(flow.missing(self.run_())))

    def gated(self, **gate):
        """A product whose design ended at minute 10 and whose gate Seraph passed from minute 20 to 25."""
        self.product("api=1h [backend]")
        self.close_design()
        run = self.run_()
        run["agents"]["a_gate"] = {"persona": "Seraph", "state": "done"}
        next(s for s in run["plan"] if s["name"] == "gate").update(
            {"state": "done", "owner": "a_gate", "closed_by": "a_gate", "taken": self.m(20), "finished": self.m(25), **gate})
        return run, {s["name"]: s for s in run["plan"]}

    def test_work_that_ended_before_the_review_and_closed_with_it_is_reviewed_work(self):
        run, plan = self.gated()
        plan["contracts"].update(ended=self.m(10), finished=self.m(25))
        self.assertEqual(flow.missing(run), [])

    def test_the_design_of_later_slices_never_shuts_an_open_gate(self):
        run, plan = self.gated()
        run["plan"] += [{"name": "second look", "stage": "gate", "activity": "review", "state": "done", "owner": "a_gate",
                         "closed_by": "a_gate", "taken": self.m(60), "finished": self.m(65), "added": self.m(50)},
                        {"name": "returns screen", "stage": "detail", "activity": "ux", "state": "pending",
                         "added": self.m(40)}]
        self.assertEqual(flow.missing(run), [], "still open")
        run["plan"][-1].update(state="done", finished=self.m(90), owner="a_gate", authors=["a_gate"])
        self.assertEqual(flow.missing(run), [], "finished later, by the reviewer")

    def test_a_gate_only_the_tech_lead_closed_is_no_first_pass(self):
        self.product("api=1h [backend]")
        self.close_design()
        pg.step("gate read", check="✓ looks good", which="gate", now=self.m(20))
        pg.add_step("returns screen=20m [detail]", now=self.m(22))
        pg.reopen("gate", "a member reads it", now=self.m(23))
        self.review_gate(at=24)
        self.assertEqual(flow.waits(self.run_(), self.step_("api")), [flow.GATE])
        self.assertIn("“returns screen” is pending", " ".join(flow.missing(self.run_())))

    def test_design_work_handed_to_a_member_who_also_writes_code_keeps_its_kind(self):
        self.product()
        dispatch.delegate("threat model of the pickup code", to="Keymaker", now=self.m(1))
        self.assertEqual(flow.waits(self.run_(), self.run_()["plan"][-1]), [])

    def test_a_review_with_an_open_row_says_the_row_and_not_changes(self):
        self.product("api=1h [backend]")
        self.close_design()
        self.review_gate(check="✗ the refund flow has no owner")
        table = "---\nkind: gate\n---\n| Id | Q | W | Settled by |\n| --- | --- | --- | --- |\n| Q1 | who? | x | open |\n"
        (self.docs / "gate.md").write_text(table)
        pg.reopen("gate", "again", now=self.m(30))
        launch("a_gate2", "devkit:seraph", "Seraph: gate", at=self.m(31))
        state.update(pg.session_path("claude", "s1"),
                     lambda s: s.setdefault(gates.PASSED, {}).update({"a_gate2": self.m(35)}))
        self.end("a_gate2", "gate", self.m(35), member="seraph", check="✓ every question is settled")
        self.assertNotIn("asked for changes", " ".join(flow.missing(self.run_())))

    def test_skipping_a_review_that_asked_for_changes_opens_nothing(self):
        run, _ = self.gated()
        run["plan"].append({"name": "second look", "stage": "gate", "activity": "review", "state": "skipped",
                            "verdict": "changes"})
        self.assertEqual(flow.missing(run), ["Gate: “second look” asked for changes"])

    def test_the_reason_code_became_something_else_is_kept(self):
        self.product("api=1h [backend]")
        pg.assign("api", "Ghost", activity="docs", why="it only writes the guide", now=self.m(1))
        self.assertIn("it only writes the guide", " ".join(h["why"] for h in self.run_()["history"]))

    def test_a_tag_before_after_is_read_too(self):
        run = self.product("last look=30m [gate] after align")
        self.assertEqual((run["plan"][-1]["stage"], run["plan"][-1]["after"]), ("gate", ["align"]))

    def test_words_free_no_delegated_code_from_the_gate(self):
        self.product()
        dispatch.delegate("debug and write the new checkout api", to="Neo", now=self.m(1))
        self.assertEqual(flow.waits(self.run_(), self.run_()["plan"][-1]), [flow.GATE])

    def test_the_tech_lead_cannot_confirm_a_gate(self):
        self.product("api=1h [backend]")
        self.close_design()
        self.review_gate()
        pg.reopen("align", "the queue does not fit", now=self.m(30))
        pg.step("align written", check="✓ traced again", which="align", now=self.m(31))
        with self.assertRaisesRegex(pg.StepError, "reopen"):
            pg.confirm("gate", "nothing changed really", now=self.m(32))

    def test_a_gate_is_a_review_whatever_kind_is_declared(self):
        with self.assertRaisesRegex(pg.StepError, "review"):
            self.product("second gate=10m [gate] [docs]")
        self.assertTrue(pg.is_review_step({"name": "g", "stage": "gate", "activity": "docs"}))

    def test_code_does_not_become_something_else_without_a_reason(self):
        self.product("api=1h [backend]")
        with self.assertRaisesRegex(pg.StepError, "--why"):
            pg.assign("api", "Ghost", activity="docs", now=self.m(1))
        self.assertEqual(self.step_("api")["activity"], "backend")

    def test_a_tag_inside_a_name_is_part_of_the_name(self):
        run = self.product("render [detail] page=1h [frontend]")
        self.assertEqual(flow.waits(run, run["plan"][-1]), [flow.GATE])

    def test_a_lookup_handed_to_the_scout_does_not_wait(self):
        self.product()
        dispatch.delegate("Which files read the fee table?", to="Sparks", now=self.m(1))
        self.assertEqual(flow.waits(self.run_(), self.run_()["plan"][-1]), [])

    def test_a_document_that_cannot_be_read_ends_the_review_unverified(self):
        self.product("api=1h [backend]")
        self.close_design()
        (self.docs / "trace.md").write_bytes(b"---\nkind: alignment\n---\n- Spec: spec.md\n")
        (self.docs / "spec.md").write_bytes(b"| R1 | caf\xe9 |\n")
        self.review_gate()
        self.assertEqual(self.step_("gate")["state"], "unverified")
        self.assertIn("spec.md", self.step_("gate")["unverified_why"])

    def test_the_gate_needs_the_decisions_document_to_exist(self):
        for ruin in (lambda f: f.unlink(), lambda f: f.write_text("# Notes\n")):
            with self.subTest():
                pg.start("Lockers", plan=DESIGN, size="product", replace=True, why="again", now=self.m(0))
                self.close_design()
                ruin(self.docs / "decisions.md")
                self.review_gate()
                self.assertEqual(self.step_("gate")["state"], "unverified")

    def test_a_finished_product_gives_its_size_to_no_later_run(self):
        self.product()
        run = self.run_()
        run["state"] = "done"
        pg._save(run)
        after = pg.start("Fix a typo", plan=["fix=5m [docs]"], replace=True, why="next", now=self.m(1))
        self.assertNotIn("size", after)

    def test_code_that_ran_before_the_run_grew_can_still_close(self):
        pg.start("Export", plan=["api=30m [feature]", "ui=30m [frontend]"], size="feature", now=self.m(0))
        pg.begin("api", now=self.m(0))
        pg.set_size("product", "it needs a new service", now=self.m(1))
        pg.step("api built", check="✓ 3 tests pass", which="api", now=self.m(2))
        self.assertEqual(self.step_("api")["state"], "done")

    def test_an_answered_decision_starts_no_code_before_the_gate(self):
        run = self.product("api=1h [backend]")
        s = run["plan"][-1]
        s["state"] = "blocked"
        self.assertEqual(coord.unblock(run, s, False, self.m(2)), "pending")

    def test_a_replaced_run_keeps_its_size(self):
        self.product("api=1h [backend]")
        pg.start("Parcel lockers", plan=["api=1h [backend]"], replace=True, why="new plan", now=self.m(1))
        self.assertEqual(flow.waits(self.run_(), self.step_("api")), [flow.GATE])

    def test_design_work_added_for_a_later_slice_leaves_the_gate_open(self):
        self.product("api=1h [backend]")
        self.close_design()
        self.review_gate()
        pg.add_step("returns screens=20m [detail]", now=self.m(60))
        self.assertEqual(flow.waits(self.run_(), self.step_("api")), [])
        pg.add_step("split the service=20m [architecture]", now=self.m(61))
        self.assertEqual(flow.waits(self.run_(), self.step_("api")), [flow.GATE])

    def test_every_kind_of_work_of_the_crew_is_classified(self):
        self.assertEqual({a["id"] for a in raci.activities()} - flow.FREE - set(flow.STAGE_OF), set())
        self.assertEqual(flow.FREE & set(flow.STAGE_OF), set())

    def test_the_skeleton_and_the_slices_wait_and_the_design_of_the_same_kind_does_not(self):
        run = {"size": "product", "plan": []}
        for stage, want in (("skeleton", [flow.GATE]), ("slices", [flow.GATE]), ("detail", []), ("gate", [])):
            self.assertEqual(flow.waits(run, {"name": "x", "activity": "database", "stage": stage}), want, stage)

    def test_only_a_product_somebody_looks_at_needs_a_direction(self):
        def named(*kinds):
            return " ".join(flow.missing({"size": "product", "plan": [{"name": k, "activity": k} for k in kinds]}))
        self.assertIn("Direction: no step", named("backend", "frontend"))
        self.assertNotIn("Direction", named("backend"))

    def test_a_product_without_a_gate_review_is_told_how_to_add_one(self):
        pg.start("Lockers", plan=[x for x in DESIGN if "[gate]" not in x] + ["api=1h [backend]"], size="product",
                 now=self.m(0))
        self.close_design()
        self.assertEqual(flow.missing(self.run_()), ["Gate: no review step: dev progress add \"gate review=30m after "
                                                     "<the alignment> [gate]\""])

    def test_a_design_redone_after_the_gate_is_reviewed_again(self):
        self.product("api=1h [backend]")
        self.close_design()
        self.review_gate()
        pg.reopen("align", "the queue does not fit", now=self.m(30))
        pg.step("align written", check="✓ traced again", which="align", now=self.m(31))
        self.assertIn("read an older version: align was reopened", " ".join(flow.missing(self.run_())))
        self.assertEqual(flow.waits(self.run_(), self.step_("api")), [flow.GATE])

    def test_only_the_gate_is_left_when_the_design_is_done(self):
        self.product("api=1h [backend]")
        self.close_design()
        run = self.run_()
        self.assertEqual((flow.stage(run), flow.missing(run)), ("gate", ["Gate: “gate” is pending"]))

    def test_a_review_that_asked_for_changes_says_so(self):
        self.product()
        self.close_design()
        run = self.run_()
        next(s for s in run["plan"] if s["name"] == "gate").update(state="unverified", verdict="changes")
        self.assertEqual(flow.missing(run), ["Gate: “gate” asked for changes"])

    def test_a_kind_devkit_only_guessed_from_words_counts_as_code(self):
        guessed = {"name": "the docs service", "activity": "docs", "activity_from": "words"}
        self.assertTrue(flow.builds(guessed))

    def test_a_reason_does_not_excuse_an_ordinary_dependency(self):
        self.product("schema=1h [database]", "api=1h after schema [backend]")
        with self.assertRaisesRegex(pg.StepError, "schema"):
            pg.begin("api", why="hurry", now=self.m(1))
        self.assertEqual(self.step_("api")["state"], "pending")

    def test_a_product_step_must_declare_its_kind_of_work(self):
        with self.assertRaisesRegex(pg.StepError, r"kind of work.*“api”"):
            self.product("api=1h")
        self.product()
        with self.assertRaisesRegex(pg.StepError, "kind of work"):
            pg.add_step("api=1h", now=self.m(1))
        self.assertNotIn("api", [s["name"] for s in self.run_()["plan"]])


class StageTests(FlowScenario):
    def test_a_product_run_without_a_plan_gets_the_stages_up_to_the_gate(self):
        run = pg.start("Parcel lockers", size="product", now=self.m(0))
        self.assertEqual([flow.stage_of(s) for s in run["plan"]],
                         ["frame", "research", "decide", "architecture", "direction", "detail", "align", "gate"])

    def test_a_product_in_an_existing_project_starts_with_the_map_of_what_exists(self):
        self.existing = True
        run = pg.start("Parcel lockers", size="product", now=self.m(0))
        plan = {s["name"]: s for s in run["plan"]}
        self.assertEqual((run["plan"][0]["name"], flow.stage_of(run["plan"][0])), ("map what exists", "research"))
        self.assertIn("map what exists", plan["architecture"]["after"])

    def test_a_feature_in_an_existing_project_needs_no_map(self):
        self.existing = True
        run = pg.start("Export", plan=["api=30m [backend]"], size="feature", now=self.m(0))
        self.assertEqual(([s["name"] for s in pg.ready(run)], flow.missing(run)), (["api"], []))

    def test_a_stage_and_a_kind_of_work_can_both_be_declared(self):
        run = self.product("tables=20m [detail] [database]")
        s = run["plan"][-1]
        self.assertEqual((s["activity"], flow.stage_of(s), flow.waits(run, s)), ("database", "detail", []))

    def test_the_progress_line_says_the_stage_and_that_there_is_no_code_yet(self):
        self.product("api=1h [backend]")
        self.assertIn("stage 1 of 11: Frame, no product code yet", pg.headline(self.run_(), self.m(1)))
        self.close_design(but=("align",))
        self.assertIn("stage 7 of 11: Align, no product code yet", pg.headline(self.run_(), self.m(10)))

    def test_the_progress_line_says_when_code_started_before_the_gate(self):
        self.product("api=1h [backend]")
        pg.begin("api", why="demo", now=self.m(1))
        self.assertIn("1 step of code started before the gate", pg.headline(self.run_(), self.m(2)))

    def test_after_the_gate_the_line_stops_saying_there_is_no_code(self):
        self.product("walk=1h [skeleton]", "api=1h after walk [backend]")
        self.close_design()
        self.review_gate()
        line = pg.headline(self.run_(), self.m(30))
        self.assertIn("stage 9 of 11: Skeleton", line)
        self.assertNotIn("no product code yet", line)

    def test_the_guide_and_the_crew_skill_list_the_stages_devkit_enforces(self):
        root = Path(__file__).resolve().parents[1]
        want = [(str(i), s[1]) for i, s in enumerate(flow.STAGES, 1)]
        for page in ("docs/crew.md", "plugin/skills/crew/SKILL.md"):
            self.assertEqual(re.findall(r"^\| (\d+) (\w+) \|", (root / page).read_text(), re.M), want, page)

    def test_the_plan_can_be_read_by_state_and_name(self):
        self.product("api=1h [backend]")
        rc, out, err = progress_cli_out("show", "--state", "pending", "--step", "AP", "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual([(s["name"], s["state"], s["waits_for"]) for s in json.loads(out)],
                         [("api", "pending", [flow.GATE])])
        self.assertIn("○ 9. api", progress_cli_out("show", "--step", "api")[1])
        self.assertNotIn("frame", progress_cli_out("show", "--step", "api")[1].split("\n", 1)[1])

    def test_a_run_with_two_steps_of_code_and_no_size_gets_one_hint(self):
        for kinds, hinted in ((("backend", "frontend"), True), (("backend", "docs"), False)):
            _, out, err = progress_cli_out("start", "Export", "--plan", "; ".join(f"{k} work [{k}]" for k in kinds),
                                           "--replace", "--why", "test")
            self.assertEqual("this run has no size" in out, hinted, out + err)

    def test_the_command_starts_a_sized_run_and_refuses_code(self):
        rc, out, err = progress_cli_out("start", "Parcel lockers", "--size", "feature", "--risk", "money")
        self.assertEqual(rc, 0, err)
        self.assertIn("size product (feature, raised by money)", out)
        rc, out, err = progress_cli_out("add", "api=1h [backend]")
        self.assertEqual(rc, 0, err)
        rc, out, err = progress_cli_out("begin", "api")
        self.assertEqual(rc, 2)
        self.assertIn("--why", err)
        self.assertNotIn("dev progress skip", err)
        rc, out, err = progress_cli_out("begin", "api", "--why", "demo")
        self.assertEqual(rc, 0, err)


if __name__ == "__main__":
    unittest.main()
