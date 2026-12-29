# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""What `dev install` says it did, honestly: a zero or a mixed result never gets a check mark, failures that share a
reason are one line with a count, and the last words give the outcome first, then each part that needs the person
with its fix. In a terminal the parts are rows; for the wizard and a log they stay `  - <part>: <what>` lines, never
`✗` lines, which the wizard counts under the part they follow. Nothing here installs anything: the parts' results
are set as dev install records them."""
import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402,F401

from devkit import core, hooks, setup, ui  # noqa: E402

V = core.VERSION
CLAUDE = "Claude Code (CLI + Desktop): settings, hooks, plugins, MCP"
DOCS = "Documentation checks (markdownlint, lychee, Vale)"  # setup.DOCS_STEP, an optional part (setup.OPTIONAL_PARTS)


def said(fn, *args, **kw) -> list:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), mock.patch.object(hooks, "sessions_to_restart", lambda: []):
        fn(*args, **kw)
    return [ui.ANSI_RE.sub("", ln).rstrip() for ln in out.getvalue().splitlines()]


class LastWordsTests(unittest.TestCase):
    def words(self, failed=(), required="", whole=True, tty=True) -> list:
        with mock.patch.object(setup, "FAILED", list(failed)), \
                mock.patch.object(setup, "PART_OF", {CLAUDE: "claude", DOCS: "docs"}):
            return said(setup._last_words, required, whole, tty=tty)

    def test_a_clean_install_gives_its_outcome_and_what_to_do_next(self):
        lines = [x for x in self.words() if x]
        self.assertEqual(lines, [f"  ✓ devkit {V} is installed.",
                                 "    Open a new Terminal window, so the dev command is loaded.",
                                 "    dev doctor checks the whole setup at any time."])

    def test_a_named_part_that_installed_gives_its_outcome_too(self):
        lines = [x for x in self.words(whole=False) if x]
        self.assertEqual(lines, ["  ✓ The parts you named are installed.",
                                 "    dev doctor checks the whole setup at any time."])

    def test_parts_that_need_the_person_come_after_the_outcome_each_with_its_fix(self):
        self.assertIn(DOCS, setup.OPTIONAL_PARTS)
        lines = self.words([(CLAUDE, "frontend-design: claude did not answer"),
                            (CLAUDE, "impeccable: claude did not answer"),
                            (DOCS, "not installed: lychee, vale. dev docs check skips them")])
        text = [x for x in lines if x]
        self.assertEqual(text[0], f"  ! devkit {V} is installed, but 2 parts need you.")
        self.assertRegex(text[1], r"^  ✗ Claude Code +frontend-design and impeccable: claude did not answer$")
        self.assertEqual(text[2], "      Fix: dev install --only claude")
        self.assertRegex(text[3], r"^  ! Documentation checks +not installed: lychee, vale\.")  # an optional part
        self.assertEqual(text[4], "      Fix: dev install --only docs")
        self.assertEqual(text[-1], "  Each command is safe to repeat. dev doctor checks every part again.")
        self.assertNotIn("✓", "\n".join(lines))

    def test_failures_that_share_a_reason_are_one_line_with_a_count(self):
        failed = [(CLAUDE, f"plugin-{i}: claude did not answer") for i in range(11)]
        rows = [x for x in self.words(failed) if x.startswith("  ✗")]
        self.assertEqual(len(rows), 1, rows)
        self.assertRegex(rows[0], r"plugin-0, plugin-1 and 9 more: claude did not answer$")

    def test_for_the_wizard_and_a_log_the_parts_stay_dash_lines_never_cross_lines(self):
        lines = self.words([(CLAUDE, "a: x"), (CLAUDE, "b: x")], tty=False)
        self.assertIn(f"! devkit {V} is installed, but 1 part needs you:", lines)
        self.assertIn(f"  - {CLAUDE}: a and b: x", lines)
        self.assertEqual([x for x in lines if x.lstrip().startswith("✗ ")], [])

    def test_a_required_part_that_failed_says_devkit_did_not_finish_first(self):
        text = [x for x in self.words([(CLAUDE, "settings.json: not valid JSON")],
                                      required="claude: settings.json: not valid JSON") if x]
        self.assertEqual(text[0], f"  ✗ devkit {V} did not finish installing.")
        self.assertEqual(text[1], "    Reason: claude: settings.json: not valid JSON")
        self.assertNotIn("is installed", "\n".join(text))

    def test_no_line_says_to_run_dev_doctor_to_verify(self):
        for tty in (True, False):
            self.assertNotIn("to verify", "\n".join(self.words(tty=tty)))


class CountTests(unittest.TestCase):
    def test_zero_skills_linked_is_never_a_check_mark(self):
        lines = said(setup._skills_said, 0, "", failed_here=False)
        self.assertEqual(lines[0][:4], "  ! ")
        self.assertIn("No skills linked", lines[0])

    def test_skills_linked_while_others_failed_is_a_warning_not_a_check_mark(self):
        self.assertTrue(said(setup._skills_said, 12, "", failed_here=True)[0].startswith("  ! 12 skills linked"))
        self.assertTrue(said(setup._skills_said, 12, "", failed_here=False)[0].startswith("  ✓ 12 skills linked"))

    def test_one_repository_is_singular(self):
        with mock.patch.object(setup, "_commit_template_rows", lambda repos, reset=False: (["/tmp/acme-api"], [], [])), \
                mock.patch.object(setup, "record_commit_template", lambda *a, **k: None), \
                mock.patch.object(core, "git", lambda *a, **k: (0, "", "")):
            lines = said(setup.setup_commit_template, remove=True, repos=["/tmp/acme-api"])
        self.assertIn("taken out of 1 repository: acme-api.", lines[0])


if __name__ == "__main__":
    unittest.main()
