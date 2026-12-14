# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# `dev plugin validate` and doctor's "Claude Code validator" row run `claude plugin validate` with --strict (and
# --json, to name what it found), so a warning the runtime tolerates (an unknown field, missing metadata) fails the
# check instead of passing silently. An older Claude Code without --strict still validates, and the row says that
# warnings were not checked. Claude Code is faked at the process boundary (core.sh); nothing else is stubbed.
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_plugin_validate
import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _sandbox  # noqa: E402,F401  (the environment of a devkit child: the suite's stand-ins first on PATH)
from devkit import cli, core, ui  # noqa: E402

PLUGIN = str(core.DEVKIT_HOME / "plugin")


class FakeClaude:
    # `claude plugin validate`: a Claude Code with --strict and --json, or an older one that refuses them as unknown
    # options; `warnings` are what the plugin's manifest gets
    WARNING = {"path": "unknownField", "message": "Unknown field 'unknownField'. Claude Code ignores it at load time.",
               "code": None}

    def __init__(self, strict=True, warnings=()):
        self.strict, self.warnings, self.calls = strict, list(warnings), []

    def __call__(self, args, cwd=None, timeout=30, env=None, input=None):
        args = [str(a) for a in args]
        if args[:3] != ["claude", "plugin", "validate"]:
            return 127, "", f"{args[0]}: not in this test"
        self.calls.append(args[3:])
        flags = [a for a in args[3:] if a.startswith("--")]
        if flags and not self.strict:
            return 1, "", f"error: unknown option '{flags[0]}'"
        if "--json" in flags:
            ok = not (self.warnings and "--strict" in flags)
            manifest = {"file": f"{args[-1]}/.claude-plugin/plugin.json", "type": "plugin", "errors": [],
                        "warnings": self.warnings, "notes": []}
            return (0 if ok else 1), json.dumps({"success": ok, "strict": "--strict" in flags, "manifest": manifest,
                                                 "contents": []}, indent=2), ""
        if self.warnings:
            return 0, "⚠ Found 1 warning:\n  ❯ unknownField: Unknown field\n\n✔ Validation passed with warnings", ""
        return 0, "✔ Validation passed", ""


class PluginValidateTests(unittest.TestCase):
    def validate(self, fake):
        out = io.StringIO()
        with mock.patch.object(core, "have", lambda name: name == "claude"), mock.patch.object(core, "sh", fake), \
                contextlib.redirect_stdout(out):
            rc = cli.main(["plugin", "validate"])
        (row,) = [ln for ln in out.getvalue().splitlines() if "Claude Code validator" in ln]
        return rc, row

    def test_a_warning_fails_the_validator_and_the_row_names_it(self):
        fake = FakeClaude(warnings=[FakeClaude.WARNING])
        rc, row = self.validate(fake)
        self.assertEqual(rc, 1)
        self.assertIn(ui.FAIL, row)
        self.assertIn("1 warning: .claude-plugin/plugin.json unknownField: Unknown field 'unknownField'", row)
        self.assertEqual(fake.calls, [["--strict", "--json", PLUGIN]])

    def test_a_clean_plugin_passes_under_strict(self):
        rc, row = self.validate(FakeClaude())
        self.assertEqual(rc, 0)
        self.assertIn(ui.OK, row)
        self.assertIn("validation passed with --strict", row)

    def test_an_older_claude_code_without_strict_still_validates_and_says_so(self):
        fake = FakeClaude(strict=False)
        rc, row = self.validate(fake)
        self.assertEqual(rc, 0)
        self.assertIn("validation passed; this Claude Code has no --strict, so warnings were not checked", row)
        self.assertEqual(fake.calls, [["--strict", "--json", PLUGIN], [PLUGIN]])


if __name__ == "__main__":
    unittest.main()
