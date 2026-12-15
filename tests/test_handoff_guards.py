# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# The handoff repository's guards: no devkit path commits or pushes a team policy file no Mac could load, or a file
# over the size a handoff file may have. On a case-insensitive Mac, policy/audit.json is also read from
# Policy/audit.json or policy/AUDIT.json, so the guards check a policy file under any letter case; and
# `dev handoff-import` commits through the one handoff committer (cli._commit_handoff) instead of its own
# `git add -A`. The repositories live in a temporary folder (tests/test_work.py's TwoMacs); no network, no
# background sync.
#
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_handoff_guards
import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS.parent / "lib"))
sys.path.insert(0, str(TESTS))

import _hermetic  # noqa: E402

_hermetic.activate()

from devkit import audit, cli, gc, migrate, work  # noqa: E402
from test_work import TwoMacs, _git  # noqa: E402

TOKEN = "ghp_" + "Z9y8X7w6V5u4T3s2R1q0P9o8N7m6L5k4J3i2"
README = "---\nkind: initiative\ntitle: Payments\n---\n# Payments\n"


def _history(remote: Path) -> str:
    return subprocess.run(["git", "-C", str(remote), "log", "--all", "-p"], capture_output=True, text=True,
                          timeout=60).stdout


def _tracked(root: Path, rev: str = "HEAD") -> list:
    return _git(root, "ls-tree", "-r", "--name-only", rev).splitlines()


class LetterCaseTests(unittest.TestCase):
    # The team policy is policy/audit.json and policy/progress.json; macOS opens them under any letter case
    CASES = (("POLICY/audit.json", '{"redact": ' + json.dumps(TOKEN), "is not valid JSON"),
             ("Policy/progress.json", "{", "is not valid JSON"),
             ("policy/AUDIT.json", json.dumps({"Redact": {"extra": [TOKEN]}}), "has an unknown key"),
             ("policy/audit.JSON", json.dumps({"redact": {"extra": [TOKEN]}, "audit.redact": 1}),
              "has an unknown key"))

    def test_a_raw_commit_of_a_broken_policy_under_another_letter_case_is_never_pushed(self):
        # The push check read only paths spelled policy/<name>.json and checked the audit section only for the name
        # audit.json, so a raw commit of Policy/audit.json, or of a policy/AUDIT.json with an unknown key, was pushed,
        # and every case-insensitive Mac then loaded it as its team policy and withheld all text
        for rel, body, why in self.CASES:
            with self.subTest(path=rel), TwoMacs() as m:
                remote = m.base / "remote.git"
                f = m.here / rel
                f.parent.mkdir(parents=True)
                f.write_bytes(body.encode())
                _git(m.here, "add", "-A")
                _git(m.here, "commit", "-qm", "a raw commit")
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    self.assertEqual(cli.commit_push(quiet=False, urgent=True), "failed")
                self.assertEqual(_tracked(remote, "main"), [])
                self.assertNotIn(TOKEN, _history(remote))
                for said in (f"{rel} (commit ", why, "git reset --soft @{u}"):
                    self.assertIn(said, err.getvalue())
                self.assertNotIn(TOKEN, err.getvalue())

    def test_an_uncommitted_broken_policy_under_another_letter_case_is_held_and_the_rest_is_pushed(self):
        # The sync's hold listed only policy/<name>.json, so its git add -A committed Policy/audit.json and the push
        # (which now refuses it) stopped every later sync; it is held like policy/audit.json, and the rest is pushed
        for rel, body, why in self.CASES:
            with self.subTest(path=rel), TwoMacs() as m:
                remote = m.base / "remote.git"
                f = m.here / rel
                f.parent.mkdir(parents=True)
                f.write_bytes(body.encode())
                (m.here / "other.md").write_text("pushed beside the hold\n")
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    self.assertEqual(cli.commit_push(quiet=False, urgent=True), "pushed")
                self.assertEqual(_tracked(remote, "main"), ["other.md"])
                self.assertNotIn(TOKEN, _history(remote))
                self.assertEqual([(h["path"], h["why"].split(":")[0][:len(why)]) for h in work.held_policies()],
                                 [(rel, why)])
                self.assertFalse(f.exists())
                self.assertIn(rel, err.getvalue())
                # the check is about what no Mac could load, not the spelling: once repaired, the file is published
                good = json.dumps({"redact": {"extra": ["acmetok-[a-z0-9]{14}"]}}) if "audit" in rel.lower() else "{}"
                f.write_text(good)
                self.assertEqual(cli.commit_push(quiet=True, urgent=True), "pushed")
                self.assertEqual(_git(remote, "show", f"main:{rel}"), good)


class ImportCommitTests(unittest.TestCase):
    def importing(self, m, staging):
        stack = contextlib.ExitStack()
        stack.enter_context(mock.patch.object(migrate, "HANDOFF", m.here))
        stack.enter_context(mock.patch.object(migrate, "NOTES", m.here / "projects"))
        stack.enter_context(mock.patch.object(gc, "LOGDIR", m.here / "log"))
        Path(staging, "README.md").write_text(README)
        return stack

    def test_an_import_never_commits_a_file_over_the_size_a_handoff_file_may_have(self):
        # migrate staged the whole handoff with its own git add -A, which had no size hold: a file GitHub refuses
        # was committed, and every later push of every Mac failed. It commits through cli._commit_handoff now:
        # the file stays on this Mac, recorded, and the import's commit keeps its own message.
        with TwoMacs() as m, tempfile.TemporaryDirectory() as staging, self.importing(m, staging), \
                mock.patch.object(audit, "PUBLISH_LIMIT", 4096):
            big = m.here / "plans" / "dump.bin"
            big.parent.mkdir(parents=True)
            big.write_bytes(b"x" * 8192)
            err = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                self.assertEqual(migrate.run(Path(staging), "payments"), 0)
            committed = _git(m.here, "show", "--name-only", "--format=", "HEAD").splitlines()
            self.assertIn("initiatives/payments/README.md", committed)
            self.assertNotIn("plans/dump.bin", _tracked(m.here))
            self.assertTrue(big.exists())
            self.assertTrue(_git(m.here, "log", "-1", "--format=%s").startswith("import initiative payments"))
            blocked = [(r["target"], r["severity"]) for r in audit.query()
                       if r["action"] == "handoff.push" and r["outcome"] == "blocked"]
            self.assertEqual(blocked, [("plans/dump.bin", "critical")])
            self.assertIn("plans/dump.bin", err.getvalue())

    def test_an_import_never_commits_a_broken_policy_under_another_letter_case(self):
        with TwoMacs() as m, tempfile.TemporaryDirectory() as staging, self.importing(m, staging):
            f = m.here / "Policy" / "audit.json"
            f.parent.mkdir(parents=True)
            f.write_text('{"redact": ' + json.dumps(TOKEN))
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(migrate.run(Path(staging), "payments"), 0)
            self.assertIn("initiatives/payments/README.md", _tracked(m.here))
            self.assertNotIn("Policy/audit.json", _tracked(m.here))
            self.assertEqual([h["path"] for h in work.held_policies()], ["Policy/audit.json"])

    def test_an_import_with_the_handoff_busy_commits_nothing_and_says_dev_sync_will(self):
        # busy, the import committed anyway without the lock, leaving out only the changed policy files: it raced a
        # sync, and an oversized file rode along. It leaves its files for dev sync, which runs every guard.
        @contextlib.contextmanager
        def busy(*_a, **_k):
            yield False

        with TwoMacs() as m, tempfile.TemporaryDirectory() as staging, self.importing(m, staging):
            head = _git(m.here, "rev-parse", "HEAD")
            err = io.StringIO()
            with mock.patch.object(work, "_repo_lock", busy), contextlib.redirect_stdout(io.StringIO()), \
                    contextlib.redirect_stderr(err):
                self.assertEqual(migrate.run(Path(staging), "payments"), 0)
            self.assertEqual(_git(m.here, "rev-parse", "HEAD"), head)
            self.assertTrue((m.here / "initiatives" / "payments" / "README.md").exists())
            self.assertIn("dev sync", err.getvalue())

    def test_an_imported_document_never_lands_outside_the_initiatives_docs_folder(self):
        # docs.txt names each document as <repo>/<path>, and the path was joined as it was given: four ../ reached
        # the team policy, and more ../ wrote anywhere this Mac's user can
        with TwoMacs() as m, tempfile.TemporaryDirectory() as staging, self.importing(m, staging):
            Path(staging, "README.md").write_text(README.replace("title: Payments\n",
                                                                 "title: Payments\nsource: [acme/legacy@" + "a" * 40
                                                                 + "]\n"))
            Path(staging, "docs.txt").write_text("legacy/../../../../policy/audit.json\nlegacy/../../../../../outside.md\n"
                                                 "legacy/docs/guide.md\n")
            fetched = mock.patch.object(migrate, "_fetch", lambda repo, sha, path: b'{"redact": ')
            err = io.StringIO()
            with fetched, contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                self.assertEqual(migrate.run(Path(staging), "payments"), 0)
            self.assertFalse((m.here / "policy" / "audit.json").exists())
            self.assertFalse((m.here.parent / "outside.md").exists())
            self.assertTrue((m.here / "initiatives" / "payments" / "docs" / "legacy" / "docs" / "guide.md").exists())
            self.assertIn("../../../../policy/audit.json", err.getvalue())


if __name__ == "__main__":
    unittest.main()
