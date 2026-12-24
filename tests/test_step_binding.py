# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# Which lane a step lands in when its member works in several lanes, when a launch names no single step, and when the
# tech lead is about to launch a member for it: a step goes to the lane that something names it for, and evidence
# about one step never closes another. Claude Code's path, through the progress API and its hooks.
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_step_binding -v
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
sys.path.insert(0, str(ROOT / "tests"))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)
from devkit import crew, dispatch  # noqa: E402
from devkit import progress as pg  # noqa: E402
from test_coord_scenarios import Scenario  # noqa: E402
from test_progress import launch  # noqa: E402


class BindingCase(Scenario):
    def plan(self, *names):
        pg.start("Parcel lockers", plan=[f"{n}=20m" for n in names], now=self.m(0))

    def give(self, step, to="Tank", at=0):
        pg.assign(step, to, why="test", now=self.m(at))

    def told(self, to="main"):
        return " ".join(m["text"] for m in self.run_().get("messages") or [] if m["to"] == to)

    def done(self, step, aid, at, check="✓ 12 tests pass", text=""):
        return pg.step(text or f"{step} built", which=step, check=check, from_agent=aid, now=self.m(at))


class TwoLaneTests(BindingCase):
    # The Backend engineer works in two lanes, on doors and on codes
    def setUp(self):
        super().setUp()
        self.plan("doors", "codes", "refunds")
        for i, step in enumerate(("doors", "codes")):
            self.give(step, at=i)
            launch(f"a_{step}", "devkit:tank", f"Tank: {step}", at=self.m(i + 1))

    def test_a_step_given_to_the_member_joins_neither_lane_by_itself(self):
        self.give("refunds", at=5)
        self.done("doors", "a_doors", 10)
        self.assertEqual(self.held("refunds"), ("main", "pending"))
        self.assertIn('dev progress assign "refunds" --to "Tank: codes"', self.told())
        self.sound()

    def test_a_new_launch_that_names_it_takes_it(self):
        self.give("refunds", at=5)
        self.done("doors", "a_doors", 10)
        launch("a_refunds", "devkit:tank", "Tank: refunds", at=self.m(11))
        self.assertEqual(self.held("refunds"), ("a_refunds", "running"))
        self.assertEqual(self.done("refunds", "a_refunds", 20)["lane_outcome"]["state"], "done")

    def test_the_free_lane_that_did_it_closes_it_by_name(self):
        self.give("refunds", at=5)
        self.done("doors", "a_doors", 10)
        self.done("refunds", "a_doors", 20)
        self.assertEqual(self.held("refunds"), ("a_doors", "done"))
        self.sound()

    def test_the_last_lane_left_takes_it(self):
        self.give("refunds", at=5)
        self.end("a_doors", "doors", self.m(10))
        self.done("codes", "a_codes", 12)
        self.assertEqual(self.held("refunds"), ("a_codes", "running"))


class LaunchForStepTests(BindingCase):
    def test_a_brief_keeps_its_step_for_the_launch_it_starts(self):
        # the Backend engineer's lane is free while the tech lead writes the brief of another launch of them
        self.plan("doors", "refunds")
        self.give("doors")
        launch("a_doors", "devkit:tank", "Tank: doors", at=self.m(1))
        self.done("doors", "a_doors", 5)
        self.assertEqual(crew._assign_for_brief(crew.member("tank"), "refunds", activity="backend"), "")
        pg.on_tool_done("claude", {"session_id": "s1", "agent_id": "a_doors"})
        self.assertEqual(self.held("refunds"), ("main", "pending"))
        self.assertIn("refunds", [s["name"] for s in dispatch.ready(self.run_())["launch"]])
        launch("a_refunds", "devkit:tank", "Tank: refunds")
        self.assertEqual(self.held("refunds"), ("a_refunds", "running"))

    def test_a_launch_takes_the_step_it_names_from_a_lane_it_only_joined(self):
        self.plan("doors", "refunds")
        self.give("doors")
        launch("a_doors", "devkit:tank", "Tank: doors", at=self.m(1))
        self.give("refunds", at=2)
        self.done("doors", "a_doors", 5)
        self.assertEqual(self.held("refunds"), ("a_doors", "running"))
        launch("a_refunds", "devkit:tank", "Tank: refunds", at=self.m(6))
        self.assertEqual(self.held("refunds"), ("a_refunds", "running"))
        self.assertIn("“refunds” went to the launch", self.told("a_doors"))
        self.sound()

    def test_a_launch_leaves_a_step_the_other_lane_recorded_work_on(self):
        self.plan("doors", "refunds")
        self.give("doors")
        launch("a_doors", "devkit:tank", "Tank: doors", at=self.m(1))
        self.give("refunds", at=2)
        self.done("doors", "a_doors", 5)
        pg.note("the refund table is in", from_agent="a_doors", which="refunds", now=self.m(6))
        launch("a_refunds", "devkit:tank", "Tank: refunds", at=self.m(7))
        self.assertEqual(self.held("refunds"), ("a_doors", "running"))

    def test_a_launch_that_names_two_steps_equally_takes_neither_until_told(self):
        self.plan("locker doors", "locker codes")
        self.give("locker doors")
        self.give("locker codes", at=1)
        launch("a_tank", "devkit:tank", "Tank: locker work", at=self.m(2))
        self.assertEqual((self.held("locker doors")[1], self.held("locker codes")[1]), ("pending", "pending"))
        self.assertIn("names “locker doors” and “locker codes” equally", self.told())
        self.give("locker codes", "Tank: locker work", at=3)
        self.assertEqual(self.held("locker codes"), ("a_tank", "running"))
        self.sound()

    def test_a_launch_that_names_none_of_several_steps_takes_none(self):
        self.plan("doors", "codes")
        self.give("doors")
        self.give("codes", at=1)
        launch("a_tank", "devkit:tank", "Tank: tidy the fixtures", at=self.m(2))
        self.assertEqual((self.held("doors")[1], self.held("codes")[1]), ("pending", "pending"))
        self.give("codes", at=3)  # said by the member's name: their one lane is the one meant
        self.assertEqual(self.held("codes"), ("a_tank", "running"))

    def test_a_step_reaches_the_working_lane_of_two_with_one_description(self):
        # a member launched again with the words of a lane that ended
        self.plan("doors", "refunds")
        self.give("doors")
        launch("a_old", "devkit:tank", "Tank: doors", at=self.m(1))
        self.end("a_old", "doors", self.m(5), check="⚠ half done")
        launch("a_new", "devkit:tank", "Tank: doors", at=self.m(6))
        launch("a_side", "devkit:tank", "Tank: other", at=self.m(6))
        self.give("refunds", "Tank: doors", at=7)
        self.done("doors", "a_new", 9)
        self.assertEqual(self.held("refunds"), ("a_new", "running"))


class SecondLaneTests(BindingCase):
    # one member in two lanes, each launched for its own step while the other works
    def test_each_lane_closes_its_own_step_by_name(self):
        self.plan("doors", "codes")
        self.give("doors")
        launch("a_doors", "devkit:tank", "Tank: doors", at=self.m(1))
        self.give("codes", at=2)
        launch("a_codes", "devkit:tank", "Tank: codes", at=self.m(3))
        self.assertTrue(self.done("codes", "a_codes", 9)["lane_outcome"]["closed"])
        self.assertTrue(self.done("doors", "a_doors", 10)["lane_outcome"]["closed"])
        with self.assertRaisesRegex(pg.StepError, "no step “refunds”"):
            self.done("refunds", "a_codes", 11)

    def test_the_second_lane_closes_the_step_the_first_had_joined(self):
        # the first lane closed its step and the next one joined it before the second launch started
        self.plan("doors", "codes")
        self.give("doors")
        launch("a_doors", "devkit:tank", "Tank: doors", at=self.m(1))
        self.give("codes", at=2)
        self.done("doors", "a_doors", 3)
        launch("a_codes", "devkit:tank", "Tank: codes", at=self.m(4))
        self.assertTrue(self.done("codes", "a_codes", 9)["lane_outcome"]["closed"])
        self.assertEqual(self.held("codes"), ("a_codes", "done"))


class DuplicateLaunchTests(BindingCase):
    def advice(self, description):
        from devkit import hooks
        return " ".join(hooks._launch_naming("claude", {"session_id": "s1", "tool_name": "Agent", "tool_input": {
            "subagent_type": "devkit:tank", "description": description}})[1])

    def test_a_launch_for_a_step_a_working_lane_runs_is_named_before_it_starts(self):
        self.plan("doors", "codes")
        self.give("doors")
        launch("a_doors", "devkit:tank", "Tank: doors")
        self.assertIn("“doors” already runs", self.advice("Tank: doors again"))
        self.give("codes", at=2)
        self.assertNotIn("already runs", self.advice("Tank: codes"))
        self.end("a_doors", "doors", None, check="⚠ half done")
        self.assertNotIn("already runs", self.advice("Tank: doors"))


class StaleReviewTests(BindingCase):
    def test_the_tech_lead_hears_of_a_review_that_a_later_one_made_needless(self):
        from test_progress import gates_passed
        pg.start("Lockers", plan=["doors=20m", "first look=9m after doors", "full review=9m after doors",
                                  "threats=9m after doors"], now=self.m(0))
        self.give("doors")
        launch("a_doors", "devkit:tank", "Tank: doors", at=self.m(1))
        self.done("doors", "a_doors", 5)
        for step, who in (("first look", "Seraph"), ("full review", "Seraph"), ("threats", "Keymaker")):
            pg.assign(step, who, why="test", activity="review", now=self.m(6))
        run = self.run_()  # the first look waits for a lane of its own
        next(s for s in run["plan"] if s["name"] == "first look")["yielded"] = ["a_ser"]
        pg._save(run)
        launch("a_ser", "devkit:seraph", "Seraph: full review", at=self.m(7))
        gates_passed("a_ser", at=self.m(9))
        self.end("a_ser", "full review", self.m(10), member="seraph")
        self.assertEqual(self.held("full review")[1], "done")
        self.assertIn('dev progress skip "first look"', self.told())
        self.assertNotIn('dev progress skip "threats"', self.told())
        self.assertEqual(self.held("first look")[1], "pending")


class EvidenceTests(BindingCase):
    def setUp(self):
        super().setUp()
        self.plan("doors", "refunds")
        self.give("doors")
        launch("a_tank", "devkit:tank", "Tank: doors", at=self.m(1))
        self.give("refunds", at=2)
        self.done("doors", "a_tank", 5)  # refunds joins the lane now

    def test_a_last_word_on_the_finished_step_closes_no_step_that_joined_since(self):
        run = pg.step("doors measured again", check="✓ p95 40 ms", from_agent="a_tank", now=self.m(6))
        self.assertEqual(self.held("refunds"), ("a_tank", "running"))
        self.assertIn('--step "refunds"', run["lane_outcome"]["why"])
        self.end("a_tank", "doors", self.m(7))
        self.assertEqual(self.held("refunds"), ("main", "pending"))

    def test_a_record_that_spells_the_joined_step_closes_it(self):
        pg.step("refunds built", check="✓ 8 tests pass", from_agent="a_tank", now=self.m(9))
        self.assertEqual(self.held("refunds"), ("a_tank", "done"))


class BeginTests(BindingCase):
    def setUp(self):
        super().setUp()
        self.plan("doors", "refunds")
        self.give("refunds")

    def test_beginning_a_members_step_starts_it_in_their_lane(self):
        launch("a_tank", "devkit:tank", "Tank: fix-up of old work", at=self.m(1))
        pg.begin("refunds", now=self.m(3))
        self.assertEqual(self.held("refunds"), ("a_tank", "running"))
        self.done("refunds", "a_tank", 9)
        self.assertEqual(self.held("refunds"), ("a_tank", "done"))

    def test_a_step_the_tech_lead_began_goes_to_the_launch_that_names_it(self):
        pg.begin("refunds", now=self.m(1))
        self.assertEqual(self.held("refunds"), ("main", "running"))
        launch("a_tank", "devkit:tank", "Tank: refunds", at=self.m(2))
        self.assertEqual(self.held("refunds"), ("a_tank", "running"))
        self.sound()

    def test_beginning_a_step_no_lane_of_its_member_takes_changes_nothing(self):
        self.give("doors", at=1)
        launch("a_tank", "devkit:tank", "Tank: doors", at=self.m(1))
        with self.assertRaisesRegex(pg.StepError, "Backend engineer"):
            pg.begin("refunds", now=self.m(3))
        self.assertEqual(self.held("refunds"), ("main", "pending"))


class NoEmptyWaitTests(BindingCase):
    def test_a_refusal_never_names_an_empty_dependency(self):
        # the lane waits for a crew slot, so it takes nothing, and nothing else stands before the step
        self.plan("doors")
        self.give("doors")
        launch("a_tank", "devkit:tank", "Tank: doors", at=self.m(1))
        run = self.run_()
        run["plan"][0].update(owner="main", state="pending", intent={"member": "Tank", "lane": None, "ts": 1})
        run["agents"]["a_tank"]["waits_slot"] = {"ts": 1, "why": "full"}
        pg._save(run)
        with self.assertRaises(pg.StepError) as e:
            self.done("doors", "a_tank", 5)
        self.assertNotIn("waits for ,", str(e.exception))
        self.assertIn("takes no step now", str(e.exception))


if __name__ == "__main__":
    unittest.main()
