# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""`dev install` and the handoff repository it finds on this Mac."""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)

from devkit import audit, core, setup, work  # noqa: E402


def _git(root: Path, *args) -> str:
    rc, out, err = core.sh(["git", "-C", str(root), *args])
    if rc != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {err or out}")
    return out


class HandoffSetupTests(unittest.TestCase):
    # A rebase left stopped blocks every later sync of the handoff repository; `dev install` is what a person runs
    # when devkit seems broken, so it ends the rebase too.
    def test_dev_install_aborts_a_rebase_left_stopped_in_the_handoff_repository(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        root = base / ".handoff"
        _git(base, "init", "-q", "-b", "main", str(root))
        _git(root, "config", "user.name", "Ana Dev")
        _git(root, "config", "user.email", "ana@example.com")
        note = root / "notes.md"

        def commit(text):
            note.write_text(text)
            _git(root, "add", "notes.md")
            _git(root, "commit", "-q", "-m", text.strip())

        commit("start\n")
        _git(root, "switch", "-q", "-c", "other")
        commit("their words\n")
        _git(root, "switch", "-q", "main")
        commit("our words\n")
        self.assertNotEqual(core.git(root, "rebase", "other")[0], 0)  # stops on the conflict in notes.md
        self.assertTrue((root / ".git" / "rebase-merge").exists())
        out = io.StringIO()
        with mock.patch.object(setup, "HANDOFF", root), mock.patch.object(work, "HANDOFF", root), \
                mock.patch.object(core, "STATE", base / "state"), mock.patch.object(audit, "AUDIT", base / "audit"), \
                mock.patch.object(audit, "policy_file", lambda: base / "no-policy.json"), \
                mock.patch.object(core, "handoff_repo", lambda: "ana/handoff"), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            setup.setup_handoff()
            recs = audit.query(days=1, action="handoff.rebase-aborted")
        self.assertFalse((root / ".git" / "rebase-merge").exists())
        self.assertEqual((_git(root, "branch", "--show-current"), note.read_text()), ("main", "our words\n"))
        self.assertIn("aborted a rebase of the handoff repository that was left stopped", out.getvalue())
        self.assertEqual([(r["outcome"], r["target"]) for r in recs], [("blocked", "notes.md")])

    def joined(self, local=None, visibility="PRIVATE", reachable=True):
        """`dev install` on a Mac whose team already has the handoff repository ana/handoff, holding README.md and a
        note; `local`: the files this Mac's folder has already. -> (its folder, the bare remote, what was printed)"""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        remote, seed, root = base / "remote.git", base / "seed", base / ".handoff"
        _git(base, "init", "-q", "--bare", "-b", "main", str(remote))
        _git(base, "clone", "-q", str(remote), str(seed))
        (seed / "projects").mkdir()
        (seed / "README.md").write_text("theirs\n")
        (seed / "projects" / "api.md").write_text("the team's note\n")
        _git(seed, "add", "-A")
        _git(seed, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "start")
        _git(seed, "push", "-q", "origin", "HEAD:main")
        for name, text in (local or {}).items():
            root.mkdir(exist_ok=True)
            (root / name).write_text(text)

        def sh(args, **kw):  # GitHub's answers; a clone comes from the bare repository
            if args[:3] == ["gh", "repo", "view"]:
                return 0, '{"name": "handoff", "visibility": "%s"}' % visibility, ""
            if args[:3] == ["gh", "repo", "clone"]:
                return core.sh(["git", "clone", "-q", str(remote), args[4]])
            raise AssertionError(args)
        out = io.StringIO()
        config = base / "gitconfig"  # the address on GitHub leads to the bare repository: no test reaches the network
        config.write_text(f'[url "{remote}"]\n\tinsteadOf = https://github.com/ana/handoff.git\n[user]\n\tname = Ana Dev\n'
                          "\temail = ana@example.com\n")
        env = {"GIT_CONFIG_GLOBAL": str(config)}
        if not reachable:
            remote.rename(base / "gone.git")
        with mock.patch.object(setup, "HANDOFF", root), mock.patch.object(work, "HANDOFF", root), \
                mock.patch.object(core, "STATE", base / "state"), mock.patch.object(audit, "AUDIT", base / "audit"), \
                mock.patch.object(audit, "policy_file", lambda: base / "no-policy.json"), \
                mock.patch.object(core, "handoff_repo", lambda: "ana/handoff"), mock.patch.object(setup, "sh", sh), \
                mock.patch.dict(core.GIT_ENV, env), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(io.StringIO()):
            setup.setup_handoff()
        return root, remote, out.getvalue()

    def test_a_folder_with_files_joins_the_teams_repository_and_deletes_nothing_of_it(self):
        root, remote, out = self.joined({"README.md": "mine\n", "draft.md": "a draft\n"})
        self.assertEqual(_git(remote, "show", "main:projects/api.md"), "the team's note", out)
        self.assertEqual((root / "projects" / "api.md").read_text(), "the team's note\n")
        self.assertEqual((root / "README.md").read_text(), "mine\n", "this Mac's words are kept")
        self.assertEqual(_git(remote, "show", "main:draft.md"), "a draft")

    def test_a_team_repository_that_cannot_be_read_gets_no_history_of_its_own(self):
        root, _, out = self.joined({"draft.md": "a draft\n"}, reachable=False)
        self.assertIn("could not read ana/handoff", out)
        self.assertEqual([f.name for f in root.iterdir()], ["draft.md"], "the next run starts from the same folder")

    def test_a_public_repository_never_gets_the_notes(self):
        root, remote, out = self.joined({"draft.md": "a draft\n"}, visibility="PUBLIC")
        self.assertIn("ana/handoff is public", out)
        self.assertNotIn("draft.md", _git(remote, "ls-tree", "--name-only", "main"))
        self.assertEqual((root / "draft.md").read_text(), "a draft\n")
        self.assertFalse((root / ".git").exists())

    def test_a_new_mac_clones_a_private_repository(self):
        root, _, out = self.joined()
        self.assertEqual((root / "projects" / "api.md").read_text(), "the team's note\n", out)

    # `dev update` runs `dev install`, so an older handoff repository gets the rules a newer devkit adds: the month's
    # activity log (log/) merges as a union like the session logs, and so do the rules themselves. Lines already in
    # the file stay as they are, in their order: two Macs that upgrade only ever add lines at the end.
    def test_dev_install_adds_the_missing_merge_rules_to_an_older_handoff_repository(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name) / ".handoff"
        _git(Path(tmp.name), "init", "-q", "-b", "main", str(root))
        older = ("*.pdf binary\n# devkit: safe merges between machines and developers\nsessions/** merge=union\n"
                 "presence/*.json merge=ours\nPROJECTS.md merge=ours\nTASKS.md merge=ours\nACTIVITY.md merge=ours\n"
                 "registry.json merge=ours\n")  # a person's rule, then what devkit 26.11.14 and older wrote
        (root / ".gitattributes").write_text(older)
        with mock.patch.object(setup, "HANDOFF", root):
            setup.handoff_merge_rules()
            once = (root / ".gitattributes").read_text()
            setup.handoff_merge_rules()
        merge = _git(root, "check-attr", "merge", "--", "log/2026-11.md", "sessions/acme/api/2026-11.md",
                     ".gitattributes", "PROJECTS.md", "a.pdf")
        self.assertEqual(merge.splitlines(), ["log/2026-11.md: merge: union",
                                              "sessions/acme/api/2026-11.md: merge: union",
                                              ".gitattributes: merge: union", "PROJECTS.md: merge: ours",
                                              "a.pdf: merge: unset"])
        self.assertTrue(once.startswith(older), once)
        self.assertEqual((root / ".gitattributes").read_text(), once)
        self.assertEqual(_git(root, "config", "merge.ours.driver"), "true")

    # devkit keeps each Mac's projects map (registry.json) in its state folder: a new handoff repository gets no merge
    # rule for it, and an older one keeps the rule it has.
    def test_a_new_handoff_repository_gets_no_merge_rule_for_registry_json(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name) / ".handoff"
        _git(Path(tmp.name), "init", "-q", "-b", "main", str(root))
        with mock.patch.object(setup, "HANDOFF", root):
            setup.handoff_merge_rules()
        self.assertEqual(_git(root, "check-attr", "merge", "--", "registry.json", "TASKS.md").splitlines(),
                         ["registry.json: merge: unspecified", "TASKS.md: merge: ours"])


if __name__ == "__main__":
    unittest.main()
