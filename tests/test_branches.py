# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
#
# The branch map (spec P-fy3bwa0pshk, R7, R8 and R11): one row per local branch, and the views that show it (the
# handoff note's generated block, `dev status`, `dev overview`, `dev branch ls` and the session-start context line).
# Branch backups (R1 to R4): `dev backup`, `dev branch embargo` and the automatic backup of `dev sync`. A branch
# reaches the remote only when the push starts no CI run, fast-forward, off the default branch, without an embargo
# and after the secret scan; anything else leaves it here with the reason and the fix. (The backup tests live here.)
#
# Offline: temporary repositories with a local bare "origin" (the GitHub URL is rewritten to it with insteadOf), and
# for the backups gh replaced by a runner that answers "no pull request". devkit's state, handoff repository, audit
# trail and work items live in a temp folder; the audit is the real audit.record. Nothing reaches a real remote,
# GitHub or devkit's real state. Run: python3 -m unittest tests.test_branches -v
import argparse
import contextlib
import io
import json
import os
import secrets
import string
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402

_hermetic.activate()  # a probe that imports this module by path gets the suite's temporary home too

from devkit import audit, backup, branches, canary, cli, core, crew, delivery, gitx, notes, progress, registry, work  # noqa: E402,E501

GITHUB_URL = "https://github.com/acme/widget.git"
PID = "acme/widget"
HOUR = 3600
ISOLATE = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "Ana Dev",
           "GIT_AUTHOR_EMAIL": "ana@example.com", "GIT_COMMITTER_NAME": "Ana Dev",
           "GIT_COMMITTER_EMAIL": "ana@example.com"}
ROSTER = crew.load(team=False)  # devkit's own roster, from the checkout

EMBARGO_NOTE = """---
status: active
priority: normal
embargo:
  - branch: release/x
    why: "keeps the parser fix off the public remote: it discloses an open hole"
    until: parser hardening
    who: keymaker
    when: 2026-11-06T10:00:00Z
---
# acme/widget
"""


def git(cwd, *args, env=None):
    rc, out, err = core.sh(["git", "-C", str(cwd), *args], env=env, timeout=60)
    if rc != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {err or out}")
    return out

# the environment of a command a crew member's lane runs
MEMBER = {"DEVKIT_AGENT": "claude", "DEVKIT_SESSION": "claude:s1", "DEVKIT_FROM_AGENT": "a_link"}


class Sandbox(unittest.TestCase):
    # A repository `widget` whose origin is a bare repository, with devkit's state in a temp folder.
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        state, handoff = self.root / "state", self.root / "handoff"
        self.saved = (core.STATE, core.HANDOFF, core.NOTES, registry.STATE, registry.HANDOFF, registry.NOTES,
                      work.HANDOFF, work.ITEMS, audit.AUDIT, progress.RUNS, progress.SESSIONS, canary.STATE,
                      canary.LOG, core.CFG.get("audit"), core.CFG.get("backup"),
                      {k: core.GIT_ENV.get(k) for k in ISOLATE}, os.getcwd())
        core.STATE = registry.STATE = canary.STATE = state
        core.HANDOFF = registry.HANDOFF = work.HANDOFF = handoff
        core.NOTES = registry.NOTES = handoff / "projects"
        work.ITEMS = handoff / "items"
        audit.AUDIT = state / "audit"
        progress.RUNS, progress.SESSIONS = state / "runs", state / "sessions"
        canary.LOG = state / "canary.jsonl"
        core.CFG["audit"] = dict(json.loads(json.dumps(core.DEFAULTS["audit"])), level="all")
        core.CFG.pop("backup", None)
        core.GIT_ENV.update(ISOLATE)
        self.now = time.time()
        self.n = 0
        self.origin = self.root / "origin.git"
        git(self.root, "init", "-q", "--bare", "-b", "main", str(self.origin))
        self.repo = self.root / "widget"
        git(self.root, "init", "-q", "-b", "main", str(self.repo))
        git(self.repo, "remote", "add", "origin", GITHUB_URL)
        git(self.repo, "config", f"url.{self.origin}.insteadOf", GITHUB_URL)
        self.commit("chore: start the widget", age=48 * HOUR)
        git(self.repo, "push", "-q", "-u", "origin", "main")
        git(self.repo, "remote", "set-head", "origin", "main")

    def tearDown(self):
        (core.STATE, core.HANDOFF, core.NOTES, registry.STATE, registry.HANDOFF, registry.NOTES, work.HANDOFF,
         work.ITEMS, audit.AUDIT, progress.RUNS, progress.SESSIONS, canary.STATE, canary.LOG, cfg_audit, cfg_backup,
         git_env, cwd) = self.saved
        for key, value in (("audit", cfg_audit), ("backup", cfg_backup)):
            if value is None:
                core.CFG.pop(key, None)
            else:
                core.CFG[key] = value
        for k, v in git_env.items():
            if v is None:
                core.GIT_ENV.pop(k, None)
            else:
                core.GIT_ENV[k] = v
        os.chdir(cwd)
        self.tmp.cleanup()

    def commit(self, msg, age=2 * HOUR, repo=None):
        repo = repo or self.repo
        self.n += 1
        (repo / f"f{self.n}.txt").write_text(msg + "\n")
        git(repo, "add", "-A")
        when = f"@{int(self.now - age)} +0000"
        git(repo, "commit", "-q", "-m", msg, env=dict(core.GIT_ENV, GIT_AUTHOR_DATE=when, GIT_COMMITTER_DATE=when))
        return git(repo, "rev-parse", "HEAD")

    def scene(self):
        # feat/pushed: on origin with its upstream. release/x: two commits only here, 3 h and 2 h old.
        # feat/inside: its commit is inside release/x. HEAD ends on release/x.
        git(self.repo, "switch", "-q", "-c", "feat/pushed", "main")
        self.commit("feat: add the pushed thing", age=4 * HOUR)
        git(self.repo, "push", "-q", "-u", "origin", "feat/pushed")
        git(self.repo, "switch", "-q", "-c", "release/x", "main")
        self.first = self.commit("feat: add the first release thing", age=3 * HOUR)
        self.commit("feat: add the second release thing", age=2 * HOUR)
        git(self.repo, "branch", "feat/inside", self.first)

    def rows(self, **kw):
        kw.setdefault("prs", [])
        return {r["name"]: r for r in branches.map(self.repo, now=self.now, **kw)}

    def write_note(self, text):
        f = core.note_path(PID)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)


class MapTests(Sandbox):
    def test_rows_say_where_each_branch_lives(self):
        self.scene()
        wt = self.root / "wt-inside"
        git(self.repo, "worktree", "add", "-q", str(wt), "feat/inside")
        rows = self.rows()
        pushed, rel, inside, main = rows["feat/pushed"], rows["release/x"], rows["feat/inside"], rows["main"]
        self.assertEqual((pushed["where"], pushed["upstream"], pushed["unpushed"]),
                         ("local + origin", "origin/feat/pushed", 0))
        self.assertEqual(pushed["backup"]["state"], "on_remote")
        self.assertEqual((rel["where"], rel["upstream"], rel["unpushed"], rel["base_ahead"]), ("local only", None, 2, 2))
        self.assertTrue(rel["current"])
        self.assertEqual(rel["backup"]["state"], "not_backed_up")
        self.assertIn("2 commits only on this Mac", rel["backup"]["reason"])
        self.assertEqual(rel["oldest_unpushed"], int(self.now - 3 * HOUR))
        self.assertEqual(rel["last_commit"], int(self.now - 2 * HOUR))
        self.assertEqual((inside["merged_into"], inside["backup"]["state"]), ("release/x", "merged"))
        self.assertEqual(core.real(inside["worktree"]), core.real(wt))
        self.assertIsNone(rel["worktree"])
        self.assertTrue(main["default"])
        self.assertEqual(main["backup"]["state"], "on_remote")

    def test_many_branches_cost_no_more_git_commands_than_a_few(self):
        # the session start has 30 s: the map runs a few git commands for the repository, not three per branch
        self.scene()
        calls = []
        real = core.sh

        def counted(args, *a, **kw):
            calls.append(args)
            return real(args, *a, **kw)

        with mock.patch.object(core, "sh", side_effect=counted):
            self.rows()
        few = len(calls)
        for k in range(12):
            git(self.repo, "switch", "-q", "-c", f"feat/more-{k}", "main")
            self.commit(f"feat: add more part {k}")
        calls.clear()
        with mock.patch.object(core, "sh", side_effect=counted):
            rows = self.rows()
        self.assertEqual(len(calls), few)
        self.assertEqual((rows["feat/more-7"]["unpushed"], rows["feat/more-7"]["base_ahead"]), (1, 1))
        self.assertEqual(rows["feat/more-7"]["oldest_unpushed"], int(self.now - 2 * HOUR))
        self.assertEqual(rows["feat/inside"]["merged_into"], "release/x")
        self.assertEqual((rows["release/x"]["unpushed"], rows["release/x"]["merged_into"]), (2, None))

    def test_a_branch_at_the_same_commit_leaves_the_backup_to_the_one_with_the_work(self):
        self.scene()
        git(self.repo, "branch", "feat/copy", "release/x")
        rows = self.rows()
        self.assertEqual((rows["feat/copy"]["merged_into"], rows["feat/copy"]["backup"]["state"]), ("release/x", "merged"))
        self.assertIsNone(rows["release/x"]["merged_into"])
        self.assertEqual(rows["release/x"]["backup"]["state"], "not_backed_up")

    def test_commits_younger_than_after_minutes_wait(self):
        git(self.repo, "switch", "-q", "-c", "feat/fresh", "main")
        self.commit("feat: add a fresh thing", age=5 * 60)
        self.assertEqual(self.rows()["feat/fresh"]["backup"]["state"], "waiting")
        core.CFG["backup"] = {"after_minutes": 1}
        self.assertEqual(self.rows()["feat/fresh"]["backup"]["state"], "not_backed_up")

    def test_the_default_branch_is_never_backed_up(self):
        self.commit("fix: commit straight on main", age=2 * HOUR)
        main = self.rows()["main"]
        self.assertEqual((main["unpushed"], main["backup"]["state"]), (1, "not_backed_up"))
        self.assertIn("default branch", main["backup"]["reason"])

    def test_a_repository_without_a_remote(self):
        solo = self.root / "solo"
        git(self.root, "init", "-q", "-b", "main", str(solo))
        self.commit("chore: start solo", repo=solo)
        row = branches.map(solo, now=self.now, prs=[])[0]
        self.assertEqual((row["where"], row["backup"]["state"]), ("local only", "no_remote"))

    def test_last_backup_and_skipped_reason_come_from_the_audit_trail(self):
        self.scene()
        rec = audit.record("git.backup", "feat/pushed", "origin 1111111..2222222", project=PID, branch="feat/pushed")
        self.assertIsNotNone(rec)
        audit.record("git.backup", "release/x", "origin 1111111..3333333", project="acme/other", branch="release/x")
        audit.record("git.backup-skipped", "release/x", "a push starts CI (ci.yml runs on every push)",
                     project=PID, branch="release/x")
        rows = self.rows()
        self.assertEqual(rows["feat/pushed"]["last_backup"], rec["ts"])
        self.assertEqual(rows["feat/pushed"]["backup"]["state"], "backed_up")
        self.assertIsNone(rows["release/x"]["last_backup"])
        self.assertEqual(rows["release/x"]["backup"]["reason"], "a push starts CI (ci.yml runs on every push)")

    def test_embargo_comes_from_the_note_metadata_and_names_the_member_by_role(self):
        self.scene()
        self.write_note(EMBARGO_NOTE)
        rel = self.rows()["release/x"]
        self.assertEqual(rel["embargo"], {"why": "keeps the parser fix off the public remote: it discloses an open hole",
                                          "until": "parser hardening", "who": "keymaker",
                                          "when": "2026-11-06T10:00:00Z"})
        self.assertEqual(rel["backup"]["state"], "embargoed")
        self.assertIn('not backed up: embargoed until "parser hardening"', branches.describe(rel, now=self.now))
        detail = "\n".join(branches.ls_lines(list(self.rows().values()), now=self.now, cols=120))
        self.assertIn("Security engineer (The Keymaker)", " ".join(detail.split()))

    def test_pull_request_and_linked_task(self):
        self.scene()
        git(self.repo, "branch", "fix/t-fy0000test1-login", "main")
        prs = [{"number": 41, "state": "OPEN", "headRefName": "feat/pushed", "isDraft": True, "checks": "failing",
                "url": "https://github.com/acme/widget/pull/41", "title": "feat: add the pushed thing",
                "updatedAt": "2026-11-06T10:00:00Z"}]
        for iid, title, links in (("T-fy0000link1", "Ship the release", ["branch:release/x"]),
                                  ("T-fy0000test1", "Fix the login timeout", [])):
            it = {"meta": {"id": iid, "type": "task", "title": title, "scope": PID, "status": "doing",
                           "bucket": "now", "links": links}, "body": "", "changelog": []}
            f = work.item_path(PID, iid)
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(work.render(it))
        rows = self.rows(prs=prs)
        self.assertEqual(rows["feat/pushed"]["pr"], {"number": 41, "state": "open", "draft": True, "checks": "failing",
                                                     "url": "https://github.com/acme/widget/pull/41",
                                                     "title": "feat: add the pushed thing"})
        self.assertIn("PR #41 draft · checks failing", branches.describe(rows["feat/pushed"], now=self.now))
        self.assertEqual(rows["release/x"]["task"], {"id": "T-fy0000link1", "title": "Ship the release",
                                                     "status": "doing"})
        self.assertEqual(rows["fix/t-fy0000test1-login"]["task"]["id"], "T-fy0000test1")
        self.assertIsNone(rows["feat/inside"]["task"])


class NoteTests(unittest.TestCase):
    def test_note_set_keeps_the_embargo_list(self):
        out = notes.set_meta(EMBARGO_NOTE, priority="high")
        meta, _ = notes.split_frontmatter(out)
        self.assertEqual(meta["priority"], "high")
        self.assertNotIn("- branch", meta)
        self.assertEqual(notes.embargoes(out), notes.embargoes(EMBARGO_NOTE))
        self.assertEqual(notes.embargoes(out)[0]["why"],
                         "keeps the parser fix off the public remote: it discloses an open hole")


class ViewTests(Sandbox):
    def project(self):
        self.scene()
        git(self.repo, "worktree", "add", "-q", str(self.root / "wt-pushed"), "feat/pushed")
        p = registry.inspect_repo(self.repo, with_prs=False)
        self.assertEqual(p["id"], PID)
        return p

    def test_note_block_has_one_row_per_branch_instead_of_the_worktree_lines(self):
        block = registry.render_auto(self.project())
        self.assertIn("- **Branches:**", block)
        self.assertNotIn("**Worktree**", block)
        rel = next(ln for ln in block.splitlines() if ln.startswith("  - `release/x`"))
        self.assertIn("`release/x` · local only · ↑2 · 2 ahead of main · not backed up: 2 commits only on this Mac", rel)
        self.assertIn(core.fmt_ts(int(self.now - 3 * HOUR)), rel)
        self.assertNotIn("ago", rel)  # absolute times: the note changes only when a branch does
        pushed = next(ln for ln in block.splitlines() if ln.startswith("  - `feat/pushed`"))
        self.assertIn("worktree `", pushed)

    def test_status_has_a_branches_section(self):
        p = self.project()
        reg = {"projects": [p], "issues": [], "sessions": []}
        v = cli.status_view(reg, p, None, runs=[], ci={"runs": [], "provider": "github"}, roster=ROSTER)
        self.assertEqual([r["name"] for r in v["branches"]][0], "release/x")
        text = "\n".join(cli.render_status(v, 120))
        self.assertIn("Branches", text)
        row = next(ln for ln in text.splitlines() if "release/x" in ln and "local only" in ln)
        self.assertIn("↑2 · 2 ahead of main · not backed up: 2 commits only on this Mac", row)

    def test_overview_counts_branches_not_backed_up_and_embargoed(self):
        self.write_note(EMBARGO_NOTE.replace("release/x", "feat/pushed"))  # shares no commit with release/x
        p = self.project()
        p["branches"] = branches.map(self.repo, now=self.now, prs=[])
        reg = {"projects": [p], "issues": [], "initiatives": [], "generated": int(self.now)}
        with mock.patch.object(registry, "build", return_value=reg):
            data = cli.overview_data(7)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                cli.cmd_overview(argparse.Namespace(days=7, json=False, all=True))
        self.assertEqual(data["projects"][0]["branches"],
                         {"total": 4, "not_backed_up": 1, "embargoed": 1, "waiting": 0})
        self.assertIn("4 branches · 1 not backed up · 1 embargoed", out.getvalue())

    def test_branch_ls_prints_the_full_map(self):
        self.scene()
        os.chdir(self.repo)
        parser = cli.build_parser()
        for argv in (["branch", "ls", "--offline"], ["branch", "ls", "--offline", "--json"]):
            a = parser.parse_args(argv)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(a.fn(a), 0)
            if "--json" in argv:
                rows = {r["name"]: r for r in json.loads(out.getvalue())}
                self.assertEqual(rows["release/x"]["backup"]["state"], "not_backed_up")
            else:
                line = next(ln for ln in out.getvalue().splitlines() if "release/x" in ln)
                self.assertIn("local only", line)
                self.assertIn("not backed up", " ".join(out.getvalue().split()))

    def test_context_line_names_what_is_at_risk(self):
        self.scene()
        self.write_note(EMBARGO_NOTE.replace("release/x", "feat/pushed"))  # shares no commit with release/x
        line = branches.context_line(branches.map(self.repo, now=self.now, prs=[]))
        self.assertIn("not backed up: `release/x` (2 commits only on this Mac)", line)
        self.assertIn("embargoed: `feat/pushed`", line)
        git(self.repo, "push", "-q", "-u", "origin", "release/x")
        self.write_note("# acme/widget\n")
        self.assertIn("nothing is only on this Mac", branches.context_line(branches.map(self.repo, prs=[])))


# --------------------------------------------------------------------------- branch backups (R1 to R4)

CI_PR_AND_MAIN = """name: ci
on:
  pull_request:
  push:
    branches: [main]
jobs:
  test:
    runs-on: ubuntu-24.04
    steps:
      - run: echo test
"""
CI_EVERY_PUSH = CI_PR_AND_MAIN.replace("  pull_request:\n  push:\n    branches: [main]\n", "  push:\n")
CI_DRAFT_GATED = CI_PR_AND_MAIN.replace("    runs-on:", "    if: github.event.pull_request.draft == false\n    runs-on:")
HAS_GITLEAKS = core.have("gitleaks")
IGNORE_TOKEN = "settings.py:github-pat:1\n"  # the token's finding in settings.py, as gitleaks' ignore list names it
REAL_VISIBILITY = backup._visibility  # BackupCase replaces it: no test reads GitHub unless it says so


class BackupCase(Sandbox):
    def setUp(self):
        super().setUp()
        self.saved_gh = gitx.GH
        gitx.GH = lambda args, cwd=None, timeout=60: (0, "[]", "")  # GitHub has no pull request for any branch
        Path(core.HANDOFF).mkdir(parents=True, exist_ok=True)  # this Mac has its handoff repository
        # a private repository, and no developer at a terminal: no test asks a question or reads GitHub
        for patch in (mock.patch.dict(os.environ, {"DEVKIT_NO_AUTOSYNC": "1"}),
                      mock.patch.object(backup, "_visibility", return_value="private"),
                      mock.patch.object(core, "set_by_developer", return_value=False)):
            patch.start()
            self.addCleanup(patch.stop)

    def tearDown(self):
        gitx.GH = self.saved_gh
        super().tearDown()

    def ci(self, text):
        wf = self.repo / ".github" / "workflows"
        wf.mkdir(parents=True, exist_ok=True)
        (wf / "ci.yml").write_text(text)
        git(self.repo, "add", "-A")
        when = f"@{int(self.now - 47 * HOUR)} +0000"
        git(self.repo, "commit", "-q", "-m", "ci: add the workflow",
            env=dict(core.GIT_ENV, GIT_AUTHOR_DATE=when, GIT_COMMITTER_DATE=when))
        git(self.repo, "push", "-q", "origin", "main")

    def branch(self, name, *ages):
        git(self.repo, "switch", "-q", "-c", name, "main")
        return [self.commit(f"feat: add part {k} of {name}", age=age) for k, age in enumerate(ages)]

    def on_origin(self, name):
        rc, out, _ = core.sh(["git", "-C", str(self.origin), "rev-parse", "--verify", "-q", f"refs/heads/{name}"])
        return out if rc == 0 else ""

    def dev(self, *argv):
        os.chdir(self.repo)
        a = cli.build_parser().parse_args(list(argv))
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = a.fn(a)
        return rc, " ".join((out.getvalue() + err.getvalue()).split())

    def project(self):
        p = registry.inspect_repo(self.repo, with_prs=False)
        p.update(prs_known=True, prs_open=[])  # as the registry has them when gh answers
        return p

    def records(self, action):
        out = []
        for f in sorted(Path(audit.AUDIT).glob("*.jsonl")):
            out += [r for r in map(json.loads, f.read_text().splitlines()) if r.get("action") == action]
        return out


@unittest.skipUnless(HAS_GITLEAKS, "the secret scan needs gitleaks")
class SyncBackupTests(BackupCase):
    def test_sync_backs_up_a_branch_older_than_after_minutes_and_audits_it(self):
        self.ci(CI_PR_AND_MAIN)
        tip = self.branch("feat/report", 2 * HOUR, HOUR)[-1]
        p = self.project()
        self.assertEqual({r["name"]: r["backup"]["state"] for r in p["branches"]}["feat/report"], "not_backed_up")
        done = backup.sync({"projects": [p]})
        self.assertEqual([(r["branch"], r["state"]) for r in done], [("feat/report", "pushed")])
        self.assertEqual(self.on_origin("feat/report"), tip)
        self.assertEqual(git(self.repo, "rev-parse", "--abbrev-ref", "feat/report@{u}"), "origin/feat/report")
        rec = self.records("git.backup")[-1]
        self.assertEqual((rec["project"], rec["branch"], rec["target"], rec["outcome"]),
                         (PID, "feat/report", "origin/feat/report", "ok"))
        self.assertIn(f"..{tip[:12]} (2 commits)", rec["detail"])
        self.assertEqual({r["name"]: r["backup"]["state"] for r in p["branches"]}["feat/report"], "backed_up")

    def test_sync_pushes_only_the_commits_older_than_after_minutes(self):
        self.ci(CI_PR_AND_MAIN)
        old, _ = self.branch("feat/fresh", 2 * HOUR, 5 * 60)
        backup.sync({"projects": [self.project()]})
        self.assertEqual(self.on_origin("feat/fresh"), old)
        row = {r["name"]: r for r in branches.map(self.repo, prs=[])}["feat/fresh"]
        self.assertEqual((row["unpushed"], row["backup"]["state"]), (1, "waiting"))

    def test_backup_auto_false_turns_the_sync_backup_off(self):
        self.ci(CI_PR_AND_MAIN)
        self.branch("feat/report", 2 * HOUR)
        core.CFG["backup"] = {"auto": False}
        self.assertEqual(backup.sync({"projects": [self.project()]}), [])
        self.assertEqual(self.on_origin("feat/report"), "")

    def test_an_embargo_keeps_the_branch_and_the_branches_inside_it_off_the_remote(self):
        self.ci(CI_PR_AND_MAIN)
        first = self.branch("release/x", 3 * HOUR, 2 * HOUR)[0]
        git(self.repo, "branch", "feat/inside", first)
        rc, out = self.dev("branch", "embargo", "release/x", "--why", "keeps the parser fix off the public remote",
                           "--until", "parser hardening")
        self.assertEqual(rc, 0, out)
        rec = notes.embargoes(core.note_path(PID).read_text())[0]
        self.assertEqual((rec["branch"], rec["why"], rec["until"]),
                         ("release/x", "keeps the parser fix off the public remote", "parser hardening"))
        self.assertEqual(backup.sync({"projects": [self.project()]}), [])  # the map says why: no backup takes it
        self.assertEqual(self.on_origin("release/x"), "")
        rows = {r["name"]: r for r in branches.map(self.repo, prs=[])}
        self.assertIn('not backed up: embargoed until "parser hardening"', branches.describe(rows["release/x"]))
        self.assertIn("held by the embargo on release/x", branches.describe(rows["feat/inside"]))
        rc, out = self.dev("backup", "feat/inside")
        self.assertEqual(rc, 1)
        self.assertIn('its commits are in release/x, which is embargoed until "parser hardening"', out)
        self.assertEqual(self.on_origin("feat/inside"), "")
        rc, out = self.dev("branch", "embargo", "--lift", "release/x")
        self.assertEqual((rc, branches.embargoes(PID)), (0, {}))
        self.assertEqual([r["detail"][:4] for r in self.records("git.embargo")], ["set:", "lift"])
        self.assertEqual(self.dev("backup", "feat/inside")[0], 0)
        self.assertEqual(self.on_origin("feat/inside"), first)


@unittest.skipUnless(HAS_GITLEAKS, "the secret scan needs gitleaks")
class EmbargoHoldsTests(BackupCase):
    # B2 of the pipeline security review: the embargo failed open. It now holds the commits, not just the name: the
    # note records the embargoed branch's tips, so a branch it was merged into keeps them off the remote after the
    # embargoed branch is deleted. A handoff note devkit cannot read means no backup, never "no embargo". Lifting an
    # embargo is the developer's own decision.
    def embargo(self, name):
        rc, out = self.dev("branch", "embargo", name, "--why", "discloses an open hole", "--until", "the release")
        self.assertEqual(rc, 0, out)

    def test_the_embargo_follows_its_commits_after_a_merge_and_the_branch_is_deleted(self):
        self.ci(CI_PR_AND_MAIN)
        first = self.branch("fix/hole", 3 * HOUR)[0]
        self.embargo("fix/hole")
        later = self.commit("fix: close the second path", age=2 * HOUR)  # after the embargo was set
        self.branch("feat/other", 2 * HOUR)
        backup.run(self.repo, ["feat/other"])  # any backup run records the embargoed branch's new tip
        git(self.repo, "switch", "-q", "-c", "release/x", "main")
        self.commit("chore: start the release", age=2 * HOUR)
        git(self.repo, "merge", "-q", "--no-ff", "-m", "chore: integrate the fix", "fix/hole")
        git(self.repo, "branch", "-q", "-D", "fix/hole")
        self.assertEqual(self.sync(), [])  # the map holds it as embargoed: the sync does not even try
        self.assertEqual(self.on_origin("release/x"), "")
        self.assertEqual(set(branches.read_embargoes(PID)[0]["fix/hole"]["commits"]), {first, later})
        res = backup.run(self.repo, ["release/x"])[0]
        self.assertEqual(res["reason"], 'its commits are in fix/hole, which is embargoed until "the release"')
        row = {r["name"]: r for r in branches.map(self.repo, prs=[])}["release/x"]
        self.assertEqual((row["embargo_via"], row["backup"]["state"]), ("fix/hole", "embargoed"))
        self.assertIn("held by the embargo on fix/hole", branches.describe(row))
        self.assertEqual(self.dev("branch", "embargo", "--lift", "fix/hole")[0], 0)
        self.assertEqual(backup.run(self.repo, ["release/x"])[0]["state"], "pushed")

    def test_dev_push_keeps_an_embargoed_branch_and_its_commits_on_this_mac(self):
        self.ci(CI_PR_AND_MAIN)
        self.branch("fix/hole", 2 * HOUR)
        self.embargo("fix/hole")
        rc, out = self.dev("push", "--ci-passed")
        self.assertEqual(rc, 2, out)
        self.assertIn('`fix/hole` is embargoed until "the release": discloses an open hole', out)
        git(self.repo, "switch", "-q", "-c", "feat/next")  # the same commits, on another branch
        rc, out = self.dev("push", "--ci-passed")
        self.assertEqual(rc, 2, out)
        self.assertIn('its commits are in fix/hole, which is embargoed until "the release"', out)
        self.assertEqual((self.on_origin("fix/hole"), self.on_origin("feat/next")), ("", ""))
        self.write_note("---\nstatus: active\nembargo:\n  - branch: fix/hole\n")  # a block that never ends
        rc, out = self.dev("push", "--ci-passed")
        self.assertEqual(rc, 2, out)
        self.assertIn("devkit cannot read the handoff note", out)

    def test_a_handoff_note_devkit_cannot_read_means_no_backup(self):
        self.ci(CI_PR_AND_MAIN)
        self.branch("feat/x", 2 * HOUR)
        broken = "---\nstatus: active\nembargo:\n  - branch: feat/x\n    why: an open hole\n"  # its block never ends
        self.write_note(broken)
        res = backup.run(self.repo, ["feat/x"])[0]
        self.assertEqual(res["state"], "skipped")
        self.assertIn("devkit cannot read the handoff note", res["reason"])
        self.assertIn("so it cannot tell which branches are embargoed", res["reason"])
        self.write_note(EMBARGO_NOTE)
        os.chmod(core.note_path(PID), 0)  # the temp folder's cleanup removes it at any mode
        self.assertIn("devkit cannot read the handoff note", backup.run(self.repo, ["feat/x"])[0]["reason"])
        os.chmod(core.note_path(PID), 0o600)
        p = self.project()
        core.HANDOFF = core.NOTES = self.root / "no-handoff"  # this Mac has no handoff repository
        self.assertEqual([(r["branch"], r["state"]) for r in backup.sync({"projects": [p]})], [("feat/x", "skipped")])
        self.assertEqual(self.on_origin("feat/x"), "")

    def test_an_embargo_gone_from_the_note_without_its_lift_record_keeps_holding(self):
        # an embargo that left the note without `dev branch embargo --lift` (a hand edit, a bad merge, a checkout of
        # an older note) keeps holding in the backup and the branch map until it is lifted
        self.ci(CI_PR_AND_MAIN)
        self.branch("fix/hole", 2 * HOUR)
        rc, out = self.dev("branch", "embargo", "fix/hole", "--why", "discloses an open hole")
        self.assertEqual(rc, 0, out)
        self.write_note("---\nstatus: active\n---\n# acme/widget\n")  # the record is gone, the lift never happened
        held, why = branches.read_embargoes(PID)
        self.assertEqual((sorted(held or {}), why), (["fix/hole"], ""))
        self.assertIn("left the handoff note without", held["fix/hole"]["why"])
        res = backup.run(self.repo, ["fix/hole"])[0]
        self.assertEqual((res["state"], res["reason"]), ("skipped", "embargoed"))
        self.assertEqual(self.on_origin("fix/hole"), "")
        row = {r["name"]: r for r in branches.map(self.repo, prs=[])}["fix/hole"]
        self.assertEqual(row["backup"]["state"], "embargoed")
        rc, out = self.dev("branch", "embargo", "--lift", "fix/hole")  # the lift releases it
        self.assertEqual(rc, 0, out)
        self.assertEqual(branches.read_embargoes(PID), ({}, ""))
        self.assertEqual([r["detail"][:4] for r in self.records("git.embargo")], ["set:", "lift"])
        self.assertEqual(backup.run(self.repo, ["fix/hole"])[0]["state"], "pushed")

    def test_a_crew_member_lifts_an_embargo_like_the_developer(self):
        self.branch("fix/hole", HOUR)
        self.embargo("fix/hole")
        with mock.patch.dict(os.environ, MEMBER):
            rc, out = self.dev("branch", "embargo", "--lift", "fix/hole")
        self.assertEqual(rc, 0, out)
        self.assertEqual(branches.embargoes(PID), {})
        self.assertEqual([r["detail"][:4] for r in self.records("git.embargo")], ["set:", "lift"])

    def sync(self):
        return [(r["branch"], r["state"]) for r in backup.sync({"projects": [self.project()]})]


class EmbargoAcrossProjectsTests(BackupCase):
    # dev push and dev backup read only the embargoes of the checkout's own project, and counted a commit on any remote
    # as public: a copy of the project under another project's remote, or a branch whose embargoed commits sat on a
    # second remote, pushed embargoed commits to origin. Every project's embargoes hold their commits wherever they
    # are, only the push target's commits count as public, and a note devkit cannot read holds every push.
    def embargo(self, name):
        rc, out = self.dev("branch", "embargo", name, "--why", "discloses an open hole", "--until", "the release")
        self.assertEqual(rc, 0, out)

    def bare(self, name):
        path = self.root / f"{name}.git"
        git(self.root, "init", "-q", "--bare", "-b", "main", str(path))
        return path

    def dev_in(self, where, *argv):
        os.chdir(where)
        a = cli.build_parser().parse_args(list(argv))
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = a.fn(a)
        return rc, " ".join((out.getvalue() + err.getvalue()).split())

    def gate(self, where, *args):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = gitx.git_push_policy(list(args), str(where), ci_passed=True)
        return rc, " ".join(err.getvalue().split())

    def test_commits_on_another_remote_stay_held_for_origin(self):
        self.ci(CI_PR_AND_MAIN)
        self.branch("fix/hole", 2 * HOUR)
        self.embargo("fix/hole")
        vault = self.bare("vault")
        git(self.repo, "remote", "add", "vault", str(vault))
        git(self.repo, "push", "-q", "vault", "fix/hole")  # a private copy: its commits are still unshipped
        git(self.repo, "switch", "-q", "-c", "feat/next")
        rc, out = self.dev("push", "--ci-passed")
        self.assertEqual(rc, 2, out)
        self.assertIn('its commits are in fix/hole, which is embargoed until "the release"', out)
        self.assertEqual(self.on_origin("feat/next"), "")
        self.assertEqual(self.gate(self.repo, "origin", "feat/next")[0], 2)
        self.assertIsNone(self.gate(self.repo, "vault", "feat/next")[0])  # vault has those commits already
        self.assertIsNone(self.gate(self.repo, str(vault), "feat/next")[0])  # and the URL of vault is vault
        # a URL no remote here names: nothing here says which commits it has, so none counts as public there
        self.assertEqual(self.gate(self.repo, str(self.bare("elsewhere")), "feat/next")[0], 2)

    def test_a_copy_under_another_projects_remote_still_holds_the_embargoed_commits(self):
        self.ci(CI_PR_AND_MAIN)
        self.branch("fix/hole", 2 * HOUR)
        self.embargo("fix/hole")
        mirror, mirror_url = self.bare("mirror"), "https://github.com/acme/mirror.git"
        git(self.repo, "push", "-q", str(mirror), "main")
        copy = self.root / "copy"
        git(self.root, "clone", "-q", str(self.repo), str(copy))
        git(copy, "remote", "set-url", "origin", mirror_url)
        git(copy, "config", f"url.{mirror}.insteadOf", mirror_url)
        git(copy, "fetch", "-q", "--prune", "origin")
        git(copy, "remote", "set-head", "origin", "main")
        git(copy, "switch", "-q", "--no-track", "-c", "feat/leak", "refs/remotes/origin/main")
        git(copy, "merge", "-q", "--ff-only", git(self.repo, "rev-parse", "fix/hole"))
        git(copy, "branch", "-q", "-D", "fix/hole")  # the clone checked it out: only its commits are here now
        self.assertEqual(gitx.ctx(copy).pid, "acme/mirror")
        rc, out = self.dev_in(copy, "push", "--ci-passed")
        self.assertEqual(rc, 2, out)
        self.assertIn('its commits are in fix/hole of acme/widget, which is embargoed until "the release"', out)
        res = backup.run(copy, ["feat/leak"])[0]
        self.assertEqual(res["state"], "skipped")
        self.assertIn("its commits are in fix/hole of acme/widget, which is embargoed", res["reason"])
        rc, _ = self.gate(copy, "origin", "feat/leak")
        self.assertEqual(rc, 2)
        # a branch of that name is held where the push target is the embargoed project, by its name alone
        git(copy, "remote", "add", "upstream", GITHUB_URL)
        git(copy, "config", f"url.{self.origin}.insteadOf", GITHUB_URL)
        git(copy, "fetch", "-q", "upstream")
        git(copy, "switch", "-q", "--no-track", "-c", "fix/hole", "refs/remotes/origin/main")
        (copy / "other.txt").write_text("unrelated\n")
        git(copy, "add", "-A")
        git(copy, "commit", "-q", "-m", "fix: an unrelated change")
        rc, out = self.gate(copy, "upstream", "fix/hole")
        self.assertEqual(rc, 2, out)
        self.assertIn("`fix/hole` is embargoed", out)
        self.assertIsNone(self.gate(copy, "origin", "fix/hole")[0])
        self.assertEqual([git(mirror, "for-each-ref", "--format=%(refname)")], ["refs/heads/main"])

    def test_a_note_of_any_project_devkit_cannot_read_holds_every_push(self):
        self.ci(CI_PR_AND_MAIN)
        self.branch("feat/x", 2 * HOUR)
        broken = core.note_path("acme/other")
        broken.parent.mkdir(parents=True, exist_ok=True)
        broken.write_text("---\nstatus: active\nembargo:\n  - branch: fix/y\n")  # its block never ends
        rc, out = self.dev("push", "--ci-passed")
        self.assertEqual(rc, 2, out)
        self.assertIn("devkit cannot read the handoff note of acme/other", out)
        res = backup.run(self.repo, ["feat/x"])[0]
        self.assertEqual(res["state"], "skipped")
        self.assertIn("devkit cannot read the handoff note of acme/other", res["reason"])
        self.assertEqual(self.on_origin("feat/x"), "")


class DeepTrailLineTests(Sandbox):
    # Any teammate can write a line into the handoff repository's audit copies, which the embargo reader reads on
    # every push, backup and sync. A line nested 100,000 levels deep reads as one no reader can read, as a line cut
    # short does: the records around it still count. A million levels is past the JSON parser's limit on every Python.
    def test_a_deeply_nested_trail_line_leaves_the_embargoes_and_backups_around_it(self):
        for d in (100_000, 1_000_000):
            deep = "[" * d + "]" * d
            with self.subTest(depth=d):
                team = core.HANDOFF / "audit" / "mate@mini" / f"{time.strftime('%Y-%m')}.jsonl"
                team.parent.mkdir(parents=True, exist_ok=True)
                team.write_text("\n".join((
                    json.dumps({"v": 2, "id": "E1", "ts": self.now, "time": "2026-11-23T10:00:00Z",
                                "action": "git.embargo", "outcome": "ok", "project": PID, "branch": "fix/hole",
                                "detail": "set until the release", "actor": {"user": "mate"},
                                "evidence": {"commit": "a" * 40}}),
                    '{"action": "git.embargo", "outcome": "ok", "project": "%s", "branch": "fix/other", '
                    '"detail": %s}' % (PID, deep))) + "\n")
                local = Path(audit.AUDIT) / f"{time.strftime('%Y-%m')}.jsonl"
                local.parent.mkdir(parents=True, exist_ok=True)
                local.write_text("\n".join((
                    json.dumps({"action": "git.backup", "outcome": "ok", "project": PID, "branch": "feat/y",
                                "ts": self.now}),
                    '{"action": "git.backup", "outcome": "ok", "project": "%s", "branch": "feat/x", "ts": 1, '
                    '"detail": %s}' % (PID, deep))) + "\n")
                trails, why = branches.embargo_trails()
                self.assertEqual(why, "")
                self.assertEqual({b: e["commits"] for b, e in trails[PID].items()}, {"fix/hole": ["a" * 40]})
                self.assertEqual(branches.backups(PID), {"feat/y": {"backup": self.now, "skipped": None}})


class LargeTrailBackupTests(unittest.TestCase):
    # Every session start reads the project's backups from this Mac's audit trail: a few hundred backup lines in
    # months of records, 336 MB on a busy Mac. Holding a file whole, and then a copy of it split in lines, took 500 MB
    # and most of the hook's time; the backup lines are found while the file is read a block at a time, so what the
    # hook holds stays a small part of the file, and a line across two blocks or with no newline after it still counts
    def test_the_backup_lines_of_a_large_audit_file_are_read_without_holding_the_file(self):
        import tracemalloc

        def backup(ts, action="git.backup", detail=""):
            return json.dumps({"ts": ts, "action": action, "outcome": "ok", "project": PID, "branch": f"feat/{ts}",
                               "detail": detail})
        noise = json.dumps({"ts": 1, "action": "tool.call", "outcome": "ok", "detail": "x" * 300}) + "\n"
        edge = getattr(branches, "_TRAIL_BLOCK", 1 << 20) - 40  # where the second backup line starts: 40 bytes
        with tempfile.TemporaryDirectory() as d:          # before the end of the reader's first block
            f = Path(d) / "2026-12.jsonl"
            with f.open("wb") as fh:
                crossed = False
                for i in range(60_000):  # about 21 MB of other records
                    fh.write(noise.encode())
                    if i == 7:
                        fh.write(backup(100).encode() + b"\n")
                    if not crossed and fh.tell() > edge - 1000:
                        fh.write(b'{"pad": "' + b"x" * (edge - fh.tell() - 12) + b'"}\n')
                        self.assertEqual(fh.tell(), edge)
                        fh.write(backup(200).encode() + b"\n")
                        crossed = True
                    if i == 40_000:
                        fh.write(backup(300).encode() + b"\n")
                fh.write(backup(400, "git.backup-skipped", "the push would start a CI run").encode())  # no newline
            size = f.stat().st_size
            branches._AUDIT_CACHE.clear()
            tracemalloc.start()
            try:
                recs = branches._backup_records(f)
                peak = tracemalloc.get_traced_memory()[1]
            finally:
                tracemalloc.stop()
        self.assertEqual([(r["action"], r["ts"], r["branch"]) for r in recs],
                         [("git.backup", 100, "feat/100"), ("git.backup", 200, "feat/200"),
                          ("git.backup", 300, "feat/300"), ("git.backup-skipped", 400, "feat/400")])
        self.assertEqual(recs[-1]["detail"], "the push would start a CI run")
        self.assertLess(peak, size // 4, f"held {peak} bytes reading a {size}-byte file")

    def test_the_embargo_lines_of_a_large_audit_file_are_read_without_holding_the_file(self):
        # the same session start reads every embargo from the same files (branches.map, embargo_trails)
        import tracemalloc
        noise = json.dumps({"ts": 1, "action": "tool.call", "outcome": "ok", "detail": "x" * 300}) + "\n"
        embargo = json.dumps({"id": "E1", "ts": 5, "action": "git.embargo", "outcome": "ok", "project": PID,
                              "branch": "fix/hole", "detail": "set until the release", "actor": {"user": "ana"},
                              "evidence": {"commit": "a" * 40}})
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "2026-12.jsonl"
            with f.open("w") as fh:
                for i in range(60_000):  # about 21 MB of other records
                    fh.write(noise)
                    if i == 30_000:
                        fh.write(embargo + "\n")
            size = f.stat().st_size
            branches._TRAIL_CACHE.clear()
            tracemalloc.start()
            try:
                recs = branches._embargo_records(f)
                peak = tracemalloc.get_traced_memory()[1]
            finally:
                tracemalloc.stop()
        self.assertEqual([(r["branch"], r["commit"], r["who"]) for r in recs], [("fix/hole", "a" * 40, "ana")])
        self.assertLess(peak, size // 4, f"held {peak} bytes reading a {size}-byte file")


class NoteEncodingTests(Sandbox):
    # a note saved with a byte-order mark or CRLF line endings keeps its embargo and its backup policy: read as "no
    # embargo" and "no backup policy", its branches would be backed up
    NOTE = ("---\nstatus: active\npriority: normal\nembargo:\n  - branch: fix/hole\n    why: \"discloses an open hole\"\n"
            "    who: keymaker\n    when: 2026-11-06T10:00:00Z\nbackup_policy:\n  - policy: off\n"
            "    why: \"a public repository\"\n    who: ana\n    when: 2026-11-06T10:00:00Z\n---\n# acme/widget\n")

    def test_a_note_with_a_bom_or_crlf_keeps_its_embargo_and_backup_policy(self):
        for text in (chr(0xFEFF) + self.NOTE, self.NOTE.replace("\n", "\r\n"),
                     chr(0xFEFF) + self.NOTE.replace("\n", "\r\n")):
            with self.subTest(text=repr(text[:6])):
                f = core.note_path(PID)
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes(text.encode())
                held, why = branches.read_embargoes(PID)
                self.assertEqual((sorted(held or {}), why), (["fix/hole"], ""))
                self.assertEqual((branches.backup_policy(PID) or {}).get("policy"), "off")


class DeployingWorkflowTests(BackupCase):
    # a workflow that runs on every push (`on: push`, no branches filter) and deploys (a job with an environment)
    # deploys from a feature branch too, so `dev backup --accept-ci` must not push it. Only a filter that leaves the
    # branch out (branches, branches-ignore, tags alone) rules it out.
    WF = "name: deploy\n{on}\njobs:\n  deploy:\n    runs-on: ubuntu-latest\n    environment: production\n" \
         "    steps:\n      - run: echo deploy\n"

    def workflow(self, on):
        wf = self.repo / ".github" / "workflows"
        wf.mkdir(parents=True, exist_ok=True)
        (wf / "deploy.yml").write_text(self.WF.format(on=on))
        return self.commit("ci: deploy from the workflow")

    def test_an_unfiltered_push_trigger_deploys_from_every_branch(self):
        self.branch("feat/x", 2 * HOUR)
        for on, deploys in (("on: push", True), ("on: [push, pull_request]", True),
                            ("on:\n  push:\n    branches-ignore: [main]", True),
                            ("on:\n  push:\n    paths: ['src/**']", True),
                            ("on:\n  push:\n    branches-ignore: ['feat/**']", False),
                            ("on:\n  push:\n    tags: ['v*']", False), ("on:\n  push:\n    branches: [main]", False),
                            ("on: pull_request", False)):
            with self.subTest(on=on):
                sha = self.workflow(on)
                self.assertEqual(bool(backup._deploys_from(self.repo, "feat/x", sha)), deploys)
        self.workflow("on: push")
        res = backup.run(self.repo, ["feat/x"], accept_ci=True)[0]
        self.assertEqual(res["state"], "skipped")
        self.assertIn("deploy.yml deploys from it (job deploy, environment production)", res["reason"])
        self.assertEqual(self.on_origin("feat/x"), "")


@unittest.skipUnless(HAS_GITLEAKS, "the secret scan needs gitleaks")
class BackupCommandTests(BackupCase):
    def test_a_push_that_starts_ci_is_not_made_and_the_message_says_both_ways_forward(self):
        self.ci(CI_EVERY_PUSH)
        tip = self.branch("feat/x", HOUR)[-1]
        rc, out = self.dev("backup")
        self.assertEqual(rc, 1)
        self.assertIn("feat/x not backed up: a push to this branch starts CI (ci.yml runs on every push)", out)
        self.assertIn("dev backup --accept-ci feat/x", out)
        self.assertIn("branches-ignore", out)
        self.assertEqual(self.on_origin("feat/x"), "")
        skipped = self.records("git.backup-skipped")[-1]
        self.assertEqual((skipped["branch"], skipped["outcome"]), ("feat/x", "recorded"))
        rc, out = self.dev("backup", "--accept-ci")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.on_origin("feat/x"), tip)

    def test_a_diverged_remote_stops_the_backup_with_the_commands(self):
        self.ci(CI_PR_AND_MAIN)
        self.branch("feat/x", 2 * HOUR)
        git(self.repo, "push", "-q", "-u", "origin", "feat/x")
        other = self.root / "other"
        git(self.root, "clone", "-q", "-b", "feat/x", str(self.origin), str(other))
        theirs = self.commit("feat: add their part", repo=other)
        git(other, "push", "-q", "origin", "feat/x")
        self.commit("feat: add my part", age=HOUR)
        rc, out = self.dev("backup")
        self.assertEqual(rc, 1)
        self.assertIn("origin/feat/x has diverged from feat/x", out)
        self.assertIn("git rebase origin/feat/x", out)
        self.assertIn("dev push --force-with-lease", out)
        self.assertEqual(self.on_origin("feat/x"), theirs)

    def test_the_default_branch_and_commits_with_a_secret_stay_here(self):
        self.ci(CI_PR_AND_MAIN)
        self.commit("fix: commit straight on main")
        rc, out = self.dev("backup", "main")
        self.assertEqual(rc, 1)
        self.assertIn("main is the default branch, which is never backed up", out)
        git(self.repo, "switch", "-q", "-c", "feat/key", "main")
        token = "ghp_" + "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(36))
        (self.repo / "settings.py").write_text(f'GITHUB_TOKEN = "{token}"\n')
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "feat: read the settings")
        rc, out = self.dev("backup")
        self.assertEqual(rc, 1)
        self.assertIn("feat/key not backed up: the secret scan found 1 finding(s)", out)
        self.assertNotIn(token, out)
        self.assertEqual(self.on_origin("feat/key"), "")

    def test_a_draft_pull_request_takes_a_backup_only_when_its_jobs_skip_drafts(self):
        draft = [{"headRefName": "feat/d", "number": 7, "isDraft": True, "state": "OPEN"}]
        self.ci(CI_PR_AND_MAIN)
        self.branch("feat/d", HOUR)
        res = backup.run(self.repo, ["feat/d"], prs=draft, prs_known=True)[0]
        self.assertEqual((res["state"], res["reason"]),
                         ("skipped", "a push to this branch starts CI (ci.yml runs on draft PR #7)"))
        git(self.repo, "switch", "-q", "main")
        self.ci(CI_DRAFT_GATED)
        git(self.repo, "switch", "-q", "feat/d")
        git(self.repo, "rebase", "-q", "main")
        res = backup.run(self.repo, ["feat/d"], prs=draft, prs_known=True)[0]
        self.assertEqual((res["state"], res["reason"]), ("pushed", "ci.yml skips every job on draft PR #7"))
        self.assertEqual(backup.run(self.repo, ["feat/d"], prs=[], prs_known=False)[0]["state"], "nothing")

    def test_a_security_fix_on_a_public_repository_waits_for_an_embargo_or_public(self):
        self.ci(CI_PR_AND_MAIN)
        git(self.repo, "switch", "-q", "-c", "fix/hole", "main")
        tip = self.commit("fix(security): close the path traversal in the upload handler")
        # this public repository's branches: backed up
        branches.set_backup_policy(PID, "on", "open source", "ana", visibility="public")
        with mock.patch.object(backup, "_visibility", return_value="public"):
            rc, out = self.dev("backup")
            self.assertEqual(rc, 1)
            self.assertIn("it may carry a security fix", out)
            self.assertIn("dev branch embargo fix/hole", out)
            self.assertEqual(self.on_origin("fix/hole"), "")
            self.assertEqual(self.dev("backup", "--public")[0], 0)
        self.assertEqual(self.on_origin("fix/hole"), tip)


@unittest.skipUnless(HAS_GITLEAKS, "the secret scan needs gitleaks")
class PolicyTests(BackupCase):
    # The developer's decision (2026-11-06, refined): each project has a backup policy, on, off or ask, kept in its
    # handoff note. Without one, private repositories are on and public ones ask. With ask, dev backup asks the
    # developer once, in a terminal, and records the answer as on or off; dev sync and agents are never asked and
    # never publish. dev backup --public pushes once whatever the policy; it and setting the policy are the
    # developer's own actions.
    def setUp(self):
        super().setUp()
        patch = mock.patch.object(backup, "_visibility", return_value="public")
        patch.start()
        self.addCleanup(patch.stop)
        self.ci(CI_PR_AND_MAIN)

    def backup(self, *argv):
        # `dev backup …` through devkit's own parser (cli.py takes the arguments from backup.register)
        return self.dev("backup", *argv)

    @contextlib.contextmanager
    def terminal(self, answer):
        # the developer at their own terminal, typing `answer`
        with mock.patch.object(core, "set_by_developer", return_value=True), \
                mock.patch.object(sys, "stdin", mock.Mock(isatty=lambda: True)), \
                mock.patch("builtins.input", return_value=answer) as asked:
            yield asked

    def never_asked(self):
        return mock.patch("builtins.input", side_effect=AssertionError("nobody may be asked here"))

    @staticmethod
    def automatic():
        return mock.patch.object(core, "config_snapshot", return_value=({"work": {"mode": "auto"}}, []))

    # automatic mode decides for agents, never for the developer at their own terminal: dev backup still asks
    def test_the_developer_at_a_terminal_is_asked_in_automatic_mode(self):
        tip = self.branch("feat/x", HOUR)[-1]
        with self.automatic(), self.terminal("y") as asked:
            rc, out = self.backup()
        self.assertEqual((rc, asked.call_count, self.on_origin("feat/x")), (0, 1, tip), out)
        self.assertEqual(branches.backup_policy(PID)["policy"], "on")

    # ask on a public repository: automatic mode never publishes an agent's branch there; the skip names the commands
    # that do it on an explicit request
    def test_an_agent_in_automatic_mode_does_not_publish_a_public_repository_whose_policy_asks(self):
        self.branch("feat/x", HOUR)
        with self.automatic(), self.never_asked():
            res = backup.run(self.repo, ["feat/x"])[0]
        self.assertEqual(res["state"], "skipped", res)
        self.assertIn("the backup policy of acme/widget is ask, the default for a public repository", res["reason"])
        self.assertEqual(res["fix"], ['dev backup policy on --why "…"   (back up this project\'s branches)',
                                      "dev backup --public feat/x   (this once)"])
        self.assertEqual((self.on_origin("feat/x"), branches.backup_policy(PID)), ("", None))

    # a private repository whose policy asks: an agent's backup waits for an answer in guided mode, and goes on in
    # automatic mode with no other check
    def test_an_agent_backs_up_a_private_repository_whose_policy_asks_in_automatic_mode_only(self):
        tip = self.branch("feat/x", HOUR)[-1]
        branches.set_backup_policy(PID, "ask", "ask before each backup", "ana", visibility="private")
        guided = mock.patch.object(core, "config_snapshot", return_value=({"work": {"mode": "guided"}}, []))
        with self.never_asked(), mock.patch.object(backup, "_visibility", return_value="private"):
            with guided:
                res = backup.run(self.repo, ["feat/x"])[0]
            self.assertEqual((res["state"], self.on_origin("feat/x")), ("skipped", ""), res)
            with self.automatic():
                res = backup.run(self.repo, ["feat/x"])[0]
        self.assertEqual((res["state"], self.on_origin("feat/x")), ("pushed", tip), res)

    def sync(self):
        with self.never_asked():
            return [(r["branch"], r["state"]) for r in backup.sync({"projects": [self.project()]})]

    def test_sync_never_publishes_a_public_repository_whose_policy_asks(self):
        self.branch("feat/report", 2 * HOUR)
        with self.never_asked():
            done = backup.sync({"projects": [self.project()]})
        self.assertEqual([(r["branch"], r["state"]) for r in done], [("feat/report", "skipped")])
        self.assertEqual(done[0]["reason"], "the backup policy of acme/widget is ask, the default for a public "
                                            "repository, and the developer has not answered")
        self.assertIn("dev backup, run by the developer in a terminal, asks once", done[0]["fix"][0])
        self.assertEqual((self.on_origin("feat/report"), branches.backup_policy(PID)), ("", None))

    def test_an_agent_or_piped_input_is_never_asked_and_pushes_nothing(self):
        self.branch("feat/x", HOUR)
        with self.never_asked():
            rc, out = self.backup()
        self.assertEqual(rc, 1)
        self.assertIn("feat/x not backed up: the backup policy of acme/widget is ask", out)
        with mock.patch.object(core, "set_by_developer", return_value=True), self.never_asked():
            self.assertFalse(backup.developer_here())  # stdin is not a terminal: an answer could be piped in
            self.assertEqual(self.backup()[0], 1)
        self.assertEqual((self.on_origin("feat/x"), branches.backup_policy(PID)), ("", None))

    def test_the_developers_yes_records_on_and_dev_sync_follows_it(self):
        tip = self.branch("feat/x", HOUR)[-1]
        with self.terminal("y") as asked:
            rc, out = self.backup()
        self.assertEqual((rc, asked.call_count, self.on_origin("feat/x")), (0, 1, tip), out)
        self.assertIn("github.com/acme/widget is public: a backup publishes each branch there", out)
        self.assertEqual(branches.backup_policy(PID)["policy"], "on")
        self.assertIn("backup_policy:", core.note_path(PID).read_text())  # in the handoff note: every Mac, the team
        rec = self.records("dev.policy")[-1]
        self.assertEqual((rec["target"], rec["detail"]), (f"backup/{PID}", "on: the developer's answer to dev backup"))
        self.assertIn("Backup policy of acme/widget: on, set by", out)
        other = self.branch("feat/y", 2 * HOUR)[-1]
        self.assertEqual(self.sync(), [("feat/y", "pushed")])
        self.assertEqual(self.on_origin("feat/y"), other)

    def test_a_no_records_off_once_and_keeps_every_branch_here(self):
        self.branch("feat/x", 2 * HOUR)
        with self.terminal("n"):
            rc, out = self.backup()
        self.assertEqual(rc, 1)
        self.assertIn("feat/x not backed up: the backup policy of acme/widget is off, set by", out)
        with self.terminal("y") as asked:  # answered once: no second question
            self.assertEqual(self.backup()[0], 1)
        self.assertEqual((asked.call_count, branches.backup_policy(PID)["policy"]), (0, "off"))
        self.assertEqual(self.sync(), [("feat/x", "skipped")])
        row = {r["name"]: r for r in branches.map(self.repo, prs=[])}["feat/x"]
        self.assertEqual(row["backup"]["reason"], "the project's backup policy is off (dev backup policy)")
        self.assertEqual(self.on_origin("feat/x"), "")

    def test_the_policy_command_shows_and_sets_it_and_on_backs_up_a_public_repository_hourly(self):
        tip = self.branch("feat/oss", 2 * HOUR)[-1]
        rc, out = self.backup("policy")
        self.assertEqual(rc, 0)
        self.assertIn("acme/widget: backup policy ask, the default for a public repository", out)
        self.assertEqual(self.backup("policy", "on")[0], 2)  # no reason, no change
        self.assertEqual(self.backup("policy", "sometimes", "--why", "x")[0], 2)
        self.assertEqual(self.backup("policy", "on", "-p", "acme/nothing", "--why", "x")[0], 2)
        self.assertEqual(branches.backup_policy(PID), None)
        rc, out = self.backup("policy", "on", "--why", "open source: the code is public anyway")
        self.assertEqual(rc, 0, out)
        self.assertEqual(branches.backup_policy(PID)["why"], "open source: the code is public anyway")
        self.assertEqual(self.sync(), [("feat/oss", "pushed")])
        self.assertEqual(self.on_origin("feat/oss"), tip)
        rows = branches.map(self.repo, prs=[])
        self.assertIn("Backup policy: on, set by", " ".join(branches.status_lines(rows, cols=200)))
        self.assertIn("backup policy: on, set by", "\n".join(branches.note_lines(rows)))
        self.assertEqual(self.backup("policy", "off", "-p", PID, "--why", "a client asked")[0], 0)
        self.branch("feat/later", 2 * HOUR)
        self.assertEqual(self.sync(), [("feat/later", "skipped")])

    def test_an_on_set_while_private_stops_the_hourly_backup_once_the_repository_is_public(self):
        # the policy keeps the visibility it was decided for; public now (this class's setUp), so dev sync publishes
        # nothing until the developer answers again
        self.branch("feat/x", 2 * HOUR)
        with mock.patch.object(backup, "_visibility", return_value="private"):
            self.assertEqual(self.backup("policy", "on", "--why", "a client's private repository")[0], 0)
        self.assertEqual(branches.backup_policy(PID)["visibility"], "private")
        with self.never_asked():
            done = backup.sync({"projects": [self.project()]})
        self.assertEqual([(r["branch"], r["state"]) for r in done], [("feat/x", "skipped")])
        self.assertIn("was set while the repository was private, and it is public now", done[0]["reason"])
        self.assertEqual(self.on_origin("feat/x"), "")
        self.assertEqual(branches.backup_policy(PID)["policy"], "on")  # nothing changed without the developer

    def test_the_developer_answers_again_in_a_terminal_and_the_answer_keeps_the_new_visibility(self):
        tip = self.branch("feat/x", 2 * HOUR)[-1]
        branches.set_backup_policy(PID, "on", "private then", "ana", visibility="private")
        with self.terminal("y") as asked:
            rc, out = self.backup()
        self.assertEqual((rc, asked.call_count, self.on_origin("feat/x")), (0, 1, tip), out)
        self.assertEqual(branches.backup_policy(PID)["visibility"], "public")
        self.branch("feat/y", 2 * HOUR)
        self.assertEqual(self.sync(), [("feat/y", "pushed")])  # decided for public: no second question

    def test_an_on_recorded_without_its_visibility_asks_again_on_a_public_repository(self):
        # a record from before devkit kept the visibility: it may have been decided while the repository was private
        self.branch("feat/x", 2 * HOUR)
        branches.set_backup_policy(PID, "on", "recorded by an older devkit", "ana")
        self.assertEqual(self.sync(), [("feat/x", "skipped")])
        with mock.patch.object(backup, "_visibility", return_value="private"):
            self.assertEqual(self.sync(), [("feat/x", "pushed")])  # private: the record still holds

    def test_an_on_recorded_without_its_visibility_waits_while_the_visibility_is_unknown(self):
        # gh fails or the machine is offline: the on may have been decided while the repository was private
        self.branch("feat/x", 2 * HOUR)
        branches._edit_records(PID, branches.POLICY_KEY, lambda recs: [
            {"policy": "on", "why": "recorded by an older devkit", "who": "ana", "when": "2026-11-01T10:00:00Z"}])
        with mock.patch.object(backup, "_visibility", return_value=None), self.never_asked():
            done = backup.sync({"projects": [self.project()]})
        self.assertEqual([(r["branch"], r["state"]) for r in done], [("feat/x", "skipped")])
        self.assertIn("of a visibility devkit did not record", done[0]["reason"])
        self.assertEqual(self.on_origin("feat/x"), "")

    def test_an_answer_given_while_the_visibility_is_unknown_holds_until_it_is_known_public(self):
        tip = self.branch("feat/x", 2 * HOUR)[-1]
        with mock.patch.object(backup, "_visibility", return_value=None):
            with self.terminal("y") as asked:
                rc, out = self.backup()
            self.assertEqual((rc, asked.call_count, self.on_origin("feat/x")), (0, 1, tip), out)
            self.assertEqual(branches.backup_policy(PID)["visibility"], "unknown")
            self.branch("feat/y", 2 * HOUR)
            self.assertEqual(self.sync(), [("feat/y", "pushed")])  # still unknown: no second question
        self.branch("feat/z", 2 * HOUR)
        self.assertEqual(self.sync(), [("feat/z", "skipped")])  # public now (this class's setUp): asked again

    def test_an_on_holds_only_for_the_visibility_it_was_decided_for(self):
        legacy, unknown = {"policy": "on", "visibility": ""}, {"policy": "on", "visibility": "unknown"}
        for rec, now, outgrown in ((legacy, None, True), (legacy, "", True), (legacy, "public", True),
                                   (legacy, "private", False), (unknown, None, False), (unknown, "public", True),
                                   (unknown, "internal", False), ({"policy": "on", "visibility": "public"}, "public",
                                                                  False),
                                   ({"policy": "on", "visibility": "private"}, "public", True),
                                   ({"policy": "off", "visibility": ""}, None, False), (None, None, False)):
            with self.subTest(rec=rec, now=now):
                self.assertEqual(branches.outgrown_on(rec, now), outgrown)

    def test_public_pushes_once_whatever_the_policy_and_a_crew_member_runs_it_like_the_developer(self):
        tip = self.branch("feat/x", HOUR)[-1]
        self.assertEqual(self.backup("policy", "off", "--why", "a client's fork")[0], 0)
        with mock.patch.dict(os.environ, MEMBER):
            rc, out = self.backup("--public")
        self.assertEqual((rc, self.on_origin("feat/x")), (0, tip), out)
        self.assertEqual(branches.backup_policy(PID)["policy"], "off")  # once: the policy stays
        with mock.patch.dict(os.environ, MEMBER):
            self.assertEqual(self.backup("policy", "on", "--why", "x")[0], 0)
        self.assertEqual(branches.backup_policy(PID)["policy"], "on")


DEPLOY_ON_RELEASE = """name: deploy
on:
  push:
    branches: ['release/**']
jobs:
  deploy:
    runs-on: ubuntu-24.04
    environment: production
    steps:
      - run: echo deploy
"""


@unittest.skipUnless(HAS_GITLEAKS, "the secret scan needs gitleaks")
class PushTargetTests(BackupCase):
    # Follow-ups of the pipeline security review: a backup never pushes a long-lived or deploying branch, it checks
    # exactly the commits the push target lacks (a commit on another remote is still sent), and it reads visibility
    # and pull requests on the remote the push goes to, not on origin.
    def remote(self, name, url):
        bare = self.root / f"{name}.git"
        git(self.root, "init", "-q", "--bare", "-b", "main", str(bare))
        git(self.repo, "remote", "add", name, url)
        git(self.repo, "config", f"url.{bare}.insteadOf", url)
        return bare

    def test_long_lived_and_deploying_branches_are_never_backed_up(self):
        self.ci(CI_PR_AND_MAIN)
        for name in ("gh-pages", "develop", "master"):
            git(self.repo, "branch", name, "main")
        git(self.repo, "switch", "-q", "-c", "chore/deploy", "main")
        (self.repo / ".github" / "workflows" / "deploy.yml").write_text(DEPLOY_ON_RELEASE)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "ci: deploy release branches")
        git(self.repo, "switch", "-q", "-c", "release/x")
        self.commit("feat: the release part")
        got = {r["branch"]: r for r in backup.run(self.repo, ["gh-pages", "develop", "master", "release/x"],
                                                  accept_ci=True, public_ok=True)}
        for name in ("gh-pages", "develop", "master"):
            self.assertEqual((got[name]["state"], got[name]["reason"]),
                             ("skipped", f"{name} is a long-lived branch, which a backup never pushes"))
        self.assertEqual((got["release/x"]["state"], got["release/x"]["reason"]),
                         ("skipped", "deploy.yml deploys from it (job deploy, environment production): a push to it "
                                     "may deploy"))
        self.assertEqual([self.on_origin(n) for n in got], ["", "", "", ""])

    def test_commits_on_another_remote_are_still_scanned_and_checked(self):
        self.ci(CI_PR_AND_MAIN)
        self.remote("mirror", "https://github.com/acme/widget-mirror.git")
        git(self.repo, "switch", "-q", "-c", "feat/key", "main")
        token = "ghp_" + "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(36))
        (self.repo / "settings.py").write_text(f'GITHUB_TOKEN = "{token}"\n')
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "feat: read the settings")
        git(self.repo, "push", "-q", "mirror", "feat/key")  # on the mirror, not on origin, where the backup goes
        res = backup.run(self.repo, ["feat/key"])[0]
        self.assertEqual(res["state"], "skipped")
        self.assertIn("the secret scan found 1 finding(s)", res["reason"])
        self.assertNotIn(token, json.dumps(res))
        git(self.repo, "switch", "-q", "-c", "feat/wip", "main")
        self.commit("wip: half of it")
        git(self.repo, "push", "-q", "mirror", "feat/wip")
        self.assertIn("WIP commit", backup.run(self.repo, ["feat/wip"])[0]["reason"])
        self.assertEqual((self.on_origin("feat/key"), self.on_origin("feat/wip")), ("", ""))

    def test_an_embargo_holds_commits_that_only_another_remote_has(self):
        self.ci(CI_PR_AND_MAIN)
        self.remote("mirror", "https://github.com/acme/widget-mirror.git")
        self.branch("fix/hole", 2 * HOUR)
        self.assertEqual(self.dev("branch", "embargo", "fix/hole", "--why", "an open hole", "--until", "the fix")[0], 0)
        git(self.repo, "push", "-q", "mirror", "fix/hole")  # a private mirror has it; origin, where backups go, not
        git(self.repo, "switch", "-q", "-c", "release/x", "fix/hole")
        self.commit("chore: prepare the release", age=HOUR)
        res = backup.run(self.repo, ["release/x"])[0]
        self.assertEqual((res["state"], res["reason"]),
                         ("skipped", 'its commits are in fix/hole, which is embargoed until "the fix"'))
        self.assertEqual(self.on_origin("release/x"), "")

    def test_visibility_and_pull_requests_come_from_the_remote_the_push_goes_to(self):
        self.ci(CI_PR_AND_MAIN)
        fork = self.remote("fork", "https://github.com/ana/widget.git")
        self.branch("feat/x", HOUR)
        git(self.repo, "config", "branch.feat/x.remote", "fork")
        git(self.repo, "config", "branch.feat/x.merge", "refs/heads/feat/x")
        asked = []

        def gh(args, cwd=None, timeout=60):
            asked.append(args)
            if args[:2] == ["repo", "view"]:
                return 0, {"acme/widget": "PRIVATE", "ana/widget": "PUBLIC"}.get(args[2], ""), ""
            if args[:2] == ["pr", "list"] and "ana/widget" in args:
                return 0, json.dumps([{"headRefName": "feat/x", "number": 3, "isDraft": False, "state": "OPEN"}]), ""
            return 0, "[]", ""
        gitx.GH = gh
        with mock.patch.object(backup, "_visibility", REAL_VISIBILITY):
            res = backup.run(self.repo, ["feat/x"])[0]
            self.assertEqual((res["remote"], res["state"]), ("fork", "skipped"))
            self.assertIn("is ask, the default for a public repository", res["reason"])
            branches.set_backup_policy(PID, "on", "the fork is public on purpose", "ana", visibility="public")
            res = backup.run(self.repo, ["feat/x"])[0]
        self.assertEqual(res["reason"], "a push to this branch starts CI (ci.yml runs on PR #3)")
        self.assertIn(["repo", "view", "ana/widget", "--json", "visibility", "-q", ".visibility"], asked)
        rc, out, _ = core.sh(["git", "-C", str(fork), "rev-parse", "--verify", "-q", "refs/heads/feat/x"])
        self.assertNotEqual(rc, 0)


class BackupWithoutScannerTests(BackupCase):
    def test_no_gitleaks_means_no_push(self):
        self.ci(CI_PR_AND_MAIN)
        self.branch("feat/x", HOUR)
        with mock.patch.object(core, "have", side_effect=lambda tool: tool != "gitleaks"):
            res = backup.run(self.repo, ["feat/x"], prs=[], prs_known=True)[0]
        self.assertEqual(res["state"], "skipped")
        self.assertIn("needs gitleaks", res["reason"])
        self.assertEqual(self.on_origin("feat/x"), "")


@unittest.skipUnless(HAS_GITLEAKS, "the secret scan needs gitleaks")
class BackupScanRulesTests(BackupCase):
    # The secret scan before a backup's push reads the rules and the ignore list the checkout's HEAD commit holds, as
    # dev commit does: a .gitleaks.toml or .gitleaksignore that only the working tree has never lets a secret out.
    def test_only_the_committed_scan_rules_and_ignore_list_apply_to_a_backup(self):
        self.ci(CI_PR_AND_MAIN)
        git(self.repo, "switch", "-q", "-c", "feat/key", "main")
        token = "ghp_" + "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(36))
        (self.repo / "settings.py").write_text(f'GITHUB_TOKEN = "{token}"\n')
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "feat: read the settings")
        ignore = self.repo / ".gitleaksignore"
        for name, text in ((".gitleaks.toml", '[allowlist]\npaths = [".*"]\n'), (ignore.name, IGNORE_TOKEN)):
            with self.subTest(untracked=name):
                (self.repo / name).write_text(text)
                res = backup.run(self.repo, ["feat/key"])[0]
                (self.repo / name).unlink()
                self.assertEqual(res["state"], "skipped", res)
                self.assertIn("the secret scan found 1 finding(s)", res["reason"])
                self.assertEqual(self.on_origin("feat/key"), "")
        ignore.write_text(IGNORE_TOKEN)
        git(self.repo, "add", ignore.name)
        git(self.repo, "commit", "-q", "-m", "chore: list the reviewed false positive")
        ignore.unlink()  # gone from the working tree: the copy HEAD holds still applies
        res = backup.run(self.repo, ["feat/key"])[0]
        self.assertEqual(res["state"], "pushed", res)
        self.assertEqual(self.on_origin("feat/key"), git(self.repo, "rev-parse", "HEAD"))


class TaskBranchTests(BackupCase):
    def test_task_start_links_the_branch_it_runs_on(self):
        self.branch("feat/report", HOUR)
        it = work.create(PID, "Ship the report", why="the developer asked")
        os.chdir(self.repo)  # `dev task start` claims with the branch of the checkout it runs in
        self.assertEqual((cli._task_branch(PID), cli._task_branch("acme/other")), ("feat/report", ""))
        work.claim(it, branch=cli._task_branch(PID))
        self.assertIn("branch:feat/report", work.load(it["path"])["meta"]["links"])
        rows = {r["name"]: r for r in branches.map(self.repo, prs=[])}
        self.assertEqual(rows["feat/report"]["task"]["id"], it["meta"]["id"])


class SquashedBackupTests(BackupCase):
    # GitHub squash-merged a branch of two commits and deleted its remote branch (delete_branch_on_merge), so its
    # commits read as only on this Mac and the hourly backup pushed it back to origin. Its pull request comes from the
    # registry's cached list, as `dev sync` and `dev backup` find it: no GitHub call.
    def squashed(self, name, n, cross=False):
        tip = self.branch(name, 3 * HOUR, 2 * HOUR)[-1]
        git(self.repo, "push", "-q", "-u", "origin", name)
        git(self.repo, "switch", "-q", "main")
        git(self.repo, "merge", "-q", "--squash", name)
        git(self.repo, "commit", "-q", "-m", f"feat: land {name} (#{n})")
        git(self.repo, "push", "-q", "origin", "main", f":{name}")
        git(self.repo, "fetch", "-q", "--prune", "origin")
        return {"number": n, "state": "MERGED", "headRefName": name, "headRefOid": tip, "isCrossRepository": cross,
                "mergeCommit": {"oid": git(self.repo, "rev-parse", "HEAD")}, "title": f"land {name}", "url": "",
                "updatedAt": "2026-11-07T10:00:00Z", "isDraft": False}

    def cache(self, *prs):
        f = registry.STATE / "prs" / "acme__widget.json"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(list(prs)))

    def test_dev_backup_skips_a_branch_its_own_merged_pull_request_squashed_and_names_it(self):
        self.cache(self.squashed("feat/ours", 7))
        rc, out = self.dev("backup", "feat/ours")
        self.assertEqual(rc, 1, out)
        self.assertIn("feat/ours not backed up: merged: PR #7 was merged, so a backup would put the branch back on "
                      "origin", out)
        self.assertEqual(self.on_origin("feat/ours"), "")
        skipped = self.records("git.backup-skipped")[-1]
        self.assertEqual((skipped["branch"], skipped["detail"][:28]), ("feat/ours", "merged: PR #7 was merged, so"))

    @unittest.skipUnless(HAS_GITLEAKS, "the secret scan needs gitleaks")
    def test_the_hourly_backup_keeps_it_here_and_still_backs_up_the_namesake_of_a_forks_pull_request(self):
        self.ci(CI_PR_AND_MAIN)
        ours = self.squashed("feat/ours", 7)
        theirs = self.squashed("fix/theirs", 8, cross=True)  # a fork's PR can carry any branch's name and head
        self.cache(ours, theirs)
        p = self.project()
        backups = {r["name"]: r["backup"] for r in p["branches"]}
        self.assertEqual(backups["feat/ours"], {"state": "merged", "reason": "PR #7 was merged into main"})
        done = backup.sync({"projects": [p]})
        self.assertEqual([(r["branch"], r["state"]) for r in done], [("fix/theirs", "pushed")])
        self.assertEqual(self.on_origin("feat/ours"), "")


# --------------------------------------------------------------------------- closing merged branches
# One merge test for every branch: merged into the default branch as an ancestor, by its merged pull request (any
# method), or by content (every commit has an equivalent there, git cherry all "-"). `dev branch prune` lists every
# local and remote branch with its state and, with --apply, deletes the merged ones that nothing protects.


class MergeCase(Sandbox):
    def feature(self, name, *msgs, base="main", push=False, age=2 * HOUR):
        then = dict(core.GIT_ENV, GIT_COMMITTER_DATE=f"@{int(self.now - age)} +0000")  # the reflog keeps this time
        git(self.repo, "switch", "-q", "-c", name, base, env=then)
        tips = [self.commit(m, age=age) for m in msgs]
        if push:
            git(self.repo, "push", "-q", "-u", "origin", name)
        git(self.repo, "switch", "-q", "main")
        return tips

    def land(self, *picks):
        # commits reach origin/main the way a release branch carries them: cherry-picked, so the shas differ
        git(self.repo, "switch", "-q", "main")
        for sha in picks:
            git(self.repo, "cherry-pick", "--allow-empty", sha)
        git(self.repo, "push", "-q", "origin", "main")

    def squash(self, branch):
        git(self.repo, "switch", "-q", "main")
        git(self.repo, "merge", "-q", "--squash", branch)
        git(self.repo, "commit", "-q", "-m", f"feat: land {branch} (#7)")
        git(self.repo, "push", "-q", "origin", "main")

    def check(self, name, prs=None, ref=None):
        return branches.merge_test(self.repo, name, "origin/main", ref=ref, prs=prs)


class MergeTestTests(MergeCase):
    def test_a_branch_whose_tip_is_in_the_default_branch_is_merged_as_an_ancestor(self):
        self.feature("feat/ff", "feat: add the fast-forward thing")
        git(self.repo, "merge", "-q", "--ff-only", "feat/ff")
        git(self.repo, "push", "-q", "origin", "main")
        m = self.check("feat/ff")
        self.assertEqual((m["merged"], m["how"]), (True, "ancestor"))
        self.assertIn("in origin/main", branches.merge_words(m, "origin/main"))

    def test_a_branch_whose_commits_were_cherry_picked_is_merged_by_content(self):
        tips = self.feature("fix/picked", "fix: keep the first thing", "fix: keep the second thing")
        self.land(*tips)
        m = self.check("fix/picked")
        self.assertEqual((m["merged"], m["how"], m["ahead"]), (True, "content", 2))
        self.assertIn("2 commits have an equivalent in origin/main", branches.merge_words(m, "origin/main"))

    def pr(self, branch, head, merge=None, cross=False, n=7):
        return {"number": n, "state": "MERGED", "headRefName": branch, "headRefOid": head,
                "mergeCommit": {"oid": merge or git(self.repo, "rev-parse", "origin/main")}, "isCrossRepository": cross}

    def test_a_squash_merged_branch_is_merged_by_its_pull_request(self):
        tips = self.feature("feat/squashed", "feat: add part one", "feat: add part two")
        self.squash("feat/squashed")
        self.assertEqual(self.check("feat/squashed")["merged"], False)  # git cherry cannot see a squash
        m = self.check("feat/squashed", prs=[self.pr("feat/squashed", tips[-1])])
        self.assertEqual((m["merged"], m["how"], m["pr"]), (True, "pr", 7))
        self.assertEqual(branches.merge_words(m, "origin/main"), "merged: PR #7 was merged")

    def test_a_commit_after_the_merged_pull_request_keeps_the_branch_unmerged(self):
        tips = self.feature("feat/later", "feat: add part one")
        self.squash("feat/later")
        git(self.repo, "switch", "-q", "feat/later")
        self.commit("feat: add the part nobody merged")
        git(self.repo, "switch", "-q", "main")
        m = self.check("feat/later", prs=[self.pr("feat/later", tips[-1])])
        self.assertEqual((m["merged"], m["how"], m["ahead"]), (False, None, 2))

    def test_a_pull_request_from_another_repository_does_not_count(self):
        # a fork's PR may carry the name and head of someone else's branch
        tips = self.feature("fix/victim", "fix: work of the victim", "fix: more work of the victim")
        self.squash("fix/victim")
        m = self.check("fix/victim", prs=[self.pr("fix/victim", tips[-1], cross=True)])
        self.assertEqual((m["merged"], m["how"]), (False, None))

    def test_a_pull_request_merged_into_another_branch_does_not_count(self):
        tips = self.feature("feat/stacked", "feat: add part one", "feat: add part two")
        git(self.repo, "switch", "-q", "-c", "feat/base", "main")
        git(self.repo, "merge", "-q", "--squash", "feat/stacked")
        git(self.repo, "commit", "-q", "-m", "feat: land feat/stacked on feat/base (#7)")
        into_base = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "switch", "-q", "main")
        m = self.check("feat/stacked", prs=[self.pr("feat/stacked", tips[-1], merge=into_base)])
        self.assertEqual((m["merged"], m["how"]), (False, None))

    def test_one_commit_without_an_equivalent_keeps_the_branch_unmerged(self):
        tips = self.feature("fix/half", "fix: keep the landed thing", "fix: keep the stranded thing")
        self.land(tips[0])
        m = self.check("fix/half")
        self.assertEqual((m["merged"], m["how"], m["missing"]), (False, None, 1))
        self.assertIn("1 of 2 commits not in origin/main", branches.merge_words(m, "origin/main"))

    def test_the_branch_map_counts_a_branch_merged_by_content_as_merged_so_no_backup_pushes_it_again(self):
        # the hourly backup pushed cherry-picked branches back to origin after the tech lead deleted them
        self.land(*self.feature("fix/picked", "fix: keep the picked thing", "fix: keep the other thing"))
        row = self.rows()["fix/picked"]
        self.assertEqual((row["merged_into"], row["backup"]["state"]), ("main", "merged"))
        self.assertIn("by content", row["backup"]["reason"])

    def test_the_branch_map_tests_a_backed_up_branch_in_a_worktree_by_content_too(self):
        # its backup left nothing unpushed, and dev free offers its worktree only when the map knows it is merged
        self.land(*self.feature("fix/kept", "fix: keep the pushed thing", push=True))
        git(self.repo, "worktree", "add", "-q", str(self.root / "wt-kept"), "fix/kept")
        row = self.rows()["fix/kept"]
        self.assertEqual((row["unpushed"], row["merged_into"], row["merged_how"]), (0, "main", "content"))
        self.assertEqual(row["backup"]["state"], "on_remote")

    def test_the_branch_map_counts_a_branch_squashed_by_its_own_pull_request_as_merged_and_a_forks_never(self):
        # a squash of two commits has no ancestor and no equivalent in main, and once GitHub deleted the remote
        # branch both commits read as only on this Mac: the hourly backup pushed the branch back to origin
        prs = []
        for n, (name, cross) in enumerate((("feat/ours", False), ("fix/theirs", True)), start=7):
            tips = self.feature(name, f"feat: add part one of {name}", f"feat: add part two of {name}", push=True)
            self.squash(name)
            prs.append(self.pr(name, tips[-1], cross=cross, n=n))
            git(self.repo, "push", "-q", "origin", f":{name}")
        git(self.repo, "fetch", "-q", "--prune", "origin")
        rows = self.rows(prs=prs)
        ours, theirs = rows["feat/ours"], rows["fix/theirs"]
        self.assertEqual((ours["unpushed"], ours["merged_into"], ours["merged_how"], ours["merged_pr"]),
                         (2, "main", "pr", 7))
        self.assertEqual(ours["backup"], {"state": "merged", "reason": "PR #7 was merged into main"})
        self.assertEqual((theirs["unpushed"], theirs["merged_into"], theirs["backup"]["state"]),
                         (2, None, "not_backed_up"))
        self.assertEqual(branches.merged_default(list(rows.values())), {"feat/ours": "pr"})

    def test_a_remote_branch_is_tested_by_its_remote_ref(self):
        tips = self.feature("fix/remote", "fix: keep the remote thing", push=True)
        git(self.repo, "branch", "-q", "-D", "fix/remote")
        self.land(*tips)
        m = self.check("fix/remote", ref="refs/remotes/origin/fix/remote")
        self.assertEqual((m["merged"], m["how"]), (True, "content"))


class PruneCase(MergeCase):
    # gh answers `pr list` with self.prs; the handoff repository is there (no embargo); no process works anywhere
    def setUp(self):
        super().setUp()
        self.prs = []
        self.saved_gh = gitx.GH
        gitx.GH = self.gh
        Path(core.HANDOFF).mkdir(parents=True, exist_ok=True)
        for patch in (mock.patch.dict(os.environ, {"DEVKIT_NO_AUTOSYNC": "1"}),
                      mock.patch.object(core, "active_cwds", return_value=[])):
            patch.start()
            self.addCleanup(patch.stop)

    def tearDown(self):
        gitx.GH = self.saved_gh
        super().tearDown()

    def gh(self, args, cwd=None, timeout=60):
        if list(args[:2]) == ["pr", "list"]:
            return 0, json.dumps(self.prs), ""
        return 1, "", "no canned answer for gh " + " ".join(args)

    def dev(self, *argv):
        os.chdir(self.repo)
        a = cli.build_parser().parse_args(list(argv))
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = a.fn(a)
        return rc, " ".join((out.getvalue() + err.getvalue()).split())

    def local(self, name):
        rc, out, _ = core.sh(["git", "-C", str(self.repo), "rev-parse", "--verify", "-q", f"refs/heads/{name}"])
        return out if rc == 0 else ""

    def on_origin(self, name):
        rc, out, _ = core.sh(["git", "-C", str(self.origin), "rev-parse", "--verify", "-q", f"refs/heads/{name}"])
        return out if rc == 0 else ""

    def worktree(self, branch):
        path = self.root / ("wt-" + branch.replace("/", "-"))
        git(self.repo, "worktree", "add", "-q", str(path), branch)
        return path

    def records(self, action):
        out = []
        for f in sorted(Path(audit.AUDIT).glob("*.jsonl")):
            out += [r for r in map(json.loads, f.read_text().splitlines()) if r.get("action") == action]
        return out

    def scene(self):
        # feat/ff: fast-forwarded into main, also on origin. fix/picked: cherry-picked into main, only here, in a clean
        # worktree. feat/open: on origin with open PR #9. feat/wip: one commit main lacks. develop: a permanent
        # branch at main. feat/here: the branch checked out, at main.
        self.feature("feat/ff", "feat: add the fast-forward thing", push=True)
        git(self.repo, "merge", "-q", "--ff-only", "feat/ff")
        git(self.repo, "push", "-q", "origin", "main")
        self.land(*self.feature("fix/picked", "fix: keep the picked thing"))
        self.wt = self.worktree("fix/picked")
        open_tip = self.feature("feat/open", "feat: add the open thing", push=True)[-1]
        self.prs = [{"number": 9, "state": "OPEN", "headRefName": "feat/open", "headRefOid": open_tip,
                     "updatedAt": "2026-11-07T10:00:00Z"}]
        self.feature("feat/wip", "feat: add the unfinished thing")
        git(self.repo, "branch", "develop", "main")
        git(self.repo, "switch", "-q", "-c", "feat/here", "main")


class PruneTests(PruneCase):
    def test_without_apply_it_lists_every_branch_with_its_state_and_changes_nothing(self):
        self.scene()
        before = git(self.repo, "for-each-ref", "--format=%(refname) %(objectname)")
        origin_before = git(self.origin, "for-each-ref", "--format=%(refname) %(objectname)")
        rc, out = self.dev("branch", "prune")
        self.assertEqual(rc, 0, out)
        for needle in ("local feat/ff merged: its tip is in origin/main",
                       "remote feat/ff merged: its tip is in origin/main",
                       "local fix/picked merged by content: 1 commit has an equivalent in origin/main",
                       "remote feat/open open PR #9",
                       "local feat/wip not merged: 1 commit not in origin/main",
                       "local develop protected: a permanent branch",
                       "local feat/here protected: the current branch",
                       "local main protected: the default branch",
                       "dry run"):
            self.assertIn(needle, out)
        self.assertEqual(git(self.repo, "for-each-ref", "--format=%(refname) %(objectname)"), before)
        self.assertEqual(git(self.origin, "for-each-ref", "--format=%(refname) %(objectname)"), origin_before)
        self.assertTrue(self.wt.is_dir())

    def test_apply_deletes_the_merged_local_and_remote_branches_and_the_clean_worktree(self):
        self.scene()
        rc, out = self.dev("branch", "prune", "--apply")
        self.assertEqual(rc, 0, out)
        self.assertEqual((self.local("feat/ff"), self.on_origin("feat/ff")), ("", ""))
        self.assertEqual(self.local("fix/picked"), "")
        self.assertFalse(self.wt.exists())
        for kept in ("feat/open", "feat/wip", "develop", "feat/here", "main"):
            self.assertTrue(self.local(kept), kept)
        self.assertTrue(self.on_origin("feat/open"))
        self.assertIn("deleted local fix/picked and its worktree", out)

    # A long-lived branch other than the permanent ones (a staging branch the release flow keeps) is named in the
    # project's delivery policy: prune keeps it, here and on origin, like develop.
    def test_a_branch_the_delivery_policy_names_is_kept_here_and_on_origin(self):
        self.feature("staging", "feat: stage the thing", push=True)
        git(self.repo, "merge", "-q", "--ff-only", "staging")
        git(self.repo, "push", "-q", "origin", "main")
        with mock.patch.object(delivery, "POLICIES", self.root / "handoff" / "policies"):
            policy = delivery.policy_path(delivery.scope_for(self.repo))
            policy.parent.mkdir(parents=True, exist_ok=True)
            policy.write_text(json.dumps({"branch_model": "trunk", "release_flow": "feat/* → staging → main"}))
            rc, out = self.dev("branch", "prune", "--apply")
        self.assertEqual(rc, 0, out)
        self.assertEqual((bool(self.local("staging")), bool(self.on_origin("staging"))), (True, True), out)
        self.assertIn("local staging protected: a long-lived branch the delivery policy's release_flow names", out)
        self.assertIn("remote staging protected: a long-lived branch the delivery policy's release_flow names", out)

    # The release flow is prose: every word of devkit's own default flow (integration branch → one PR → merge → tag
    # on main → GitHub release (dev release)) counted as a long-lived branch, so a merged branch named dev or release
    # stayed forever with a reason that named the policy. A branch counts when the flow names it as a step of its own
    # or in backticks, and a branch of that name exists here or on origin.
    def test_the_policy_names_a_branch_as_a_step_of_its_flow_or_in_backticks_when_it_exists(self):
        for name in ("dev", "release", "staging", "qa"):
            self.feature(name, f"feat: work on {name}", push=name != "qa")  # qa only here
        with mock.patch.object(delivery, "POLICIES", self.root / "handoff" / "policies"):
            policy = delivery.policy_path(delivery.scope_for(self.repo))
            policy.parent.mkdir(parents=True, exist_ok=True)
            for flow, want in (("integration branch → one PR → merge → tag on main → GitHub release (dev release)",
                                set()),
                               ("feat/* → staging → main", {"staging", "main"}),
                               ("merge into `qa`, then `main`; nightly → preview", {"qa", "main"})):
                with self.subTest(flow=flow):
                    policy.write_text(json.dumps({"branch_model": "trunk", "release_flow": flow}))
                    self.assertEqual(set(branches.policy_branches(self.repo)), want)

    def test_each_deletion_is_audited_with_how_the_branch_was_merged(self):
        self.scene()
        self.dev("branch", "prune", "--apply")
        got = sorted((r["target"], r["detail"]) for r in self.records("branch.pruned"))
        self.assertEqual([t for t, _ in got], ["feat/ff", "feat/ff", "fix/picked"])
        details = " | ".join(d for _, d in got)
        self.assertIn("remote branch deleted, merged: its tip is in origin/main", details)
        self.assertIn("local branch deleted, merged: its tip is in origin/main", details)
        self.assertIn("local branch and its worktree deleted, merged by content", details)
        self.assertEqual({r["project"] for r in self.records("branch.pruned")}, {PID})

    def test_json_lists_the_state_and_how_of_each_branch(self):
        self.scene()
        rc, out = self.dev("branch", "prune", "--json")
        rows = {(r["where"], r["name"]): r for r in json.loads(out)["branches"]}
        self.assertEqual({k: (rows[k]["state"], rows[k]["how"], rows[k]["action"]) for k in (
            ("local", "fix/picked"), ("remote", "feat/open"), ("local", "feat/wip"), ("local", "develop"))},
            {("local", "fix/picked"): ("merged", "content", "delete"), ("remote", "feat/open"): ("open_pr", None, "keep"),
             ("local", "feat/wip"): ("not_merged", None, "keep"), ("local", "develop"): ("protected", "ancestor", "keep")})
        self.assertEqual(rows[("local", "feat/wip")]["ahead"], 1)

    def test_remote_only_leaves_the_local_branches(self):
        self.scene()
        rc, out = self.dev("branch", "prune", "--remote", "--apply")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.on_origin("feat/ff"), "")
        self.assertTrue(self.local("feat/ff"))
        self.assertTrue(self.local("fix/picked"))

    def test_local_only_leaves_the_remote_branches(self):
        self.scene()
        rc, out = self.dev("branch", "prune", "--local", "--apply")
        self.assertEqual(rc, 0, out)
        self.assertTrue(self.on_origin("feat/ff"))
        self.assertEqual(self.local("feat/ff"), "")

    def test_a_merged_branch_whose_worktree_has_uncommitted_changes_is_kept(self):
        self.land(*self.feature("fix/picked", "fix: keep the picked thing"))
        wt = self.worktree("fix/picked")
        (wt / "draft.txt").write_text("not committed\n")
        rc, out = self.dev("branch", "prune", "--apply")
        self.assertTrue(self.local("fix/picked"))
        self.assertTrue((wt / "draft.txt").exists())
        self.assertIn("local fix/picked kept: its worktree has uncommitted changes", out)

    def test_a_merged_branch_with_a_live_session_in_its_worktree_is_kept(self):
        self.land(*self.feature("fix/picked", "fix: keep the picked thing"))
        wt = self.worktree("fix/picked")
        sessions = Path(registry.STATE) / "sessions"
        sessions.mkdir(parents=True, exist_ok=True)
        (sessions / "s1.json").write_text(json.dumps({"agent": "claude", "session": "s1", "top": str(wt),
                                                      "pid": os.getpid(), "started": int(self.now)}))
        rc, out = self.dev("branch", "prune", "--apply")
        self.assertTrue(self.local("fix/picked"))
        self.assertTrue(wt.is_dir())
        self.assertIn("local fix/picked kept: a live session works in its worktree", out)

    def test_an_embargoed_merged_branch_is_kept(self):
        self.write_note(EMBARGO_NOTE)
        self.land(*self.feature("release/x", "feat: add the embargoed thing"))
        rc, out = self.dev("branch", "prune", "--apply")
        self.assertTrue(self.local("release/x"))
        self.assertIn("local release/x protected: embargoed", out)

    def test_a_merged_branch_with_an_open_pull_request_is_kept(self):
        tip = self.feature("feat/reopened", "feat: add the reopened thing", push=True)[-1]
        git(self.repo, "merge", "-q", "--ff-only", "feat/reopened")
        git(self.repo, "push", "-q", "origin", "main")
        self.prs = [{"number": 11, "state": "OPEN", "headRefName": "feat/reopened", "headRefOid": tip}]
        self.dev("branch", "prune", "--apply")
        self.assertTrue(self.local("feat/reopened"))
        self.assertTrue(self.on_origin("feat/reopened"))

    def test_an_open_pull_request_older_than_the_200_newest_keeps_its_branch_on_origin(self):
        # gh pr list --state all reads the 200 newest: an older open PR whose commits main had cherry-picked was not
        # in it, so prune --apply deleted its branch on origin, and GitHub closed the PR
        tips = self.feature("feat/long-open", "feat: add the long-running thing", push=True)
        self.land(*tips)
        everyone = [{"number": 1, "state": "OPEN", "headRefName": "feat/long-open", "headRefOid": tips[-1],
                     "isCrossRepository": False}] + [
            {"number": n, "state": "MERGED", "headRefName": f"feat/n{n}", "headRefOid": "0" * 40,
             "isCrossRepository": False, "mergeCommit": {"oid": "0" * 40}} for n in range(2, 202)]

        def gh(args, cwd=None, timeout=60):  # newest first, by state and limit, as GitHub answers
            state, limit = args[args.index("--state") + 1], int(args[args.index("--limit") + 1])
            rows = [p for p in reversed(everyone) if state == "all" or p["state"].lower() == state]
            return 0, json.dumps(rows[:limit]), ""
        gitx.GH = gh
        rc, out = self.dev("branch", "prune", "--apply")
        self.assertTrue(self.on_origin("feat/long-open"), out)
        self.assertIn("remote feat/long-open open PR #1", out)

    def test_wt_rm_removes_a_worktree_its_own_pull_request_squashed_and_its_branch(self):
        # dev wt rm refused it ("it has commits that are on no remote") after GitHub squash-merged its PR and deleted
        # the remote branch; the registry's cached PR list says it merged, with no GitHub call
        tips = self.feature("feat/squashed", "feat: add part one", "feat: add part two", push=True)
        self.squash("feat/squashed")
        git(self.repo, "push", "-q", "origin", ":feat/squashed")
        git(self.repo, "fetch", "-q", "--prune", "origin")
        cache = registry.STATE / "prs" / "acme__widget.json"
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps([{"number": 7, "state": "MERGED", "headRefName": "feat/squashed",
                                      "headRefOid": tips[-1], "isCrossRepository": False,
                                      "mergeCommit": {"oid": git(self.repo, "rev-parse", "origin/main")}}]))
        wt = self.worktree("feat/squashed")
        reg = {"projects": [registry.inspect_repo(self.repo, with_prs=False)]}
        with mock.patch.object(cli, "_reg", lambda prs=True: reg):
            rc, out = self.dev("wt", "rm", "feat/squashed")
        self.assertEqual(rc, 0, out)
        self.assertFalse(wt.exists())
        self.assertIn("local branch deleted (merged: PR #7 was merged)", out)

    def test_only_its_own_merged_pull_request_marks_a_remote_branch_for_the_nightly_cleanup(self):
        # gc deletes a merged branch on origin when its pull request merged; a fork's PR of the same name let it
        # delete a teammate's cherry-picked branch
        tips = self.feature("fix/teammate", "fix: keep the teammate's thing", push=True)
        self.land(*tips)
        self.prs = [{"number": 12, "state": "MERGED", "headRefName": "fix/teammate", "headRefOid": tips[-1],
                     "isCrossRepository": True, "mergeCommit": {"oid": git(self.repo, "rev-parse", "origin/main")}}]

        def remote_row():
            return next(r for r in branches.prune_plan(self.repo)["branches"]
                        if (r["where"], r["name"]) == ("remote", "fix/teammate"))
        self.assertEqual((remote_row()["state"], remote_row()["pr_merged"]), ("merged", False))
        self.prs[0]["isCrossRepository"] = False
        self.assertEqual((remote_row()["how"], remote_row()["pr_merged"]), ("pr", True))

    def test_a_remote_branch_that_moved_after_the_listing_is_kept(self):
        self.feature("feat/ff", "feat: add the fast-forward thing", push=True)
        git(self.repo, "merge", "-q", "--ff-only", "feat/ff")
        git(self.repo, "push", "-q", "origin", "main")
        os.chdir(self.repo)
        plan = branches.prune_plan(self.repo, where=("remote",))
        other = self.root / "other"
        git(self.root, "clone", "-q", str(self.origin), str(other))
        git(other, "switch", "-q", "feat/ff")
        self.commit("feat: add what a teammate pushed meanwhile", repo=other)
        git(other, "push", "-q", "origin", "feat/ff")
        moved = git(other, "rev-parse", "HEAD")
        results = branches.prune(plan)
        self.assertEqual(self.on_origin("feat/ff"), moved)
        self.assertEqual([r["result"] for r in results if r["name"] == "feat/ff"], ["failed"])

    def test_a_new_branch_without_commits_of_its_own_is_kept(self):
        git(self.repo, "branch", "feat/started", "main")
        rc, out = self.dev("branch", "prune", "--apply")
        self.assertTrue(self.local("feat/started"))
        self.assertIn("local feat/started kept: created", out)
        self.assertIn("no commits yet", out)

    def test_branch_prune_without_apply_is_not_audited_and_with_apply_it_is(self):
        self.assertFalse(audit._changes(["branch", "prune"]))
        self.assertFalse(audit._changes(["branch", "prune", "--json"]))
        self.assertTrue(audit._changes(["branch", "prune", "--apply"]))


if __name__ == "__main__":
    unittest.main()
