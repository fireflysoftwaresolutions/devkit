# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""How devkit reads Codex's plugins (lib/devkit/setup.py, codex_plugin_list) and the rows and install steps that use
it. A fake `codex` replays answers captured from Codex 0.167.0 on 2026-12-11 (tests/fixtures/hosts, the home path
replaced): online, with the remote catalog unreachable, a call that never answers, and a build without --json.
A list devkit could not read is "could not read", never "0/N enabled"; a remote plugin it could not check because the
catalog was unreachable is "not checked", never "missing"; and a doctor run never waits twice for the same answer.
Run: python3 -m unittest tests.test_setup_codex_plugins -v"""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import _hermetic  # noqa: E402

_hermetic.activate()
sys.path.insert(0, str(ROOT / "lib"))

from devkit import core, ext, setup  # noqa: E402

HOSTS = ROOT / "tests" / "fixtures" / "hosts"
ONLINE = HOSTS / "codex-0.167-plugin-list.json"
OFFLINE, OFFLINE_ERR = HOSTS / "codex-0.167-plugin-list-offline.json", HOSTS / "codex-0.167-plugin-list-offline.err"
TABLE = HOSTS / "codex-0.167-plugin-list.txt"
WANTED = ["devkit@firefly-devkit", "superpowers@openai-curated-remote", "impeccable@openai-curated-remote",
          "codex-security@openai-curated-remote"]
USAGE = "error: unexpected argument '--json' found\n\nUsage: codex plugin list [OPTIONS]"


class CodexCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.calls = self.tmp / "calls.log"
        self.state = self.tmp / "state"
        self.state.mkdir()
        setup.codex_plugin_list.cache_clear()
        self.addCleanup(setup.codex_plugin_list.cache_clear)
        for p in (mock.patch.object(setup, "STATE", self.state), mock.patch.object(core, "STATE", self.state),
                  mock.patch.dict(core.CFG, {"agents": {"claude": True, "codex": True}, "ext": {}})):
            p.start()
            self.addCleanup(p.stop)

    def fake_codex(self, json_answer: str = "", json_err: str = "", json_rc: int = 0, table: str = "",
                   hang: bool = False) -> str:
        """A `codex` that replays one answer for `plugin list --json` and one for `plugin list`, and logs its calls."""
        out, err, txt = self.tmp / "out.json", self.tmp / "err.txt", self.tmp / "table.txt"
        out.write_text(json_answer)
        err.write_text(json_err)
        txt.write_text(table)
        script = self.tmp / "codex"
        script.write_text("#!/bin/sh\n"
                          f'printf "%s\\n" "$*" >> "{self.calls}"\n'
                          'case "$*" in\n'
                          f'  "plugin list --json") {"exec sleep 30" if hang else ""}\n'
                          f'    cat "{out}"; cat "{err}" >&2; exit {json_rc};;\n'
                          f'  "plugin list") cat "{txt}"; exit 0;;\n'
                          '  "--version") echo "codex-cli 0.167.0";;\n'
                          "esac\n")
        script.chmod(0o755)
        return str(script)

    def logged(self) -> list:
        return [ln for ln in self.calls.read_text().splitlines() if ln.startswith("plugin")] \
            if self.calls.exists() else []

    def rows(self, answer):
        with mock.patch.object(ext, "effective_plugin_ids", return_value=WANTED):
            return setup.codex_plugin_check(answer), setup.impeccable_codex_check(answer)


class ReaderTests(CodexCase):
    def test_the_json_answer_gives_each_plugin_by_its_full_id(self):
        got = setup.codex_plugin_list(self.fake_codex(ONLINE.read_text()))
        self.assertEqual((got.problem, got.remote_unreachable, len(got.plugins)), (None, False, 17))
        self.assertEqual(got.plugins["visualize@openai-bundled"]["version"], "1.0.114")  # one name, two marketplaces
        self.assertEqual(got.plugins["visualize@openai-curated-remote"],
                         {"enabled": True, "version": "1.0.131", "install_policy": "INSTALLED_BY_DEFAULT",
                          "remote": True})
        self.assertEqual(got.plugins["devkit@firefly-devkit"]["remote"], False)

    def test_one_answer_per_binary_per_process(self):
        codex = self.fake_codex(ONLINE.read_text())
        first, second = setup.codex_plugin_list(codex), setup.codex_plugin_list(codex)
        self.assertIs(first, second)
        self.assertEqual(self.logged(), ["plugin list --json"])

    def test_a_call_that_never_answers_is_a_problem_and_is_not_asked_again_as_text(self):
        with mock.patch.object(setup, "CODEX_LIST_TIMEOUT", 0.5):
            got = setup.codex_plugin_list(self.fake_codex(table=TABLE.read_text(), hang=True))
        self.assertIn("no answer within", got.problem)
        self.assertEqual(self.logged(), ["plugin list --json"])

    def test_a_build_without_json_is_read_from_its_table_at_once(self):
        got = setup.codex_plugin_list(self.fake_codex(json_err=USAGE, json_rc=2, table=TABLE.read_text()))
        self.assertIsNone(got.problem)
        self.assertEqual(self.logged(), ["plugin list --json", "plugin list"])
        self.assertEqual(got.plugins["impeccable@openai-curated-remote"]["version"], "4.13.8")
        self.assertTrue(all(got.plugins[p]["enabled"] for p in WANTED))

    def test_an_answer_that_is_no_plugin_list_is_a_problem(self):
        for answer, why in (('{"available": []}', "no installed list"), ("[1, 2]", "no installed list"),
                            ("Warning: something else", "not JSON")):
            with self.subTest(answer=answer):
                setup.codex_plugin_list.cache_clear()
                self.calls.unlink(missing_ok=True)
                got = setup.codex_plugin_list(self.fake_codex(answer))
                self.assertIn(why, got.problem)


class DoctorRowTests(CodexCase):
    def test_every_wanted_plugin_enabled_is_green(self):
        plugins, impeccable = self.rows(setup.codex_plugin_list(self.fake_codex(ONLINE.read_text())))
        self.assertEqual((plugins[2], plugins[3]), (True, "4/4 enabled"))
        self.assertIs(impeccable[2], True)

    def test_an_unreachable_remote_catalog_is_not_checked_rather_than_missing(self):
        answer = setup.codex_plugin_list(self.fake_codex(OFFLINE.read_text(), OFFLINE_ERR.read_text()))
        self.assertTrue(answer.remote_unreachable)
        plugins, impeccable = self.rows(answer)
        self.assertEqual(plugins[2], setup.DOCTOR_WARN)
        self.assertIn("not checked: remote catalog unreachable", plugins[3])
        self.assertNotIn("missing", plugins[3])
        self.assertEqual(impeccable[2], setup.DOCTOR_WARN)
        self.assertIn("not checked: remote catalog unreachable", impeccable[3])

    def test_a_list_it_could_not_read_says_so_and_never_0_of_n(self):
        with mock.patch.object(setup, "CODEX_LIST_TIMEOUT", 0.5):
            plugins, impeccable = self.rows(setup.codex_plugin_list(self.fake_codex(hang=True)))
        for row in (plugins, impeccable):
            with self.subTest(row=row[1]):
                self.assertEqual(row[2], setup.DOCTOR_WARN)
                self.assertIn("could not read `codex plugin list`", row[3])
                self.assertNotIn("0/4", row[3])

    def test_the_chatgpt_apps_row_reads_the_apps_own_codex(self):
        codex = self.fake_codex(OFFLINE.read_text(), OFFLINE_ERR.read_text())
        with mock.patch.object(setup, "CHATGPT_APP", self.tmp), mock.patch.object(setup, "CHATGPT_CODEX", Path(codex)), \
                mock.patch.object(setup, "CLAUDE_APP", self.tmp / "absent"), \
                mock.patch.object(setup, "_surface_sessions", return_value=[]):
            rows = setup.app_checks(WANTED)
        app = next(r for r in rows if r[0] == "ChatGPT app")
        self.assertEqual(app[2], setup.DOCTOR_WARN)
        self.assertIn("not checked: remote catalog unreachable", app[3])


class AccountRecordTests(CodexCase):
    """The remote part of each answer devkit read is recorded (ext.account_file), so observe(), which runs in hooks
    and starts no process, can tell the plugins Codex installs for the account from plugins installed outside."""

    def recorded(self) -> dict:
        import json
        return json.loads((self.state / "codex-account-plugins.json").read_text())

    def test_an_answer_it_read_is_recorded_with_its_remote_plugins_only(self):
        setup.codex_plugin_list(self.fake_codex(ONLINE.read_text()))
        rec = self.recorded()
        self.assertEqual((rec["codex_version"], rec["remote_unreachable"]), ("codex-cli 0.167.0", False))
        self.assertEqual(sorted(rec["plugins"]), sorted(f"{n}@openai-curated-remote" for n in (
            "codex-security", "impeccable", "superpowers", "plugin-management", "work-pets", "visualize")))
        self.assertEqual(rec["plugins"]["work-pets@openai-curated-remote"],
                         {"version": "0.1.6", "install_policy": "INSTALLED_BY_DEFAULT"})

    def test_an_unreachable_catalog_keeps_the_remote_plugins_recorded_before(self):
        setup.codex_plugin_list(self.fake_codex(ONLINE.read_text()))
        before = self.recorded()["plugins"]
        setup.codex_plugin_list.cache_clear()
        setup.codex_plugin_list(self.fake_codex(OFFLINE.read_text(), OFFLINE_ERR.read_text()))
        rec = self.recorded()
        self.assertEqual((rec["plugins"], rec["remote_unreachable"]), (before, True))

    def test_a_list_it_could_not_read_records_nothing(self):
        with mock.patch.object(setup, "CODEX_LIST_TIMEOUT", 0.5):
            setup.codex_plugin_list(self.fake_codex(hang=True))
        self.assertFalse((self.state / "codex-account-plugins.json").exists())


class InstallStepTests(CodexCase):
    def test_install_adds_only_what_codex_lacks_and_devkit_only_at_this_exact_version(self):
        answer = setup.codex_plugin_list(self.fake_codex(ONLINE.read_text().replace('"26.11.28"', '"26.11.280"')))
        with mock.patch.object(core, "VERSION", "26.11.28"):
            add, skipped, why = setup.codex_plugins_to_add(answer, WANTED)
        self.assertEqual((add, skipped), (["devkit@firefly-devkit"], []))

    def test_install_skips_remote_plugins_while_the_catalog_is_unreachable_and_says_so(self):
        answer = setup.codex_plugin_list(self.fake_codex(OFFLINE.read_text(), OFFLINE_ERR.read_text()))
        with mock.patch.object(core, "VERSION", "26.11.28"):
            add, skipped, why = setup.codex_plugins_to_add(answer, WANTED)
        self.assertEqual(add, [])
        self.assertEqual(skipped, WANTED[1:])
        self.assertIn("remote catalog unreachable", why)

    def test_install_adds_nothing_when_it_could_not_read_the_list(self):
        with mock.patch.object(setup, "CODEX_LIST_TIMEOUT", 0.5):
            answer = setup.codex_plugin_list(self.fake_codex(hang=True))
        add, skipped, why = setup.codex_plugins_to_add(answer, WANTED)
        self.assertEqual((add, skipped), ([], WANTED))
        self.assertIn("could not read `codex plugin list`", why)


if __name__ == "__main__":
    unittest.main()
