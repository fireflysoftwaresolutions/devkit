# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""The setup wizard's summaries and review, as a person reads them at 80 columns: a failure's reason wraps under its
value column instead of being cut; the commands to start working stand on lines of their own; the installer's path
is written with ~; "esc back" shows once per screen; the review says both agents run without prompts once. The
Claude Desktop extension's row shows a real outcome only: a skipped part (Claude off, Claude Desktop not installed)
is no warning. The `dev install` lines fed to the wizard are printed by setup.py itself."""
import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402

_hermetic.activate()

from devkit import core, desktop, setup, tui, wizard  # noqa: E402
from tests.test_wizard import FakeTerm  # noqa: E402

ORDER = ("save", "brew", "npm", "claude", "codex", "configure", "docker", "signin-claude", "signin-codex", "doctor")


def setUpModule():
    tui.set_color(False)


def tearDownModule():
    tui.set_color()


def plain(lines) -> list:
    return [tui.strip(x).rstrip() for x in lines]


class SummaryTests(unittest.TestCase):
    def test_a_long_failure_reason_wraps_under_its_value_column_and_is_never_cut(self):
        reason = ("devkit hit a bug while pinning its copy: KeyError: 'version' in the manifest of the release it "
                  "downloaded a moment ago")
        self.assertGreater(len(reason), 100)
        run = wizard._preview_run(dict({k: "done" for k in ORDER}, configure="failed"), {"configure": {"reason": reason}})
        lines = plain(wizard.summary_lines(run, 80)[0])
        at = next(i for i, x in enumerate(lines) if x.startswith("  ✗ Set up devkit"))
        block = [lines[at]] + [x for x in lines[at + 1:at + 3] if x.startswith(" " * 35)]
        self.assertIn(len(block), (2, 3), block)
        self.assertEqual(" ".join(x[35:].strip() for x in block), reason)
        self.assertEqual([x for x in lines if len(x) > 79 or x.endswith("…")], [])

    def test_the_commands_to_start_working_stand_on_their_own_lines(self):
        run = wizard._preview_run({k: "done" for k in ORDER})
        lines = plain(wizard.summary_lines(run, 80)[0])
        for cmd in ("dev new my-app", "dcd my-app", "claude", "dev dashboard"):
            self.assertIn("       " + cmd, lines)
        self.assertFalse([x for x in lines if "dev new my-app," in x])

    def test_a_paused_setup_writes_the_installers_path_with_a_tilde(self):
        run = wizard._preview_run({"save": "done", "brew": "pending"})
        installer = str(core.HOME / "Development" / "acme" / "devkit" / "install.sh")
        lines = plain(wizard.summary_lines(run, 80, paused=True, installer=installer)[0])
        self.assertIn("    ~/Development/acme/devkit/install.sh", lines)
        self.assertNotIn(str(core.HOME), "\n".join(lines))


class ReviewTests(unittest.TestCase):
    def test_esc_back_shows_once_per_screen(self):
        screens = wizard.preview(width=80, color=False)
        for name in ("W-3", "W-6", "W-7"):
            with self.subTest(screen=name):
                self.assertLessEqual(screens[name].count("esc back"), 1, screens[name])
        self.assertEqual(screens["W-3"].count("esc back"), 1)  # the agents question can go back

    def test_the_review_says_both_agents_run_without_prompts_once(self):
        text = wizard.preview(width=80, color=False)["W-7"]
        self.assertRegex(text, r"\n  2  Agents +Claude Code and Codex, both without prompts\n")


class DesktopRowTests(unittest.TestCase):
    """The summary's Claude Desktop extension row, from what the Desktop part of `dev install` printed."""

    def desktop_part(self, patches) -> list:
        """The lines setup.setup_desktop() prints, its header included, with these stand-ins."""
        out = io.StringIO()
        with contextlib.ExitStack() as stack:
            for (obj, name), value in patches.items():
                stack.enter_context(mock.patch.object(obj, name, value))
            stack.enter_context(contextlib.redirect_stdout(out))
            setup.setup_desktop()
        return [x for x in out.getvalue().splitlines() if x.strip()]

    def summary_with(self, lines) -> list:
        """The ready summary after a Set up devkit step whose `dev install` printed `lines`."""
        w = wizard._Wizard(FakeTerm(), lines=True)
        w.a, w.extra = wizard.Answers(commit_template=True), {}

        def fake_exec(argv, on_line=None, log=None, env=None, timeout=None):
            for ln in lines:
                on_line(ln)
            return wizard._Exit(0)
        cl = tui.Checklist(FakeTerm(), ["Set up devkit"], animate=False)
        with mock.patch.object(wizard, "_exec", fake_exec):
            w._configure(cl, 0)
        run = wizard._preview_run({k: "done" for k in ORDER}, {"configure": w.extra.get("configure", {})})
        return plain(wizard.summary_lines(run, 80)[0])

    def test_a_skipped_desktop_part_leaves_the_row_out_and_a_real_outcome_keeps_it(self):
        for case, patches in (("Claude off", {(setup, "agent_on"): lambda k: False}),
                              ("no Claude Desktop", {(setup, "agent_on"): lambda k: True,
                                                     (setup, "claude_app"): lambda: None})):
            with self.subTest(case=case):
                lines = self.desktop_part(patches)
                self.assertEqual(lines[0].strip(), "▸ " + setup.DESKTOP_STEP)  # dev install's own header
                self.assertFalse([x for x in lines if x.lstrip().startswith("! ")], lines)
                summary = self.summary_with(lines)
                self.assertFalse([x for x in summary if "Claude Desktop" in x], summary)
        # an extension the person installs by hand is a real outcome: its row keeps the needs-you mark
        lines = self.desktop_part({(setup, "agent_on"): lambda k: True,
                                   (setup, "claude_app"): lambda: "/Applications/Claude.app",
                                   (desktop, "status"): lambda: {"installed": False},
                                   (desktop, "pack"): lambda **kw: {"bundle": Path("/tmp/devkit-26.12.2.mcpb")},
                                   (core, "set_by_developer"): lambda *a, **k: False})
        row = [x for x in self.summary_with(lines) if "Claude Desktop extension" in x]
        self.assertEqual(len(row), 1, row)
        self.assertTrue(row[0].startswith("  ! Claude Desktop extension"), row)


if __name__ == "__main__":
    unittest.main()
