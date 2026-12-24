# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# `!path` in a step's scope: a file it matches is never the step's, wherever devkit reads the scope (assign, the
# overlap check, the edit advice, dev crew owner, dev commit and dev test in a lane, delegate, the + and - changes),
# and two working lanes still never hold one file.
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_scope_exclusions -v
import json
import random
import sys
import time
import unittest
from pathlib import Path

for _d in ("lib", "tests"):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / _d))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)
from devkit import coord, dispatch, hooks, lanescope, testx  # noqa: E402
from devkit import progress as pg  # noqa: E402
from test_commit_lanes import KEY, SID, Lanes, git  # noqa: E402
from test_coord_scenarios import Scenario  # noqa: E402
from test_progress import launch  # noqa: E402


class SharedFileTests(unittest.TestCase):
    FILES = ["a.py", "b.md", "src/a.py", "src/b.md", "src/x/a.py", "src/x/b.md", "src/x/y/a.py", "src/z/a.py",
             "docs/a.py", "docs/x/b.md"]
    GLOBS = ["**", "src/**", "src/x/**", "src/x", "src/*", "src/*.py", "src/a.py", "**/*.md", "src/**/a.py", "docs/",
             "docs/x/b.md", "src/x/y/**", "a.py", "s*/x/**", "src/x/[ab].*"]

    def test_two_scopes_that_share_a_file_always_overlap(self):
        # every pair of random scopes, against the files both really hold: a missed overlap would let two lanes write
        # one file
        rng = random.Random(8)
        shared = 0
        for _ in range(4000):
            a, b = ([rng.choice(self.GLOBS) for _ in range(rng.randint(1, 2))] +
                    ["!" + rng.choice(self.GLOBS) for _ in range(rng.randint(0, 2))] for _ in "ab")
            both = [f for f in self.FILES if pg._in_globs(f, a) and pg._in_globs(f, b)]
            if both:
                shared += 1
                self.assertTrue(coord.scopes_overlap(a, b), (a, b, both))
        self.assertGreater(shared, 500)

    def test_an_exclusion_wins_wherever_it_stands(self):
        for scope in (["src/**", "!src/x/**"], ["!src/x/**", "src/**"], ["src/x/a.py", "!src/x"]):
            self.assertFalse(pg._in_globs("src/x/a.py", scope), scope)
        self.assertTrue(pg._in_globs("src/z/a.py", ["src/**", "!src/x/**"]))
        self.assertFalse(lanescope.scope_holds("src/X/a.py", "/repo", ["src/**", "!src/x/**"], base="/repo")
                         and pg._folds_case())


class AssignTests(Scenario):
    def setUp(self):
        super().setUp()
        pg.start("Lockers", plan=["identity=20m", "tokens=20m", "rest=20m"], now=self.m(0))
        self.give("identity", "identity/**,!identity/tokens.py", "Tank")
        launch("a_tank", "devkit:tank", "Tank: identity", at=self.m(1))

    def give(self, step, scope, to, at=2):
        pg.assign(step, to, scope=scope, why="test", now=self.m(at))

    def scope(self, step):
        return next(s for s in self.run_()["plan"] if s["name"] == step)["scope"]

    def test_the_excluded_file_goes_to_another_working_lane(self):
        self.give("tokens", "identity/tokens.py", "Neo")
        launch("a_neo", "devkit:neo", "Neo: tokens", at=self.m(3))
        self.assertEqual(self.held("tokens"), ("a_neo", "running"))
        self.sound()

    def test_a_scope_that_still_shares_a_file_is_refused(self):
        for scope in ("identity/**", "identity/**,!identity/users.py", "identity/tokens.py,identity/users.py"):
            with self.subTest(scope=scope), self.assertRaisesRegex(pg.StepError, "overlaps the files"):
                self.give("tokens", scope, "Neo")

    def test_dropping_the_exclusion_is_refused_once_the_other_lane_holds_the_file(self):
        self.give("tokens", "identity/tokens.py", "Neo")
        launch("a_neo", "devkit:neo", "Neo: tokens", at=self.m(3))
        with self.assertRaisesRegex(pg.StepError, "overlaps the files"):
            self.give("identity", "-!identity/tokens.py", "Tank", at=4)
        self.assertEqual(self.scope("identity"), ["identity/**", "!identity/tokens.py"])

    def test_a_signed_change_adds_an_exclusion(self):
        self.give("identity", "+!identity/keys/**", "Tank", at=4)
        self.assertEqual(self.scope("identity"), ["identity/**", "!identity/tokens.py", "!identity/keys/**"])

    def test_a_scope_of_exclusions_alone_is_refused(self):
        for scope in ("!identity/tokens.py", "!", "identity/**,!"):
            with self.subTest(scope=scope), self.assertRaises(pg.StepError):
                self.give("rest", scope, "Neo")
        with self.assertRaises(pg.StepError):
            self.give("identity", "-identity/**", "Tank", at=4)

    def test_a_delegated_step_keeps_its_exclusion(self):
        got = dispatch.delegate("tidy the web client", to="Trinity", scope="web/**,!web/generated/**", from_agent="a_tank",
                                now=self.m(5))
        self.assertEqual(got["step"]["scope"], ["web/**", "!web/generated/**"])
        with self.assertRaises(pg.StepError):
            dispatch.delegate("tidy the rest", to="Trinity", scope="!web/generated/**", from_agent="a_tank",
                              now=self.m(6))

    def test_an_excluded_file_says_nothing_about_the_kind_of_work(self):
        from devkit import raci
        self.assertEqual(raci.file_activities(["lib/**", "!docs/guide.md"]), raci.file_activities(["lib/**"]))
        self.assertNotEqual(raci.file_activities(["docs/guide.md"]), [])

    def test_a_file_the_scope_excludes_is_no_rework_of_the_step(self):
        self.give("identity", "identity/**,!identity/tokens.py", "Tank", at=4)
        pg.step("identity built", which="identity", check="✓ 9 tests pass", from_agent="a_tank", now=self.m(5))
        for path, state in (("identity/tokens.py", "done"), ("identity/users.py", "unverified")):
            pg.note_edit("claude", {"session_id": "s1", "agent_id": "a_tank", "tool_name": "Edit", "cwd": "/",
                                    "tool_use_id": path, "tool_input": {"file_path": path}}, now=self.m(8))
            self.end("a_tank", "identity", self.m(9))
            self.assertEqual(self.held("identity")[1], state, path)


class ReaderTests(Lanes):
    # the Security engineer's lane owns lib/** without lib/old.py, in a real repository
    def setUp(self):
        super().setUp()
        self.record(["lib/**", "!lib/old.py"])

    def record(self, scope, **step):
        f = pg.RUNS / f"claude-{SID}.json"
        run = json.loads(f.read_text())
        run["plan"][0].update(scope=scope, **step)
        f.write_text(json.dumps(run))

    def test_dev_commit_in_the_lane_leaves_the_excluded_file_staged(self):
        self.write("lib/rules.py", "RULES = 2\n")
        self.write("lib/old.py", "OLD = 2\n")
        git(self.repo, "add", "-A")
        rc, out, err = self.dev(KEY, "commit", "-m", "refactor: read the rules once", "--why", "one read per call")
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(git(self.repo, "show", "--name-only", "--format=", "HEAD").split(), ["lib/rules.py"])
        self.assertEqual(git(self.repo, "diff", "--cached", "--name-only").split(), ["lib/old.py"])

    def test_the_edit_advice_names_the_excluded_file_and_no_other(self):
        def advice(rel):
            return hooks._scope_advice("claude", {"session_id": SID, "agent_id": KEY, "tool_name": "Edit",
                                                  "cwd": str(self.repo), "tool_input": {"file_path": str(self.repo / rel)}})
        self.assertIn("lib/old.py is outside", " ".join(advice("lib/old.py")))
        self.assertEqual(advice("lib/rules.py"), [])

    def test_a_link_to_an_excluded_file_is_excluded_too(self):
        (self.repo / "lib" / "alias.py").symlink_to("old.py")
        self.assertFalse(lanescope.scope_holds("lib/alias.py", str(self.repo), ["lib/**", "!lib/old.py"]))

    def test_dev_crew_owner_calls_the_excluded_file_free(self):
        pg.SESSIONS.mkdir(parents=True, exist_ok=True)
        (pg.SESSIONS / f"claude-{SID}.json").write_text(json.dumps(
            {"agent": "claude", "session": SID, "top": str(self.repo), "cwd": str(self.repo)}))

        def holders(rel, sid=SID):
            return [h["lane"] for h in pg.scope_holders(rel, "claude", sid, cwd=str(self.repo)) if h["lane"] == KEY]
        self.assertEqual((holders("lib/rules.py"), holders("lib/old.py")), ([KEY], []))
        self.assertEqual((holders("lib/rules.py", "another"), holders("lib/old.py", "another")), ([KEY], []))

    def test_dev_test_in_the_lane_leaves_the_excluded_file_out(self):
        layers = pg.lane_scope(pg.load_run("claude", SID), KEY, str(self.repo))
        with unittest.mock.patch.object(testx, "_lane_layers", lambda top: (layers, str(self.repo))):
            self.assertEqual(testx.lane_files(str(self.repo), ["lib/rules.py", "lib/old.py"]),
                             (["lib/rules.py"], ["lib/old.py"]))

    def test_an_exclusion_given_as_a_worktree_path_counts_in_that_checkout(self):
        globs, _ = dispatch._repository_globs([f"{self.repo}/lib/**", f"!{self.repo}/lib/old.py"], "", str(self.repo))
        self.assertEqual(globs, ["lib/**", "!lib/old.py"])
        self.assertEqual(pg._scope_checkout([f"{self.repo}/lib/**", "!lib/old.py"], "", str(self.repo)),
                         str(self.repo))

    def test_an_exclusion_through_a_link_is_refused_and_names_the_real_folder(self):
        (self.repo / "lib" / "gen").mkdir()
        (self.repo / "alias").symlink_to("lib/gen")
        (self.repo / "out").symlink_to(self.root)
        for scope, real in ((["**", "!alias/**"], "!lib/gen/**"), (["**", "!out/**"], "outside")):
            with self.subTest(scope=scope):
                with self.assertRaises(pg.StepError) as e:
                    dispatch._repository_globs(scope, "", str(self.repo))
                self.assertIn(real, str(e.exception))
        self.assertEqual(dispatch._repository_globs(["**", "!lib/gen/**"], "", str(self.repo))[0],
                         ["**", "!lib/gen/**"])

    def test_two_scopes_that_reach_one_folder_through_a_link_overlap(self):
        (self.repo / "lib" / "gen").mkdir()
        (self.repo / "alias").symlink_to("lib/gen")
        top = str(self.repo)
        for a, b in ((["**", "!alias/**"], ["alias/**"]), (["lib/gen/**"], ["alias/**"]), (["lib/**"], ["alias/x.py"])):
            with self.subTest(a=a, b=b):
                self.assertTrue(pg._scopes_overlap(a, b, top))
                self.assertTrue(pg._scopes_overlap(b, a, top))
        self.assertEqual(pg._scopes_overlap(["lib/**", "!lib/gen/**"], ["alias/**"], top), [])
        self.assertEqual(pg._scopes_overlap(["lib/*.py"], ["alias/**"], top), [])

    def test_a_lane_with_two_scoped_steps_claims_what_either_holds(self):
        # one step excludes the file another step of the lane names: the lane holds it, so nobody else may
        f = pg.RUNS / f"claude-{SID}.json"
        run = json.loads(f.read_text())
        run["plan"][0]["activity"] = "review"
        run["plan"].append({"name": "old", "owner": KEY, "state": "running", "activity": "review",
                            "scope": ["lib/old.py"], "started": time.time()})
        f.write_text(json.dumps(run))
        self.assertTrue(pg.scope_holders("lib/old.py", "claude", SID, cwd=str(self.repo)))
        self.assertIsNotNone(lanescope.scope_owner_across(str(self.repo / "lib/old.py"), [run],
                                                          checkout_of=lambda r: str(self.repo)))


if __name__ == "__main__":
    unittest.main()
