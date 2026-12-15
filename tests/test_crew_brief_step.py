# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""`dev crew brief --step`: the brief's record command names the step, and a step nobody was given is assigned to
the briefed member, so the launch the brief starts holds it.
Run: python3 -m unittest tests.test_crew_brief_step"""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)
from devkit import cli, crew, ui  # noqa: E402
from devkit import progress as pg  # noqa: E402
from test_progress import TempState, launch  # noqa: E402

RECORD = 'dev progress step "<what finished>"{} --check "✓ <evidence>"'


def crew_cli(*argv):
    """`dev crew …` through the real parser and handler -> (exit code, stdout, stderr)."""
    a = cli.build_parser().parse_args(["crew", *argv])
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = a.fn(a) or 0
    return rc, ui.ANSI_RE.sub("", out.getvalue()), ui.ANSI_RE.sub("", err.getvalue())


class BriefStepTests(unittest.TestCase):
    def setUp(self):
        state = TempState().__enter__()
        self.addCleanup(state.__exit__, None, None, None)
        pg.start("Export", plan=["api=30m", "export=30m", "review=20m [review] after export"])

    def step_(self, name):
        return next(s for s in pg.load_run("claude", "s1")["plan"] if s["name"] == name)

    def test_the_brief_for_a_step_names_it_in_the_record_command(self):
        # a lane that also held a step joined from its member's queue closed nothing with the brief's command
        pg.assign("api", "Tank")
        with tempfile.TemporaryDirectory() as d:
            text = ui.ANSI_RE.sub("", crew.brief_text(crew.member("tank"), "Build the api.", step="api", cwd=d))
            plain = ui.ANSI_RE.sub("", crew.brief_text(crew.member("tank"), "Build the api.", cwd=d))
        self.assertIn(RECORD.format(' --step "api"'), text)
        self.assertIn(RECORD.format(""), plain)

    def test_briefing_a_step_nobody_was_given_assigns_it_so_the_launch_holds_it(self):
        # the brief only printed the assign command; launches started without it held no step
        rc, out, err = crew_cli("brief", "tank", "Write the export.", "--step", "export", "--scope", "export/**")
        self.assertEqual(rc, 0, err)
        self.assertEqual((self.step_("export").get("label"), self.step_("export").get("scope")),
                         ("Tank", ["export/**"]))
        self.assertIn("“export” is Backend engineer (Tank)'s: the launch takes it", out)
        self.assertNotIn("Link the lane", out)
        launch("a_tank", "devkit:tank", "Tank: export")
        self.assertEqual(self.step_("export").get("owner"), "a_tank")

    def test_a_brief_whose_step_cannot_be_assigned_prints_no_brief_and_says_to_assign_it_first(self):
        rc, out, err = crew_cli("brief", "tank", "Review the export.", "--step", "review")
        self.assertEqual(rc, 2, out)
        self.assertEqual(out, "")
        self.assertIn("Code reviewer (Seraph) does it", err)  # assign's own refusal, with what to do
        self.assertIn("devkit printed no brief: assign the step first (dev progress assign)", err)
        self.assertFalse(self.step_("review").get("label"))


if __name__ == "__main__":
    unittest.main()
