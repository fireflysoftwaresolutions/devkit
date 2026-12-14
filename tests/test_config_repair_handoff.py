# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""`dev install` creating the handoff repository (lib/devkit/setup.py, setup_handoff): its first commit goes through
the handoff's one committer (cli._commit_handoff), so a team policy file no Mac could load and a file over the size a
handoff file may have stay out of it, as they do from every `dev sync`. GitHub is a bare repository in a temporary
folder (git's url.insteadOf), and gh is the suite's stand-in.
Run: python3 -m unittest tests.test_config_repair_handoff"""
import contextlib
import io
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import _hermetic  # noqa: E402

_hermetic.activate()  # a run of this module alone gets the suite's temporary home too
sys.path.insert(0, str(ROOT / "lib"))

from devkit import audit, core, setup, work  # noqa: E402


def _git(root: Path, *args) -> str:
    rc, out, err = core.sh(["git", "-C", str(root), *args])
    if rc != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {err or out}")
    return out


class NewHandoffRepositoryTests(unittest.TestCase):
    def test_the_first_commit_leaves_out_a_broken_policy_and_an_oversized_file(self):
        base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, base, True)
        root = base / ".handoff"  # a folder with files in it, not yet a repository
        (root / "policy").mkdir(parents=True)
        (root / "policy" / "team.json").write_text("{not json")
        (root / "notes.bin").write_bytes(b"x" * 128 * 1024)
        remote = base / "remote.git"
        _git(base, "init", "-q", "--bare", "-b", "main", str(remote))
        gitconfig = base / "gitconfig"
        gitconfig.write_text(f'[user]\n\tname = Ana Dev\n\temail = ana@example.com\n'
                             f'[url "{remote.as_uri()}"]\n\tinsteadOf = https://github.com/ana/handoff.git\n')
        with mock.patch.object(setup, "HANDOFF", root), mock.patch.object(work, "HANDOFF", root), \
                mock.patch.object(core, "HANDOFF", root), mock.patch.object(core, "STATE", base / "state"), \
                mock.patch.object(audit, "AUDIT", base / "audit"), \
                mock.patch.object(audit, "PUBLISH_LIMIT", 64 * 1024), \
                mock.patch.object(audit, "policy_file", lambda: base / "no-policy.json"), \
                mock.patch.object(core, "handoff_repo", lambda: "ana/handoff"), \
                mock.patch.dict(core.GIT_ENV, {"GIT_CONFIG_GLOBAL": str(gitconfig)}), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            setup.setup_handoff()
        pushed = _git(remote, "ls-tree", "-r", "--name-only", "main").splitlines()
        self.assertIn("README.md", pushed)  # the template's files are committed and pushed
        self.assertIn("projects/.gitkeep", pushed)
        self.assertNotIn("policy/team.json", pushed)
        self.assertNotIn("notes.bin", pushed)
        self.assertTrue((root / "notes.bin").is_file())  # held: it stays on this Mac

    def test_the_first_push_holds_a_commit_that_publishes_a_broken_policy(self):
        # a commit made outside the one committer (an older devkit, a raw git commit) holds a policy file no Mac could
        # load: the first push refuses it, as every dev sync push does, and says which file
        base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, base, True)
        root = base / ".handoff"
        (root / "policy").mkdir(parents=True)
        (root / "policy" / "team.json").write_text("{not json")
        remote = base / "remote.git"
        _git(base, "init", "-q", "--bare", "-b", "main", str(remote))
        gitconfig = base / "gitconfig"
        gitconfig.write_text(f'[user]\n\tname = Ana Dev\n\temail = ana@example.com\n'
                             f'[url "{remote.as_uri()}"]\n\tinsteadOf = https://github.com/ana/handoff.git\n')

        def raw_commit(repo, st, quiet=True):
            _git(repo, "add", "-A")
            _git(repo, "commit", "-q", "-m", "raw commit")

        out = io.StringIO()
        with mock.patch.object(setup, "HANDOFF", root), mock.patch.object(work, "HANDOFF", root), \
                mock.patch.object(core, "HANDOFF", root), mock.patch.object(core, "STATE", base / "state"), \
                mock.patch.object(audit, "AUDIT", base / "audit"), \
                mock.patch.object(audit, "policy_file", lambda: base / "no-policy.json"), \
                mock.patch.object(core, "handoff_repo", lambda: "ana/handoff"), \
                mock.patch.dict(core.GIT_ENV, {"GIT_CONFIG_GLOBAL": str(gitconfig)}), \
                mock.patch("devkit.cli._commit_handoff", raw_commit), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            setup.setup_handoff()
        rc, _, _ = core.sh(["git", "-C", str(remote), "rev-parse", "-q", "--verify", "main"])
        self.assertNotEqual(rc, 0, "the commit holding the broken policy was pushed")
        self.assertIn("policy/team.json", out.getvalue())


if __name__ == "__main__":
    unittest.main()
