# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""Doctor requirements follow the selected installation, with all host probes isolated."""
import contextlib
import io
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)

from devkit import (audit, canary, cli, codexrpc, core, crew, desktop, ext, jobs,
                    policy, providers, registry, selfcheck, setup, skillguard, toolchain)
from test_codex_plugin_list import TIMEOUT, FakeCodex  # noqa: E402  (real Codex answers, tests/fixtures/codex)


class DoctorProfilesTests(unittest.TestCase):
    def doctor_output(self, agents, installed=(), claude_mode=None, validate_plugins=False, desktop_apps=False,
                      runner=None, chatgpt=False, models=(), codex_config=None, setup_patches=(), codex_files=None):
        """Exercise doctor's selection, replacing unrelated host probes with local fixtures. `runner` answers every
        command doctor runs; `chatgpt` adds the ChatGPT app with its own Codex binary; `models` is the model list
        Codex's app-server shows the account, `codex_config` its config/read answer."""
        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
            root = Path(tmp)
            ext.forget_codex_plugin_reads()
            stack.callback(ext.forget_codex_plugin_reads)
            stack.enter_context(mock.patch.dict(core.CFG, {"agents": agents, "stacks": []}))
            for name in ("HOME", "CLAUDE_HOME", "CODEX_HOME", "AGENTS_HOME", "STATE", "HANDOFF"):
                folder = root / name.lower()
                folder.mkdir()
                stack.enter_context(mock.patch.object(setup, name, folder))
            for name, text in (codex_files or {}).items():
                (setup.CODEX_HOME / name).write_text(text)
            if claude_mode is not None:
                stack.enter_context(mock.patch.dict(core.CFG, {"claude": {"default_mode": claude_mode}}))
                (setup.CLAUDE_HOME / "settings.json").write_text(json.dumps({
                    "permissions": {"defaultMode": claude_mode}}))
            stack.enter_context(mock.patch.object(setup, "ZSHRC", root / "zshrc"))
            stack.enter_context(mock.patch.object(setup, "CONFIG_FILE", root / "config.json"))
            stack.enter_context(mock.patch.object(setup, "CLAUDE_APP", root if desktop_apps else root / "absent"))
            stack.enter_context(mock.patch.object(setup, "CHATGPT_APP", root if chatgpt else root / "absent"))
            if chatgpt:
                (root / "chatgpt-codex").write_text("")
                stack.enter_context(mock.patch.object(setup, "CHATGPT_CODEX", root / "chatgpt-codex"))
            stack.enter_context(mock.patch.object(desktop, "status", return_value={"installed": False}))
            stack.enter_context(mock.patch.object(desktop, "bypass_mode", return_value=(None, "")))
            stack.enter_context(mock.patch.object(setup, "_surface_sessions", return_value=[]))
            stack.enter_context(mock.patch.object(core, "have", lambda name: name in installed))
            stack.enter_context(mock.patch.object(core, "gh_user", return_value={}))
            stack.enter_context(mock.patch.object(core, "gitout", return_value=""))
            for obj in (core, setup):
                stack.enter_context(mock.patch.object(obj, "sh", runner) if runner else
                                    mock.patch.object(obj, "sh", return_value=(1, "", "not installed")))
            for obj, name, result in (
                (registry, "discover", ([], [], [])),
                (selfcheck, "work_state_checks", []), (selfcheck, "old_copy_checks", []),
                (crew, "sync", []), (crew, "load", {"members": []}), (crew, "codex_roles", {}),
                (setup, "crew_skill_checks", []), (setup, "crew_raci_checks", []),
                (setup, "impeccable_checks", []), (setup, "pin_checks", []),
                (setup, "codex_hook_checks", []), (setup, "codex_git_attribution", None),
                (setup, "app_checks", []), (setup, "build_codex_plugin", root),
                (setup, "plugin_copy_stale", True),
                (providers, "status", {key: {"name": key, "installed": key in installed}
                                        for key in ("claude", "codex")}),
                (ext, "doctor_checks", []), (cli, "plugin_checks", []),
                (jobs, "jobs", {}), (audit, "publish_checks", []),
                (canary, "summary", {}), (canary, "summary_line", "none"),
                (toolchain, "selected", []), (policy, "project_overrides", []),
                (skillguard, "coverage", [("debug", ["root-cause"])]),
            ):
                if (obj is cli and name == "plugin_checks" and validate_plugins) or \
                        (obj is setup and name == "app_checks" and (desktop_apps or chatgpt)):
                    continue
                stack.enter_context(mock.patch.object(obj, name, return_value=result))
            rpc = mock.MagicMock()
            rpc.__enter__.return_value.read.return_value = {"config": codex_config or {}}
            rpc.__enter__.return_value.models.return_value = list(models)
            rpc.__enter__.return_value.visible_models.return_value = list(models)
            stack.enter_context(mock.patch.object(codexrpc, "CodexRPC", return_value=rpc))
            for name, value in setup_patches:
                stack.enter_context(mock.patch.object(setup, name, value))
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                result = setup.doctor()
            return result, output.getvalue()

    def test_a_cold_catalog_costs_one_wait_and_the_apps_codex_reads_after_it(self):
        fake = FakeCodex(full=TIMEOUT)
        _, output = self.doctor_output({"claude": False, "codex": True}, installed=("codex",), runner=fake,
                                       chatgpt=True)
        lists = fake.lists()
        self.assertEqual(lists.count(("codex", "full")), 1, lists)  # both Codex rows share the one read
        first_app = min(i for i, (binary, _) in enumerate(lists) if binary != "codex")
        self.assertGreater(first_app, lists.index(("codex", "full")), lists)
        row = next(ln for ln in output.splitlines() if ln.split()[1:2] == ["plugins"])
        self.assertIn("1/1 enabled", row)
        self.assertIn("could not read `codex plugin list`: timed out after 180 s", row)
        app = next(ln for ln in output.splitlines() if "plugins enabled" in ln)
        self.assertIn("1/1 plugins enabled", app)
        self.assertNotRegex(row + app, r"(?<!\d)0/\d")

    def test_doctor_never_rebuilds_the_live_codex_marketplace_copy(self):
        rebuilt = mock.Mock(side_effect=AssertionError("doctor rebuilt ~/.local/share/devkit/codex-marketplace"))
        _, output = self.doctor_output({"claude": False, "codex": True}, installed=("codex",),
                                       setup_patches=[("build_codex_plugin", rebuilt)])
        self.assertIn("devkit plugin copy is current", output)
        rebuilt.assert_not_called()

    def test_codex_only_does_not_require_claude_settings(self):
        _, output = self.doctor_output({"claude": False, "codex": True}, installed=("codex",))
        self.assertNotIn("dev install --only claude", output)

    def test_claude_only_does_not_check_a_present_but_disabled_codex(self):
        _, output = self.doctor_output({"claude": True, "codex": False}, installed=("claude", "codex"))
        self.assertNotIn("approval/sandbox", output)

    def test_disabled_agents_do_not_need_skill_rule_coverage(self):
        for disabled in ("claude", "codex"):
            with self.subTest(disabled=disabled):
                agents = {key: key != disabled for key in ("claude", "codex")}
                _, output = self.doctor_output(agents)
                self.assertNotIn(f"skills for every rule ({disabled})", output)

    def test_missing_selected_agents_remain_failed_rows(self):
        for agent in ("claude", "codex"):
            with self.subTest(agent=agent):
                selected = {name: name == agent for name in ("claude", "codex")}
                result, output = self.doctor_output(selected)
                self.assertEqual(result, 1)
                row = next(line for line in output.splitlines() if f"{agent} installed + signed in" in line)
                self.assertIn(setup.ui.FAIL, row)
                self.assertIn(f"install {agent} and sign in", output)

    def test_disabled_agents_do_not_run_plugin_validators(self):
        for disabled, label in (("claude", "Claude Code validator"), ("codex", "Codex parser")):
            with self.subTest(disabled=disabled):
                _, output = self.doctor_output({key: key != disabled for key in ("claude", "codex")},
                                               installed=("claude", "codex"), validate_plugins=True)
                self.assertNotIn(label, output)

    def test_claude_desktop_is_checked_without_the_codex_binary(self):
        _, output = self.doctor_output({"claude": True, "codex": False}, installed=("claude",), desktop_apps=True)
        self.assertIn("devkit extension", output)
        self.assertIn("dev install --only desktop", output)

    def test_selected_claude_accepts_the_configured_permission_mode(self):
        for mode in ("acceptEdits", "default"):
            with self.subTest(mode=mode):
                _, output = self.doctor_output({"claude": True, "codex": False},
                                               installed=("claude",), claude_mode=mode)
                row = next(line for line in output.splitlines() if mode in line and "permission" in line.lower())
                self.assertIn(setup.ui.OK, row)


class DesktopProfilesTests(unittest.TestCase):
    def test_install_does_not_offer_a_disabled_claude_desktop_integration(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(core.CFG, {"agents": {"claude": False, "codex": True}}), \
                mock.patch.object(setup, "CLAUDE_APP", Path(tmp)), \
                mock.patch.object(desktop, "status", return_value={"installed": False}), \
                mock.patch.object(desktop, "pack", return_value={"bundle": str(Path(tmp) / "devkit.mcpb")}), \
                mock.patch.object(sys.stdin, "isatty", return_value=False), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            setup.setup_desktop()
        self.assertIn("turned off", output.getvalue())
        self.assertNotIn("open ", output.getvalue())

    def app_rows(self, agents, status=None):
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp)
            with mock.patch.dict(core.CFG, {"agents": agents}), \
                    mock.patch.object(setup, "CLAUDE_APP", app), \
                    mock.patch.object(setup, "CHATGPT_APP", app), \
                    mock.patch.object(setup, "CHATGPT_CODEX", app / "absent"), \
                    mock.patch.object(setup, "_surface_sessions", return_value=[]), \
                    mock.patch.object(canary, "by_surface", return_value={}), \
                    mock.patch.object(desktop, "status", return_value=status or {"installed": False}), \
                    mock.patch.object(desktop, "bypass_mode", return_value=(None, "")):
                return setup.app_checks()

    # desktop.status() gives the text to show for the installed extension (`version_text`): the same version built
    # differently reads as such, never as "26.12.0 (this checkout is 26.12.0)". An older desktop.py has no such key.
    SAME_VERSION = {"installed": True, "current": False, "enabled": True, "installed_version": "26.12.0",
                    "version": "26.12.0"}
    BUILD_TEXT = "26.12.0, a different build than ~/.local/share/devkit/desktop/devkit-26.12.0.mcpb"

    def extension_row(self, status):
        return next(r for r in self.app_rows({"claude": True, "codex": False}, status) if r[1] == "devkit extension")

    def test_the_extension_row_shows_the_text_desktop_status_gives(self):
        row = self.extension_row({**self.SAME_VERSION, "version_text": self.BUILD_TEXT})
        self.assertEqual(row[3], f"{self.BUILD_TEXT}, enabled")
        self.assertFalse(row[2])
        older = self.extension_row({**self.SAME_VERSION, "installed_version": "26.11.28"})  # no version_text key
        self.assertEqual(older[3], "26.11.28 (this checkout is 26.12.0), enabled")

    def test_install_says_the_same_text(self):
        status = {**self.SAME_VERSION, "current": True, "version_text": "26.12.0, the build of this checkout"}
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(core.CFG, {"agents": {"claude": True, "codex": False}}), \
                mock.patch.object(setup, "CLAUDE_APP", Path(tmp)), \
                mock.patch.object(desktop, "status", return_value=status), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            setup.setup_desktop()
        self.assertIn("devkit 26.12.0, the build of this checkout installed", output.getvalue())

    def test_codex_only_does_not_require_the_claude_desktop_extension(self):
        rows = self.app_rows({"claude": False, "codex": True})
        self.assertFalse([row for row in rows if row[0] == "Claude Desktop"], rows)

    def test_selected_claude_desktop_missing_extension_still_fails(self):
        rows = self.app_rows({"claude": True, "codex": False})
        extension = next(row for row in rows if row[1] == "devkit extension")
        self.assertFalse(extension[2])
        self.assertEqual(extension[4], "dev install --only desktop")


class ExtensionProfilesTests(unittest.TestCase):
    def extension_rows(self, selected):
        team = {key: {"plugins": ["required@example"], "meta": {"required@example": {
            "why": "Required workflow", "license": "MIT", "required": True}}}
                for key in ("claude", "codex")}
        team["skills"] = {"sources": []}
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.dict(core.CFG, {"agents": selected, "ext": {}, "skills": {"groups": []}}))
            for name, result in (("team", team), ("observe", {}), ("read_lock", {}),
                                 ("project_plugins", {}), ("managed_plugins", {})):
                stack.enter_context(mock.patch.object(ext, name, return_value=result))
            stack.enter_context(mock.patch.object(ext, "report_drift", return_value=[]))
            return ext.doctor_checks()

    def test_missing_extensions_of_disabled_agents_are_not_reported_as_required(self):
        for disabled in ("claude", "codex"):
            with self.subTest(disabled=disabled):
                rows = self.extension_rows({key: key != disabled for key in ("claude", "codex")})
                required = next(row for row in rows if row[1] == "required extensions on")
                self.assertNotIn(f"({disabled})", required[3])

    def test_missing_extensions_of_selected_agents_remain_required(self):
        rows = self.extension_rows({"claude": True, "codex": False})
        required = next(row for row in rows if row[1] == "required extensions on")
        self.assertFalse(required[2])
        self.assertIn("(claude)", required[3])


class OptionalSkillProfilesTests(unittest.TestCase):
    def test_doctor_coverage_respects_optional_groups_without_disabling_work_rules(self):
        for agent in ("claude", "codex"):
            with self.subTest(agent=agent), \
                    mock.patch.dict(core.CFG, {"skills": {"groups": []}}), \
                    mock.patch.object(skillguard, "installed", return_value=set()):
                gaps = dict(skillguard.coverage(agent))
                self.assertNotIn("postgres", gaps)
                self.assertIn("api", gaps)
                pg = next(r for r in skillguard.rules() if r["id"] == "postgres")
                self.assertIn("supabase-postgres-best-practices", skillguard.required(pg, agent))

    def test_all_groups_enables_optional_work_rules(self):
        with mock.patch.dict(core.CFG, {"skills": {"groups": ["all"]}}):
            self.assertIn("terraform", [r["id"] for r in skillguard.rules()])

    def check_postgres(self, groups):
        roster = {"members": [{"id": "dozer", "skills": ["supabase-postgres-best-practices"]}], "activities": []}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            return setup.crew_skill_checks(["claude"], roster=roster,
                                           homes={"claude": (root, root / "skills")}, groups=groups)[0]

    def test_explicitly_omitted_optional_group_does_not_require_its_skill(self):
        row = self.check_postgres([])
        self.assertTrue(row[2], row[3])

    def test_selected_optional_group_still_requires_its_skill(self):
        row = self.check_postgres(["postgres"])
        self.assertFalse(row[2])
        self.assertIn("supabase-postgres-best-practices", row[3])

    def test_all_groups_requires_an_opt_in_skill(self):
        roster = {"members": [{"id": "niobe", "skills": ["terraform-style-guide"]}], "activities": []}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            row = setup.crew_skill_checks(["claude"], roster=roster,
                                          homes={"claude": (root, root / "skills")}, groups=["all"])[0]
        self.assertFalse(row[2], row[3])


def run_doctor(provider_status=None, job_defs=None, last_runs=None):
    """setup.doctor() with every host probe replaced by a local fixture, as DoctorProfilesTests does, plus the agents'
    status (`provider_status`), the scheduled jobs (`job_defs`) and each job's last run (`last_runs`) -> (exit code,
    output without colors)."""
    installed = ("claude", "codex")
    with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
        root = Path(tmp)
        stack.enter_context(mock.patch.dict(core.CFG, {"agents": {"claude": True, "codex": True}, "stacks": []}))
        for name in ("HOME", "CLAUDE_HOME", "CODEX_HOME", "AGENTS_HOME", "STATE", "HANDOFF"):
            folder = root / name.lower()
            folder.mkdir()
            stack.enter_context(mock.patch.object(setup, name, folder))
        stack.enter_context(mock.patch.object(setup, "ZSHRC", root / "zshrc"))
        stack.enter_context(mock.patch.object(setup, "CONFIG_FILE", root / "config.json"))
        stack.enter_context(mock.patch.object(setup, "CLAUDE_APP", root / "absent"))
        stack.enter_context(mock.patch.object(setup, "CHATGPT_APP", root / "absent"))
        stack.enter_context(mock.patch.object(desktop, "status", return_value={"installed": False}))
        stack.enter_context(mock.patch.object(desktop, "bypass_mode", return_value=(None, "")))
        stack.enter_context(mock.patch.object(setup, "_surface_sessions", return_value=[]))
        stack.enter_context(mock.patch.object(core, "have", lambda name: name in installed))
        stack.enter_context(mock.patch.object(core, "gh_user", return_value={}))
        stack.enter_context(mock.patch.object(core, "gitout", return_value=""))
        for obj in (core, setup):
            stack.enter_context(mock.patch.object(obj, "sh", return_value=(1, "", "not installed")))
        for obj, name, result in (
            (registry, "discover", ([], [], [])),
            (selfcheck, "work_state_checks", []), (selfcheck, "old_copy_checks", []),
            (crew, "sync", []), (crew, "load", {"members": []}), (crew, "codex_roles", {}),
            (setup, "crew_skill_checks", []), (setup, "crew_raci_checks", []),
            (setup, "impeccable_checks", []), (setup, "pin_checks", []),
            (setup, "codex_hook_checks", []), (setup, "codex_git_attribution", None),
            (setup, "app_checks", []), (setup, "build_codex_plugin", root),
            (setup, "plugin_copy_stale", True),
            (providers, "status", provider_status or {key: {"name": key, "installed": True} for key in installed}),
            (ext, "doctor_checks", []), (cli, "plugin_checks", []),
            (jobs, "jobs", job_defs or {}), (jobs, "loaded", True), (jobs, "schedule_text", "weekly"),
            (audit, "publish_checks", []),
            (canary, "summary", {}), (canary, "summary_line", "none"),
            (toolchain, "selected", []), (policy, "project_overrides", []),
            (skillguard, "coverage", [("debug", ["root-cause"])]),
        ):
            stack.enter_context(mock.patch.object(obj, name, return_value=result))
        stack.enter_context(mock.patch.object(jobs, "last_run", lambda name: (last_runs or {}).get(name)))
        rpc = mock.MagicMock()
        rpc.__enter__.return_value.read.return_value = {"config": {}}
        rpc.__enter__.return_value.models.return_value = []
        stack.enter_context(mock.patch.object(codexrpc, "CodexRPC", return_value=rpc))
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            result = setup.doctor()
        return result, setup.ui.ANSI_RE.sub("", output.getvalue())


def row(output, name):
    return next(line for line in output.splitlines() if f" {name} " in line)


class DoctorVerdictTests(unittest.TestCase):
    """What a row's mark says: a fault to fix, a warning, or fine; and each section printed once."""

    # the weekly doctor job exits 1 when a check it ran failed: the job ran, so its own row is no failure (else every
    # failed check counts twice, once itself and once as the job's exit). A crash or a timeout still fails the row,
    # and another job's exit 1 is still that job's failure
    def test_the_doctor_job_is_judged_by_whether_it_ran(self):
        week = {"enabled": True, "weekly": "mon 09:00", "cmd": ["doctor"]}
        hourly = {"enabled": True, "every": 60, "cmd": ["sync", "--scheduled", "--quiet"]}
        start = time.time() - 13 * 3600
        for rc, mark in ((1, "✓"), (70, "✗"), (124, "✗")):
            with self.subTest(rc=rc):
                _, out = run_doctor(job_defs={"doctor": week, "sync": hourly},
                                    last_runs={"doctor": {"start": start, "rc": rc},
                                               "sync": {"start": start, "rc": 1}})
                self.assertEqual(row(out, "job doctor").split()[0], mark, out)
                self.assertEqual(row(out, "job sync").split()[0], "✗", out)
        self.assertIn("ran; reported failed checks", row(run_doctor(
            job_defs={"doctor": week}, last_runs={"doctor": {"start": start, "rc": 1}})[1], "job doctor"))

    # a job that is off is a warning: what it does stops (the nightly sleep job: lessons never decay, logs grow), and
    # the row says what and how to turn it on
    def test_a_job_that_is_off_is_a_warning_that_says_what_stops(self):
        sleep = {"enabled": False, "at": "03:30", "cmd": ["sleep", "--quiet"], "about": "Lessons: decay, merge"}
        _, out = run_doctor(job_defs={"sleep": sleep}, last_runs={})
        line = row(out, "job sleep")
        self.assertEqual(line.split()[0], "!", out)
        self.assertIn("off · Lessons: decay, merge: this does not run", line)
        self.assertIn("dev jobs enable sleep", out)
        # turned off in the configuration (`dev jobs disable`, or the wizard's report-only gc): a choice, not a fault
        with mock.patch.dict(core.CFG, {"jobs": {"sleep": {"enabled": False}}}):
            _, out = run_doctor(job_defs={"sleep": sleep}, last_runs={})
        line = row(out, "job sleep")
        self.assertEqual(line.split()[0], "✓", out)
        self.assertIn("off in your configuration · Lessons: decay, merge: this does not run", line)

    # a usage limit reached is no setup fault: the quota row is a warning that names when it resets, it is not
    # counted as a failed check, and a quota with room left passes
    def test_a_used_up_quota_is_a_warning_not_a_failure(self):
        status = {"claude": {"name": "Claude Code", "installed": True, "logged_in": True,
                             "quota": {"available": True, "used_percent": 40, "resets_at": time.time() + 3600}},
                  "codex": {"name": "Codex", "installed": True, "logged_in": True,
                            "quota": {"available": False, "used_percent": 100, "resets_at": time.time() + 86400}}}
        _, out = run_doctor(provider_status=status)
        self.assertEqual(row(out, "Codex quota").split()[0], "!", out)
        self.assertEqual(row(out, "Claude Code quota").split()[0], "✓", out)
        total = sum(1 for line in out.splitlines() if line.strip()[:1] in ("✓", "✗", "!") and "checks passed" not in line)
        failed = sum(1 for line in out.splitlines() if line.strip().startswith("✗") and "checks passed" not in line)
        warned = sum(1 for line in out.splitlines() if line.strip().startswith("!"))  # the quota and unread lists
        self.assertRegex(out, rf"{total - failed - warned}/{total} checks passed · {warned} warnings?\n")

    # rows of one section reach the doctor at different times (Workspace before and after GitHub): each section's
    # header prints once, with all its rows under it
    def test_each_section_header_prints_once(self):
        _, out = run_doctor()
        headers = [line.split(" ─")[0].strip() for line in out.splitlines() if line.rstrip().endswith("───")]
        self.assertIn("Workspace", headers)
        self.assertEqual(sorted(h for h in set(headers) if headers.count(h) > 1), [])


VISIBLE = ["gpt-6-luna", "gpt-5.6-luna"]  # model/list for a free-plan account (tests/fixtures/codex/model-list.json)
CODEX_SETTINGS = {"approval_policy": "never", "sandbox_mode": "danger-full-access", "project_doc_max_bytes": 131072}


def written_profiles(models) -> dict:
    """{file name: text} of the profiles devkit writes for an account that lists `models` (None: list not read)."""
    with tempfile.TemporaryDirectory() as tmp, mock.patch.object(setup, "CODEX_HOME", Path(tmp)), \
            contextlib.redirect_stdout(io.StringIO()):
        setup.write_codex_profiles(setup.load_conf("codex/config.json"), models=models)
        return {f.name: f.read_text() for f in Path(tmp).glob("*.config.toml")}


class RecordingRPC:
    """Codex's app-server as write_codex_config talks to it: the account's models, and the edits it is sent."""

    def __init__(self, models):
        self.models_, self.edits = models, []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def visible_models(self):
        return list(self.models_)

    def write(self, edits, reload=True):
        self.edits += list(edits)

    def trust_hooks(self, cwd, path, own):
        return 0

    def hooks(self, cwd):
        return []


class CodexModelTests(unittest.TestCase):
    """devkit prefers gpt-6.3-astra for review and the deep and review profiles; an account that does not list it
    gets the first of model_fallbacks it lists, never a hidden model, and never a fallback on an unread list."""

    def test_the_preferred_model_when_the_account_lists_it(self):
        self.assertEqual(setup.resolve_codex_model("gpt-6.3-astra", {"gpt-6.3-astra", "gpt-6-luna"}),
                         ("gpt-6.3-astra", ""))

    def test_the_first_fallback_the_account_lists_in_their_order(self):
        model, note = setup.resolve_codex_model("gpt-6.3-astra", set(VISIBLE))
        self.assertEqual(model, "gpt-6-luna")
        self.assertIn("gpt-6.3-astra is not on this account", note)
        self.assertEqual(setup.resolve_codex_model("gpt-6.3-astra", {"gpt-6.2-sol", "gpt-6-luna", "gpt-6-astra"})[0],
                         "gpt-6-astra")

    def test_an_unread_list_keeps_the_preferred_model(self):
        model, note = setup.resolve_codex_model("gpt-6.3-astra", None)
        self.assertEqual(model, "gpt-6.3-astra")
        self.assertIn("not checked", note)

    def test_no_listed_fallback_keeps_the_preferred_model_and_says_so(self):
        model, note = setup.resolve_codex_model("gpt-6.3-astra", {"gpt-5.6-luna"})
        self.assertEqual(model, "gpt-6.3-astra")
        self.assertIn("none of its model_fallbacks", note)

    def test_model_fallbacks_are_checked_by_the_configuration_schema(self):
        from devkit import configschema
        self.assertEqual(configschema.model_fallbacks_errors(setup.load_conf("codex/config.json")["model_fallbacks"]),
                         [])
        for bad in ({"gpt-6.3-astra": "gpt-6-luna"}, {"gpt 6": ["gpt-6-luna"]}, {"gpt-6.3-astra": [""]},
                    ["gpt-6-luna"]):
            with self.subTest(bad=bad):
                self.assertTrue(configschema.model_fallbacks_errors(bad))
                with self.assertRaises(ValueError):
                    setup.resolve_codex_model("gpt-6.3-astra", set(VISIBLE), fallbacks=bad)

    def test_profiles_get_the_resolved_models_and_say_what_was_written(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(setup, "CODEX_HOME", Path(tmp)), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            setup.write_codex_profiles(setup.load_conf("codex/config.json"), models=set(VISIBLE))
            deep = (Path(tmp) / "deep.config.toml").read_text()
            review = (Path(tmp) / "review.config.toml").read_text()
        self.assertIn('model = "gpt-6-luna"\n', deep)
        self.assertIn('review_model = "gpt-6-luna"\n', review)
        self.assertIn("deep: model gpt-6.3-astra is not on this account; wrote gpt-6-luna", out.getvalue())

    def test_an_unread_model_list_writes_the_preferred_models(self):
        files = written_profiles(None)
        self.assertIn('model = "gpt-6.3-astra"\n', files["deep.config.toml"])

    def test_review_model_is_written_resolved(self):
        from devkit import registry
        rpc = RecordingRPC(VISIBLE)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(setup, "CODEX_HOME", Path(tmp)), \
                mock.patch.object(setup, "backup", lambda f: None), \
                mock.patch.object(codexrpc, "CodexRPC", return_value=rpc), \
                mock.patch.object(registry, "discover", lambda: ([], [], [])), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            setup.write_codex_config()
        self.assertIn(("review_model", "gpt-6-luna", "replace"), rpc.edits)
        self.assertIn("review_model: gpt-6.3-astra is not on this account; wrote gpt-6-luna", out.getvalue())

    def model_rows(self, models, config, files) -> dict:
        _, output = DoctorProfilesTests.doctor_output(self, {"claude": False, "codex": True}, installed=("codex",),
                                                      models=models, codex_config={**CODEX_SETTINGS, **config},
                                                      codex_files=files)
        return {name: line for name in ("approval/sandbox", "review model available", "profile models available",
                                        "model you chose")
                for line in output.splitlines() if f" {name} " in line}

    def test_doctor_compares_with_what_devkit_writes_on_this_account(self):
        rows = self.model_rows(VISIBLE, {"review_model": "gpt-6-luna", "model": "gpt-6-astra"},
                               written_profiles(set(VISIBLE)))
        self.assertTrue(rows["approval/sandbox"].lstrip().startswith("✓"), rows)
        self.assertNotIn("review_model", rows["approval/sandbox"])
        self.assertTrue(rows["review model available"].lstrip().startswith("✓"), rows)
        self.assertIn("review_model=gpt-6-luna", rows["review model available"])
        self.assertTrue(rows["profile models available"].lstrip().startswith("✓"), rows)
        self.assertTrue(rows["model you chose"].lstrip().startswith("!"), rows)  # the developer's: a warning
        self.assertIn("gpt-6-astra is not on this account", rows["model you chose"])

    def test_a_model_written_before_the_fallback_fails_with_the_install_fix(self):
        rows = self.model_rows(VISIBLE, {"review_model": "gpt-6-astra"}, written_profiles(None))
        self.assertTrue(rows["review model available"].lstrip().startswith("✗"), rows)
        self.assertIn("devkit writes gpt-6-luna on this account", rows["review model available"])
        self.assertTrue(rows["profile models available"].lstrip().startswith("✗"), rows)
        self.assertIn("deep", rows["profile models available"])
        self.assertNotIn("model you chose", rows)  # no model of the developer's own

    def test_an_unread_model_list_is_a_warning(self):
        rows = self.model_rows((), {"review_model": "gpt-6.3-astra"}, written_profiles(None))
        for name in ("review model available", "profile models available"):
            self.assertTrue(rows[name].lstrip().startswith("!"), rows)
            self.assertIn("not checked", rows[name])


if __name__ == "__main__":
    unittest.main()
