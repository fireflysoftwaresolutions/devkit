# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""What the tools devkit installs would send by default, turned off: the opt-out variables on every surface devkit
configures (Claude Code's env, the environment of the commands Codex runs, the shell integration), the opt-outs of
the MCP servers devkit registers, the `dev doctor` row for the opt-outs that live outside the environment (gh's
telemetry setting, Homebrew's analytics), and the removal of old Codex sessions, which only the developer turns on.
Every test runs in temporary folders, with stand-ins for gh and brew: none reads or changes this Mac's settings."""
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)
from devkit import core, ext, gc, policy, setup  # noqa: E402

# Usage data and crash reports of the CLIs a developer or an agent runs: the cross-vendor convention, the GitHub CLI
# (command events with a stored device id), Homebrew, the Azure CLI, and the Google Cloud CLI.
VENDOR = {"DO_NOT_TRACK": "1", "GH_TELEMETRY": "0", "HOMEBREW_NO_ANALYTICS": "1",
          "AZURE_CORE_COLLECT_TELEMETRY": "false", "CLOUDSDK_CORE_DISABLE_USAGE_REPORTING": "true"}
# The security scanners: no usage data, no version checks.
SCANNERS = {"TRIVY_DISABLE_TELEMETRY": "true", "TRIVY_SKIP_VERSION_CHECK": "true", "SEMGREP_SEND_METRICS": "off",
            "SYFT_CHECK_FOR_APP_UPDATE": "false", "GRYPE_CHECK_FOR_APP_UPDATE": "false"}
# Claude Code's own telemetry and error reports stay the developer's choice: DISABLE_TELEMETRY would turn off more of
# Claude Code than its usage data.
CLAUDE_CODES_OWN = ("DISABLE_TELEMETRY", "DISABLE_ERROR_REPORTING")
ZSH = shutil.which("zsh")


def shell_environment(names) -> dict:
    """The value of each variable in `names` once shell/devkit.zsh is sourced, in a temporary home ('' when unset)."""
    with tempfile.TemporaryDirectory() as home:
        script = f"source {json.dumps(str(ROOT / 'shell' / 'devkit.zsh'))}\n" + \
            'for n in "$@"; do print -r -- "$n=${(P)n-}"; done'
        out = subprocess.run([ZSH, "-f", "-c", script, "zsh", *names], capture_output=True, text=True, timeout=120,
                             env={"HOME": home, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8"})
    if out.returncode:
        raise AssertionError(out.stderr)
    return dict(line.split("=", 1) for line in out.stdout.splitlines())


class EnvironmentOptOutTests(unittest.TestCase):
    def test_claude_code_sessions_get_every_vendor_and_scanner_opt_out_but_keep_their_own_telemetry(self):
        env = setup.load_conf("claude/settings.json")["env"]
        self.assertEqual({k: env.get(k) for k in {**VENDOR, **SCANNERS}}, {**VENDOR, **SCANNERS})
        self.assertEqual([k for k in CLAUDE_CODES_OWN if k in env], [])

    def test_the_commands_codex_runs_get_every_vendor_and_scanner_opt_out(self):
        env = setup.load_conf("codex/config.json")["upsert"]["shell_environment_policy"]["set"]
        self.assertEqual({k: env.get(k) for k in {**VENDOR, **SCANNERS}}, {**VENDOR, **SCANNERS})

    @unittest.skipUnless(ZSH, "zsh is not installed")
    def test_the_shell_integration_exports_every_vendor_and_scanner_opt_out_but_not_claude_codes_own(self):
        got = shell_environment([*VENDOR, *SCANNERS, *CLAUDE_CODES_OWN])
        self.assertEqual({k: got[k] for k in {**VENDOR, **SCANNERS}}, {**VENDOR, **SCANNERS})
        self.assertEqual({k: got[k] for k in CLAUDE_CODES_OWN}, {k: "" for k in CLAUDE_CODES_OWN})


CHROME_ENV = {"CHROME_DEVTOOLS_MCP_NO_USAGE_STATISTICS": "1", "CHROME_DEVTOOLS_MCP_NO_UPDATE_CHECKS": "1"}


class McpOptOutTests(unittest.TestCase):
    def test_both_agents_start_chrome_devtools_and_angular_cli_with_their_opt_outs(self):
        for agent in ("claude", "codex"):
            with self.subTest(agent=agent):
                mcp = ext.team()[agent]["mcp"]
                self.assertEqual(mcp["chrome-devtools"].get("env"), CHROME_ENV)
                self.assertIn("--no-usage-statistics", mcp["chrome-devtools"]["args"])
                self.assertIn("--no-performance-crux", mcp["chrome-devtools"]["args"])
                # Codex starts an MCP server with its own environment, not the shell policy's: the server needs it
                self.assertEqual(mcp["angular-cli"].get("env"), {"NG_CLI_ANALYTICS": "false"})

    def test_dev_install_registers_a_claude_mcp_server_with_its_environment(self):
        calls = []

        def sh(argv, timeout=None, **kw):
            calls.append(list(argv))
            return (1, "", "") if list(argv[:3]) == ["claude", "mcp", "get"] else (0, "", "")
        spec = {"command": "npx", "args": ["-y", "demo-mcp@1.0.0"], "env": {"A_OPT_OUT": "1", "B_OPT_OUT": "off"}}
        with mock.patch.object(setup, "sh", sh), mock.patch.object(setup, "write_claude_settings"), \
                mock.patch.object(setup, "remove_unselected_mcp"), mock.patch.object(setup, "_extensions"), \
                mock.patch.object(setup, "plugin_copy_stale", lambda *a, **k: False), \
                mock.patch.object(setup, "load_conf", lambda name: {"marketplaces": {}, "plugins": [], "mcp": {},
                                                                    "permissions": {"defaultMode": "auto"},
                                                                    "hooks": {}}), \
                mock.patch.object(policy, "lock_status", lambda: "off"), \
                mock.patch.object(core, "have", lambda t: True), \
                mock.patch.object(ext, "effective_plugin_ids", lambda a: []), \
                mock.patch.object(ext, "effective_mcp", lambda a: {"demo": spec}), \
                mock.patch("sys.stdout", io.StringIO()):
            setup.setup_claude()
        self.assertIn(["claude", "mcp", "add", "-s", "user", "demo", "-e", "A_OPT_OUT=1", "-e", "B_OPT_OUT=off",
                       "--", "npx", "-y", "demo-mcp@1.0.0"], calls)

    def test_dev_ext_adds_an_mcp_server_with_its_environment_for_either_agent(self):
        spec = {"command": "npx", "args": ["-y", "demo-mcp@1.0.0"], "env": {"A_OPT_OUT": "1"}}
        meta = {"license": "MIT", "why": "a test server"}
        self.assertEqual(ext.entry_argv("add", ext._mcp("claude", "demo", spec, meta, "user")),
                         ["claude", "mcp", "add", "-s", "user", "demo", "-e", "A_OPT_OUT=1", "--", "npx", "-y",
                          "demo-mcp@1.0.0"])
        self.assertEqual(ext.entry_argv("add", ext._mcp("codex", "demo", spec, meta, "user")),
                         ["codex", "mcp", "add", "demo", "--env", "A_OPT_OUT=1", "--", "npx", "-y", "demo-mcp@1.0.0"])

    def test_a_server_devkit_wrote_before_it_had_these_opt_outs_still_reads_as_devkits(self):
        for agent in ("claude", "codex"):
            with self.subTest(agent=agent):
                now = dict(ext.team()[agent]["mcp"]["chrome-devtools"])
                self.assertEqual(now.get("env"), CHROME_ENV)
                before = {k: v for k, v in now.items() if k != "env"}
                inventory = ext.mcp_inventory(agent)
                for installed, owned in ((now, True), (before, True), ({**before, "env": {}}, True),
                                         ({**now, "env": {**CHROME_ENV, "MY_PROFILE": "work"}}, False),
                                         ({**now, "env": {"CHROME_DEVTOOLS_MCP_NO_USAGE_STATISTICS": "0"}}, False)):
                    with self.subTest(env=installed.get("env")):
                        self.assertEqual(setup._devkit_mcp(inventory, {"chrome-devtools": installed}),
                                         ["chrome-devtools"] if owned else [])


STUB_GH = """#!/bin/sh
[ "$*" = "config get telemetry" ] || exit 1
[ "$(cat "$STUB_DIR/gh-mode")" = hang ] && exec sleep 5
cat "$STUB_DIR/gh-telemetry"
"""
# Homebrew reads HOMEBREW_NO_ANALYTICS before its saved setting, as `brew analytics state` does
STUB_BREW = """#!/bin/sh
[ "$*" = "analytics state" ] || exit 1
if [ -n "$HOMEBREW_NO_ANALYTICS" ] || [ "$(cat "$STUB_DIR/brew-analytics")" = off ]; then
  echo "InfluxDB analytics are disabled."
else
  echo "InfluxDB analytics are enabled."
fi
echo "Google Analytics were destroyed."
"""


class TelemetryDoctorRowTests(unittest.TestCase):
    """The `dev doctor` row for the opt-outs a tool saves in its own settings, which no environment variable of an
    agent or the shell reaches: a GUI app or another terminal runs gh or brew without them."""

    def setUp(self):
        # in the run's temporary home: the suite's tripwire lets this process start a gh or brew only from below the
        # system's temporary folders, and a runner may point TMPDIR elsewhere (tests/_sandbox.py)
        folder = tempfile.TemporaryDirectory(dir=str(core.HOME))
        self.addCleanup(folder.cleanup)
        self.stubs = Path(folder.name)

    def tools(self, gh=None, brew=None, gh_mode="answer"):
        for name, body, value in (("gh", STUB_GH, gh), ("brew", STUB_BREW, brew)):
            if value is not None:
                (self.stubs / name).write_text(body)
                (self.stubs / name).chmod(0o755)
                (self.stubs / f"{name}-{'telemetry' if name == 'gh' else 'analytics'}").write_text(value + "\n")
        (self.stubs / "gh-mode").write_text(gh_mode)
        # the agents' environment now carries the opt-outs: the row must read the saved setting past them
        env = dict(os.environ, PATH=f"{self.stubs}:/usr/bin:/bin", STUB_DIR=str(self.stubs), **VENDOR)
        with mock.patch.dict(os.environ, env, clear=True):
            return setup.telemetry_check()

    def test_warns_with_both_fixes_when_gh_telemetry_and_homebrew_analytics_are_on(self):
        group, name, ok, detail, fix = self.tools(gh="enabled", brew="on")
        self.assertEqual(ok, setup.DOCTOR_WARN)
        self.assertEqual(fix, "gh config set telemetry disabled; brew analytics off")
        self.assertIn("gh telemetry enabled", detail)
        self.assertIn("Homebrew analytics on", detail)

    def test_passes_when_both_are_off_in_their_own_settings(self):
        group, name, ok, detail, fix = self.tools(gh="disabled", brew="off")
        self.assertIs(ok, True)
        self.assertEqual(detail, "gh telemetry disabled · Homebrew analytics off")

    def test_names_only_the_fix_of_what_is_on(self):
        self.assertEqual(self.tools(gh="disabled", brew="on")[2:], (
            setup.DOCTOR_WARN, "gh telemetry disabled · Homebrew analytics on", "brew analytics off"))
        self.assertEqual(self.tools(gh="enabled", brew="off")[4], "gh config set telemetry disabled")

    def test_gh_logging_telemetry_to_its_own_output_sends_nothing(self):
        self.assertIs(self.tools(gh="log", brew="off")[2], True)

    def test_a_tool_that_is_not_installed_is_not_checked(self):
        group, name, ok, detail, fix = self.tools()
        self.assertIs(ok, True)
        self.assertEqual(detail, "gh not installed · Homebrew not installed")

    def test_a_tool_that_does_not_answer_in_time_is_a_warning_that_says_so(self):
        with mock.patch.object(setup, "TELEMETRY_TIMEOUT", 1):
            group, name, ok, detail, fix = self.tools(gh="enabled", brew="off", gh_mode="hang")
        self.assertEqual(ok, setup.DOCTOR_WARN)
        self.assertIn("gh config get telemetry did not answer", detail)
        self.assertEqual(fix, "gh config set telemetry disabled")


DAY = 86400


class CodexSessionRetentionTests(unittest.TestCase):
    """`codex.session_days`: off unless the developer sets it; then the cleanup removes the Codex sessions nobody
    touched for that many days, and nothing else in ~/.codex."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.codex = Path(folder.name) / ".codex"
        self.now = time.time()
        self.files = {}
        for key, rel, age in (("old", "sessions/2026/10/01/rollout-2026-10-01T10-00-00-a.jsonl", 40),
                              ("old-zst", "sessions/2026/10/02/rollout-2026-10-02T10-00-00-b.jsonl.zst", 31),
                              ("archived", "archived_sessions/rollout-2026-09-01T10-00-00-c.jsonl", 90),
                              ("recent", "sessions/2026/12/10/rollout-2026-12-10T10-00-00-d.jsonl", 4),
                              ("history", "history.jsonl", 90),
                              ("other", "sessions/2026/10/01/notes.txt", 90)):
            p = self.codex / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("{}\n")
            os.utime(p, (self.now - age * DAY, self.now - age * DAY))
            self.files[key] = p
        for patch in (mock.patch.object(core, "CODEX_HOME", self.codex),
                      mock.patch.dict(core.CFG["gc"], {"docker": False})):
            patch.start()
            self.addCleanup(patch.stop)

    def days(self, value):
        codex = {k: v for k, v in core.CFG["codex"].items() if k != "session_days"}
        if value is not None:
            codex["session_days"] = value
        return mock.patch.dict(core.CFG, {"codex": codex})

    def test_off_by_default_no_session_is_listed(self):
        with self.days(None):
            self.assertEqual(gc.codex_sessions(self.now), [])
        with self.days(0):
            self.assertEqual(gc.codex_sessions(self.now), [])

    def test_with_session_days_set_the_cleanup_removes_only_sessions_untouched_that_long(self):
        with self.days(30):
            actions = gc.codex_sessions(self.now)
            self.assertEqual(sorted(a["path"] for a in actions),
                             sorted(str(self.files[k]) for k in ("old", "old-zst", "archived")))
            self.assertTrue(all(a["auto"] and "codex.session_days" in a["reason"] for a in actions))
            results = gc.apply({"actions": actions}, remote=False)
        self.assertTrue(all(ok for ok, _ in results), results)
        self.assertEqual(sorted(k for k, p in self.files.items() if p.exists()), ["history", "other", "recent"])

    def test_a_session_resumed_after_the_plan_was_made_is_kept(self):
        with self.days(30):
            actions = gc.codex_sessions(self.now)
            os.utime(self.files["old"], None)  # Codex appended to it: someone resumed the chat
            kept = [msg for ok, msg in gc.apply({"actions": actions}, remote=False) if not ok]
        self.assertTrue(self.files["old"].exists())
        self.assertFalse(self.files["archived"].exists())
        self.assertEqual(len(kept), 1, kept)
        self.assertIn("rollout-2026-10-01T10-00-00-a.jsonl", kept[0])

    def test_dev_config_set_takes_whole_days_and_refuses_anything_else(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
            from devkit import audit
            stack.enter_context(mock.patch.object(audit, "AUDIT", Path(tmp) / "audit"))
            path = Path(tmp) / "config.json"
            path.write_text("{}\n")
            self.assertEqual(core.config_set("codex.session_days", "30", path=path)[1], 30)
            self.assertEqual(json.loads(path.read_text()), {"codex": {"session_days": 30}})
            for value in ("-1", "1.5", "true", '"30"'):
                with self.subTest(value=value), self.assertRaises(core.ConfigError):
                    core.config_set("codex.session_days", value, path=path)


class SkillLicenseTests(unittest.TestCase):
    def test_every_third_party_skill_names_its_license_or_records_that_upstream_states_none(self):
        sources = json.loads((ROOT / "config" / "skills.json").read_text())["sources"]
        named = {s["repo"]: ext._base_license(s.get("license")) for s in sources}
        vague = {repo: lic for repo, lic in named.items()
                 if lic != "none stated upstream" and not re.fullmatch(r"[A-Za-z0-9.+-]+", lic)}
        self.assertEqual(vague, {})


if __name__ == "__main__":
    unittest.main(verbosity=2)
