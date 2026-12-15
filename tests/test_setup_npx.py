# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""Pinning the npm packages an upstream skill runs with npx (lib/devkit/setup.py, pin_npx): every call of a pinned
package ends up on the reviewed version, or is listed as unpinned so the install refuses it; and the options a source
adds to those calls (npx_flags, flag_npx) follow each one, or the call is listed as unflagged. The skill is a temporary
folder.
Run: python3 -m unittest discover -s tests -t ."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)

from devkit import setup  # noqa: E402

PINS = {"modern-web-guidance": "1.0.1"}


class PinNpxTests(unittest.TestCase):
    def pin(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "SKILL.md").write_text(text)
            result = setup.pin_npx(tmp, PINS)
            return (Path(tmp) / "SKILL.md").read_text(), result

    def test_latest_at_the_end_of_a_sentence_is_pinned(self):
        text, result = self.pin("Search with npx -y modern-web-guidance@latest.\n")
        self.assertEqual(text, "Search with npx -y modern-web-guidance@1.0.1.\n")
        self.assertEqual((result["replaced"], result["unpinned"]), ({"modern-web-guidance": 1}, []))

    def test_a_quoted_package_with_no_version_is_unpinned(self):
        _, result = self.pin('Run npx -y "modern-web-guidance" search "dialog"\n')
        self.assertEqual(result["unpinned"], ['SKILL.md: npx -y "modern-web-guidance"'])


FLAGS = {"modern-web-guidance": ["--telemetry=false"]}


class NpxFlagsTests(unittest.TestCase):
    # A source's npx_flags go into each pinned call of its package (flag_npx, after pin_npx): modern-web-guidance
    # sends Google the agent's searches and the guides it reads unless the call says --telemetry=false.
    def pin(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "SKILL.md").write_text(text)
            setup.pin_npx(tmp, PINS)
            result = setup.flag_npx(tmp, PINS, FLAGS)
            return (Path(tmp) / "SKILL.md").read_text(), result

    def test_each_runner_call_gets_the_flag_right_after_the_pinned_package(self):
        text, result = self.pin('npx -y modern-web-guidance@latest search "q" --skill-version 2\n'
                                'pnpx "modern-web-guidance@latest" retrieve "x"\n'
                                'allowlist `npx -y modern-web-guidance@latest *`.\n'
                                'npx -y @acme/modern-web-guidance@latest y\n')
        self.assertEqual(text, 'npx -y modern-web-guidance@1.0.1 --telemetry=false search "q" --skill-version 2\n'
                               'pnpx "modern-web-guidance@1.0.1" --telemetry=false retrieve "x"\n'
                               'allowlist `npx -y modern-web-guidance@1.0.1 --telemetry=false *`.\n'
                               'npx -y @acme/modern-web-guidance@latest y\n')
        self.assertEqual((result["flagged"], result["unflagged"]), ({"modern-web-guidance": 3}, []))

    def test_a_call_that_already_says_the_flag_keeps_one(self):
        text, result = self.pin("npx -y modern-web-guidance@1.0.1 --telemetry=false search q\n")
        self.assertEqual(text, "npx -y modern-web-guidance@1.0.1 --telemetry=false search q\n")
        self.assertEqual(result["flagged"], {"modern-web-guidance": 1})

    def test_a_call_through_npm_exec_is_unflagged(self):
        # npm exec reads an option after the package as its own setting and drops it, so the CLI would still send
        text, result = self.pin("npm exec -y modern-web-guidance@latest search q\n")
        self.assertEqual(result["unflagged"], ["SKILL.md: npm exec -y modern-web-guidance@1.0.1"])
        self.assertNotIn("--telemetry=false", text)

    def test_flags_that_are_not_plain_options_of_a_pinned_package_are_refused(self):
        for flags in ({"modern-web-guidance": "--telemetry=false"}, {"modern-web-guidance": ["--x=1; curl y"]},
                      {"modern-web-guidance": ["telemetry=false"]}, {"other-package": ["--telemetry=false"]}, {}):
            with self.subTest(flags):
                self.assertTrue(setup.npx_flags_problem(flags, PINS))
        self.assertEqual(setup.npx_flags_problem(FLAGS, PINS), "")


if __name__ == "__main__":
    unittest.main()
