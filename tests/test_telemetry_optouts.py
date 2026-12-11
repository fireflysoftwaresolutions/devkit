# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
#
# The telemetry and sign-in opt-outs devkit sets for the skills and MCP servers agents run: the same four variables in
# Claude Code's environment (config/claude/settings.json), Codex's shell environment (config/codex/config.json) and
# the developer's shell (shell/devkit.zsh, sourced by ~/.zshrc). A variable missing from one of them lets that tool
# send usage data, check for updates or offer a sign-in there.
# Run: python3 -m unittest tests.test_telemetry_optouts -v
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ZSH = shutil.which("zsh")

OPTOUTS = {
    "DISABLE_TELEMETRY": "1",  # modern-web-guidance's usage events, and Claude Code's own telemetry
    "IMPECCABLE_NO_SIGN_IN_OFFER": "1",  # impeccable's offer to sign in to its account service
    "CHROME_DEVTOOLS_MCP_NO_UPDATE_CHECKS": "1",  # the npm version check at every server start
    "CHROME_DEVTOOLS_MCP_NO_USAGE_STATISTICS": "1",  # its usage statistics, also off by --no-usage-statistics
}


class TelemetryOptOutTests(unittest.TestCase):
    def assert_optouts(self, env: dict, where: str):
        for name, value in OPTOUTS.items():
            with self.subTest(file=where, variable=name):
                self.assertEqual(env.get(name), value, f"{where} does not set {name}={value}")

    def test_claude_codes_environment_sets_every_optout(self):
        settings = json.loads((ROOT / "config" / "claude" / "settings.json").read_text())
        self.assert_optouts(settings["env"], "config/claude/settings.json")

    def test_codexs_shell_environment_sets_every_optout(self):
        config = json.loads((ROOT / "config" / "codex" / "config.json").read_text())
        self.assert_optouts(config["upsert"]["shell_environment_policy"]["set"], "config/codex/config.json")

    @unittest.skipUnless(ZSH, "zsh is not installed")
    def test_a_shell_that_sources_devkit_zsh_exports_every_optout(self):
        # A clean zsh with a temporary HOME sources the file, then prints the environment a program it starts gets:
        # a variable set without export would not reach the tools.
        with tempfile.TemporaryDirectory() as home:
            out = subprocess.run(
                [ZSH, "-f", "-c", f'source "{ROOT / "shell" / "devkit.zsh"}" && /usr/bin/env'],
                env={"HOME": home, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8"},
                capture_output=True, text=True, timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr)
        exported = dict(line.split("=", 1) for line in out.stdout.splitlines() if "=" in line)
        self.assert_optouts(exported, "shell/devkit.zsh")


if __name__ == "__main__":
    unittest.main()
