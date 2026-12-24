# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
#
# The `dev ci --run` proof of a crew member: owed where the repository has a pipeline, on any CI service, and not in one
# that has none, where there is nothing to run.
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_flow_defects_ci_proof
import sys
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE / "lib"))
sys.path.insert(0, str(TREE / "tests"))

import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)

from devkit import gates  # noqa: E402
from test_crew_gates import LINK, GateCase  # noqa: E402

WORKFLOW = "on: push\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - run: make test\n"


class PipelineProofTests(GateCase):
    def setUp(self):
        super().setUp()
        self.tx.skill("communicating").bash('dev progress step "notes updated" --check "read them again"')

    def proofs(self):
        return [item for rule, item in self.rules(gates.crew_gates(LINK, self.tx.save(), str(self.repo)))
                if rule == "proofs"]

    def test_a_repository_without_a_pipeline_owes_no_local_ci_run(self):
        self.assertEqual(self.proofs(), [])

    def test_a_repository_with_a_pipeline_owes_it_on_any_ci_service(self):
        for name in (".github/workflows/ci.yml", ".gitlab-ci.yml", "azure-pipelines.yml", "Jenkinsfile",
                     ".circleci/config.yml"):
            f = self.repo / name
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(WORKFLOW)
            with self.subTest(name=name):
                self.assertEqual(self.proofs(), ["dev ci --run"])
            f.unlink()

    def test_a_member_whose_checkout_cannot_be_read_still_owes_it(self):
        self.assertTrue(gates._proof_owed({"proof": "dev ci --run"}, [], []))


if __name__ == "__main__":
    unittest.main()
