# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""`dev pr merge --on-local-evidence` (a PR whose checks GitHub never started for an account limit, merged on the local
CI evidence of its head) and `dev pr merge --keep-branch` in a repository that deletes merged branches.

Offline: the repositories of tests.test_gitx (a bare origin, gh replaced by canned JSON).
Run: python3 -m unittest tests.test_pr_merge_local -v
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)

from devkit import audit, gitx, work  # noqa: E402
from test_gitx import ME, Sandbox, _pr, dev, git  # noqa: E402

# What GitHub's check run annotation says when Actions cannot start a job on the account (seen on a real run)
BILLING = "The job was not started because your account is locked due to a billing issue."
WHY = "GitHub Actions cannot start on this account (billing lock); the full local suite passed"


def check(name, job, conclusion="FAILURE"):
    """A check run of the PR's head as gh's statusCheckRollup lists it: GitHub gives a job it never started a start
    time too."""
    return {"__typename": "CheckRun", "name": name, "status": "COMPLETED", "conclusion": conclusion,
            "startedAt": "2026-12-24T23:51:03Z", "completedAt": "2026-12-24T23:51:10Z", "workflowName": "ci",
            "detailsUrl": f"https://github.com/acme/widget/actions/runs/51689289852/job/{job}"}


class MergeOnLocalEvidenceTests(unittest.TestCase):
    def branch(self, s):
        """feat/invoice with a commit, checked out, and an open work item linked to it."""
        s.branch("feat/invoice")
        s.commit("feat(invoice): add csv export", {"inv.py": "x\n"})
        return work.claim(work.create("acme/widget", "Export invoices", a=ME), a=ME, branch="feat/invoice")

    def passed_here(self, s):
        """A passed `dev ci --run` on HEAD's tree."""
        c = s.ctx()
        return gitx.record_evidence(c, "run", gitx._head(c.top)[1], note="python3 -m unittest: 42 passed")

    def pr(self, s, checks, ran=(), notes=None, head=None, base=None):
        """PR #7 of feat/invoice at `head` (default HEAD) into main at `base` (default: main on origin, as GitHub
        reports it) with `checks`. The job of each check is one of `head`, with no steps (it never started) unless
        its id is in `ran`; its annotation is the billing lock unless `notes` gives another."""
        head = head or s.head()
        s.gh.on(["repo", "view"], {"squashMergeAllowed": True, "viewerDefaultMergeMethod": "SQUASH",
                                   "deleteBranchOnMerge": True})
        s.gh.on(["pr", "merge"], "")
        s.gh.on(["pr", "view"], _pr(headRefOid=head, baseRefOid=base or s.head("main", repo=s.origin),
                                    statusCheckRollup=checks, mergeStateStatus="UNSTABLE",
                                    mergeCommit={"oid": "abc1234" + "0" * 33}))
        for ch in checks:
            job = (ch.get("detailsUrl") or ch.get("targetUrl")).rsplit("/", 1)[1]
            steps = [{"name": "Set up job", "conclusion": "success"}, {"name": "tests", "conclusion": "failure"}] \
                if int(job) in ran else []
            s.gh.on(["api", f"repos/acme/widget/actions/jobs/{job}"],
                    {"id": int(job), "head_sha": head, "status": "completed", "conclusion": "failure", "steps": steps})
            s.gh.on(["api", f"repos/acme/widget/check-runs/{job}/annotations"],
                    [{"annotation_level": "failure", "message": (notes or {}).get(int(job), BILLING)}])
        return head

    def merge(self, *flags):
        return dev("pr", "merge", "7", "--on-local-evidence", "--why", WHY, *flags)

    def test_a_pr_whose_checks_never_started_for_an_account_limit_merges_on_local_evidence(self):
        with Sandbox() as s:
            item = self.branch(s)
            self.passed_here(s)
            head = self.pr(s, [check("tests (Python 3.9)", 11), check("Security scans", 12),
                               check("lint", 13, conclusion="SUCCESS")])
            rc, out, err = self.merge()
            self.assertEqual(rc, 0, out + err)
            call, = s.gh.called("pr", "merge")
            self.assertEqual(call[call.index("--match-head-commit") + 1], head)
            self.assertIn("merged #7 (squash) into main", out)
            self.assertIn("on local CI evidence (dev ci --run", out)
            self.assertIn("in place of 2 check(s) GitHub never started: " + BILLING, out)
            rec, = audit.query(action="dev.pr.merge.local-evidence")
            self.assertEqual((rec["target"], rec["why"], rec["evidence"]["commit"]), ("acme/widget#7", WHY, head))
            self.assertIn("tests (Python 3.9), Security scans", rec["detail"])
            self.assertEqual(work.load(item["path"])["meta"]["status"], "done")  # the usual post-merge work

    def test_the_dry_run_says_what_it_would_merge_past_and_records_nothing(self):
        with Sandbox() as s:
            self.branch(s)
            self.passed_here(s)
            self.pr(s, [check("tests (Python 3.9)", 11)])
            rc, out, err = self.merge("--dry-run")
            self.assertEqual(rc, 0, out + err)
            self.assertIn("dry run: would merge #7 (squash) into main", out)
            self.assertIn("on local CI evidence (dev ci --run", out)
            self.assertEqual(s.gh.called("pr", "merge"), [])
            self.assertEqual(audit.query(action="dev.pr.merge.local-evidence"), [])

    def test_a_check_that_ran_and_failed_is_never_merged_past(self):
        with Sandbox() as s:
            self.branch(s)
            self.passed_here(s)
            self.pr(s, [check("tests (Python 3.9)", 11), check("Security scans", 12)], ran={12})
            rc, out, err = self.merge()
            self.assertEqual(rc, 2, out + err)
            self.assertIn("“Security scans” ran and failed", err)
            self.assertNotIn("tests (Python 3.9)", err)
            self.assertEqual(s.gh.called("pr", "merge"), [])
            self.assertEqual(audit.query(action="dev.pr.merge.local-evidence"), [])

    def test_a_job_kept_from_starting_for_another_reason_is_never_merged_past(self):
        with Sandbox() as s:
            self.branch(s)
            self.passed_here(s)
            label = "The job was not started because no runner has the label macos-27-xl."
            self.pr(s, [check("tests (Python 3.9)", 11), check("tests (macOS)", 12)], notes={12: label})
            rc, out, err = self.merge()
            self.assertEqual(rc, 2, out + err)
            self.assertIn("“tests (macOS)” never started, but not for an account limit: " + label, err)
            self.assertEqual(s.gh.called("pr", "merge"), [])

    def test_checks_that_never_reported_or_still_run_are_never_merged_past(self):
        cases = (([], "no check of #7 reported"),
                 ([dict(check("tests (Python 3.9)", 11), status="IN_PROGRESS", conclusion="")],
                  "“tests (Python 3.9)” is still running"))
        for checks, said in cases:
            with self.subTest(said=said), Sandbox() as s:
                s.write(".github/workflows/ci.yml", "on: [pull_request]\njobs:\n  t:\n    runs-on: ubuntu-latest\n"
                                                    "    steps:\n      - run: echo hi\n")
                self.branch(s)
                self.passed_here(s)
                self.pr(s, checks)
                rc, out, err = self.merge()
                self.assertEqual(rc, 2, out + err)
                self.assertIn(said, err)
                self.assertEqual(s.gh.called("pr", "merge"), [])

    def test_a_pr_whose_checks_passed_needs_no_local_evidence(self):
        with Sandbox() as s:
            self.branch(s)
            self.passed_here(s)
            self.pr(s, [check("tests (Python 3.9)", 11, conclusion="SUCCESS")])
            rc, out, err = self.merge()
            self.assertEqual(rc, 2, out + err)
            self.assertIn("no check of #7 failed", err)
            self.assertIn("dev pr merge 7", err)
            self.assertEqual(s.gh.called("pr", "merge"), [])

    def test_the_head_needs_passed_local_evidence_of_its_own_tree(self):
        with Sandbox() as s:
            self.branch(s)
            self.pr(s, [check("tests (Python 3.9)", 11)])
            rc, out, err = self.merge()  # no local run at all
            self.assertEqual(rc, 2, out + err)
            self.assertIn(f"no local CI evidence for {s.head()[:7]}, the head of PR #7", err)
            self.passed_here(s)
            s.commit("fix(invoice): round totals")  # the head moved on after the local run
            self.pr(s, [check("tests (Python 3.9)", 11)])
            rc, out, err = self.merge()
            self.assertEqual(rc, 2, out + err)
            self.assertIn(f"no local CI evidence for {s.head()[:7]}, the head of PR #7", err)
            self.assertIn("verified a different tree", err)
            self.pr(s, [check("tests (Python 3.9)", 11)], head="f" * 40)  # a head this checkout does not have
            rc, out, err = self.merge()
            self.assertEqual(rc, 2, out + err)
            self.assertIn("is not in this checkout", err)
            self.assertEqual(s.gh.called("pr", "merge"), [])

    def test_the_reason_is_required(self):
        with Sandbox() as s:
            self.branch(s)
            self.passed_here(s)
            self.pr(s, [check("tests (Python 3.9)", 11)])
            for why in ((), ("--why", "  ")):
                with self.subTest(why=why):
                    rc, out, err = dev("pr", "merge", "7", "--on-local-evidence", *why)
                    self.assertEqual(rc, 2, out + err)
                    self.assertIn("--on-local-evidence needs --why", err)
            rc, out, err = dev("pr", "merge", "7", "--on-local-evidence", "--why", WHY, "--auto")
            self.assertEqual(rc, 2, out + err)
            self.assertIn("--auto waits for GitHub's checks", err)
            self.assertEqual(s.gh.called("pr", "merge"), [])

    def test_a_head_that_does_not_contain_its_base_is_never_merged_on_local_evidence(self):
        # GitHub merges onto main as it is now, and a PR behind an unprotected main shows UNSTABLE, not BEHIND: the
        # local run verified the head's tree, not the tree the merge would land
        with Sandbox() as s:
            self.branch(s)
            self.passed_here(s)
            s.advance_main()  # main moved on since the branch was cut, and this checkout has not fetched it yet
            base = s.head("main", repo=s.origin)
            self.pr(s, [check("tests (Python 3.9)", 11)])
            rc, out, err = self.merge()
            self.assertEqual(rc, 2, out + err)
            self.assertIn(f"PR #7's head {s.head()[:7]} does not contain main at {base[:7]}", err)
            self.assertIn("git switch feat/invoice (or its worktree), dev rebase, dev ci --run, "
                          "dev push --force-with-lease, then dev pr merge 7 --on-local-evidence", err)
            self.pr(s, [check("tests (Python 3.9)", 11)], base="e" * 40)  # a base this checkout cannot fetch
            rc, out, err = self.merge()
            self.assertEqual(rc, 2, out + err)
            self.assertIn("the base of PR #7, main at eeeeeee, is not in this checkout", err)
            self.assertEqual(s.gh.called("pr", "merge"), [])
            rc, out, err = dev("rebase")  # the head contains the base now: the merge goes ahead
            self.assertEqual(rc, 0, out + err)
            self.passed_here(s)
            self.pr(s, [check("tests (Python 3.9)", 11)])
            rc, out, err = self.merge()
            self.assertEqual(rc, 0, out + err)
            self.assertIn("merged #7 (squash) into main", out)

    def test_a_head_missing_the_base_tip_is_never_merged_when_github_reports_an_older_base(self):
        # GitHub's baseRefOid can lag the base branch, and GitHub merges onto the branch's tip: the head holds the
        # base GitHub reports, but not main as origin has it now
        with Sandbox() as s:
            self.branch(s)
            self.passed_here(s)
            reported = s.head("main", repo=s.origin)
            s.advance_main()
            tip = s.head("main", repo=s.origin)
            self.pr(s, [check("tests (Python 3.9)", 11)], base=reported)
            rc, out, err = self.merge()
            self.assertEqual(rc, 2, out + err)
            self.assertIn(f"PR #7's head {s.head()[:7]} does not contain main at {tip[:7]}", err)
            self.assertIn("git switch feat/invoice (or its worktree), dev rebase, dev ci --run, "
                          "dev push --force-with-lease, then dev pr merge 7 --on-local-evidence", err)
            self.assertEqual(s.gh.called("pr", "merge"), [])
            self.assertEqual(audit.query(action="dev.pr.merge.local-evidence"), [])

    def test_the_base_tip_is_read_from_origin_when_the_fetch_config_maps_only_the_branch(self):
        # a clone of one branch fetches only that branch by default, which would leave origin/main where it was
        with Sandbox() as s:
            self.branch(s)
            self.passed_here(s)
            reported = s.head("main", repo=s.origin)
            git(s.repo, "config", "remote.origin.fetch", "+refs/heads/feat/invoice:refs/remotes/origin/feat/invoice")
            s.advance_main()
            tip = s.head("main", repo=s.origin)
            self.pr(s, [check("tests (Python 3.9)", 11)], base=reported)
            rc, out, err = self.merge()
            self.assertEqual(rc, 2, out + err)
            self.assertIn(f"PR #7's head {s.head()[:7]} does not contain main at {tip[:7]}", err)
            self.assertEqual(s.gh.called("pr", "merge"), [])

    def test_a_base_that_cannot_be_fetched_is_never_trusted_as_github_reports_it(self):
        # without the fetch nothing shows where the base branch is now, and the base GitHub reports can lag it
        with Sandbox() as s:
            self.branch(s)
            self.passed_here(s)
            self.pr(s, [check("tests (Python 3.9)", 11)])
            s.origin.rename(s.origin.with_name("unreachable.git"))
            rc, out, err = self.merge()
            self.assertEqual(rc, 2, out + err)
            self.assertIn("git fetch origin main failed", err)
            self.assertIn("git fetch origin main, then dev pr merge 7 --on-local-evidence", err)
            self.assertEqual(s.gh.called("pr", "merge"), [])
            self.assertEqual(audit.query(action="dev.pr.merge.local-evidence"), [])

    def test_only_a_check_run_of_the_heads_own_job_stands_for_a_check_github_never_started(self):
        status = {"__typename": "StatusContext", "context": "external/deploy", "state": "FAILURE",
                  "targetUrl": "https://github.com/acme/widget/actions/runs/51689289852/job/12"}
        for case in ("a commit status linking a job", "a job of another commit"):
            with self.subTest(case=case), Sandbox() as s:
                self.branch(s)
                self.passed_here(s)
                if case == "a commit status linking a job":
                    self.pr(s, [check("tests (Python 3.9)", 11), status])  # job 12 never started either
                    said = "“external/deploy” failed, and it is no GitHub Actions check run whose start can be checked"
                else:
                    self.pr(s, [check("tests (Python 3.9)", 11)])
                    old = s.head("main")  # the job GitHub never started for an earlier commit
                    s.gh.on(["api", "repos/acme/widget/actions/jobs/11"],
                            {"id": 11, "head_sha": old, "status": "completed", "conclusion": "failure", "steps": []})
                    said = f"“tests (Python 3.9)” is a job of {old[:7]}, not of the PR's head {s.head()[:7]}"
                rc, out, err = self.merge()
                self.assertEqual(rc, 2, out + err)
                self.assertIn(said, err)
                self.assertEqual(s.gh.called("pr", "merge"), [])
                self.assertEqual(audit.query(action="dev.pr.merge.local-evidence"), [])

    def test_only_evidence_a_local_run_produced_stands_in_for_the_checks(self):
        cases = (("attested", None, "an attested local run (--ci-passed)"),
                 ("marked", None, "`dev ci --mark-passed`"),
                 ("host-only", "marked", "carried over from `dev ci --mark-passed`"),
                 ("host-only", "run", None), ("resumed", None, None))
        for how, base, said in cases:
            with self.subTest(how=how, base=base), Sandbox() as s:
                self.branch(s)
                c = s.ctx()
                extra = {"base": {"sha": s.head("main"), "tree": gitx._head(c.top, "main")[1], "how": base},
                         "changes": [".github/workflows/ci.yml: timeout-minutes"]} if base else {}
                gitx.record_evidence(c, how, gitx._head(c.top)[1], **extra)
                self.pr(s, [check("tests (Python 3.9)", 11)])
                rc, out, err = self.merge()
                if said is None:
                    self.assertEqual(rc, 0, out + err)
                    self.assertIn("merged #7 (squash) into main", out)
                    continue
                self.assertEqual(rc, 2, out + err)
                self.assertIn(f"the local CI evidence for {s.head()[:7]} is {said}, not a local run", err)
                self.assertIn("dev ci --run, then dev pr merge 7 --on-local-evidence", err)
                self.assertEqual(s.gh.called("pr", "merge"), [])

    def test_a_reason_without_the_option_is_refused_not_ignored(self):
        with Sandbox() as s:
            self.branch(s)
            self.pr(s, [check("tests (Python 3.9)", 11, conclusion="SUCCESS")])  # it would merge
            rc, out, err = dev("pr", "merge", "7", "--why", WHY)
            self.assertEqual(rc, 2, out + err)
            self.assertIn("--why is the reason for --on-local-evidence", err)
            self.assertIn('dev pr merge 7 --on-local-evidence --why "<reason>"', err)
            self.assertEqual(s.gh.called("pr", "merge"), [])

    def test_without_the_option_failing_checks_still_refuse_the_merge(self):
        for ran, hint in ((set(), True), ({11}, False)):
            with self.subTest(ran=ran), Sandbox() as s:
                self.branch(s)
                self.passed_here(s)
                self.pr(s, [check("tests (Python 3.9)", 11)], ran=ran)
                rc, out, err = dev("pr", "merge", "7")
                self.assertEqual(rc, 2, out + err)
                self.assertIn("checks are failing", err)
                # the way through is named only when every failing check never started for an account limit
                self.assertEqual("dev pr merge 7 --on-local-evidence --why" in err, hint, err)
                self.assertEqual(s.gh.called("pr", "merge"), [])


class KeepBranchInARepositoryThatDeletesMergedBranchesTests(unittest.TestCase):
    def pr(self, s, deletes, **kw):
        s.branch("feat/invoice")
        s.commit("feat(invoice): add csv export", {"inv.py": "x\n"})
        s.gh.on(["repo", "view"], {"squashMergeAllowed": True, "viewerDefaultMergeMethod": "SQUASH",
                                   "deleteBranchOnMerge": deletes})
        s.gh.on(["api", "repos/acme/widget"], {"allow_auto_merge": True})
        s.gh.on(["pr", "merge"], "")
        s.gh.on(["pr", "view"], _pr(headRefOid=s.head(), mergeCommit={"oid": "abc1234" + "0" * 33}, **kw))

    def test_keep_branch_says_github_deletes_the_remote_branch_anyway(self):
        said = "GitHub deletes the remote branch anyway: the repository deletes merged branches"
        for flags in ((), ("--dry-run",)):
            with self.subTest(flags=flags), Sandbox() as s:
                self.pr(s, deletes=True)
                rc, out, err = dev("pr", "merge", "7", "--keep-branch", *flags)
                self.assertEqual(rc, 0, out + err)
                self.assertIn("feat/invoice kept here only", out)
                self.assertIn(said, out)
                self.assertNotIn("--delete-branch", (s.gh.called("pr", "merge") or [[]])[0])
                self.assertTrue(gitx._ref_sha(s.repo, "refs/heads/feat/invoice"))  # the local branch stays
        with Sandbox() as s:  # an auto-merge GitHub does later deletes it then
            self.pr(s, deletes=True, statusCheckRollup=[{"status": "IN_PROGRESS"}], mergeStateStatus="BLOCKED")
            s.gh.on(["pr", "view"], {"state": "OPEN", "autoMergeRequest": {"mergeMethod": "SQUASH"}},
                    when=lambda args: "autoMergeRequest" in args[-1])
            rc, out, err = dev("pr", "merge", "7", "--keep-branch", "--auto")
            self.assertEqual(rc, 0, out + err)
            self.assertIn("auto-merge (squash) enabled for #7", out)
            self.assertIn(said, out)
        with Sandbox() as s:  # a repository that keeps merged branches: nothing to say of GitHub
            self.pr(s, deletes=False)
            rc, out, err = dev("pr", "merge", "7", "--keep-branch")
            self.assertEqual(rc, 0, out + err)
            self.assertIn("merged #7 (squash) into main", out)
            self.assertNotIn("GitHub deletes", out)


if __name__ == "__main__":
    unittest.main()
