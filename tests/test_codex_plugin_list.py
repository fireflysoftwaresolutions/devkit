# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# What Codex says is installed: one reader of `codex plugin list --json` (lib/devkit/ext.py) behind doctor's Codex rows,
# its impeccable row, the ChatGPT app row and `dev install`'s Codex step. The answers are trimmed copies of real
# output from Codex 0.167.2 (tests/fixtures/codex, home folder replaced): online (17 installed), offline (11 installed
# and the remote-catalog warning on stderr), devkit's own marketplace alone (`-m firefly-devkit`), the catalog with
# `--available`, and the text table. The runner is faked at its boundary; no test starts a real `codex`.
# Run: python3 -m unittest tests.test_codex_plugin_list -v
import contextlib
import io
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import _hermetic  # noqa: E402

_hermetic.activate()
sys.path.insert(0, str(ROOT / "lib"))

from devkit import core, ext, setup  # noqa: E402

FIX = ROOT / "tests" / "fixtures" / "codex"
TIMEOUT = "timeout"
DEVKIT = "devkit@firefly-devkit"
WITHDRAWN = ["finances@openai-curated-remote", "sites@openai-curated-remote"]


def fixture(name: str) -> str:
    return (FIX / name).read_text()


class FakeCodex:
    """Answers `codex plugin list` the way the real binary did, by the arguments it gets, and records each call."""

    def __init__(self, **answers):
        self.answers = {"full": (0, fixture("plugin-list.json"), ""),
                        "own": (0, fixture("plugin-list-devkit.json"), ""),
                        "available": (0, fixture("plugin-list-available.json"), ""),
                        "text": (0, fixture("plugin-list.txt"), ""),
                        "version": (0, "codex-cli 0.167.2", "")}
        self.answers.update(answers)
        self.calls = []

    @staticmethod
    def kind(argv) -> str:
        words = argv[1:]
        if words == ["--version"]:
            return "version"
        if words[:2] != ["plugin", "list"]:
            return "other"
        if "--json" not in words:
            return "text"
        return "own" if "-m" in words else "available" if "--available" in words else "full"

    def lists(self) -> list:
        """(binary, kind) of each `plugin list` call, in order."""
        return [(b, k) for b, k, _ in self.calls if k not in ("version", "other")]

    def __call__(self, argv, timeout=30, **_):
        argv = [str(a) for a in argv]
        kind = self.kind(argv)
        self.calls.append((argv[0], kind, timeout))
        if kind == "other":  # any other command: as if its tool were missing
            return 1, "", "not faked here"
        answer = self.answers[kind]
        if answer == TIMEOUT:  # what core.sh returns when the command runs past its timeout
            return 127, "", f"Command '{argv}' timed out after {timeout} seconds"
        return answer


OFFLINE = (0, fixture("plugin-list-offline.json"), fixture("plugin-list-offline.err"))


class ReaderCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name) / "state"
        for patch in (mock.patch.object(core, "STATE", self.state),
                      mock.patch.object(core, "CODEX_HOME", Path(tmp.name) / "codex")):
            patch.start()
            self.addCleanup(patch.stop)
        ext.forget_codex_plugin_reads()
        self.addCleanup(ext.forget_codex_plugin_reads)


class ReaderTests(ReaderCase):
    def test_every_installed_plugin_is_keyed_by_its_full_id(self):
        got = ext.codex_plugin_list(run=FakeCodex())
        self.assertIsNone(got.problem)
        self.assertFalse(got.remote_unreachable)
        self.assertEqual(len(got.plugins), 17)
        # installed from two marketplaces: two entries, each with its own version
        self.assertEqual(got.plugins["visualize@openai-bundled"]["version"], "1.0.114")
        self.assertEqual(got.plugins["visualize@openai-curated-remote"]["version"], "1.0.131")
        self.assertEqual(got.plugins["impeccable@openai-curated-remote"],
                         {"enabled": True, "version": "4.13.8", "install_policy": "AVAILABLE", "remote": True,
                          "marketplace": "openai-curated-remote"})
        self.assertFalse(got.plugins[DEVKIT]["remote"])
        self.assertEqual(got.plugins["work-pets@openai-curated-remote"]["install_policy"], "INSTALLED_BY_DEFAULT")

    def test_the_offline_answer_says_the_remote_catalog_was_unreachable(self):
        got = ext.codex_plugin_list(run=FakeCodex(full=OFFLINE))
        self.assertIsNone(got.problem)
        self.assertTrue(got.remote_unreachable)
        self.assertEqual(len(got.plugins), 11)
        self.assertNotIn("openai-curated-remote", got.marketplaces)

    def test_a_timeout_is_a_problem_and_the_text_list_never_runs_after_it(self):
        fake = FakeCodex(full=TIMEOUT)
        got = ext.codex_plugin_list(run=fake)
        self.assertIn("timed out after 180 s", got.problem)
        self.assertEqual(got.plugins, {})
        self.assertEqual([k for _, k, _ in fake.calls], ["full"])
        self.assertEqual(fake.calls[0][2], 180)

    def test_a_codex_without_json_falls_back_to_the_text_table(self):
        fake = FakeCodex(full=(2, "", "error: unexpected argument '--json' found"))
        got = ext.codex_plugin_list(run=fake)
        self.assertIsNone(got.problem)
        self.assertEqual([k for _, k in fake.lists()], ["full", "text"])
        self.assertEqual(got.plugins[DEVKIT]["version"], "26.11.28")
        self.assertTrue(got.plugins["impeccable@openai-curated-remote"]["enabled"])
        self.assertEqual(got.plugins["impeccable@openai-curated-remote"]["version"], "4.13.8")
        self.assertNotIn("chrome@openai-bundled", got.plugins)  # listed as not installed
        self.assertNotIn("sites-preview@openai-curated-remote", got.plugins)

    def test_an_answer_that_is_not_the_list_is_a_problem(self):
        for out in ("Warning: something\n", '{"plugins": []}', "[]", '{"installed": {}}'):
            with self.subTest(out=out):
                ext.forget_codex_plugin_reads()
                got = ext.codex_plugin_list(run=FakeCodex(full=(0, out, "")))
                self.assertTrue(got.problem)
                self.assertEqual(got.plugins, {})

    def test_one_read_per_binary_and_question(self):
        fake = FakeCodex()
        for _ in range(3):
            ext.codex_plugin_list(run=fake)
            ext.codex_plugin_list("/Applications/ChatGPT.app/codex", run=fake)
        self.assertEqual(fake.lists(), [("codex", "full"), ("/Applications/ChatGPT.app/codex", "full")])

    def test_devkits_own_marketplace_is_read_alone_and_quickly(self):
        fake = FakeCodex()
        got = ext.codex_plugin_list(marketplace="firefly-devkit", run=fake)
        self.assertEqual(list(got.plugins), [DEVKIT])
        (_, kind, timeout), = fake.calls
        self.assertEqual(kind, "own")
        self.assertLessEqual(timeout, 30)


class StatesTests(ReaderCase):
    def states(self, want, **answers):
        fake = FakeCodex(**answers)
        full = ext.codex_plugin_list(run=fake)
        own = ext.codex_plugin_list(marketplace="firefly-devkit", run=fake)
        return ext.codex_plugin_states(want, full, own, lambda: ext.codex_plugin_list(available=True, run=fake)), fake

    def test_a_withdrawn_plugin_is_told_from_one_that_is_only_not_installed(self):
        want = [DEVKIT, "impeccable@openai-curated-remote", "sites-preview@openai-curated-remote"] + WITHDRAWN
        states, fake = self.states(want)
        self.assertEqual({p: s for p, (s, _) in states.items()},
                         {DEVKIT: "enabled", "impeccable@openai-curated-remote": "enabled",
                          "sites-preview@openai-curated-remote": "missing",
                          WITHDRAWN[0]: "withdrawn", WITHDRAWN[1]: "withdrawn"})
        self.assertEqual([k for _, k, _ in fake.calls].count("available"), 1)

    def test_the_catalog_is_not_asked_when_nothing_is_missing(self):
        _, fake = self.states([DEVKIT, "impeccable@openai-curated-remote"])
        self.assertNotIn("available", [k for _, k, _ in fake.calls])

    def test_devkits_row_does_not_wait_for_the_remote_catalog(self):
        states, _ = self.states([DEVKIT, "impeccable@openai-curated-remote"], full=TIMEOUT)
        self.assertEqual(states[DEVKIT][0], "enabled")
        self.assertEqual(states["impeccable@openai-curated-remote"][0], "unchecked")
        self.assertIn("could not read `codex plugin list`", states["impeccable@openai-curated-remote"][1])

    def test_a_codex_without_marketplace_filter_reads_devkit_from_the_whole_list(self):
        usage = (2, "", "error: unexpected argument '-m' found")  # both -m calls, the JSON and the text one
        states, fake = self.states([DEVKIT, "impeccable@openai-curated-remote"], own=usage, text=usage)
        self.assertEqual(states[DEVKIT], ("enabled", ""))
        self.assertIn(("codex", "full"), fake.lists())

    def test_offline_remote_plugins_are_not_checked_rather_than_missing(self):
        states, fake = self.states([DEVKIT, "impeccable@openai-curated-remote"] + WITHDRAWN, full=OFFLINE)
        for pid in ["impeccable@openai-curated-remote"] + WITHDRAWN:
            self.assertEqual(states[pid], ("unchecked", "remote catalog unreachable"))
        self.assertNotIn("available", [k for _, k, _ in fake.calls])


class ColdCatalogTests(ReaderCase):
    """Both Codex binaries share ~/.codex and its remote catalog: when the whole list timed out for the first, a
    second binary in the same run does not wait for the same cold catalog again."""

    APP = "/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex"

    def test_a_whole_list_that_timed_out_is_read_once_per_run(self):
        fake = FakeCodex(full=TIMEOUT)
        with mock.patch.object(setup, "sh", fake), mock.patch.dict(core.CFG, {"ext": {}}):
            setup.codex_plugins_read("codex")
            app = setup.codex_plugins_read(self.APP)
            states = setup._codex_states([DEVKIT, "impeccable@openai-curated-remote"], app)
        self.assertEqual([k for _, k in fake.lists()].count("full"), 1, fake.lists())
        self.assertEqual(app["full"].problem, "codex plugin list timed out for codex")
        self.assertEqual(states[DEVKIT], ("enabled", ""))  # from the app's own marketplace read
        self.assertEqual(states["impeccable@openai-curated-remote"][0], "unchecked")


class DoctorRowTests(ReaderCase):
    """The rows doctor prints for Codex's plugins, from the team's set and the developer's overlay."""

    def rows(self, overlay=None, **answers):
        fake = FakeCodex(**answers)
        with mock.patch.dict(core.CFG, {"ext": overlay or {}}), mock.patch.object(setup, "sh", fake):
            listed = setup.codex_plugins_read("codex")
            return setup.codex_plugin_check(listed), setup.impeccable_codex_check(listed), fake

    def test_the_team_set_reads_four_of_four_from_the_real_answer(self):
        (_, name, ok, detail, _), (_, _, iok, idetail, _), _ = self.rows()
        self.assertEqual((name, ok, detail), ("plugins", True, "4/4 enabled"))
        self.assertTrue(iok, idetail)

    def test_an_unreadable_list_is_a_warning_never_zero_of_n(self):
        (_, _, ok, detail, fix), (_, _, iok, idetail, _), _ = self.rows(full=TIMEOUT)
        self.assertEqual(ok, setup.DOCTOR_WARN)
        self.assertIn("1/1 enabled", detail)  # devkit's own, from its marketplace alone
        self.assertIn("3 not checked: could not read `codex plugin list`: timed out after 180 s", detail)
        self.assertNotIn("missing", detail)
        self.assertNotIn("dev install", fix)
        self.assertEqual(iok, setup.DOCTOR_WARN)
        self.assertIn("not checked", idetail)

    def test_nothing_read_at_all_gives_no_count(self):
        (_, _, ok, detail, _), _, _ = self.rows(full=TIMEOUT, own=TIMEOUT)
        self.assertEqual(ok, setup.DOCTOR_WARN)
        self.assertNotRegex(detail, r"\d+/\d+")
        self.assertIn("could not read `codex plugin list`", detail)

    def test_offline_the_curated_plugins_are_not_checked_not_missing(self):
        (_, _, ok, detail, _), _, _ = self.rows(full=OFFLINE)
        self.assertEqual(ok, setup.DOCTOR_WARN)
        self.assertIn("not checked: remote catalog unreachable", detail)
        self.assertNotIn("missing", detail)

    def test_withdrawn_plugins_are_a_warning_that_says_dev_ext_remove(self):
        add = [{"kind": "plugin", "agent": "codex", "id": p, "license": "Proprietary (OpenAI)", "why": "w"}
               for p in WITHDRAWN]
        (_, _, ok, detail, fix), _, _ = self.rows({"add": add})
        self.assertEqual(ok, setup.DOCTOR_WARN)
        self.assertIn("4/4 enabled", detail)
        self.assertIn(f"withdrawn from OpenAI's catalog: {', '.join(WITHDRAWN)}", detail)
        self.assertTrue(fix.startswith(f"dev ext remove plugin:codex:{WITHDRAWN[0]} --why "), fix)
        self.assertNotIn("dev install", fix)

    def test_a_plugin_the_catalog_offers_but_codex_lacks_is_missing(self):
        add = [{"kind": "plugin", "agent": "codex", "id": "sites-preview@openai-curated-remote", "license": "x",
                "why": "w"}]
        (_, _, ok, detail, fix), _, _ = self.rows({"add": add})
        self.assertIs(ok, False)
        self.assertIn("missing: sites-preview@openai-curated-remote", detail)
        self.assertEqual(fix, "dev install --only codex")

    def test_the_chatgpt_app_row_reads_the_apps_own_binary(self):
        fake = FakeCodex(full=OFFLINE)
        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
            app = Path(tmp)
            binary = app / "codex"
            binary.write_text("")
            stack.enter_context(mock.patch.dict(core.CFG, {"agents": {"claude": False, "codex": True}, "ext": {}}))
            stack.enter_context(mock.patch.object(setup, "CHATGPT_APP", app))
            stack.enter_context(mock.patch.object(setup, "CHATGPT_CODEX", binary))
            stack.enter_context(mock.patch.object(setup, "_surface_sessions", return_value=[]))
            stack.enter_context(mock.patch.object(setup, "sh", fake))
            (row,) = setup.app_checks(ext.effective_plugin_ids("codex"))
        self.assertEqual(row[:2], ("ChatGPT app", "Codex"))
        self.assertEqual(row[2], setup.DOCTOR_WARN)
        self.assertIn("1/1 plugins enabled", row[3])
        self.assertIn("not checked: remote catalog unreachable", row[3])
        self.assertEqual({b for b, k, _ in fake.calls if k in ("full", "own")}, {str(binary)})


class SetupCodexTests(ReaderCase):
    """`dev install`'s Codex step adds only what Codex's own answer shows missing, and says what it skipped."""

    def install(self, overlay=None, **answers):
        if "own" not in answers:  # devkit's plugin at this checkout's version: current
            own = json.loads(fixture("plugin-list-devkit.json"))
            own["installed"][0]["version"] = core.VERSION
            answers["own"] = (0, json.dumps(own), "")
        fake = FakeCodex(**answers)
        adds = []

        def run(argv, timeout=30, **kw):
            argv = [str(a) for a in argv]
            if argv[1:3] == ["plugin", "add"]:
                adds.append(argv[3])
                return 0, "", ""
            return fake(argv, timeout=timeout)
        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.dict(core.CFG, {"ext": overlay or {}}))
            stack.enter_context(mock.patch.object(setup, "CODEX_HOME", Path(tmp)))
            stack.enter_context(mock.patch.object(core, "have", return_value=True))
            stack.enter_context(mock.patch.object(setup, "sh", side_effect=run))
            for name in ("remove_unselected_mcp", "write_codex_config", "write_codex_profiles", "write_codex_agents",
                         "_extensions"):
                stack.enter_context(mock.patch.object(setup, name))
            stack.enter_context(mock.patch.object(setup, "build_codex_plugin", return_value=Path(tmp) / "market"))
            stack.enter_context(mock.patch.object(setup, "plugin_copy_stale", return_value=False))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                setup.setup_codex()
        return adds, out.getvalue()

    def test_withdrawn_plugins_are_never_added(self):
        add = [{"kind": "plugin", "agent": "codex", "id": p, "license": "x", "why": "w"} for p in WITHDRAWN]
        adds, out = self.install({"add": add})
        self.assertEqual(adds, [])
        self.assertIn("withdrawn from OpenAI's catalog", out)
        self.assertIn(WITHDRAWN[0], out)

    def test_offline_remote_plugins_are_skipped_and_named(self):
        adds, out = self.install(full=OFFLINE)
        self.assertEqual(adds, [])
        self.assertIn("remote catalog unreachable", out)

    def test_an_unreadable_list_adds_nothing(self):
        adds, out = self.install(full=TIMEOUT, own=TIMEOUT)
        self.assertEqual(adds, [])
        self.assertIn("could not read `codex plugin list`", out)

    def test_devkits_plugin_is_current_only_at_this_exact_version(self):
        own = json.loads(fixture("plugin-list-devkit.json"))
        own["installed"][0]["version"] = core.VERSION + ".1"  # contains this version, is not this version
        adds, _ = self.install(own=(0, json.dumps(own), ""))
        self.assertEqual(adds, [DEVKIT])

    def test_a_missing_plugin_is_added(self):
        full = json.loads(fixture("plugin-list.json"))
        full["installed"] = [p for p in full["installed"] if p["pluginId"] != "superpowers@openai-curated-remote"]
        adds, _ = self.install(full=(0, json.dumps(full), ""))
        self.assertEqual(adds, ["superpowers@openai-curated-remote"])


REMOTE = "plugin:codex:impeccable@openai-curated-remote"
ACCOUNT = "plugin:codex:work-pets@openai-curated-remote"


def codex_team(*extra) -> dict:
    plugins = [DEVKIT, "impeccable@openai-curated-remote", *extra]
    return {"claude": {"plugins": [], "meta": {}}, "skills": {"sources": []},
            "codex": {"plugins": plugins, "meta": {p: {"why": "w", "license": "MIT"} for p in plugins}}}


class RemoteAnswerCase(ReaderCase):
    """Codex's plugin cache in a temporary home, and Codex's answer about it remembered as `dev doctor` does."""

    def setUp(self):
        super().setUp()
        self.h = ext.Homes(claude=self.state.parent / ".claude", codex=core.CODEX_HOME,
                           agents_skills=self.state.parent / ".agents" / "skills",
                           skills_share=self.state.parent / "share", claude_json=self.state.parent / ".claude.json",
                           apps=())
        self.lock = self.state / "ext-lock.json"

    def cache(self, pid: str, version: str):
        name, _, market = pid.partition("@")
        d = self.h.codex / "plugins" / "cache" / market / name / version
        d.mkdir(parents=True)
        (d / "SKILL.md").write_text("---\nname: x\n---\n")

    def answer(self, **answers):
        ext.forget_codex_plugin_reads()
        return ext.codex_plugin_list(run=FakeCodex(**answers))

    def rows(self, lock=None, team=None) -> dict:
        rows = ext.status(ext.catalog(team or codex_team(), {}, set()), ext.observe(self.h), lock or {})
        return {r["id"]: r for r in rows}


class AccountTests(RemoteAnswerCase):
    """Plugins Codex installs by default for the ChatGPT account: listed as the account's, never as installed outside
    devkit, but only when Codex's own answer names them at the version in the cache."""

    def test_what_codex_installs_by_default_is_the_accounts_and_the_rest_stays_outside(self):
        for pid, version in (("work-pets@openai-curated-remote", "0.1.6"), ("codex-security@openai-curated-remote",
                                                                            "0.1.34")):
            self.cache(pid, version)
        self.answer()
        by = self.rows()
        self.assertEqual((by[ACCOUNT]["layer"], by[ACCOUNT]["why"], by[ACCOUNT]["drift"]),
                         ("agent", "installed by default for the ChatGPT account", []))
        other = by["plugin:codex:codex-security@openai-curated-remote"]  # AVAILABLE, and not in the catalog
        self.assertEqual((other["layer"], [d["kind"] for d in other["drift"]]), ("outside", ["not-in-catalog"]))

    def test_only_the_version_codex_answered_is_the_accounts(self):
        self.cache("work-pets@openai-curated-remote", "0.1.6")
        self.answer()
        self.assertEqual(self.rows()[ACCOUNT]["layer"], "agent")
        self.cache("work-pets@openai-curated-remote", "0.2.0")  # a newer folder Codex did not name
        self.assertEqual(self.rows()[ACCOUNT]["layer"], "outside")

    def test_without_codexs_answer_nothing_is_the_accounts(self):
        self.cache("work-pets@openai-curated-remote", "0.1.6")
        self.assertEqual(self.rows()[ACCOUNT]["layer"], "outside")
        self.answer()
        self.assertEqual(self.rows()[ACCOUNT]["layer"], "agent")

    def test_observe_starts_no_process(self):
        self.cache("work-pets@openai-curated-remote", "0.1.6")
        self.answer()
        with mock.patch.object(core, "sh", side_effect=AssertionError("observe ran a command")), \
                mock.patch("subprocess.Popen", side_effect=AssertionError("observe started a process")):
            self.assertEqual(ext.observe(self.h)[ACCOUNT].get("app"), "account")

    def test_the_remembered_answer_holds_codexs_remote_plugins_only(self):
        self.answer()
        doc = json.loads(ext.codex_remote_file().read_text())
        self.assertEqual(sorted(doc["plugins"]), sorted(
            f"{n}@openai-curated-remote" for n in ("codex-security", "impeccable", "superpowers", "plugin-management",
                                                   "work-pets", "visualize")))
        self.assertEqual(doc["plugins"]["work-pets@openai-curated-remote"],
                         {"version": "0.1.6", "install_policy": "INSTALLED_BY_DEFAULT"})
        self.assertEqual((doc["codex_version"], doc["remote_unreachable"]), ("0.167.2", False))

    def test_an_offline_answer_keeps_the_last_one_marked_not_current(self):
        self.answer()
        before = json.loads(ext.codex_remote_file().read_text())
        self.answer(full=OFFLINE)
        after = json.loads(ext.codex_remote_file().read_text())
        self.assertEqual(after["plugins"], before["plugins"])
        self.assertTrue(after["remote_unreachable"])

    def test_dev_install_records_no_lock_for_the_accounts_plugins(self):
        self.cache("work-pets@openai-curated-remote", "0.1.6")
        self.answer()
        self.assertEqual(ext.observe(self.h)[ACCOUNT].get("app"), "account")
        ext.record_lock("codex", self.h, t=codex_team(), user={}, path=self.lock)
        self.assertNotIn(ACCOUNT, ext.read_lock(self.lock))
        self.assertEqual(ext.new_app_entries("codex", self.h, t=codex_team(), user={}, path=self.lock), [])


class KeptCurrentTests(RemoteAnswerCase):
    """A remote catalog plugin that Codex updated itself is a change to review, not a fault: doctor warns and names
    it, and `dev ext outdated` reports Codex's own version."""

    LOCKED = {REMOTE: {"pin": "observed", "version": "4.3.1", "sha": ""}}

    def doctor_row(self, rows: dict):
        with mock.patch.object(ext, "current_rows", return_value=list(rows.values())), \
                mock.patch.object(ext, "report_drift", return_value=[]), \
                mock.patch.dict(core.CFG, {"agents": {"claude": True, "codex": True}}):
            return next(r for r in ext.doctor_checks() if r[1] == "vendor plugins match the lock")

    def test_a_codex_without_signature_checks_says_so_and_how_to_upgrade(self):
        self.cache("impeccable@openai-curated-remote", "4.13.8")
        self.answer()  # Codex 0.167.2, as on the PATH of the Mac the fixtures come from
        (drift,) = self.rows(self.LOCKED)[REMOTE]["drift"]
        self.assertEqual(drift["detail"], "4.3.1 → 4.13.8, kept current by Codex; review before accepting; Codex "
                                          "0.167.2 installs remote plugins without a signature check (0.174 and "
                                          "later check it): brew upgrade --cask codex")

    def test_a_plugin_codex_updated_itself_is_a_warning_that_names_the_drift(self):
        self.cache("impeccable@openai-curated-remote", "4.13.8")
        self.answer(version=(0, "codex-cli 0.177.4", ""))  # checks the signature of what it installs
        rows = self.rows(self.LOCKED)
        self.assertEqual(rows[REMOTE]["drift"], [{"kind": "kept-current", "from": "4.3.1", "to": "4.13.8",
                                                  "detail": "4.3.1 → 4.13.8, kept current by Codex; review before "
                                                            "accepting"}])
        _, _, ok, detail, fix = self.doctor_row(rows)
        self.assertEqual(ok, setup.DOCTOR_WARN)
        self.assertIn("impeccable (codex): 4.3.1 → 4.13.8, kept current by Codex", detail)
        self.assertIn("dev ext update <name> --apply", fix)
        self.assertIn("4.3.1 → 4.13.8, kept current by Codex", ext.drift_text(list(rows.values())))

    def test_offline_the_drift_is_not_checked(self):
        self.cache("impeccable@openai-curated-remote", "4.13.8")
        self.answer()
        self.answer(full=OFFLINE)
        (drift,) = self.rows(self.LOCKED)[REMOTE]["drift"]
        self.assertTrue(drift["detail"].startswith("4.3.1 → 4.13.8, not checked: remote catalog unreachable"), drift)
        self.assertNotIn(ext.KEPT_CURRENT, drift["detail"])

    def test_a_version_codex_did_not_report_is_still_a_change_outside_devkit(self):
        self.cache("impeccable@openai-curated-remote", "4.13.8")
        self.answer()
        self.assertEqual([d["kind"] for d in self.rows(self.LOCKED)[REMOTE]["drift"]], ["kept-current"])
        self.cache("impeccable@openai-curated-remote", "4.13.9")  # a newer folder Codex did not name
        rows = self.rows(self.LOCKED)
        self.assertEqual([d["kind"] for d in rows[REMOTE]["drift"]], ["changed"])
        self.assertIs(self.doctor_row(rows)[2], False)


class OutdatedTests(RemoteAnswerCase):
    def outdated(self, **answers):
        self.cache("impeccable@openai-curated-remote", "4.13.8")
        cat = ext.catalog(codex_team("sites-preview@openai-curated-remote", *WITHDRAWN), {}, set())
        rows = ext.outdated(cat, ext.Upstream(run=FakeCodex(**answers)), agent="codex", observed=ext.observe(self.h))
        return {r["id"]: r for r in rows}

    def test_codexs_remote_plugins_are_current_at_codexs_own_version(self):
        row = self.outdated()[REMOTE]
        self.assertEqual((row["status"], row["latest"], row["label"]), ("current", "4.13.8", "kept current by Codex"))

    def test_a_plugin_gone_from_the_catalog_is_named_withdrawn(self):
        rows = self.outdated()
        for pid in WITHDRAWN:
            row = rows[f"plugin:codex:{pid}"]
            self.assertEqual(row["status"], "withdrawn")
            self.assertIn(f"dev ext remove plugin:codex:{pid}", row["reason"])
        self.assertEqual(rows["plugin:codex:sites-preview@openai-curated-remote"]["status"], "not-comparable")
        lines = ext.outdated_lines(list(rows.values()))
        self.assertIn("finances (codex plugin) is withdrawn from OpenAI's catalog: dev ext remove "
                      "plugin:codex:finances@openai-curated-remote --why \"withdrawn from OpenAI's catalog\"", lines)
        self.assertIn("1 up to date (1 kept current by Codex)", lines)

    def test_offline_remote_plugins_are_not_checked(self):
        row = self.outdated(full=OFFLINE)[REMOTE]
        self.assertEqual((row["status"], row["reason"]), ("unchecked", "remote catalog unreachable"))

    def exit_code(self, rows: dict) -> tuple:
        with mock.patch.object(ext, "catalog"), mock.patch.object(ext, "outdated", return_value=list(rows.values())), \
                mock.patch.object(ext, "upstream"), contextlib.redirect_stdout(io.StringIO()) as out:
            return ext.cmd_outdated(types.SimpleNamespace(name=None, agent=None, json=False)), out.getvalue()

    def test_what_has_no_version_to_compare_by_design_is_no_failure(self):
        market = self.h.claude / "plugins" / "marketplaces" / "claude-plugins-official"
        (market / ".claude-plugin").mkdir(parents=True)
        (market / ".claude-plugin" / "marketplace.json").write_text(json.dumps(
            {"plugins": [{"name": "frontend-design", "source": "./plugins/frontend-design"}]}))  # no plugin.json
        pid = "frontend-design@claude-plugins-official"
        team = codex_team("sites-preview@openai-curated-remote")  # not installed in Codex: doctor's business
        team["claude"] = {"plugins": [pid], "meta": {pid: {"why": "w", "license": "Apache-2.0"}}}
        self.cache("impeccable@openai-curated-remote", "4.13.8")
        up = ext.Upstream(run=FakeCodex(), h=self.h)
        rows = {r["id"]: r for r in ext.outdated(ext.catalog(team, {}, set()), up, observed=ext.observe(self.h))}
        self.assertEqual({rid: r["status"] for rid, r in rows.items()},
                         {REMOTE: "current", f"plugin:claude:{pid}": "not-comparable",
                          "plugin:codex:sites-preview@openai-curated-remote": "not-comparable"})
        rc, out = self.exit_code(rows)
        self.assertEqual(rc, 0, out)
        self.assertIn("2 not comparable: frontend-design (claude): the claude-plugins-official marketplace copy "
                      "gives no version for frontend-design", out)
        ext.forget_codex_plugin_reads()  # Codex cannot answer now: that upstream could not be checked
        rows = {r["id"]: r for r in ext.outdated(ext.catalog(team, {}, set()), ext.Upstream(
            run=FakeCodex(full=TIMEOUT), h=self.h), observed=ext.observe(self.h))}
        self.assertEqual(rows[REMOTE]["status"], "unchecked")
        self.assertEqual(self.exit_code(rows)[0], 1)

    def test_a_withdrawn_plugin_makes_the_command_exit_1(self):
        rows = self.outdated()
        with mock.patch.object(ext, "catalog"), mock.patch.object(ext, "outdated", return_value=list(rows.values())), \
                mock.patch.object(ext, "upstream"), contextlib.redirect_stdout(io.StringIO()) as out:
            rc = ext.cmd_outdated(types.SimpleNamespace(name=None, agent="codex", json=False))
        self.assertEqual(rc, 1)
        self.assertIn("withdrawn from OpenAI's catalog", out.getvalue())


if __name__ == "__main__":
    unittest.main()
