# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""The Codex models devkit writes (lib/devkit/setup.py, resolve_codex_model): config/codex/config.json names the
preferred models, and model_fallbacks lists, in order, what to write when the account does not show a preferred one.
The account here is the one `codex app-server`'s model/list described on 2026-12-11 (Codex 0.167.0, a free plan): it
shows gpt-6-luna and gpt-5.6-luna, not gpt-6-astra, which the deep and review profiles and review_model prefer.
devkit writes only models the account shows, says what it wrote instead, keeps the preferred names when the list was
not read, and never writes the developer's own model. Run: python3 -m unittest tests.test_setup_codex_models -v"""
import contextlib
import io
import json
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

from devkit import codexrpc, core, setup  # noqa: E402

LISTED = ["gpt-6-luna", "gpt-5.6-luna"]  # model/list on this account, hidden models left out
FALLBACKS = {"gpt-6-astra": ["gpt-6.2-astra", "gpt-6.2-sol", "gpt-6-luna"]}


class ResolverTests(unittest.TestCase):
    def test_a_model_the_account_shows_is_written_as_preferred(self):
        self.assertEqual(setup.resolve_codex_model("gpt-6-luna", LISTED, FALLBACKS), ("gpt-6-luna", ""))

    def test_a_model_the_account_lacks_gets_its_first_listed_fallback_and_a_note(self):
        model, note = setup.resolve_codex_model("gpt-6-astra", LISTED, FALLBACKS)
        self.assertEqual(model, "gpt-6-luna")
        self.assertEqual(note, "gpt-6-astra is not on this account; wrote gpt-6-luna instead (model_fallbacks)")
        model, _ = setup.resolve_codex_model("gpt-6-astra", ["gpt-6.2-sol", "gpt-6-luna"], FALLBACKS)
        self.assertEqual(model, "gpt-6.2-sol")  # the fallbacks' order, not the list's

    def test_no_listed_fallback_keeps_the_preferred_model_and_warns(self):
        model, note = setup.resolve_codex_model("gpt-6-astra", ["gpt-5.6-luna"], FALLBACKS)
        self.assertEqual(model, "gpt-6-astra")
        self.assertIn("no model in model_fallbacks is either", note)

    def test_an_unread_list_keeps_the_preferred_model_and_says_it_was_not_checked(self):
        model, note = setup.resolve_codex_model("gpt-6-astra", None, FALLBACKS)
        self.assertEqual(model, "gpt-6-astra")
        self.assertIn("not checked", note)


class FakeRPC:
    """The app-server calls write_codex_config makes, with the account's visible models."""

    def __init__(self, listed):
        self.listed, self.edits = listed, []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def visible_models(self):
        if self.listed is None:
            raise codexrpc.CodexError("model/list: no answer")
        return list(self.listed)

    def write(self, edits, reload=True):
        self.edits += edits

    def trust_hooks(self, *a):
        return 0

    def hooks(self, cwd):
        return []


class WriterTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.codex = Path(tmp.name) / ".codex"
        self.codex.mkdir()
        self.state = Path(tmp.name) / "state"
        for p in (mock.patch.object(setup, "CODEX_HOME", self.codex), mock.patch.object(setup, "STATE", self.state),
                  mock.patch.object(core, "STATE", self.state)):
            p.start()
            self.addCleanup(p.stop)

    def profiles(self, listed):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            setup.write_codex_profiles(setup.load_conf("codex/config.json"), listed)
        return {n: (self.codex / f"{n}.config.toml").read_text() for n in ("fast", "deep", "review")}, out.getvalue()

    def test_profiles_get_a_model_the_account_shows_and_say_so(self):
        files, out = self.profiles(LISTED)
        self.assertIn('model = "gpt-6-luna"', files["deep"])
        self.assertIn('model = "gpt-6-luna"', files["review"])
        self.assertIn('review_model = "gpt-6-luna"', files["review"])
        self.assertNotIn("gpt-6-astra", files["deep"] + files["review"])
        self.assertIn("deep.model: gpt-6-astra is not on this account; wrote gpt-6-luna instead (model_fallbacks)", out)

    def test_profiles_keep_the_preferred_models_when_the_list_was_not_read(self):
        files, out = self.profiles(None)
        self.assertIn('model = "gpt-6-astra"', files["deep"])
        self.assertIn("not checked", out)

    def test_review_model_is_written_from_the_accounts_models_and_recorded(self):
        rpc = FakeRPC(LISTED)
        with mock.patch.object(codexrpc, "CodexRPC", return_value=rpc), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            listed = setup.write_codex_config()
        self.assertEqual(listed, LISTED)
        written = {k: v for k, v, _ in rpc.edits}
        self.assertEqual(written["review_model"], "gpt-6-luna")
        self.assertNotIn("model", written)  # the developer's own model is never written
        self.assertIn("review_model: gpt-6-astra is not on this account; wrote gpt-6-luna instead", out.getvalue())
        rec = json.loads((self.state / "codex-models.json").read_text())
        self.assertEqual(rec["review_model"], {"preferred": "gpt-6-astra", "written": "gpt-6-luna"})

    def test_review_model_stays_preferred_when_the_list_was_not_read(self):
        rpc = FakeRPC(None)
        with mock.patch.object(codexrpc, "CodexRPC", return_value=rpc), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            listed = setup.write_codex_config()
        self.assertIsNone(listed)
        self.assertEqual({k: v for k, v, _ in rpc.edits}["review_model"], "gpt-6-astra")
        self.assertIn("not checked", out.getvalue())


class DoctorRowTests(unittest.TestCase):
    """What `codex app-server` config/read returns after `dev install` on this account: devkit's settings with the
    fallback review model, and the developer's own model, which the account does not show."""

    CFG = {"approval_policy": "never", "sandbox_mode": "danger-full-access", "project_doc_max_bytes": 131072,
           "review_model": "gpt-6-luna", "model": "gpt-6-astra"}

    def rows(self, cfg, listed):
        return {r[1]: r[2:4] for r in setup.codex_model_checks(cfg, listed, setup.load_conf("codex/config.json"))}

    def test_doctor_compares_the_resolved_models_not_the_defaults(self):
        rows = self.rows(self.CFG, LISTED)
        self.assertIs(rows["approval/sandbox"][0], True)
        self.assertEqual(rows["review model available"],
                         (True, "review_model=gpt-6-luna (gpt-6-astra is not on this account; model_fallbacks)"))
        self.assertIs(rows["profile models available"][0], True)
        self.assertIn("deep=gpt-6-luna", rows["profile models available"][1])

    def test_the_developers_own_model_the_account_lacks_is_a_warning(self):
        ok, detail = self.rows(self.CFG, LISTED)["your Codex model available"]
        self.assertEqual(ok, setup.DOCTOR_WARN)
        self.assertIn("gpt-6-astra", detail)

    def test_a_review_model_other_than_the_resolved_one_fails(self):
        ok, detail = self.rows({**self.CFG, "review_model": "gpt-6-astra"}, LISTED)["review model available"]
        self.assertIs(ok, False)
        self.assertIn("gpt-6-luna", detail)

    def test_an_unread_model_list_is_not_checked(self):
        rows = self.rows(self.CFG, None)
        self.assertEqual(rows["review model available"][0], setup.DOCTOR_WARN)
        self.assertIn("not checked", rows["review model available"][1])


if __name__ == "__main__":
    unittest.main()
