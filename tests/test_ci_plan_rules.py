# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""What `dev ci --run` plans and what `--resume` keeps, by GitHub's own rules.

- A value written over several lines (`>-`, `|`, a plain value that goes on) reaches the step as YAML reads it.
- A job GitHub skips takes the jobs that wait for it with it, and a workflow that only runs on tags or on a closed
  pull request is no check of a change.
- `--resume` keeps a passed test suite only when its command and the repository's files show that no changed file can
  reach its tests; otherwise it runs again and the file that caused it is named.

Offline: the gitx Sandbox (real repositories). Run: python3 -m unittest tests.test_ci_plan_rules -v
"""
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)

from devkit import core, gitx  # noqa: E402
import test_gitx as G  # noqa: E402  (its Sandbox and dev() drive the commands)


def plan(text: str) -> dict:
    return {j["id"]: j for j in gitx.plan_workflow(text, "ci.yml", "/nowhere")}


def job(jid: str, *lines: str) -> str:
    return f"  {jid}:\n    runs-on: ubuntu-latest\n" + "".join(f"    {ln}\n" for ln in lines) + \
        f"    steps:\n      - run: echo {jid}\n"


ON_PR = "name: CI\non: [pull_request]\njobs:\n"


class ValuesOnSeveralLines(unittest.TestCase):
    def test_folded_literal_and_continued_values_reach_the_step_as_yaml_reads_them(self):
        text = ("name: CI\non: [pull_request]\nenv:\n  FLAGS: >-\n    --strict\n    --color=no\n"
                "  LINES: | # kept as lines\n    one\n    two\n  LONG: first\n    second\njobs:\n  parcels:\n"
                "    runs-on: ubuntu-latest\n    if: >-\n      github.event_name == 'pull_request' &&\n"
                "      !github.event.pull_request.draft\n    steps:\n      - name: >-\n          Check the\n"
                "          lockers\n        run: >-\n          echo\n          done\n")
        parcels = plan(text)["parcels"]
        step = parcels["steps"][0]
        self.assertIsNone(parcels["skip"])
        self.assertEqual(step["env"], {"FLAGS": "--strict --color=no", "LINES": "one\ntwo\n", "LONG": "first second"})
        self.assertEqual((step["name"], step["run"]), ("Check the lockers", "echo done"))


class JobsGithubSkips(unittest.TestCase):
    def run_ci(self, s, text, *args):
        s.write(".github/workflows/ci.yml", text)
        s.branch("feat/lockers")
        s.commit("ci: jobs that wait for each other")
        return G.dev("ci", "--run", *args)

    # The skipped job is a deploy, or calls a reusable workflow: what kept it from running here hid that GitHub skips
    # it too, so the job after it ran.
    def test_a_job_that_waits_for_a_job_its_own_if_skips_does_not_run(self):
        for kind in ("release", "shared"):
            first = job("release", "if: github.ref == 'refs/heads/main'") if kind == "release" else \
                "  shared:\n    if: github.event_name == 'push'\n    uses: ./.github/workflows/shared.yml\n"
            with self.subTest(kind=kind), G.Sandbox() as s:
                rc, out, err = self.run_ci(s, ON_PR + job("lint") + first + job("smoke", f"needs: {kind}"))
                self.assertEqual(rc, 0, out + err)
                self.assertEqual([x["job"] for x in gitx.evidence(s.ctx())["steps"]], ["lint"])
                self.assertIn(f"needs {kind}, which is skipped", out)

    def test_the_skip_goes_through_a_job_that_always_runs(self):
        with G.Sandbox() as s:
            text = ON_PR + job("release", "if: github.event_name == 'push'") + \
                job("report", "needs: release", "if: always()") + job("smoke", "needs: report")
            rc, out, err = self.run_ci(s, text)
            self.assertEqual(rc, 0, out + err)
            self.assertEqual([x["job"] for x in gitx.evidence(s.ctx())["steps"]], ["report"])

    def test_the_dry_run_plans_no_step_of_a_job_that_waits_for_a_skipped_one(self):
        with G.Sandbox() as s:
            text = ON_PR + job("lint") + job("release", "if: github.event_name == 'push'") + \
                job("smoke", "needs: release")
            _, out, _ = self.run_ci(s, text, "--dry-run")
            self.assertIn("$ lint", out)
            self.assertNotIn("$ smoke", out)

    # A word in the condition (release, github.ref) is no proof that the job never runs on a pull request.
    def test_a_condition_that_can_be_true_on_a_pull_request_is_never_skipped_quietly(self):
        jobs = plan(ON_PR + job("a", "if: github.ref != 'refs/heads/main'") +
                    job("b", "if: startsWith(github.head_ref, 'release/')") + job("c", "if: ${{ !cancelled() }}") +
                    job("d", "if: startsWith(github.ref, 'refs/tags/')"))
        self.assertEqual({k: (bool(j["skip"]), j["blocking"], j["never"]) for k, j in jobs.items()},
                         {"a": (False, False, False), "b": (True, True, False), "c": (False, False, False),
                          "d": (True, False, True)})


class ToolsAreNotInstalledHere(unittest.TestCase):
    def test_a_uv_or_pipx_tool_install_is_setup_and_the_check_after_it_still_runs(self):
        for install in ("uv tool install --python 3.12 ruff==0.14.0", "pipx install ruff==0.14.0"):
            with self.subTest(install=install):
                steps = plan(ON_PR + job("lint") + f"      - run: {install}\n"
                             f"      - run: {install} && ruff check .\n")["lint"]["steps"]
                self.assertIn("dependency install", steps[1]["skip"])
                self.assertEqual((steps[2]["skip"], steps[2]["run"]), (None, "ruff check ."))


class WorkflowsThatCheckNoChange(unittest.TestCase):
    def test_only_a_trigger_that_can_run_on_a_change_plans_its_steps(self):
        cases = {"\n  push:\n    tags: ['v*']": False, " {push: {tags: ['v*']}}": False,
                 "\n  pull_request:\n    types: [closed]": False, " workflow_dispatch": False,
                 "\n  push:\n    branches: [main]\n    tags: ['v*']": True, "\n  push:\n    branches: [main]": True,
                 "\n  pull_request:\n    types: [labeled, closed]": True, " push": True}
        for on, planned in cases.items():
            with self.subTest(on=on):
                got = plan(f"name: CI\non:{on}\njobs:\n" + job("lockers"))["lockers"]
                self.assertEqual((got["skip"] is None, got["blocking"]), (planned, False), got["skip"])


SUITE = {
    "pyproject.toml": "[project]\nname = 'lockers'\nversion = '1'\n\n[tool.ruff]\nexclude = ['e2e']\n",
    "lockers.py": "def free():\n    return 3\n",
    "tests/test_lockers.py": "import lockers\n\n\ndef test_free():\n    assert lockers.free() == 3\n",
    "e2e/test_door.py": "from pages import DOOR\n\n\ndef test_door():\n    assert DOOR\n",
    "e2e/pages.py": "DOOR = 1\n",
}
# The step's command stays devkit's to read; `uv` and `pytest` on PATH are stand-ins that note each run.
STUB = "#!/bin/sh\necho \"$(basename \"$0\") $*\" >> \"$RUNS_LOG\"\n"


class ResumeKeepsWhatAChangeCannotReach(unittest.TestCase):
    def resume(self, s, change, command="uv run --python 3.11 pytest tests -m 'not slow'", files=None):
        """Pass the step, commit `change`, resume -> (output, how often the step's command ran)."""
        for path, text in dict(SUITE, **(files or {})).items():
            s.write(path, text)
        s.write(".github/workflows/ci.yml", "name: CI\non: [pull_request]\njobs:\n  test:\n"
                f"    runs-on: ubuntu-latest\n    steps:\n      - name: Floor\n        run: {command}\n")
        s.branch("feat/lockers")
        s.commit("feat: lockers")
        tools, log = s.root / "tools", s.root / "runs.log"
        tools.mkdir()
        for name in ("uv", "pytest", "pnpm"):
            (tools / name).write_text(STUB)
            (tools / name).chmod(0o755)
        with mock.patch.dict(os.environ, {"PATH": f"{tools}{os.pathsep}{os.environ['PATH']}", "RUNS_LOG": str(log)}):
            rc, out, err = G.dev("ci", "--run")
            self.assertEqual(rc, 0, out + err)
            for path, text in change.items():
                s.write(path, text)
            s.commit("test: change")
            rc, out, err = G.dev("ci", "--run", "--resume")
            self.assertEqual(rc, 0, out + err)
        return out + err, len(log.read_text().splitlines())

    def test_a_suite_no_changed_file_reaches_is_kept(self):
        cases = {"a test elsewhere": {"e2e/test_door.py": SUITE["e2e/test_door.py"] + "    assert DOOR == 1\n"},
                 "a helper elsewhere": {"e2e/pages.py": "DOOR = 2\n"}}
        for name, change in cases.items():
            with self.subTest(name), G.Sandbox() as s:
                out, runs = self.resume(s, change)
                self.assertIn("kept", out)
                self.assertEqual(runs, 1)

    def test_a_package_script_is_kept_when_only_another_folder_changed(self):
        client = {"client/package.json": json.dumps({"scripts": {"test:unit": "vitest run src"}}),
                  "client/src/door.test.ts": "import { door } from './door'\n",
                  "client/src/door.ts": "export const door = 1\n"}
        with G.Sandbox() as s:
            out, runs = self.resume(s, {"e2e/pages.py": "DOOR = 2\n"}, "pnpm --dir client run test:unit", client)
            self.assertIn("kept", out)
            self.assertEqual(runs, 1)

    def test_a_suite_that_can_reach_the_change_runs_again_and_the_file_is_named(self):
        reader = {"tests/test_pages.py": "from pathlib import Path\n\nHERE = Path('e2e')\n"}
        path = {"pyproject.toml": SUITE["pyproject.toml"] + "\n[tool.pytest.ini_options]\npythonpath = ['e2e']\n"}
        cases = {"the code under test": ({"lockers.py": "def free():\n    return 1 + 2\n"}, "lockers.py", {}, None),
                 "code that names the folder": ({"e2e/pages.py": "DOOR = 2\n"}, "e2e/pages.py", reader, None),
                 "a setting that names it": ({"e2e/pages.py": "DOOR = 2\n"}, "pyproject.toml names e2e", path, None),
                 "the project file": ({"pyproject.toml": SUITE["pyproject.toml"] + "# note\n"}, "pyproject.toml", {},
                                      None),
                 "a command that proves nothing": ({"e2e/pages.py": "DOOR = 2\n"}, "e2e/pages.py", {},
                                                   "uv run pytest tests && uv run pytest tests"),
                 "a suite that collects everywhere": ({"e2e/pages.py": "DOOR = 2\n"}, "e2e/pages.py", {},
                                                      "uv run --python 3.11 pytest")}
        for name, (change, named, files, command) in cases.items():
            with self.subTest(name), G.Sandbox() as s:
                out, runs = self.resume(s, change, *([command] if command else []), files=files)
                self.assertNotIn("kept", out)
                self.assertRegex(out, rf"Floor: the whole step \(.*{named}")
                self.assertGreater(runs, 1)


class DockerSpaceBeforeTheRun(unittest.TestCase):
    """Every container test fails on a full Docker disk, minutes into the run: the run says so first."""

    def run_ci(self, s, files, free_kb):
        for path, text in files.items():
            s.write(path, text)
        s.write(".github/workflows/ci.yml", ON_PR + job("lockers"))
        s.branch("feat/lockers")
        s.commit("feat: lockers")
        tools = s.root / "tools"
        tools.mkdir()
        (tools / "colima").write_text("#!/bin/sh\ncase \"$1\" in\n"
                                      "  list) echo '{\"name\": \"default\", \"status\": \"Running\"}' ;;\n"
                                      "  ssh) echo Filesystem; "
                                      f"echo '/dev/vdb1 81985944 1 {free_kb} 99% /var/lib/docker' ;;\nesac\n")
        (tools / "colima").chmod(0o755)
        path = {"PATH": f"{tools}{os.pathsep}{os.environ['PATH']}"}
        with mock.patch.dict(os.environ, path), mock.patch.dict(core.GIT_ENV, path):
            rc, out, err = G.dev("ci", "--run")
        self.assertEqual(rc, 0, out + err)
        return out + err

    def test_a_repository_that_uses_testcontainers_is_told_that_the_disk_is_full(self):
        uses, full, room = {"pyproject.toml": "dependencies = ['testcontainers==4.9']\n"}, 16 * 1024, 40 * 1024 * 1024
        for files, free_kb, told in ((uses, full, True), (uses, room, False), ({}, full, False)):
            with self.subTest(files=files, free_kb=free_kb), G.Sandbox() as s:
                self.assertEqual("No space left on device" in self.run_ci(s, files, free_kb), told)


if __name__ == "__main__":
    unittest.main()
