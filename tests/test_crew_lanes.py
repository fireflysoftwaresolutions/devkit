# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""Crew lanes and the steps they hold, through the progress API on Claude Code's path: which evidence a lane's stop
closes a step on, where a step goes when the lane it names has ended, what the tech lead may begin, how a launch's
name binds steps, and the files a lane holds in each checkout.
Run: python3 -m unittest tests.test_crew_lanes"""
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)
from devkit import coord  # noqa: E402
from devkit import progress as pg  # noqa: E402
from test_progress import TempState, launch, member_call, progress_cli_out, repo_with_worktrees  # noqa: E402

REPORT = ("**[Firefly> DevKit · {who}]** api · `main` · {task}\n- **Done:** {done}\n"
          "- **Check:** {check}\n- **Next:** the tech lead decides")


class Lanes(unittest.TestCase):
    def setUp(self):
        self.state = TempState().__enter__()
        self.addCleanup(self.state.__exit__, None, None, None)
        self.t0 = time.time() - 3600

    def m(self, minutes):
        return self.t0 + minutes * 60

    def run_(self):
        return pg.load_run("claude", "s1")

    def step_(self, name):
        return next(s for s in self.run_()["plan"] if s["name"] == name)

    def held(self, name):
        st = self.step_(name)
        return st.get("owner"), st.get("state")

    def end(self, aid, task, done, at, member="tank", who="Backend engineer (Tank)", check="✓ 12 tests pass"):
        report = REPORT.format(who=who, task=task, done=done, check=check)
        pg.on_subagent("claude", {"session_id": "s1", "agent_id": aid, "agent_type": f"devkit:{member}",
                                  "last_assistant_message": report}, False, now=at)

    def resume(self, aid, at, member="tank"):
        pg.on_subagent("claude", {"session_id": "s1", "agent_id": aid, "agent_type": f"devkit:{member}"}, True,
                       now=at)

    def told(self, to):
        return [m.get("text") or "" for m in self.run_().get("messages") or [] if m.get("to") == to
                and m.get("from") == "devkit"]

    def sound(self):
        self.assertEqual(coord.check(self.run_(), time.time(), review=pg.is_review_step), [])

    def tank_closes_api(self, text="api done", at=10):
        pg.start("Export", plan=["api=30m", "export=30m"], now=self.m(0))
        pg.assign("api", "Tank", scope="api/**", why="test", now=self.m(0))
        launch("a_tank", "devkit:tank", "Tank: api", at=self.m(1))
        pg.step(text, which="api", check="✓ 12 tests pass", from_agent="a_tank", now=self.m(at))


class StaleEvidenceTests(Lanes):
    # A lane's stop closes the steps its evidence is about. Evidence the lane gave before it took a step is about the
    # work it did then, so it never closes a step that joined the lane later or came back to it after a reopen.

    def test_a_step_that_joined_the_lane_stays_open_when_the_lane_stops_on_its_earlier_steps_evidence(self):
        # export joined Tank's lane when api closed; the record that closed api and the report name export only as
        # what comes next, and the lane's stop closed export as done
        pg.start("Export", plan=["api=30m", "export=30m"], now=self.m(0))
        pg.assign("api", "Tank", scope="api/**", why="test", now=self.m(0))
        launch("a_tank", "devkit:tank", "Tank: api", at=self.m(1))
        pg.assign("export", "Tank", scope="export/**", why="test", now=self.m(2))
        pg.step("api done; export is next", which="api", check="✓ 12 tests pass", from_agent="a_tank",
                now=self.m(10))
        self.assertEqual(self.held("export"), ("a_tank", "running"))
        self.end("a_tank", "api", "built the api; export is next", self.m(11))
        self.assertEqual(self.held("export"), ("main", "pending"))
        self.assertIn("since it took it", self.run_()["history"][-1]["why"])
        launch("a_tank2", "devkit:tank", "Tank: carry on", at=self.m(12))
        self.assertEqual(self.held("export"), ("a_tank2", "running"))
        self.sound()

    def test_a_joined_step_the_lane_worked_on_since_it_joined_closes_with_its_report(self):
        pg.start("Export", plan=["api=30m", "export=30m"], now=self.m(0))
        pg.assign("api", "Tank", scope="api/**", why="test", now=self.m(0))
        launch("a_tank", "devkit:tank", "Tank: api", at=self.m(1))
        pg.assign("export", "Tank", scope="export/**", why="test", now=self.m(2))
        pg.step("api done", which="api", check="✓ 12 tests pass", from_agent="a_tank", now=self.m(10))
        pg.note("export columns written", which="export", from_agent="a_tank", now=self.m(15))
        self.end("a_tank", "export", "wrote the export", self.m(20))
        self.assertEqual(self.held("export"), ("a_tank", "done"))

    def test_a_step_reopened_into_its_lane_stays_open_when_the_lane_stops_without_working_on_it(self):
        # api went back to Tank's live lane; the lane stopped with nothing done on it since, and its stop closed api
        # as done on the launch's name and the record from before the reopen, so the next launch had no step
        self.tank_closes_api()
        pg.reopen("api", why="the tests miss the error path", now=self.m(11))
        self.assertEqual(self.held("api"), ("a_tank", "running"))
        self.end("a_tank", "wrap up", "answered the tech lead", self.m(12))
        self.assertEqual(self.held("api"), ("main", "pending"))
        launch("a_tank2", "devkit:tank", "Tank: error path", at=self.m(13))
        self.assertEqual(self.held("api"), ("a_tank2", "running"))
        self.sound()

    def test_a_step_reopened_into_its_lane_closes_with_the_report_once_the_lane_worked_on_it(self):
        self.tank_closes_api()
        pg.reopen("api", why="the tests miss the error path", now=self.m(11))
        pg.note("error path covered", which="api", from_agent="a_tank", now=self.m(15))
        self.end("a_tank", "api", "covered the error path", self.m(20))
        self.assertEqual(self.held("api"), ("a_tank", "done"))

    def test_a_resumed_member_holds_its_reopened_steps_files_after_the_tech_lead_began_and_reassigned_it(self):
        # the sequence after which dev commit kept refusing the member: "your crew lane runs no step"
        self.tank_closes_api()
        pg.reopen("api", why="the tests miss the error path", now=self.m(11))
        pg.begin("api", now=self.m(12))
        pg.assign("api", "Tank", scope="api/**", why="test", now=self.m(13))
        self.end("a_tank", "wrap up", "answered the tech lead", self.m(14))
        self.resume("a_tank", self.m(15))  # the tech lead sends it the fix
        layers = pg.lane_scope(self.run_(), "a_tank")  # what dev commit reads for the lane
        self.assertEqual(layers, [["api/**"]])
        self.assertTrue(pg.in_scope("api/x.py", layers))
        self.sound()


class EndedLaneTests(Lanes):
    def test_a_step_assigned_to_an_ended_lanes_description_goes_to_the_members_next_launch(self):
        # the step kept the ended lane's description as its label and stayed bound to that lane, so no later launch of
        # the member took it
        self.tank_closes_api()
        self.end("a_tank", "api", "built the api", self.m(11))
        pg.assign("export", "Tank: api", scope="export/**", why="test", now=self.m(12))
        self.assertTrue(any("ended" in t and "export" in t for t in self.told("main")), self.told("main"))
        launch("a_tank2", "devkit:tank", "Tank: carry on", at=self.m(13))
        self.assertEqual(self.held("export"), ("a_tank2", "running"))
        self.sound()

    def test_a_step_bound_to_a_lane_that_ended_goes_to_the_members_next_launch(self):
        # export was given to the lane "Tank: api" while it worked; the lane ended before it took it, and a new launch
        # of Tank that does not name export took nothing, so export waited for a resume nobody sent
        pg.start("Export", plan=["api=30m", "export=30m"], now=self.m(0))
        pg.assign("api", "Tank", scope="api/**", why="test", now=self.m(0))
        launch("a_tank", "devkit:tank", "Tank: api", at=self.m(1))
        pg.assign("export", "Tank: api", scope="export/**", why="test", now=self.m(2))
        self.end("a_tank", "api", "built the api", self.m(10))
        self.assertEqual(pg._queued_lanes(self.step_("export")), ["a_tank"])  # a resume of that lane still takes it
        launch("a_tank2", "devkit:tank", "Tank: carry on", at=self.m(11))
        self.assertEqual(self.held("export"), ("a_tank2", "running"))
        self.sound()


class BeginTests(Lanes):
    def test_begin_refuses_a_step_that_waits_for_a_pending_decision_and_names_decide_and_withdraw(self):
        # begin ran the step while its decision stayed pending: the developer was still asked
        pg.start("Export", plan=["api=30m"], now=self.m(0), mode="guided")
        pg.assign("api", "Tank", scope="api/**", why="test", now=self.m(0))
        launch("a_tank", "devkit:tank", "Tank: api", at=self.m(1))
        d = pg.crew_decision("CSV or JSON?", options="A: csv | B: json", recommend="A", from_agent="a_tank",
                             now=self.m(5))
        self.assertEqual(self.held("api"), ("a_tank", "blocked"))
        rc, out, err = progress_cli_out("begin", "api")
        self.assertEqual(rc, 2, out)
        self.assertIn(f"dev crew decide {d['id']}", err)
        self.assertIn(f"dev crew withdraw {d['id']} --why", err)
        self.assertEqual((self.held("api"), [x["state"] for x in self.run_()["decisions"]]),
                         (("a_tank", "blocked"), ["pending"]))


class LaunchNameTests(Lanes):
    def test_a_launch_named_for_a_closed_step_takes_a_step_sharing_its_word_only_as_joined(self):
        # "Tank: build the api" took api-orders as its own once api closed, by the one word they share
        pg.start("Export", plan=["api=30m", "api-orders=30m"], now=self.m(0))
        pg.assign("api", "Tank", scope="api/**", why="test", now=self.m(0))
        pg.assign("api-orders", "Tank", scope="orders/**", why="test", now=self.m(0))
        launch("a_tank", "devkit:tank", "Tank: build the api", at=self.m(1))
        self.assertEqual(self.held("api"), ("a_tank", "running"))
        pg.step("api done", which="api", check="✓ 12 tests pass", from_agent="a_tank", now=self.m(10))
        orders = self.step_("api-orders")
        self.assertEqual((orders.get("owner"), orders.get("joined")), ("a_tank", "a_tank"))
        self.assertTrue(any("“api-orders” is your step now" in t for t in self.told("a_tank")), self.told("a_tank"))


class FollowUpTests(Lanes):
    def test_a_step_given_to_its_member_after_a_follow_up_launch_goes_to_that_free_lane(self):
        # the follow-up of a done step took no step given to its member afterwards, which waited for another launch
        self.tank_closes_api()
        self.end("a_tank", "api", "built the api", self.m(11))
        launch("a_tank2", "devkit:tank", "Tank: api follow-up", at=self.m(12))
        self.assertEqual(self.run_()["agents"]["a_tank2"].get("follow_up"), "api")
        pg.assign("export", "Tank", scope="export/**", why="test", now=self.m(13))
        self.assertEqual(self.held("export"), ("a_tank2", "running"))
        self.sound()


class ImplicitStepTests(Lanes):
    def test_a_reviewers_record_without_step_is_about_the_one_review_its_lane_runs(self):
        # the record said "your lane runs none" while the lane ran its review, and named no step
        pg.start("Export", plan=["api=30m", "review=20m [review] after api"], now=self.m(0))
        pg.assign("api", "Tank", why="test", now=self.m(0))
        pg.assign("review", "Seraph", why="test", now=self.m(0))
        launch("a_tank", "devkit:tank", "Tank: api", at=self.m(1))
        pg.step("api done", which="api", check="✓ 12 tests pass", from_agent="a_tank", now=self.m(5))
        launch("a_ser", "devkit:seraph", "Seraph: review", at=self.m(6))
        with member_call("a_ser"):
            rc, out, err = progress_cli_out("step", "read the diff", "--check", "✓ read the diff")
        self.assertEqual(rc, 0, err)
        self.assertIn("is a review, so it stays running", out)
        self.assertNotIn("runs none", out)
        self.assertEqual(self.run_()["agents"]["a_ser"]["updates"][-1].get("step"), "review")


class CheckoutTests(Lanes):
    # Scopes are kept repository-relative with the checkout they count in (progress._scope_checkout). A lane that
    # holds steps of two checkouts (reviews share a lane) counted every glob in the first step's checkout.
    def setUp(self):
        super().setUp()
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.main, self.wta, self.wtb = repo_with_worktrees(d.name, Path(d.name) / "wtA", Path(d.name) / "wtB")
        pg.start("Release", plan=["ui=30m", "api=30m", "review-ui=20m [review] after ui",
                                  "review-api=20m [review] after api"], now=self.m(0))
        for name in ("ui", "api"):
            pg.step(f"{name} done", which=name, check="✓ 12 tests pass", now=self.m(2))
        pg.assign("review-ui", "Seraph", scope=f"{self.wta}/ui/**", cwd=str(self.wta), why="test", now=self.m(3))
        pg.assign("review-api", "Seraph", scope=f"{self.wtb}/lib/**", cwd=str(self.wtb), why="test", now=self.m(3))
        launch("a_ser", "devkit:seraph", "Seraph: review-ui and review-api", at=self.m(4))
        self.assertEqual((self.held("review-ui"), self.held("review-api")), (("a_ser", "running"),) * 2)

    def holders(self, path):
        return [h["lane"] for h in pg.scope_holders(str(path), "claude", "s1", cwd=str(self.main), now=self.m(5))]

    def test_each_held_steps_files_are_the_lanes_only_in_that_steps_checkout(self):
        self.assertEqual([self.holders(p) for p in (self.wta / "ui" / "x.ts", self.wtb / "lib" / "x.py",
                                                    self.wta / "lib" / "x.py", self.wtb / "ui" / "x.ts")],
                         [["a_ser"], ["a_ser"], [], []])

    def test_the_lanes_scope_in_a_checkout_holds_only_the_globs_of_its_steps_there(self):
        run = self.run_()
        self.assertEqual((pg.lane_scope(run, "a_ser", str(self.wta)), pg.lane_scope(run, "a_ser", str(self.wtb))),
                         ([["ui/**"]], [["lib/**"]]))
        self.assertEqual((pg.lane_home(run, "a_ser", str(self.wta)), pg.lane_home(run, "a_ser", str(self.wtb))),
                         (str(Path(self.wta).resolve()), str(Path(self.wtb).resolve())))


if __name__ == "__main__":
    unittest.main()
