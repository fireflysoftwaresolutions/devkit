# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# A proof that ran inside a pipe, a redirect, a compound command or a time limit wrapper: the `dev` command records its
# own exit code and result under the call that ran it, and the crew gates take that record, never the shell's. With no
# record the call proves nothing, as before.
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_proof_records -v
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

for _d in ("lib", "tests"):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / _d))
import _hermetic  # noqa: E402

_hermetic.activate()
from devkit import core, gates, proofrun  # noqa: E402
from devkit import progress as pg  # noqa: E402
from test_crew_gates import KID, GateCase  # noqa: E402
from test_identity_token import TokenCase  # noqa: E402
from test_progress import TempState  # noqa: E402

PASSES = "import unittest\n\n\nclass T(unittest.TestCase):\n    def test_size(self):\n        self.assertEqual(1 + 1, 2)\n"


class CommandRecordTests(TokenCase):
    # real `dev test` runs of a small repository, each under the call of the Release engineer's lane
    def setUp(self):
        super().setUp()
        self.plan_with_link()
        self.repo = Path(self.root) / "lockers"
        (self.repo / "tests").mkdir(parents=True)
        (self.repo / "tests" / "__init__.py").write_text("")
        (self.repo / "tests" / "test_size.py").write_text(PASSES)
        for args in (("init", "-q", "-b", "main"), ("add", "-A"),
                     ("-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-q", "-m", "chore: start")):
            subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True)
        here = os.getcwd()
        self.addCleanup(os.chdir, here)
        os.chdir(self.repo)

    def ran(self, command, *args, aid="a_link", token=True):
        data, tok, _ = self.hook(command, aid=aid)
        rc, out = self.dev(*args, token=tok if token else "")
        return data["tool_use_id"], rc, out

    def test_a_run_inside_a_pipe_records_its_own_exit_code_and_result(self):
        tid, rc, out = self.ran("dev test run tests/test_size.py | tail -2", "test", "run", "tests/test_size.py")
        self.assertEqual(rc, 0, out)
        (rec,) = proofrun.results("s1", "a_link")[tid]
        self.assertEqual((rec["rc"], rec["argv"], Path(rec["cwd"]).name), (0, ["test", "run", "tests/test_size.py"],
                                                                           "lockers"))
        self.assertIn("1 test(s) passed", rec["output"])

    def test_a_failing_run_records_its_failure(self):
        (self.repo / "tests" / "test_size.py").write_text(PASSES.replace("2)", "3)"))
        tid, rc, _ = self.ran("dev test run tests/test_size.py || true", "test", "run", "tests/test_size.py")
        self.assertEqual((rc, proofrun.results("s1", "a_link")[tid][0]["rc"]), (1, 1))

    def test_a_run_records_only_for_the_caller_its_token_names(self):
        self.ran("dev test run tests/test_size.py | tail -2", "test", "run", "tests/test_size.py", aid=None)
        self.ran("dev test run tests/test_size.py | tail -2", "test", "run", "tests/test_size.py", token=False)
        self.assertEqual(proofrun.results("s1", "a_link"), {})
        self.assertEqual(len(proofrun.results("s1", "main")), 1)

    def test_a_command_that_is_no_proof_records_nothing(self):
        self.ran("dev crew inbox | tail -2", "crew", "inbox")
        self.assertEqual(proofrun.results("s1", "a_link"), {})


class GateReadsRecordTests(GateCase):
    ALARM = "perl -e 'alarm shift; exec @ARGV' 600 dev test"

    def setUp(self):
        super().setUp()
        self.state = TempState().__enter__()
        self.addCleanup(self.state.__exit__, None, None, None)
        (pg.CALLS / "s1").mkdir(parents=True, exist_ok=True)
        self.write("calc.py", "def add(a, b):\n    return a + b\n")
        self.tx.skill("superpowers:test-driven-development").skill("testing").skill("communicating")

    def call(self, command, rc=0, output="✓ 12 test(s) passed", argv=("test",), caller="a_kid", cwd=None, result="ok",
             record=True):
        self.tx.bash(command, result)
        if record:
            proofrun._append("s1", {
                "tid": f"toolu_{self.tx.n:04d}", "caller": caller, "argv": list(argv), "cwd": str(cwd or self.repo),
                "exe": str(core.DEVKIT_HOME / "bin" / "dev"), "rc": rc, "ts": 1.0, "ended": 2.0,
                "output": proofrun.summary(output)})
        return self

    def judged(self):
        self.tx.bash('dev progress step "built it" --check "✓ 12 tests pass"')
        found = gates.crew_gates(KID, self.tx.save(), str(self.repo), session="s1", lane="a_kid", successful=True)
        return [f for f in found if f["rule"] == "proofs"]

    def test_a_recorded_pass_counts_in_every_wrapper(self):
        for command in ("dev test 2>&1 | tail -40", "dev test > /tmp/out.txt 2>&1", "dev test | tee out.txt", self.ALARM,
                        "dev test; echo done", "bash -c 'dev test | tail -3'"):
            with self.subTest(command=command):
                self.assertEqual(self.call(command).judged(), [])

    def test_the_same_calls_prove_nothing_without_a_record(self):
        for command in ("dev test 2>&1 | tail -40", "dev test > /tmp/out.txt 2>&1", self.ALARM, "dev test; echo done"):
            with self.subTest(command=command):
                self.assertEqual([f["item"] for f in self.call(command, record=False).judged()], ["dev test"])

    def test_the_recorded_result_decides_not_the_shells(self):
        for name, kw in {"failed": {"rc": 1, "output": "✗ 1 of 12 test(s) failed"},
                         "nothing ran": {"output": "✓ nothing to run for the changes"},
                         "partial": {"output": "✓ 3 test(s) passed\n⚠ partial: this branch reaches 80 test file(s)\n"},
                         "partial in JSON": {"output": json.dumps({"partial": {"ran": ["a"]}, "steps": [
                             {"runs": [{"passed": 3, "failed": 0}]}]}), "argv": ("test", "--json")},
                         "output too long": {"output": None}}.items():
            with self.subTest(name):
                self.assertEqual([f["item"] for f in self.call("dev test | tail -3", **kw).judged()], ["dev test"])

    def test_a_record_counts_only_for_its_own_call_caller_and_repository(self):
        other = Path(self.tmp.name) / "other"
        other.mkdir()
        for name, kw in {"another caller": {"caller": "a_tank"}, "another folder": {"cwd": other}}.items():
            with self.subTest(name):
                self.assertEqual([f["item"] for f in self.call("dev test | tail -3", **kw).judged()], ["dev test"])
        self.call("bash tools/all.sh")  # a script that runs dev test: the call's own text does not name it
        self.assertEqual([f["item"] for f in self.judged()], ["dev test"])

    def test_a_later_failure_is_not_hidden_by_an_earlier_recorded_pass(self):
        self.call("dev test | tail -3").call("dev test | tail -3", rc=1, output="✗ 1 of 12 test(s) failed")
        self.assertEqual([f["item"] for f in self.judged()], ["dev test"])

    def test_a_piped_step_record_in_the_same_call_as_a_proof_keeps_its_own_rule(self):
        self.call("dev test | tail -3")
        self.tx.bash('dev progress step "tidied" --check "✓ done" | tail -3')
        found = gates.crew_gates(KID, self.tx.save(), str(self.repo), session="s1", lane="a_kid", successful=True)
        self.assertEqual([f["item"] for f in found if f["rule"] == "proofs"], ["dev progress step"])


class SummaryTests(unittest.TestCase):
    def test_a_telling_line_far_above_the_end_is_kept_and_a_secret_is_not(self):
        token = "ghp_" + "a1B2" * 9
        text = "⚠ partial: this branch reaches 80 test file(s)\n" + "line\n" * 500 + f"token {token}\n✓ 3 test(s) passed"
        kept = proofrun.summary(text)
        self.assertIn("partial: ", kept)
        self.assertIn("3 test(s) passed", kept)
        self.assertNotIn(token, kept)
        self.assertLess(len(kept), 2000)


if __name__ == "__main__":
    unittest.main()
