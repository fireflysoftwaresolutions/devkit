# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""The registry workflow: it folds every payload comment of a registry issue into the one record comment its bot
writes, keeps the abuse limits, moves a duplicate's votes to the first issue, marks bugs fixed when a release is
published, and reopens regressions. A fake GitHub stands in for the API, the events are GitHub's own JSON shapes
written to a file as the runner does, and the workflow file is checked for its hardening."""
import copy
import hashlib
import hmac
import importlib.util
import io
import json
import os
import re
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.parse
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)

from devkit import bugs  # noqa: E402

_spec = importlib.util.spec_from_file_location("bug_registry_action", ROOT / "tools" / "bug_registry_action.py")
action = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(action)

WORKFLOW = ROOT / ".github" / "workflows" / "bug-registry.yml"
KEY = "5c" * 32
FP = bugs.fingerprint("crash", exc_class="KeyError", frames=("work.actor_str",))  # what the report fixture hashes
FP2 = bugs.fingerprint("crash", exc_class="ValueError", frames=("work.actor_str",))  # another bug's fingerprint
NOW = 1_800_000_000.0  # 2027-01-15T08:00:00Z
DAY = 86400.0
TODAY = "2027-01-15"
BOT = {"login": "github-actions[bot]", "id": 41898282, "type": "Bot"}
# who edited a comment, as GitHub's GraphQL edit history names the account: the workflow's bot without "[bot]"
WORKFLOW_EDITOR = {"login": "github-actions", "type": "Bot"}
MAINTAINER = {"login": "maint", "type": "User"}


def _iso(ts: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


def _user(n: int) -> dict:
    return {"login": f"user{n}", "id": n, "type": "User"}


def _account(account_id: int, key: str = KEY) -> str:
    """The digest an older workflow published for an account on every bug: the keyed hash of the account id alone."""
    return hmac.new(key.encode(), str(account_id).encode(), hashlib.sha256).hexdigest()


def _h(account_id: int, key: str = KEY, fp: str = FP) -> str:
    """The digest that stands for an account in one bug's record: keyed by the bug's fingerprint as well."""
    data = b"bug\0" + fp.encode() + b"\0" + _account(account_id, key).encode()
    return hmac.new(key.encode(), data, hashlib.sha256).hexdigest()


def _report2():
    """A valid report of the bug FP2 names."""
    return _payload("report", fp=FP2, exc_class="ValueError")


def _payload(kind, fp=FP, **fields):
    base = {"devkit_bug": 1, "type": kind, "fingerprint": fp, "version": "26.11.7"}
    if kind == "report":
        base.update({"impact": "blocked", "kind": "crash", "command": "progress step", "exc_class": "KeyError",
                     "frames": ["work.actor_str"]})
    elif kind == "vote":
        base.update({"impact": "blocked", "window": TODAY})
    elif kind == "detour":
        base.update({"steps": [{"dev": "sync --offline"}], "evidence": {"successes": 1}})
    elif kind in ("confirm", "failed"):
        base.update({"detour_id": "d1"})
    base.update(fields)
    return base


def _body(payload) -> str:
    return bugs.render_payload(payload)


# GitHub's event payloads, trimmed to the fields the workflow reads; each test fills in the issue and comment it is
# about and writes the event to a file, as the runner does.
EVENTS = {
    "issues": {
        "action": "opened",
        "issue": {"number": 12, "title": "[bug] crash in dev progress step: KeyError", "body": "",
                  "user": {"login": "user1", "id": 1, "type": "User"}, "author_association": "NONE", "labels": [],
                  "state": "open", "state_reason": None, "created_at": "2027-01-15T07:00:00Z", "closed_at": None},
        "repository": {"full_name": "owner/registry", "default_branch": "main"},
        "sender": {"login": "user1", "id": 1, "type": "User"},
    },
    "issue_comment": {
        "action": "created",
        "issue": {"number": 12, "title": "[bug] crash in dev progress step: KeyError", "body": "",
                  "user": {"login": "user1", "id": 1, "type": "User"}, "author_association": "NONE",
                  "labels": [{"name": "devkit-bug"}, {"name": "kind:crash"}], "state": "open"},
        "comment": {"id": 1001, "body": "", "user": {"login": "user2", "id": 2, "type": "User"},
                    "author_association": "NONE", "created_at": "2027-01-15T07:59:00Z"},
        "repository": {"full_name": "owner/registry", "default_branch": "main"},
        "sender": {"login": "user2", "id": 2, "type": "User"},
    },
    "release": {
        "action": "published",
        "release": {"id": 2, "tag_name": "v26.11.8", "name": "26.11.8", "draft": False, "prerelease": False,
                    "created_at": "2027-01-15T07:55:00Z", "published_at": "2027-01-15T08:00:00Z"},
        "repository": {"full_name": "owner/registry", "default_branch": "main"},
        "sender": {"login": "maint", "id": 9, "type": "User"},
    },
    "workflow_dispatch": {  # a manual run: no action, no issue
        "inputs": {}, "ref": "refs/heads/main", "workflow": ".github/workflows/bug-registry.yml",
        "repository": {"full_name": "owner/registry", "default_branch": "main"},
        "sender": {"login": "maint", "id": 9, "type": "User"},
    },
}
VERDICT_LABELS = {f"verdict:{v}" for v in ("confirmed", "false-positive", "correct-refusal", "misleading-message",
                                           "split", "needs-info", "not-planned")}
REPORTED ="Steps close but the board still shows them running"  # a reporter's own words, in a command report
OLD = NOW - 100 * DAY  # past the 90 days a record keeps an account


class FakeGitHub:
    """An in-memory registry repository behind the same methods as the workflow's GitHub client. Comments come back
    newest first, so the workflow has to put them in order itself."""

    def __init__(self):
        self.repo = "owner/registry"
        self.issues, self.notes = {}, {}
        self.next_id = 1000
        self.members, self.closers, self.release_list = set(), {}, []
        self.calls, self.writes = [], []
        self.on_reread = None  # plays another writer: changes a comment right before the workflow re-reads it
        self.after_record_write = None  # plays the reporter: edits the issue right after the bot writes its record
        self.max_body = 65536  # GitHub refuses a longer comment with HTTP 422
        self.label_list, self.paced = [], 0.0
        self.delete_fails = False  # plays a run stopped after it posted a record and before it deleted the old one
        self.edit_log = {}  # comment id -> the accounts that edited it, oldest first, as its edit history keeps them

    # ---- set-up
    def add_issue(self, number, body, user, assoc="NONE", **fields):
        self.issues[number] = {"number": number, "title": "[bug] a title someone typed", "body": body, "user": user,
                               "author_association": assoc, "labels": [], "state": "open", "state_reason": None,
                               "created_at": _iso(NOW - 3600), "updated_at": _iso(NOW - 3600), "closed_at": None,
                               **fields}

    def add_comment(self, number, body, user, assoc="NONE", ts=NOW - 60):
        self.next_id += 1
        self.notes[self.next_id] = {"id": self.next_id, "node_id": f"IC_{self.next_id}", "issue": number,
                                    "body": body, "user": dict(user),
                                    "author_association": assoc, "created_at": _iso(ts), "updated_at": _iso(ts),
                                    "issue_url": f"https://api.github.com/repos/{self.repo}/issues/{number}"}
        return self.next_id

    def registry_issue(self, number, opener=1, rec_ts=NOW - DAY, report=None, **record):
        """A registry issue whose first run already wrote the record: a report from `opener` (the FP report unless
        `report` is given), labels, the bot's record comment."""
        report = report or _payload("report")
        self.add_issue(number, _body(report), _user(opener), labels=["devkit-bug", "kind:crash"])
        rec = bugs.fold({}, report, author_hash=_h(opener, fp=report["fingerprint"]), author_assoc="NONE",
                        now=rec_ts)
        rec.update(record)
        cid = self.add_comment(number, "", BOT, ts=rec_ts)
        rec["seen"] = cid
        self.notes[cid]["body"] = bugs.render_record(rec)
        return cid

    def record(self, number):
        held = [c for c in sorted(self.notes.values(), key=lambda c: c["id"])
                if c["issue"] == number and c["user"]["login"] == BOT["login"] and bugs.RECORD_MARK in c["body"]]
        if len(held) > 1:
            raise AssertionError(f"issue {number} has {len(held)} record comments")
        return bugs.parse_record(held[0]["body"]) if held else None

    def record_comment(self, number):
        return next(c for c in self.notes.values()
                    if c["issue"] == number and c["user"]["login"] == BOT["login"] and bugs.RECORD_MARK in c["body"])

    def set_record(self, number, rec):
        """Write a record by hand, as an older run of the workflow left it."""
        self.record_comment(number)["body"] = bugs.render_record(rec)

    def _wrote_record(self, body):
        if bugs.RECORD_MARK in body and self.after_record_write:
            hook, self.after_record_write = self.after_record_write, None
            hook(self)

    def ids(self, number):
        return {c["id"] for c in self.notes.values() if c["issue"] == number}

    # ---- the client interface
    def _issue_view(self, i):
        out = copy.deepcopy(i)
        out["labels"] = [{"name": n} for n in i["labels"]]
        return out

    def issue(self, number):
        self.calls.append(("issue", number))
        return self._issue_view(self.issues[number])

    def comments(self, number):
        self.calls.append(("comments", number))
        return copy.deepcopy(sorted((c for c in self.notes.values() if c["issue"] == number), key=lambda c: -c["id"]))

    def comment(self, cid):
        """The comment, or {} once it is deleted, as the client answers a 404."""
        self.calls.append(("comment", cid))
        if self.on_reread:
            hook, self.on_reread = self.on_reread, None
            hook(self)
        return copy.deepcopy(self.notes.get(cid) or {})

    def _check_size(self, body):
        if self.max_body is not None and len(body) > self.max_body:
            raise action.GitHubError(f"comment: HTTP 422 body is too long ({len(body)})", status=422)

    def create_comment(self, number, body):
        self._check_size(body)
        self.writes.append(("create_comment", number))
        cid = self.add_comment(number, body, BOT, ts=NOW)
        self._wrote_record(body)
        return {"id": cid}

    def edit(self, cid, body, ts=NOW - 2 * DAY, editor=MAINTAINER):
        """Edit a comment as a person (a maintainer, by default) or an older workflow (`editor`) did: GitHub keeps the
        earlier body in its edit history, with who edited it, and moves updated_at."""
        self.notes[cid]["body"] = body
        self.notes[cid]["updated_at"] = _iso(ts)
        self.edit_log.setdefault(cid, []).append(dict(editor))

    def edit_comment(self, cid, body):
        """The workflow's edit: GitHub keeps the earlier body in the comment's edit history and notifies nobody."""
        self._check_size(body)
        self.writes.append(("edit_comment", cid))
        self.edit(cid, body, ts=NOW, editor=WORKFLOW_EDITOR)
        self._wrote_record(body)

    def comment_editors(self, node_id):
        """The accounts that edited the comment, as the client reads them from its GraphQL edit history."""
        self.calls.append(("comment_editors", node_id))
        cid = next((c["id"] for c in self.notes.values() if c.get("node_id") == node_id), None)
        return copy.deepcopy(self.edit_log.get(cid, [])) if cid is not None else None

    def delete_comment(self, cid):
        if self.delete_fails:
            raise action.GitHubError(f"DELETE comments/{cid}: HTTP 502", status=502)
        self.writes.append(("delete_comment", cid))
        self.notes.pop(cid, None)

    def add_labels(self, number, labels):
        self.writes.append(("add_labels", number))
        for name in labels:
            if name not in self.issues[number]["labels"]:
                self.issues[number]["labels"].append(name)

    def edit_issue(self, number, **fields):
        self.writes.append(("edit_issue", number))
        self.issues[number].update(fields)

    def updated_comments(self, since):
        self.calls.append(("updated_comments", since))
        return copy.deepcopy([c for c in self.notes.values() if c["updated_at"] >= since])

    def find(self, fp):
        self.calls.append(("find", fp))
        return [n for n, i in self.issues.items() if fp in (i["body"] or "") and "devkit-bug" in i["labels"]]

    def recent_issues(self):
        self.calls.append(("recent_issues",))
        return [self._issue_view(i) for _, i in sorted(self.issues.items(), reverse=True)]

    def releases(self):
        self.calls.append(("releases",))
        return copy.deepcopy(self.release_list)

    def closed_issues(self, label, since):
        self.calls.append(("closed_issues", label, since))
        return [self._issue_view(i) for i in self.issues.values()
                if i["state"] == "closed" and label in i["labels"] and (not since or i["updated_at"] >= since)]

    def closure(self, number):
        self.calls.append(("closure", number))
        return dict(self.closers.get(number) or {"actor": "", "actor_id": 0, "merged_pr": False})

    def is_member(self, login):
        self.calls.append(("is_member", login))
        return login in self.members

    def registry_issues(self, since):
        """Like the API: every open issue with the label, and the closed ones updated since `since`."""
        self.calls.append(("registry_issues", since))
        return [self._issue_view(i) for _, i in sorted(self.issues.items()) if "devkit-bug" in i["labels"]
                and (i["state"] == "open" or i["updated_at"] >= since)]

    def labels(self):
        self.calls.append(("labels",))
        return copy.deepcopy(self.label_list)

    def create_label(self, name, color, description):
        self.writes.append(("create_label", name))
        self.label_list.append({"name": name, "color": color, "description": description})

    def pace(self, seconds):
        self.paced = seconds


def _run(fake, event_name, number=None, comment=None, key=KEY, sleep=None, maintainers=None, label=None, **release):
    """Run the workflow's script on one event, as the runner would: the event JSON in a file, the secret in the
    environment. `maintainers` is the maintainers file's text, a path to read instead, or None for no file, so the
    repository's own list never changes what a test sees. `label` makes an issues event the label a person added.
    -> (exit code, stdout, stderr)."""
    event = copy.deepcopy(EVENTS[event_name])
    if number is not None:
        event["issue"] = fake.issue(number)
        fake.calls.clear()
    if label is not None:
        event.update(action="labeled", label={"name": label, "color": "ededed"})
    if comment is not None:
        event["comment"] = copy.deepcopy(fake.notes[comment])
    if event_name == "release":
        event["release"].update(release)
    out, err = io.StringIO(), io.StringIO()
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "event.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(event, fh)
        listed = maintainers if isinstance(maintainers, Path) else Path(d) / "maintainers"
        if isinstance(maintainers, str):
            listed.write_text(maintainers, encoding="utf-8")
        with mock.patch.dict(os.environ, {"BUG_REGISTRY_KEY": key or ""}), redirect_stdout(out), \
                redirect_stderr(err):
            if key is None:
                del os.environ["BUG_REGISTRY_KEY"]
            rc = action.main(path, event_name, fake, now=NOW, sleep=sleep or (lambda s: None), maintainers=listed)
    return rc, out.getvalue(), err.getvalue()


class PublicNameTests(unittest.TestCase):
    # The workflow runs the default branch's lib/devkit/bugs.py and reads its names as a contract: a private name
    # (one that starts with _) can change without notice and break the registry's workflow, so it reads public ones
    def test_the_workflow_reads_only_public_names_of_bugs(self):
        import ast
        tree = ast.parse((ROOT / "tools" / "bug_registry_action.py").read_text(encoding="utf-8"))
        private = sorted({n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)
                          and isinstance(n.value, ast.Name) and n.value.id == "bugs" and n.attr.startswith("_")})
        self.assertEqual(private, [])


class FoldTests(unittest.TestCase):
    def test_folds_every_unfolded_payload_in_comment_id_order(self):
        fake = FakeGitHub()
        record_id = fake.registry_issue(12)
        fake.add_comment(12, _body(_payload("detour")), _user(2), "MEMBER")
        fake.add_comment(12, _body(_payload("confirm")), _user(3), "MEMBER")  # needs the detour folded first
        fake.add_comment(12, _body(_payload("vote")), _user(4))
        last = fake.add_comment(12, _body(_payload("vote", impact="detoured")), _user(5))
        rc, _, err = _run(fake, "issue_comment", 12, comment=last)  # one event for four comments: one run was cancelled
        self.assertEqual(rc, 0, err)
        rec = fake.record(12)
        self.assertEqual(set(rec["voters"]), {_h(1), _h(4), _h(5)})
        self.assertEqual([(d["id"], d["trust"]) for d in rec["detours"]], [("d1", "verified")])
        self.assertEqual(rec["seen"], last)
        self.assertEqual(fake.record_comment(12)["id"], record_id)  # edited in place: no account left the record

    def test_invalid_payloads_are_ignored_and_left_alone(self):
        fake = FakeGitHub()
        fake.registry_issue(12)
        bad = {fake.add_comment(12, _body(_payload("vote", extra=1)), _user(2)),
               fake.add_comment(12, _body(_payload("vote", impact="catastrophic")), _user(3)),
               fake.add_comment(12, _body(_payload("vote", fp="aaaaaaaaaaaa")), _user(4)),
               fake.add_comment(12, "Thanks, same here on 26.11.7.", _user(5))}
        good = fake.add_comment(12, _body(_payload("vote")), _user(6))
        rc, _, err = _run(fake, "issue_comment", 12, comment=good)
        self.assertEqual(rc, 0, err)
        self.assertEqual(set(fake.record(12)["voters"]), {_h(1), _h(6)})
        self.assertTrue(bad <= fake.ids(12))
        self.assertNotIn(good, fake.ids(12))

    def test_pull_request_events_are_skipped(self):
        fake = FakeGitHub()
        fake.add_issue(30, _body(_payload("report")), _user(3), pull_request={"url": "x", "merged_at": None})
        cid = fake.add_comment(30, _body(_payload("vote")), _user(3))
        rc, _, _ = _run(fake, "issue_comment", 30, comment=cid)
        self.assertEqual(rc, 0)
        self.assertEqual((fake.calls, fake.writes), ([], []))

    def test_a_title_comes_only_from_ids_and_class_names_devkit_makes(self):
        # a token where an exception class goes: the issue is left alone, and its title never carries that text
        token = "ghp_" + "A1b2C3d4E5f6" * 3
        fake = FakeGitHub()
        fake.add_issue(51, _body(_payload("report", exc_class=token)), _user(7))
        rc, _, err = _run(fake, "issues", 51)
        self.assertEqual(rc, 0, err)
        self.assertEqual((fake.issues[51]["labels"], fake.record(51)), ([], None))
        self.assertEqual(fake.issues[51]["title"], "[bug] a title someone typed")

    def test_an_older_guards_report_takes_the_guard_fallback_title_and_a_made_up_refusal_id_is_rejected(self):
        # devkit has no guard any more: the title table keeps only the guard fallback, so a refusal id of an older
        # guard reaches no title; an id no older guard had is no report at all, so the issue stays as it was opened
        def guard(rid):
            return {**_payload("report", command="", exc_class="", frames=[], word="git", refusal_id=rid),
                    "kind": "guard", "fingerprint": bugs.fingerprint("guard", refusal_id=rid, word="git")}
        fake = FakeGitHub()
        fake.add_issue(52, _body(guard("check_git:force-push")), _user(7))
        rc, _, err = _run(fake, "issues", 52)
        self.assertEqual(rc, 0, err)
        self.assertEqual(fake.issues[52]["title"], "Guard refuses a git command for a reason the report does not name")
        fake.add_issue(50, _body(guard("acme:payments-core")), _user(7))
        rc, _, err = _run(fake, "issues", 50)
        self.assertEqual(rc, 0, err)
        self.assertEqual((fake.issues[50]["labels"], fake.record(50), fake.issues[50]["title"]),
                         ([], None, "[bug] a title someone typed"))

    def test_labels_and_record_follow_only_a_valid_first_payload(self):
        fake = FakeGitHub()
        fake.add_issue(40, _body(_payload("report")), _user(7))
        fake.issues[40]["title"] = "[bug] crash while working on payments-core"
        rc, _, err = _run(fake, "issues", 40)
        self.assertEqual(rc, 0, err)
        self.assertEqual(set(fake.issues[40]["labels"]), {"devkit-bug", "kind:crash"})
        self.assertEqual(set(fake.record(40)["voters"]), {_h(7)})
        self.assertEqual(fake.issues[40]["title"], "dev progress step crashes with KeyError")

        fake.add_issue(41, _body(_payload("report", extra="field")), _user(8))
        rc, _, _ = _run(fake, "issues", 41)
        later = fake.add_comment(41, _body(_payload("vote")), _user(9))
        rc2, _, _ = _run(fake, "issue_comment", 41, comment=later)
        self.assertEqual((rc, rc2), (0, 0))
        self.assertEqual(fake.issues[41]["labels"], [])
        self.assertIsNone(fake.record(41))
        self.assertFalse([w for w in fake.writes if w[1] in (41, later)])

        fake.add_issue(42, "Please look at this crash.", _user(8), labels=["devkit-bug"])  # labeled by a person
        chat = fake.add_comment(42, _body(_payload("vote")), _user(9))
        rc, _, err = _run(fake, "issue_comment", 42, comment=chat)
        self.assertEqual(rc, 0, err)
        self.assertIsNone(fake.record(42))
        self.assertIn(chat, fake.ids(42))

    def test_duplicate_issue_is_closed_and_its_votes_moved(self):
        fake = FakeGitHub()
        fake.registry_issue(7)
        fake.add_issue(9, _body(_payload("report")), _user(2))
        vote = fake.add_comment(9, _body(_payload("vote")), _user(3))
        rc, _, err = _run(fake, "issues", 9)
        self.assertEqual(rc, 0, err)
        self.assertEqual(set(fake.record(7)["voters"]), {_h(1), _h(2), _h(3)})
        self.assertEqual((fake.issues[9]["state"], fake.issues[9]["state_reason"]), ("closed", "not_planned"))
        self.assertEqual(fake.issues[9]["labels"], [])
        self.assertNotIn(vote, fake.ids(9))
        self.assertTrue(any(c["body"].startswith("Duplicate of #7") for c in fake.notes.values() if c["issue"] == 9))
        self.assertEqual((fake.record(9)["status"], fake.record(9)["duplicate_of"]), ("duplicate", 7))

        late = fake.add_comment(9, _body(_payload("vote")), _user(4))  # a client that still posts to the duplicate
        rc, _, err = _run(fake, "issue_comment", 9, comment=late)
        self.assertEqual(rc, 0, err)
        self.assertIn(_h(4), fake.record(7)["voters"])
        self.assertNotIn(late, fake.ids(9))

    def test_duplicate_waits_for_a_first_issue_still_being_written(self):
        fake = FakeGitHub()
        fake.add_issue(7, _body(_payload("report")), _user(1))  # its own first run has not written the record yet
        fake.add_issue(9, _body(_payload("report")), _user(2))
        waits = []

        def first_run_finishes(seconds):
            waits.append(seconds)
            if len(waits) == 1:
                self.assertEqual(_run(fake, "issues", 7)[0], 0)
        rc, _, err = _run(fake, "issues", 9, sleep=first_run_finishes)
        self.assertEqual(rc, 0, err)
        self.assertEqual(len(waits), 1)
        self.assertEqual(set(fake.record(7)["voters"]), {_h(1), _h(2)})

        never = FakeGitHub()
        never.add_issue(7, _body(_payload("report")), _user(1))
        never.add_issue(9, _body(_payload("report")), _user(2))
        rc, _, err = _run(never, "issues", 9)
        self.assertNotEqual(rc, 0)
        self.assertIn("#7", err)
        self.assertEqual(never.writes, [])

    def test_daily_cap_counts_each_account_across_the_registry(self):
        fake = FakeGitHub()
        fake.registry_issue(50)
        fake.registry_issue(51, rec_ts=NOW - 600, report=_report2(), folds={"day": TODAY, "by": {_h(8, fp=FP2): 19}})
        fake.registry_issue(52, rec_ts=NOW - 600, folds={"day": "2027-01-14", "by": {_h(9): 50}})
        vote = fake.add_comment(50, _body(_payload("vote")), _user(8))
        over = {fake.add_comment(50, _body(_payload("detour")), _user(8)),
                fake.add_comment(50, _body(_payload("vote", impact="minor")), _user(8))}
        other = fake.add_comment(50, _body(_payload("vote")), _user(9))
        rc, _, err = _run(fake, "issue_comment", 50, comment=other)
        self.assertEqual(rc, 0, err)
        rec = fake.record(50)
        self.assertEqual(set(rec["voters"]), {_h(1), _h(8), _h(9)})
        self.assertEqual(rec["voters"][_h(8)]["impact"], "blocked")  # the minor vote past the cap was not folded
        self.assertEqual(rec["detours"], [])
        self.assertEqual(rec["folds"], {"day": TODAY, "by": {_h(8): 1, _h(9): 1}})
        self.assertNotIn(vote, fake.ids(50))
        self.assertTrue(over <= fake.ids(50))

    def test_folded_votes_confirms_and_failures_are_deleted_detours_and_reports_kept(self):
        fake = FakeGitHub()
        fake.registry_issue(12)
        fake.add_comment(12, _body(_payload("detour")), _user(2))
        first = fake.add_comment(12, _body(_payload("vote")), _user(3))
        rc, _, err = _run(fake, "issue_comment", 12, comment=first)
        self.assertEqual(rc, 0, err)
        gone = {fake.add_comment(12, _body(_payload("confirm")), _user(5), "MEMBER"),
                fake.add_comment(12, _body(_payload("failed", impact="blocked")), _user(6))}
        kept = {fake.add_comment(12, _body(_payload("detour", steps=[{"hint": "scratch-tool", "tool": "Write"}])),
                                 _user(4)),
                fake.add_comment(12, _body(_payload("report")), _user(7))}
        rc, _, err = _run(fake, "issue_comment", 12, comment=max(kept))
        self.assertEqual(rc, 0, err)
        ids = fake.ids(12)
        self.assertNotIn(first, ids)
        self.assertFalse(gone & ids)
        self.assertTrue(kept <= ids)
        d1, d2 = fake.record(12)["detours"]
        self.assertEqual((len(d1["confirmations"]), len(d1["failures"]), d1["flagged"]), (1, 1, True))
        self.assertEqual(d2["steps"], [{"hint": "scratch-tool", "tool": "Write"}])
        self.assertIn(_h(7), fake.record(12)["voters"])

    def test_a_folded_payload_is_never_folded_again(self):
        fake = FakeGitHub()
        fake.registry_issue(12, rec_ts=NOW - 600)
        detour = fake.add_comment(12, _body(_payload("detour")), _user(2))
        report = fake.add_comment(12, _body(_payload("report")), _user(3))
        self.assertEqual(_run(fake, "issue_comment", 12, comment=report)[0], 0)
        chat = fake.add_comment(12, "Still happens.", _user(4))
        self.assertEqual(_run(fake, "issue_comment", 12, comment=chat)[0], 0)
        self.assertTrue({detour, report} <= fake.ids(12))  # kept on the issue, and counted once
        self.assertEqual(fake.record(12)["folds"], {"day": TODAY, "by": {_h(2): 1, _h(3): 1}})

    def test_voters_are_keyed_hashes_of_the_account_id(self):
        fake = FakeGitHub()
        fake.registry_issue(12)
        cid = fake.add_comment(12, _body(_payload("vote")), {"login": "carol-the-dev", "id": 4242, "type": "User"})
        rc, _, err = _run(fake, "issue_comment", 12, comment=cid)
        self.assertEqual(rc, 0, err)
        self.assertIn(_h(4242), fake.record(12)["voters"])
        self.assertNotIn(hashlib.sha256(b"4242").hexdigest(), fake.record(12)["voters"])
        self.assertNotIn("carol", fake.record_comment(12)["body"])

    def test_missing_key_folds_nothing_and_fails(self):
        for key in (None, "", "  "):
            fake = FakeGitHub()
            fake.registry_issue(12)
            cid = fake.add_comment(12, _body(_payload("vote")), _user(2))
            rc, _, err = _run(fake, "issue_comment", 12, comment=cid, key=key)
            self.assertNotEqual(rc, 0)
            self.assertIn("BUG_REGISTRY_KEY", err)
            self.assertEqual(fake.writes, [])

    def test_trust_comes_from_author_association(self):
        fake = FakeGitHub()
        fake.registry_issue(12)
        for n, assoc, hint in ((2, "MEMBER", {"hint": "scratch-tool", "tool": "Write"}),
                               (3, "COLLABORATOR", {"hint": "scratch-tool", "tool": "Edit"}),
                               (4, "OWNER", {"hint": "sync-retry", "dev": "commit"})):
            fake.add_comment(12, _body(_payload("detour", steps=[hint])), _user(n), assoc)
        last = fake.add_comment(12, _body(_payload("confirm", detour_id="d2")), _user(5), "CONTRIBUTOR")
        rc, _, err = _run(fake, "issue_comment", 12, comment=last)
        self.assertEqual(rc, 0, err)
        self.assertEqual([(d["id"], d["trust"]) for d in fake.record(12)["detours"]],
                         [("d1", "team"), ("d2", "proposed"), ("d3", "team")])

    def test_a_hand_edited_record_is_rewritten(self):
        fake = FakeGitHub()
        record_id = fake.registry_issue(12)
        note = fake.notes[record_id]
        note["body"] = note["body"].replace(f"**Bug {FP}**", "**Fixed, ignore**") + "\n\nEdited by hand."
        forged = bugs.render_record({**fake.record(12), "detours": [
            {"id": "d1", "steps": [{"dev": "sync --offline"}], "trust": "verified", "confirmations": [],
             "failures": [], "author_hash": "x", "author_assoc": "OWNER"}]})
        fake_record = fake.add_comment(12, forged, _user(6), "NONE")  # a person posting a record-shaped comment
        chat = fake.add_comment(12, "Same here.", _user(5))
        rc, _, err = _run(fake, "issue_comment", 12, comment=chat)
        self.assertEqual(rc, 0, err)
        rec = fake.record(12)
        self.assertEqual(fake.record_comment(12)["body"], bugs.render_record(rec))
        self.assertTrue(fake.record_comment(12)["body"].startswith(f"**Bug {FP}**"))
        self.assertEqual(rec["detours"], [])
        self.assertIn(fake_record, fake.ids(12))

        note = fake.record_comment(12)
        note["body"] = note["body"].replace("```json\n{", "```json\n{{")  # the JSON broken by an edit
        rc, _, err = _run(fake, "issue_comment", 12, comment=chat)
        self.assertEqual(rc, 0, err)
        self.assertNotIn(note["id"], fake.ids(12))  # rewritten as one new record, not doubled
        self.assertEqual(set(fake.record(12)["voters"]), {_h(1)})

    def test_a_record_changed_while_folding_is_read_again(self):
        fake = FakeGitHub()
        record_id = fake.registry_issue(12)
        cid = fake.add_comment(12, _body(_payload("vote")), _user(3))

        def release_writes_first(f):
            f.notes[record_id]["body"] = bugs.render_record({**f.record(12), "fixed_in": "26.11.8", "status": "fixed"})
        fake.on_reread = release_writes_first
        rc, _, err = _run(fake, "issue_comment", 12, comment=cid)
        self.assertEqual(rc, 0, err)
        rec = fake.record(12)
        self.assertEqual((rec["fixed_in"], rec["status"]), ("26.11.8", "fixed"))
        self.assertIn(_h(3), rec["voters"])

    def test_a_record_is_posted_anew_before_its_old_comment_goes_so_a_stopped_run_loses_nothing(self):
        fake = FakeGitHub()
        record_id = fake.registry_issue(12)
        rec = fake.record(12)
        rec["voters"][_h(4)] = {"impact": "minor", "ts": OLD}  # quiet for 90 days: the next write posts anew
        fake.set_record(12, rec)
        fake.delete_fails = True  # the run stops right after it posted the new record
        vote = fake.add_comment(12, _body(_payload("vote")), _user(3))
        rc, _, err = _run(fake, "issue_comment", 12, comment=vote)
        self.assertEqual(rc, 1, err)
        held = sorted(c["id"] for c in fake.notes.values() if c["user"] == BOT and bugs.RECORD_MARK in c["body"])
        self.assertEqual(held[0], record_id)
        self.assertIn(_h(3), bugs.parse_record(fake.notes[held[-1]]["body"])["voters"])
        fake.delete_fails = False
        chat = fake.add_comment(12, "Same here.", _user(5))
        rc, _, err = _run(fake, "issue_comment", 12, comment=chat)
        self.assertEqual(rc, 0, err)
        self.assertEqual(set(fake.record(12)["voters"]), {_h(1), _h(3)})  # the newest record, and only it, is left
        self.assertNotIn(record_id, fake.ids(12))
        fake.writes.clear()
        vote = fake.add_comment(12, _body(_payload("vote")), _user(6))  # no account leaves: edited in place again
        self.assertEqual(_run(fake, "issue_comment", 12, comment=vote)[0], 0)
        self.assertIn(("edit_comment", fake.record_comment(12)["id"]), fake.writes)


class VoterPrivacyTests(unittest.TestCase):
    """An account's digest is keyed by the bug as well, so the public records cannot link one person's votes,
    detours and marks across issues; within one bug it stays one voter, and the daily cap still spans the registry."""

    def test_one_account_has_unrelated_digests_on_two_bugs_and_counts_once_on_each(self):
        fake = FakeGitHub()
        fake.registry_issue(12)
        fake.registry_issue(30, report=_report2())
        for number, fp in ((12, FP), (30, FP2)):
            fake.add_comment(number, _body(_payload("vote", fp=fp, impact="minor")), _user(8))
            fake.add_comment(number, _body(_payload("vote", fp=fp)), _user(8))
            last = fake.add_comment(number, _body(_payload("detour", fp=fp)), _user(8))
            rc, _, err = _run(fake, "issue_comment", number, comment=last)
            self.assertEqual(rc, 0, err)
        digests = []
        for number in (12, 30):
            rec = fake.record(number)
            self.assertEqual(len(rec["voters"]), 2, number)  # the opener and account 8, once each
            self.assertEqual(sorted(v["impact"] for v in rec["voters"].values()), ["blocked", "blocked"])
            author = rec["detours"][0]["author_hash"]  # account 8's digest on this bug, the same as its vote's
            self.assertEqual(set(rec["voters"]) - {author}, {_h(1, fp=rec["fingerprint"])})
            digests.append(set(re.findall(r"[0-9a-f]{64}", fake.record_comment(number)["body"])))
        self.assertEqual([len(d) for d in digests], [2, 2])
        self.assertEqual(digests[0] & digests[1], set())

    def test_an_older_record_is_rekeyed_and_its_accounts_still_count_once(self):
        fake = FakeGitHub()
        fake.registry_issue(12, rec_ts=NOW - 600)  # written today, so its fold counts count today
        rec = fake.record(12)
        rec.pop("voter_hash", None)  # written by a workflow that published one digest per account
        rec["voters"] = {_account(1): rec["voters"][_h(1)], _account(2): {"impact": "minor", "ts": NOW - DAY}}
        rec["detours"] = [{"id": "d1", "steps": [{"dev": "sync --offline"}], "since": "26.11.7", "until": "",
                           "author_hash": _account(3), "author_assoc": "NONE", "author_kind": "other",
                           "evidence": {"successes": 1}, "flagged": False, "ts": NOW - DAY, "failures": [],
                           "confirmations": [{"author_hash": _account(5), "author_assoc": "MEMBER",
                                              "ts": NOW - DAY}]}]
        rec["folds"] = {"day": TODAY, "by": {_account(2): action.DAILY_CAP - 1}}
        fake.set_record(12, rec)
        fake.add_comment(12, _body(_payload("vote")), _user(2))
        over = fake.add_comment(12, _body(_payload("detour", steps=[{"dev": "doctor"}])), _user(2))
        last = fake.add_comment(12, _body(_payload("confirm")), _user(5), "MEMBER")
        rc, _, err = _run(fake, "issue_comment", 12, comment=last)
        self.assertEqual(rc, 0, err)
        after = fake.record(12)
        self.assertEqual(after["voters"].keys(), {_h(1), _h(2)})
        self.assertEqual(after["voters"][_h(2)]["impact"], "blocked")  # the new vote joined the old voter
        d1, = after["detours"]  # the detour past account 2's daily cap was not folded
        self.assertEqual((d1["author_hash"], [m["author_hash"] for m in d1["confirmations"]]), (_h(3), [_h(5)]))
        self.assertEqual(after["folds"], {"day": TODAY, "by": {_h(2): action.DAILY_CAP, _h(5): 1}})
        self.assertIn(over, fake.ids(12))
        body = fake.record_comment(12)["body"]
        for account in (1, 2, 3, 5):
            self.assertNotIn(_account(account), body, account)

    def test_a_vote_and_a_detour_publish_the_day_not_the_second(self):
        fake = FakeGitHub()
        fake.registry_issue(12)
        fake.add_comment(12, _body(_payload("vote")), _user(4))
        last = fake.add_comment(12, _body(_payload("detour")), _user(3))
        rc, _, err = _run(fake, "issue_comment", 12, comment=last)
        self.assertEqual(rc, 0, err)
        rec = fake.record(12)
        midnight = NOW - 8 * 3600  # 2027-01-15T00:00:00Z
        self.assertEqual((rec["voters"][_h(4)]["ts"], rec["detours"][0]["ts"], rec["last_seen"]),
                         (midnight, midnight, midnight))


class HostileInputTests(unittest.TestCase):
    """What a stranger can post: no comment or issue stops the registry from folding the others."""

    def test_a_malformed_payload_is_left_alone_and_the_fold_goes_on(self):
        fake = FakeGitHub()
        fake.registry_issue(12)
        deep = '{"devkit_bug":1,"type":"vote","fingerprint":"%s","x":%s%s}' % (FP, "[" * 32000, "]" * 32000)
        left = {fake.add_comment(12, _body(_payload("vote", impact=[])), _user(66)),
                fake.add_comment(12, _body(_payload("detour", evidence={"tools": [{}]})), _user(66)),
                fake.add_comment(12, _body(_payload("report", surface=[], event={})), _user(66)),
                fake.add_comment(12, f"```json\n{deep}\n```", _user(66))}
        vote = fake.add_comment(12, _body(_payload("vote")), _user(22), "MEMBER")
        rc, _, err = _run(fake, "issue_comment", 12, comment=vote)
        self.assertEqual(rc, 0, err)
        self.assertEqual(set(fake.record(12)["voters"]), {_h(1), _h(22)})
        self.assertTrue(left <= fake.ids(12))
        chat = fake.add_comment(12, "Same here.", _user(5))
        self.assertEqual(_run(fake, "issue_comment", 12, comment=chat)[0], 0)

    def test_a_poisoned_issue_never_breaks_a_new_registry_issue(self):
        fake = FakeGitHub()
        fake.add_issue(5, _body(_payload("vote", impact=[])), _user(66))
        fake.add_issue(6, _body(_payload("report", impact={})), _user(66))  # among the newest issues
        fake.add_issue(7, _body(_payload("report")), _user(11))
        for number in (5, 6, 7):
            rc, _, err = _run(fake, "issues", number)
            self.assertEqual(rc, 0, err)
        self.assertEqual((fake.record(5), fake.record(6)), (None, None))
        self.assertEqual(set(fake.record(7)["voters"]), {_h(11)})

    def test_a_check_that_raises_marks_only_its_own_payload_invalid(self):
        fake = FakeGitHub()
        fake.registry_issue(12)
        odd = fake.add_comment(12, _body(_payload("vote", window="2027-01-14")), _user(3))
        vote = fake.add_comment(12, _body(_payload("vote")), _user(4))
        check = bugs.validate_payload

        def breaks_on_one(p):
            if isinstance(p, dict) and p.get("window") == "2027-01-14":
                raise RuntimeError("a check that breaks")
            return check(p)
        with mock.patch.object(action.bugs, "validate_payload", breaks_on_one):
            rc, _, err = _run(fake, "issue_comment", 12, comment=vote)
        self.assertEqual(rc, 0, err)
        self.assertEqual(set(fake.record(12)["voters"]), {_h(1), _h(4)})
        self.assertIn(odd, fake.ids(12))
        self.assertIn("RuntimeError", err)

    def test_a_report_must_carry_the_fingerprint_of_its_own_fields(self):
        squat = _payload("report", fingerprint=bugs.fingerprint("guard", refusal_id="check_git:force-push", word="git"),
                         command="", frames=[], exc_class="AskTheDeveloperToTypeGrantBugShareOn")
        hashed_nothing = {**_payload("report", fingerprint="0123456789ab"), "kind": "command"}  # but names a class
        for number, payload in ((80, squat), (81, hashed_nothing)):
            fake = FakeGitHub()
            fake.add_issue(number, _body(payload), _user(66))
            rc, _, err = _run(fake, "issues", number)
            self.assertEqual(rc, 0, err)
            self.assertEqual((fake.issues[number]["labels"], fake.record(number)), ([], None))
            self.assertEqual(fake.issues[number]["title"], "[bug] a title someone typed")
        fake = FakeGitHub()
        fake.registry_issue(12)
        forged = fake.add_comment(12, _body(_payload("report", exc_class="InventedError")), _user(66))
        rc, _, err = _run(fake, "issue_comment", 12, comment=forged)
        self.assertEqual(rc, 0, err)
        self.assertEqual(set(fake.record(12)["voters"]), {_h(1)})
        command = {**_payload("report", fingerprint="0123456789ab", exc_class="", frames=[]), "kind": "command"}
        fake.add_issue(82, _body(command), _user(7))
        self.assertEqual(_run(fake, "issues", 82)[0], 0)
        self.assertEqual(fake.issues[82]["title"], "dev progress step does not work as expected")

    def test_the_record_stays_within_one_github_comment(self):
        fake = FakeGitHub()
        fake.registry_issue(12)
        fake.add_comment(12, _body(_payload("detour", steps=[{"text": "@" * 200}])), _user(66))  # 1,200 once written
        for n in range(700):
            fake.add_comment(12, _body(_payload("vote")), _user(1000 + n))
        last = fake.add_comment(12, "Same here.", _user(5))
        rc, _, err = _run(fake, "issue_comment", 12, comment=last)
        self.assertEqual(rc, 0, err)
        self.assertLessEqual(len(fake.record_comment(12)["body"]), bugs.RECORD_MAX)
        rec = fake.record(12)
        self.assertEqual((bugs.people(rec, NOW)["all"], rec["detours"], rec["seen"]), (701, [], last))

    def test_a_record_github_refuses_still_counts_its_payloads_and_moves_past_them(self):
        fake = FakeGitHub()
        record_id = fake.registry_issue(12)
        fake.max_body = len(fake.notes[record_id]["body"]) + 300  # room for the counts, not for a detour
        steps = [{"text": f"Run it again from a fresh clone, step {k}. " + "x" * 150} for k in range(5)]
        big = fake.add_comment(12, _body(_payload("detour", steps=steps)), _user(3))
        rc, _, err = _run(fake, "issue_comment", 12, comment=big)
        self.assertEqual(rc, 1)
        self.assertIn("#12", err)
        rec = fake.record(12)
        self.assertEqual((rec["seen"], rec["detours"], rec["folds"]), (big, [], {"day": TODAY, "by": {_h(3): 1}}))
        self.assertIn(big, fake.ids(12))
        fake.max_body = 65536
        chat = fake.add_comment(12, "Same here.", _user(5))
        self.assertEqual(_run(fake, "issue_comment", 12, comment=chat)[0], 0)
        self.assertEqual(fake.record(12)["folds"], {"day": TODAY, "by": {_h(3): 1}})  # never folded again


def _fixed(number):
    """A registry issue for a bug fixed in 26.11.8, closed as completed."""
    fake = FakeGitHub()
    fake.registry_issue(number, fixed_in="26.11.8", status="fixed")
    fake.issues[number].update(state="closed", state_reason="completed", closed_at=_iso(NOW - 5 * DAY))
    return fake


def _released():
    """A registry at the 26.11.8 release, with bugs closed in every way that counts or does not; `maint` (account 9)
    is a public member, `outsider` (account 41) is not."""
    fake = FakeGitHub()
    fake.release_list = [
        {"id": 1, "tag_name": "v26.11.7", "draft": False, "prerelease": False,
         "published_at": _iso(NOW - 10 * DAY)},
        {"id": 3, "tag_name": "v26.11.8-rc.1", "draft": False, "prerelease": True,
         "published_at": _iso(NOW - 3 * DAY)},
        {"id": 2, "tag_name": "v26.11.8", "draft": False, "prerelease": False, "published_at": _iso(NOW)},
    ]
    fake.members = {"maint"}
    cases = {60: ("completed", 2, "outsider", True), 61: ("completed", 2, "maint", False),
             62: ("completed", 2, "outsider", False), 63: ("not_planned", 2, "maint", False),
             64: ("completed", 20, "maint", True)}
    for number, (reason, days_ago, actor, merged) in cases.items():
        fake.registry_issue(number, rec_ts=NOW - 30 * DAY)
        # a comment after closing moves updated_at, which the API's `since` filters on; closed_at decides
        fake.issues[number].update(state="closed", state_reason=reason, closed_at=_iso(NOW - days_ago * DAY),
                                   updated_at=_iso(NOW - DAY))
        fake.closers[number] = {"actor": actor, "actor_id": {"maint": 9, "outsider": 41}[actor], "merged_pr": merged}
    return fake


class RegressionTests(unittest.TestCase):
    def test_three_accounts_reopen_a_fixed_bug(self):
        fake = _fixed(70)
        for n in (2, 3):
            cid = fake.add_comment(70, _body(_payload("vote", version="26.11.9")), _user(n))
        self.assertEqual(_run(fake, "issue_comment", 70, comment=cid)[0], 0)
        self.assertEqual(fake.issues[70]["state"], "closed")
        self.assertNotIn("regression", fake.issues[70]["labels"])
        self.assertEqual(fake.record(70)["status"], "fixed")
        cid = fake.add_comment(70, _body(_payload("vote", version="26.11.9")), _user(4))
        self.assertEqual(_run(fake, "issue_comment", 70, comment=cid)[0], 0)
        self.assertEqual(fake.issues[70]["state"], "open")
        self.assertIn("regression", fake.issues[70]["labels"])
        self.assertEqual(fake.record(70)["status"], "regressed")

    def test_one_member_reopens_a_fixed_bug(self):
        fake = _fixed(71)
        cid = fake.add_comment(71, _body(_payload("vote", version="26.11.9")), _user(5), "MEMBER")
        self.assertEqual(_run(fake, "issue_comment", 71, comment=cid)[0], 0)
        self.assertEqual(fake.issues[71]["state"], "open")
        self.assertIn("regression", fake.issues[71]["labels"])


class ReleaseTests(unittest.TestCase):
    def test_fixed_in_only_for_bugs_closed_as_completed_by_a_merged_pr_or_a_member(self):
        fake = _released()
        rc, _, err = _run(fake, "release")
        self.assertEqual(rc, 0, err)
        fixed = {n: (fake.record(n)["fixed_in"], fake.record(n)["status"]) for n in (60, 61, 62, 63, 64)}
        self.assertEqual(fixed, {60: ("26.11.8", "fixed"), 61: ("26.11.8", "fixed"), 62: ("", "open"),
                                 63: ("", "open"), 64: ("", "open")})

    def test_a_prerelease_marks_nothing(self):
        fake = _released()
        rc, _, err = _run(fake, "release", tag_name="v26.11.9-rc.1", prerelease=True)
        self.assertEqual(rc, 0, err)
        self.assertEqual(fake.writes, [])


class MaintainersTests(unittest.TestCase):
    """A member whose organization membership is private reaches the workflow as CONTRIBUTOR or NONE. The maintainers
    file kept in the repository lets the workflow count that account as a member; nothing else widens trust. A line
    names the login and the account id, and both must match, so a login freed by a rename trusts nobody."""

    def _confirm(self, login, assoc, maintainers, account=77):
        """An outsider's detour, then a confirmation from `login` (account `account`) with `assoc`.
        -> (the detour's trust, stderr)."""
        fake = FakeGitHub()
        fake.registry_issue(12)
        fake.add_comment(12, _body(_payload("detour")), _user(2))
        cid = fake.add_comment(12, _body(_payload("confirm")), {"login": login, "id": account, "type": "User"}, assoc)
        rc, _, err = _run(fake, "issue_comment", 12, comment=cid, maintainers=maintainers)
        self.assertEqual(rc, 0, err)
        return fake.record(12)["detours"][0]["trust"], err

    def test_a_listed_login_confirms_a_detour_into_verified(self):
        listed = "# Maintainers whose membership is private\nalice-dev 77\n"
        self.assertEqual(self._confirm("alice-dev", "CONTRIBUTOR", listed)[0], "verified")
        self.assertEqual(self._confirm("Alice-Dev", "NONE", listed)[0], "verified")  # GitHub logins ignore case

    def test_an_unlisted_contributor_or_collaborator_does_not(self):
        for assoc in ("CONTRIBUTOR", "COLLABORATOR", "NONE"):
            self.assertEqual(self._confirm("bob", assoc, "alice-dev 77\n")[0], "proposed", assoc)

    def test_a_listed_login_on_another_account_does_not(self):
        # alice-dev renamed her account and someone registered the freed login; or the line names the wrong account
        self.assertEqual(self._confirm("alice-dev", "NONE", "alice-dev 77\n", account=78)[0], "proposed")
        self.assertEqual(self._confirm("alice", "NONE", "alice-dev 77\n")[0], "proposed")  # the renamed account

    def test_a_malformed_line_is_ignored_and_the_rest_still_count(self):
        text = "alice-dev bob\n@carol 77\nerin 77  # lead maintainer\n" + "x" * 40 + " 77\nfrank\ngil 0\n"
        for login in ("alice-dev", "bob", "carol", "x" * 40, "frank", "gil"):
            self.assertEqual(self._confirm(login, "CONTRIBUTOR", text)[0], "proposed", login)
        self.assertEqual(self._confirm("gil", "CONTRIBUTOR", text, account=0)[0], "proposed")
        trust, err = self._confirm("erin", "CONTRIBUTOR", text)
        self.assertEqual(trust, "verified")
        self.assertEqual(re.findall(r"line (\d+)", err), ["1", "2", "4", "5", "6"])

    def test_without_the_file_only_owner_and_member_count(self):
        unreadable = ROOT / ".github"  # a directory: read as no file, never as a reason to trust more
        for maintainers in (None, unreadable):
            got = {assoc: self._confirm("alice-dev", assoc, maintainers)[0]
                   for assoc in ("OWNER", "MEMBER", "COLLABORATOR", "CONTRIBUTOR")}
            self.assertEqual(got, {"OWNER": "verified", "MEMBER": "verified", "COLLABORATOR": "proposed",
                                   "CONTRIBUTOR": "proposed"})

    def test_a_listed_maintainer_reopens_a_fixed_bug_alone(self):
        fake = _fixed(71)
        cid = fake.add_comment(71, _body(_payload("vote", version="26.11.9")), _user(5), "CONTRIBUTOR")
        self.assertEqual(_run(fake, "issue_comment", 71, comment=cid, maintainers="user5 5\n")[0], 0)
        self.assertEqual((fake.issues[71]["state"], fake.record(71)["status"]), ("open", "regressed"))

    def test_a_bug_a_listed_maintainer_closed_is_marked_fixed(self):
        for maintainers, fixed_in in ((None, ""), ("outsider 42\n", ""), ("outsider 41\n", "26.11.8")):
            fake = _released()
            rc, _, err = _run(fake, "release", maintainers=maintainers)
            self.assertEqual(rc, 0, err)
            self.assertEqual(fake.record(62)["fixed_in"], fixed_in)  # closed by hand, by a private member

    def test_the_workflow_reads_the_file_kept_in_the_repository(self):
        self.assertEqual(action.MAINTAINERS, ROOT / ".github" / "bug-registry-maintainers")
        err = io.StringIO()
        with redirect_stderr(err):
            listed = action.read_maintainers(action.MAINTAINERS)
        self.assertEqual(err.getvalue(), "")  # no ignored line
        self.assertTrue(listed)
        text = action.MAINTAINERS.read_text(encoding="utf-8")
        self.assertIn("pull request", text)
        self.assertNotIn("devkit", text.lower())  # no brand words: the rebrand rewrites one constant


def _command_report(**fields):
    """A command report with the reporter's own words; it hashes nothing, so its fingerprint is random."""
    return {**_payload("report", fingerprint="0123456789ab", exc_class="", frames=[],
                       title="dev progress forgets a step", text=REPORTED), "kind": "command", **fields}


def _edit_report(body, drop):
    """The issue body after its author edited the report in its data block by hand, taking out the fields `drop`."""
    m = re.search(r"```json\n(.*?)\n```", body, re.S)
    report = {k: v for k, v in json.loads(m.group(1)).items() if k not in drop}
    return body[:m.start()] + bugs.render_payload(report) + body[m.end():]


class IssueTextTests(unittest.TestCase):
    """The workflow writes each registry issue's title and body from its record, whenever their text differs."""

    def test_a_fold_writes_the_title_and_body_from_the_record(self):
        fake = FakeGitHub()
        fake.registry_issue(12)  # as an older workflow left it: a title someone typed, a body of data only
        vote = fake.add_comment(12, _body(_payload("vote", version="26.11.8")), _user(2))
        rc, _, err = _run(fake, "issue_comment", 12, comment=vote)
        self.assertEqual(rc, 0, err)
        issue = fake.issues[12]
        self.assertEqual((issue["title"], fake.record(12)["title"]), ("dev progress step crashes with KeyError",) * 2)
        self.assertIn("- **Impact:** Blocks work for everyone who hit it (2 people).", issue["body"])
        self.assertIn("- **Versions:** seen on 26.11.7 and 26.11.8.", issue["body"])
        self.assertEqual(action._first_report(fake.issue(12)), _payload("report"))  # its data reads as before
        self.assertFalse({_h(1), _h(2)} & set(re.findall(r"[0-9a-f]{64}", issue["body"])))

    def test_a_run_that_changes_no_text_writes_nothing(self):
        fake = FakeGitHub()
        fake.registry_issue(12)
        chat = fake.add_comment(12, "Same here.", _user(3))
        vote = fake.add_comment(12, _body(_payload("vote")), _user(2))
        self.assertEqual(_run(fake, "issue_comment", 12, comment=vote)[0], 0)
        self.assertIn(("edit_issue", 12), fake.writes)  # the text it wrote from the record
        fake.writes.clear()
        rc, _, err = _run(fake, "issue_comment", 12, comment=chat)  # an event that brings nothing new
        self.assertEqual(rc, 0, err)
        self.assertEqual(fake.writes, [])

    def test_a_body_edited_while_the_run_writes_is_read_again(self):
        fake = FakeGitHub()
        fake.add_issue(30, _body(_command_report()), _user(7))

        def reporter_takes_out_their_text(f):
            f.issues[30]["body"] = _edit_report(f.issues[30]["body"], ["text"])
        fake.after_record_write = reporter_takes_out_their_text
        rc, _, err = _run(fake, "issues", 30)
        self.assertEqual(rc, 0, err)
        body = fake.issues[30]["body"]
        self.assertNotIn(REPORTED, body)
        self.assertIn("The reporter's description: dev progress forgets a step", body)  # the words they kept
        self.assertEqual(fake.writes.count(("edit_issue", 30)), 1)

    def test_the_record_keeps_none_of_the_reporters_words_and_the_text_drops_what_they_take_out(self):
        fake = FakeGitHub()
        fake.add_issue(31, _body(_command_report()), _user(7))
        self.assertEqual(_run(fake, "issues", 31)[0], 0)
        self.assertIn(f"- The reporter's description: dev progress forgets a step — {REPORTED}",
                      fake.issues[31]["body"])  # shown while the reporter's own issue carries it
        self.assertNotIn(REPORTED, fake.record_comment(31)["body"])
        self.assertFalse({"title", "text", "template"} & set(fake.record(31)["first"]))

        fake.issues[31]["body"] = _edit_report(fake.issues[31]["body"], ["text"])
        vote = fake.add_comment(31, _body(_payload("vote", fp="0123456789ab")), _user(8))
        rc, _, err = _run(fake, "issue_comment", 31, comment=vote)
        self.assertEqual(rc, 0, err)
        self.assertNotIn(REPORTED, fake.issues[31]["body"])
        self.assertNotIn(REPORTED, fake.record_comment(31)["body"])

    def test_an_older_record_gets_its_first_report_without_the_reporters_words(self):
        fake = FakeGitHub()
        fake.add_issue(32, _body(_command_report()), _user(7), labels=["devkit-bug", "kind:command"])
        rec = bugs.fold({}, _command_report(), author_hash=_h(7), author_assoc="NONE", now=NOW - DAY)
        older = {k: v for k, v in rec.items() if k not in ("first", "days_seen", "last_day")}
        older["voters"][_h(8)] = {"impact": "minor", "ts": NOW - 3 * DAY}
        cid = fake.add_comment(32, "", BOT, ts=NOW - DAY)
        fake.notes[cid]["body"] = bugs.render_record({**older, "title": "dev progress step misbehaves", "seen": cid})
        chat = fake.add_comment(32, "Same here.", _user(5))
        rc, _, err = _run(fake, "issue_comment", 32, comment=chat)
        self.assertEqual(rc, 0, err)
        rec = fake.record(32)
        self.assertEqual(rec["first"], {k: v for k, v in _command_report().items() if k not in ("title", "text")})
        self.assertEqual((rec["title"], fake.issues[32]["title"]), ("dev progress step does not work as expected",) * 2)
        self.assertNotIn(REPORTED, fake.record_comment(32)["body"])
        self.assertEqual((rec["days_seen"], rec["last_day"]), (2, "2027-01-14"))  # the days its voters last voted
        self.assertIn("- **How often:** 2 people in the last 30 days, on 2 days.", fake.issues[32]["body"])

    def test_a_duplicate_reads_as_the_first_issues_bug_and_points_to_it(self):
        fake = FakeGitHub()
        fake.registry_issue(7)
        fake.issues[7]["created_at"] = _iso(NOW - 5 * DAY)
        fake.add_issue(9, _body(_payload("report")), _user(2))
        rc, _, err = _run(fake, "issues", 9)
        self.assertEqual(rc, 0, err)
        dup = fake.issues[9]
        self.assertEqual(dup["title"], "dev progress step crashes with KeyError")
        self.assertIn("- **Status:** Duplicate of #7. Reports and votes for this bug count there.", dup["body"])
        self.assertIn("2 people in the last 30 days", dup["body"])  # the first issue's count, which it joined
        self.assertIn("First seen 2027-01-10", dup["body"])
        self.assertEqual(action._first_report(fake.issue(9)), _payload("report"))  # its own report stays readable

    def test_a_release_rewrites_the_text_of_the_bugs_it_marks_fixed(self):
        fake = _released()
        left = fake.issues[62]["body"]
        rc, _, err = _run(fake, "release")
        self.assertEqual(rc, 0, err)
        body = fake.issues[60]["body"]
        self.assertIn("- **Status:** Fixed in 26.11.8: run `dev update` to get it.", body)
        self.assertIn("- `dev update` gets the fix, in 26.11.8.", body)
        self.assertEqual(fake.issues[62]["body"], left)  # not fixed by this release: not rewritten by it


def _mark(account, assoc, ts):
    return {"author_hash": _h(account), "author_assoc": assoc, "ts": ts}


def _detour(n, confirmations, failures):
    return {"id": f"d{n}", "steps": [{"hint": "scratch-tool", "tool": "Write"}], "since": "26.11.7", "until": "",
            "author_hash": _h(2), "author_assoc": "NONE", "author_kind": "other", "evidence": {"successes": 1},
            "confirmations": confirmations, "failures": failures, "flagged": True, "ts": OLD}


class RetentionTests(unittest.TestCase):
    """Every write of a record forgets the accounts that have been quiet for 90 days."""

    def test_voters_regression_marks_and_fold_counts_of_quiet_accounts_go(self):
        fake = _fixed(70)
        rec = fake.record(70)
        rec["voters"].update({_h(2): {"impact": "blocked", "ts": OLD}, _h(3): {"impact": "minor", "ts": NOW - 2 * DAY}})
        rec.update(older_voters={"minor": {"n": 4, "ts": OLD}}, regression=[_h(2), _h(3)],
                   folds={"day": "2026-10-07", "by": {_h(2): 1}})
        fake.set_record(70, rec)
        chat = fake.add_comment(70, "Same here.", _user(5))
        rc, _, err = _run(fake, "issue_comment", 70, comment=chat)
        self.assertEqual(rc, 0, err)
        after = fake.record(70)
        self.assertEqual((set(after["voters"]), after["regression"]), ({_h(1), _h(3)}, [_h(3)]))
        self.assertFalse({"older_voters", "folds"} & set(after))
        self.assertNotIn(_h(2), fake.record_comment(70)["body"])
        self.assertEqual(after["score"], rec["score"])  # a quiet account never counted in the score

    def test_old_team_marks_keep_their_count_so_what_agents_are_served_holds(self):
        fake = FakeGitHub()
        fake.registry_issue(12)
        rec = fake.record(12)
        rec["detours"] = [  # d1 verified only by old team marks; d2 retired only by old team failures
            _detour(1, [_mark(3, "MEMBER", OLD), _mark(4, "OWNER", OLD)],
                    [_mark(5, "NONE", OLD), _mark(6, "NONE", NOW - DAY)]),
            _detour(2, [_mark(7, "MEMBER", NOW - DAY)], [_mark(8, "MEMBER", OLD), _mark(9, "MEMBER", OLD)])]
        fake.set_record(12, rec)

        def served(r):
            return [(d["id"], d["trust"]) for d in bugs.agent_view(r)["detours"]]
        self.assertEqual(served(rec), [("d1", "verified")])
        chat = fake.add_comment(12, "Same here.", _user(5))
        rc, _, err = _run(fake, "issue_comment", 12, comment=chat)
        self.assertEqual(rc, 0, err)
        after = fake.record(12)
        self.assertEqual(served(after), [("d1", "verified")])
        self.assertEqual([bugs.trust_of(d, d["confirmations"]) for d in after["detours"]], ["verified", "retired"])
        d1 = after["detours"][0]
        self.assertEqual((len(d1["confirmations"]), [m["author_hash"] for m in d1["failures"]], d1["flagged"]),
                         (2, [_h(6)], True))
        body = fake.record_comment(12)["body"]
        for account in (3, 4, 5, 8, 9):
            self.assertNotIn(_h(account), body, account)
        for account in (6, 7):
            self.assertIn(_h(account), body, account)


class NotificationTests(unittest.TestCase):
    """A new comment emails every subscriber of the issue; an edit emails no one. The record is edited in place, and
    posted anew (the old comment deleted with its edit history) only when an account leaves it or anyone but the
    workflow edited it, so the public edit history never keeps an account the record no longer names."""

    def test_a_fold_edits_the_record_in_place(self):
        fake = FakeGitHub()
        record_id = fake.registry_issue(12)
        for n in (2, 3):
            fake.writes.clear()
            vote = fake.add_comment(12, _body(_payload("vote")), _user(n))
            rc, _, err = _run(fake, "issue_comment", 12, comment=vote)
            self.assertEqual(rc, 0, err)
            self.assertEqual([w for w in fake.writes if w[0] in ("create_comment", "edit_comment", "delete_comment")],
                             [("edit_comment", record_id), ("delete_comment", vote)])
        self.assertEqual(fake.record_comment(12)["id"], record_id)
        self.assertEqual(set(fake.record(12)["voters"]), {_h(1), _h(2), _h(3)})

    def test_a_write_that_drops_an_account_posts_the_record_anew(self):
        fake = FakeGitHub()
        record_id = fake.registry_issue(12)
        vote = fake.add_comment(12, _body(_payload("vote")), _user(2))
        self.assertEqual(_run(fake, "issue_comment", 12, comment=vote)[0], 0)  # edited in place
        rec = fake.record(12)
        rec["voters"][_h(4)] = {"impact": "minor", "ts": OLD}  # quiet past the 90 days: the next write forgets it
        fake.edit(record_id, bugs.render_record(rec), ts=NOW)
        fake.writes.clear()
        chat = fake.add_comment(12, "Same here.", _user(5))
        rc, _, err = _run(fake, "issue_comment", 12, comment=chat)
        self.assertEqual(rc, 0, err)
        self.assertEqual([w for w in fake.writes if w[0] in ("create_comment", "edit_comment", "delete_comment")],
                         [("create_comment", 12), ("delete_comment", record_id)])
        self.assertNotIn(record_id, fake.ids(12))
        self.assertNotIn(_h(4), fake.record_comment(12)["body"])

    def test_a_record_an_older_workflow_edited_is_posted_anew_once(self):
        # GitHub's edit history of that comment may keep accounts an older record named: only a new comment drops it
        fake = FakeGitHub()
        record_id = fake.registry_issue(12)
        fake.edit(record_id, fake.notes[record_id]["body"], editor=WORKFLOW_EDITOR)
        vote = fake.add_comment(12, _body(_payload("vote")), _user(2))
        rc, _, err = _run(fake, "issue_comment", 12, comment=vote)
        self.assertEqual(rc, 0, err)
        self.assertEqual([w for w in fake.writes if w[0] in ("create_comment", "edit_comment")], [("create_comment", 12)])
        self.assertNotIn(record_id, fake.ids(12))
        fake.writes.clear()
        vote = fake.add_comment(12, _body(_payload("vote")), _user(3))
        self.assertEqual(_run(fake, "issue_comment", 12, comment=vote)[0], 0)
        self.assertIn(("edit_comment", fake.record_comment(12)["id"]), fake.writes)

    def test_a_maintainer_who_drops_an_account_has_the_next_write_post_the_record_anew(self):
        # the edit history keeps the workflow's earlier bodies, which name the account the maintainer took out
        fake = FakeGitHub()
        record_id = fake.registry_issue(12)
        for n in (2, 3):
            vote = fake.add_comment(12, _body(_payload("vote")), _user(n))
            self.assertEqual(_run(fake, "issue_comment", 12, comment=vote)[0], 0)  # edited in place
        rec = fake.record(12)
        del rec["voters"][_h(2)]
        (rec.get("folds") or {}).get("by", {}).pop(_h(2), None)
        fake.edit(record_id, bugs.render_record(rec), ts=NOW)  # the same mark the workflow writes, by a person
        fake.writes.clear()
        vote = fake.add_comment(12, _body(_payload("vote")), _user(4))
        rc, _, err = _run(fake, "issue_comment", 12, comment=vote)
        self.assertEqual(rc, 0, err)
        self.assertEqual([w for w in fake.writes if w[0] in ("create_comment", "edit_comment")],
                         [("create_comment", 12)])
        self.assertNotIn(record_id, fake.ids(12))
        self.assertNotIn(_h(2), fake.record_comment(12)["body"])
        self.assertEqual(set(fake.record(12)["voters"]), {_h(1), _h(3), _h(4)})
        fake.writes.clear()
        vote = fake.add_comment(12, _body(_payload("vote")), _user(5))  # only the workflow edited the new one
        self.assertEqual(_run(fake, "issue_comment", 12, comment=vote)[0], 0)
        self.assertIn(("edit_comment", fake.record_comment(12)["id"]), fake.writes)

    def test_a_record_whose_text_is_not_the_workflows_is_posted_anew(self):
        # a hand edit the edit history does not show (it names only the workflow): the text alone tells
        fake = FakeGitHub()
        record_id = fake.registry_issue(12)
        vote = fake.add_comment(12, _body(_payload("vote")), _user(2))
        self.assertEqual(_run(fake, "issue_comment", 12, comment=vote)[0], 0)  # edited in place
        body = fake.notes[record_id]["body"]
        fake.edit(record_id, body.replace("The registry's record of this bug", "Our record"), ts=NOW,
                  editor=WORKFLOW_EDITOR)
        fake.writes.clear()
        vote = fake.add_comment(12, _body(_payload("vote")), _user(3))
        rc, _, err = _run(fake, "issue_comment", 12, comment=vote)
        self.assertEqual(rc, 0, err)
        self.assertEqual([w for w in fake.writes if w[0] in ("create_comment", "edit_comment")],
                         [("create_comment", 12)])
        self.assertNotIn(record_id, fake.ids(12))


class VerdictTests(unittest.TestCase):
    """A maintainer gives a verdict with one verdict:* label; the issue's text states it."""

    def test_a_verdict_label_states_its_sentence_and_changes_nothing_agents_see(self):
        fake = FakeGitHub()
        fake.registry_issue(12)
        chat = fake.add_comment(12, "Same here.", _user(5))
        self.assertEqual(_run(fake, "issue_comment", 12, comment=chat)[0], 0)
        seen_by_agents = bugs.agent_view(fake.record(12))
        fake.issues[12]["labels"].append("verdict:false-positive")
        rc, _, err = _run(fake, "issues", 12, label="verdict:false-positive")
        self.assertEqual(rc, 0, err)
        self.assertIn("- **Status:** Open. Confirmed: the guard refused a command it should allow.",
                      fake.issues[12]["body"])
        self.assertEqual(fake.record(12)["triage"], {"verdict": "false-positive"})
        self.assertEqual(bugs.agent_view(fake.record(12)), seen_by_agents)

    def test_the_verdict_added_last_counts_and_other_labels_change_nothing(self):
        fake = FakeGitHub()
        fake.registry_issue(12)
        for name in ("verdict:confirmed", "verdict:not-planned"):
            fake.issues[12]["labels"].append(name)
            self.assertEqual(_run(fake, "issues", 12, label=name)[0], 0)
        self.assertIn("- **Status:** Open. Not planned: devkit keeps this behavior.", fake.issues[12]["body"])
        fake.writes.clear()
        for name in ("verdict:wontfix", "help wanted"):
            fake.issues[12]["labels"].append(name)
            rc, _, err = _run(fake, "issues", 12, label=name)
            self.assertEqual(rc, 0, err)
        self.assertEqual(fake.writes, [])
        fake.issues[12]["labels"].remove("verdict:not-planned")  # taken back: the next event uses the one left
        chat = fake.add_comment(12, "Same here.", _user(5))
        self.assertEqual(_run(fake, "issue_comment", 12, comment=chat)[0], 0)
        self.assertIn("- **Status:** Open. Confirmed as a devkit bug.", fake.issues[12]["body"])


class ManualRunTests(unittest.TestCase):
    """A maintainer runs the workflow by hand once after a release that changes how issues read."""

    def test_it_rewrites_every_registry_issue_and_folds_nothing(self):
        fake = FakeGitHub()
        for number in (17, 20, 21, 22):
            fake.registry_issue(number)
        unfolded = fake.add_comment(20, _body(_payload("vote")), _user(5))
        fake.issues[21].update(state="closed", state_reason="completed", closed_at=_iso(NOW - 10 * DAY),
                               updated_at=_iso(NOW - 10 * DAY))
        fake.issues[22].update(state="closed", state_reason="completed", closed_at=_iso(OLD),
                               updated_at=_iso(NOW - 2 * DAY))  # a later comment moved updated_at; closed_at decides
        fake.add_issue(23, "A question about devkit.", _user(9))
        before = {n: fake.record(n) for n in (17, 20, 21)}
        untouched = {n: copy.deepcopy(fake.issues[n]) for n in (22, 23)}
        rc, out, err = _run(fake, "workflow_dispatch")
        self.assertEqual(rc, 0, err)
        kept = ("seen", "folds", "score", "voters")
        for n in (17, 20, 21):
            self.assertEqual(fake.issues[n]["title"], "dev progress step crashes with KeyError", n)
            self.assertIn("- **Workaround:** None known yet.", fake.issues[n]["body"], n)
            self.assertEqual(action._first_report(fake.issue(n)), _payload("report"), n)
            self.assertEqual({k: fake.record(n).get(k) for k in kept}, {k: before[n].get(k) for k in kept}, n)
        self.assertIn(unfolded, fake.ids(20))
        self.assertEqual({n: fake.issues[n] for n in (22, 23)}, untouched)
        self.assertTrue(out.strip().endswith("0 left"), out)

    def test_it_stops_at_its_cap_and_the_next_run_goes_on(self):
        fake = FakeGitHub()
        for number in (1, 2, 3):
            fake.registry_issue(number)
        with mock.patch.object(action, "RERENDER_MAX", 2):
            rc, out, err = _run(fake, "workflow_dispatch")
            self.assertEqual(rc, 0, err)
            self.assertEqual(sorted(n for w, n in fake.writes if w == "edit_issue"), [1, 2])
            self.assertTrue(out.strip().endswith("1 left"), out)
            fake.writes.clear()
            rc, out, err = _run(fake, "workflow_dispatch")
            self.assertEqual(rc, 0, err)
            self.assertEqual(sorted(n for w, n in fake.writes if w == "edit_issue"), [3])
            self.assertIn("2 already current", out)
            self.assertTrue(out.strip().endswith("0 left"), out)

    def test_it_waits_a_second_between_requests_and_makes_the_verdict_labels(self):
        fake = FakeGitHub()
        fake.registry_issue(1)
        fake.label_list = [{"name": "devkit-bug"}, {"name": "verdict:confirmed"}]
        rc, _, err = _run(fake, "workflow_dispatch")
        self.assertEqual(rc, 0, err)
        self.assertEqual(fake.paced, 1.0)
        self.assertEqual(sorted(n for w, n in fake.writes if w == "create_label"),
                         sorted(VERDICT_LABELS - {"verdict:confirmed"}))
        fake.writes.clear()
        self.assertEqual(_run(fake, "workflow_dispatch")[0], 0)
        self.assertEqual(fake.writes, [])

    def test_it_posts_an_edited_record_anew_with_its_votes_once(self):
        fake = FakeGitHub()
        for number in (12, 17):
            fake.registry_issue(number)
        self.assertEqual(_run(fake, "workflow_dispatch")[0], 0)
        old = fake.record_comment(12)
        voters = fake.record(12)["voters"]
        legacy = {k: v for k, v in fake.record(12).items() if k != "edit_history"}
        fake.edit(old["id"], bugs.render_record(legacy), editor=WORKFLOW_EDITOR)  # by an older workflow: GitHub
        # keeps the earlier bodies
        fake.writes.clear()
        rc, out, err = _run(fake, "workflow_dispatch")
        self.assertEqual(rc, 0, err)
        self.assertEqual(fake.writes, [("create_comment", 12), ("delete_comment", old["id"])])
        self.assertEqual(fake.record(12)["voters"], voters)
        self.assertEqual(fake.record(12)["edit_history"], action.EDIT_HISTORY)  # its own edits never post it anew
        self.assertIn("rewrote 1 issue(s)", out)
        fake.writes.clear()
        self.assertEqual(_run(fake, "workflow_dispatch")[0], 0)
        self.assertEqual(fake.writes, [])

    def test_it_posts_anew_the_record_of_a_bug_closed_long_ago_that_a_person_edited(self):
        fake = FakeGitHub()
        record_id = fake.registry_issue(22, rec_ts=OLD)
        fake.issues[22].update(state="closed", state_reason="completed", closed_at=_iso(OLD), updated_at=_iso(OLD))
        rec = {**fake.record(22), "edit_history": action.EDIT_HISTORY}  # as this workflow writes it
        fake.set_record(22, rec)
        voters = dict(rec["voters"])
        fake.edit(record_id, bugs.render_record(rec), ts=OLD + DAY)  # a maintainer's edit, the text unchanged
        fake.writes.clear()
        rc, out, err = _run(fake, "workflow_dispatch")
        self.assertEqual(rc, 0, err)
        self.assertEqual([w for w in fake.writes if w[0] != "create_label"],
                         [("create_comment", 22), ("delete_comment", record_id)])
        self.assertEqual(fake.record(22)["voters"], voters)
        self.assertIn("posted anew 1 record(s)", out)
        fake.writes.clear()
        self.assertEqual(_run(fake, "workflow_dispatch")[0], 0)
        self.assertEqual(fake.writes, [])

    def test_it_posts_anew_the_record_of_a_bug_closed_long_ago_keyed_per_bug_with_every_vote(self):
        fake = FakeGitHub()
        record_id = fake.registry_issue(22, rec_ts=OLD)
        fake.issues[22].update(state="closed", state_reason="completed", closed_at=_iso(OLD), updated_at=_iso(OLD))
        rec = fake.record(22)
        rec.pop("voter_hash", None)  # written by a workflow that published one digest per account on every bug
        rec["voters"] = {_account(1): rec["voters"][_h(1)], _account(2): {"impact": "minor", "ts": OLD}}
        fake.set_record(22, rec)
        fake.edit(record_id, fake.notes[record_id]["body"], ts=OLD + DAY, editor=WORKFLOW_EDITOR)
        issue = copy.deepcopy(fake.issues[22])
        rc, out, err = _run(fake, "workflow_dispatch")
        self.assertEqual(rc, 0, err)
        self.assertEqual(fake.record(22)["voters"].keys(), {_h(1), _h(2)})  # rekeyed; none pruned, though quiet long
        self.assertNotIn(record_id, fake.ids(22))
        self.assertEqual(fake.issues[22], issue)  # its text stays as it is
        self.assertIn("posted anew 1 record(s)", out)
        fake.writes.clear()
        self.assertEqual(_run(fake, "workflow_dispatch")[0], 0)
        self.assertEqual(fake.writes, [])


class _Response:
    def __init__(self, status=200, data=None, link=""):
        self.status, self._raw, self.headers = status, b"" if data is None else json.dumps(data).encode(), {
            "Link": link}

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class ClientTests(unittest.TestCase):
    def _client(self, answers):
        seen, self.slept = [], []

        def opener(req, timeout):
            seen.append(req)
            answer = answers.pop(0)
            if isinstance(answer, int):
                raise urllib.error.HTTPError(req.full_url, answer, "error", {}, io.BytesIO(b'{"message":"no"}'))
            return answer
        return action.GitHub(repo="owner/registry", token="t0k3n-value", opener=opener, sleep=self.slept.append), seen

    def test_requests_carry_the_token_in_a_header_and_read_every_page(self):
        client, seen = self._client([_Response(data=[{"id": 2}], link='<https://x?page=2>; rel="next"'),
                                     _Response(data=[{"id": 3}])])
        self.assertEqual([c["id"] for c in client.comments(12)], [2, 3])
        self.assertEqual([r.get_header("Authorization") for r in seen], ["Bearer t0k3n-value"] * 2)
        self.assertTrue(all(r.full_url.startswith("https://api.github.com/repos/owner/registry/issues/12/comments")
                            and "t0k3n" not in r.full_url for r in seen))

    def test_membership_closures_and_gone_comments(self):
        client, seen = self._client([_Response(status=204), 404, 404, 404, _Response(data={"data": {"repository": {
            "issue": {"timelineItems": {"nodes": [{"actor": {"login": "maint", "databaseId": 9},
                                                   "stateReason": "COMPLETED",
                                                   "closer": {"__typename": "PullRequest", "merged": True}}]}}}}})])
        self.assertTrue(client.is_member("maint"))
        self.assertFalse(client.is_member("outsider"))
        self.assertTrue(client.is_member("Owner"))  # the repository's owner, without asking
        client.delete_comment(5)  # already gone: nothing to do
        self.assertEqual(client.comment(5), {})  # a record another run replaced reads as changed
        self.assertEqual(client.closure(60), {"actor": "maint", "actor_id": 9, "merged_pr": True})
        self.assertEqual(len(seen), 5)
        with self.assertRaises(action.GitHubError):
            self._client([500, 500, 500])[0].issue(1)

    def test_a_request_github_may_answer_later_is_tried_three_times_but_a_post_once(self):
        client, seen = self._client([502, 503, _Response(data={"number": 1})])
        self.assertEqual(client.issue(1), {"number": 1})
        self.assertEqual((len(seen), self.slept), (3, [2.0, 4.0]))
        client, seen = self._client([502, _Response(data={"id": 9})])
        with self.assertRaises(action.GitHubError):  # posting again after a lost answer could post a record twice
            client.create_comment(12, "a record")
        self.assertEqual((len(seen), self.slept), (1, []))

    # the record is edited with a PATCH of the comment, which the workflow's issues: write permission covers; an edit
    # sends the same body again, so it is tried again like a read
    def test_a_record_edit_patches_the_comment_and_is_tried_again(self):
        client, seen = self._client([502, _Response(data={"id": 5})])
        self.assertEqual(client.edit_comment(5, "a record"), {"id": 5})
        self.assertEqual([(r.get_method(), r.full_url) for r in seen],
                         [("PATCH", "https://api.github.com/repos/owner/registry/issues/comments/5")] * 2)
        self.assertEqual(json.loads(seen[-1].data), {"body": "a record"})

    def test_a_comments_editors_come_from_its_graphql_edit_history(self):
        edits = {"totalCount": 3, "nodes": [{"editor": {"__typename": "Bot", "login": "github-actions"}},
                                            {"editor": {"__typename": "User", "login": "maint"}},
                                            {"editor": None}]}  # an account deleted since
        client, seen = self._client([_Response(data={"data": {"node": {"userContentEdits": edits}}})])
        self.assertEqual(client.comment_editors("IC_5"), [{"login": "github-actions", "type": "Bot"},
                                                          {"login": "maint", "type": "User"},
                                                          {"login": "", "type": ""}])
        sent = json.loads(seen[0].data)
        self.assertEqual((seen[0].full_url, sent["variables"]), ("https://api.github.com/graphql", {"id": "IC_5"}))
        self.assertIn("userContentEdits", sent["query"])
        # more edits than one page holds, or no such comment: unknown
        for data in ({"data": {"node": {"userContentEdits": {**edits, "totalCount": 101}}}}, {"data": {"node": None}},
                     {"errors": [{"type": "NOT_FOUND"}]}):
            with self.subTest(data=data):
                self.assertIsNone(self._client([_Response(data=data)])[0].comment_editors("IC_5"))
        client, seen = self._client([])
        self.assertIsNone(client.comment_editors(""))  # a comment without a node id: nothing to ask
        self.assertEqual(seen, [])

    def test_the_duplicate_search_reads_only_registry_issues(self):
        label = [{"name": "devkit-bug"}]
        client, seen = self._client([_Response(data={"items": [
            {"number": 3, "labels": []}, {"number": 4, "labels": label},
            {"number": 5, "labels": label, "pull_request": {"url": "x"}}]})])
        self.assertEqual(client.find(FP), [4])
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(seen[0].full_url).query)["q"][0]
        self.assertEqual(query, f"repo:owner/registry is:issue label:devkit-bug in:body {FP}")

    def test_a_paced_client_starts_each_request_a_second_after_the_last(self):
        clock, starts, slept = [100.0], [], []

        def opener(req, timeout):
            starts.append(clock[0])
            return _Response(data={})

        def sleep(seconds):
            slept.append(seconds)
            clock[0] += seconds
        client = action.GitHub(repo="owner/registry", token="t0k3n-value", opener=opener, sleep=sleep,
                               clock=lambda: clock[0])
        client.issue(1)
        client.issue(2)
        self.assertEqual(slept, [])  # unpaced: no wait
        client.pace(1.0)
        client.issue(3)
        clock[0] += 0.25
        client.issue(4)
        client.issue(5)
        self.assertEqual(starts, [100.0, 100.0, 101.0, 102.0, 103.0])

    def test_the_registry_listing_reads_open_and_recently_closed_issues(self):
        client, seen = self._client([_Response(data=[{"number": 1}]), _Response(data=[{"number": 2}])])
        self.assertEqual([i["number"] for i in client.registry_issues("2026-10-17T08:00:00Z")], [1, 2])
        queries = [urllib.parse.parse_qs(urllib.parse.urlsplit(r.full_url).query) for r in seen]
        self.assertEqual([(q["labels"], q["state"], q.get("since")) for q in queries],
                         [(["devkit-bug"], ["open"], None), (["devkit-bug"], ["closed"], ["2026-10-17T08:00:00Z"])])

    def test_the_client_needs_a_token(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(action.GitHubError):
                action.GitHub(repo="owner/registry")


class WorkflowFileTests(unittest.TestCase):
    def setUp(self):
        self.text = WORKFLOW.read_text(encoding="utf-8")

    def test_event_text_reaches_no_command(self):
        exprs = sorted(" ".join(e.split()) for e in re.findall(r"\$\{\{(.*?)\}\}", self.text, re.S))
        self.assertEqual(exprs, sorted([
            "!github.event.issue.pull_request && (github.event_name == 'release' || github.event_name == "
            "'workflow_dispatch' || (github.event_name == 'issues' && github.event.action == 'opened' && "
            "contains(github.event.issue.body, '```json')) || (github.event_name == 'issues' && github.event.action == "
            "'labeled' && startsWith(github.event.label.name, 'verdict:')) || (github.event_name == 'issue_comment' && "
            "contains(github.event.comment.body, '```json')))",  # the job's condition: compared, never run
            "github.event.issue.number || github.event.release.id || 'rerender'",  # the concurrency group: numbers
            "github.event_name == 'workflow_dispatch' && 30 || 5",  # the job's timeout: longer for the manual run
            "github.token", "secrets.BUG_REGISTRY_KEY"]))
        self.assertNotIn("github.event", self.text[self.text.index("\n    steps:"):])

    def test_only_the_allowed_permissions(self):
        lines = self.text.splitlines()
        starts = [i for i, ln in enumerate(lines) if re.match(r"\s*permissions:", ln)]
        self.assertEqual(len(starts), 2)
        self.assertEqual(lines[starts[0]], "permissions: {}")
        indent = len(lines[starts[1]]) - len(lines[starts[1]].lstrip())
        grants = []
        for ln in lines[starts[1] + 1:]:
            if not ln.strip() or len(ln) - len(ln.lstrip()) <= indent:
                break
            grants.append(ln.split("#")[0].strip())
        self.assertEqual(sorted(grants), ["contents: read", "issues: write"])
        self.assertNotRegex(self.text, r"write-all|read-all")

    def test_one_pinned_checkout_and_one_step_with_a_timeout(self):
        ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        pin = re.compile(r"uses: actions/checkout@([0-9a-f]{40}) # v[\d.]+")
        self.assertEqual(pin.findall(self.text), pin.findall(ci)[:1])
        self.assertEqual(len(re.findall(r"\buses:", self.text)), 1)
        self.assertIn("persist-credentials: false", self.text)
        runs = [ln.strip() for ln in self.text.splitlines() if re.match(r"\s*(- )?run:", ln)]
        self.assertEqual(runs, ['run: python3 tools/bug_registry_action.py "$GITHUB_EVENT_PATH" "$GITHUB_EVENT_NAME"'])
        for line in ("runs-on: ubuntu-24.04", "cancel-in-progress: false",
                     "timeout-minutes: ${{ github.event_name == 'workflow_dispatch' && 30 || 5 }}",
                     "GITHUB_TOKEN: ${{ github.token }}", "BUG_REGISTRY_KEY: ${{ secrets.BUG_REGISTRY_KEY }}"):
            self.assertIn(line, self.text)
        self.assertNotRegex(self.text, r"pull_request_target|workflow_run|pip install")
        self.assertNotIn("devkit", self.text.lower())  # no brand words: the rebrand rewrites one constant

    def test_triggers(self):
        for event, types in (("issues", "opened, labeled"), ("issue_comment", "created"), ("release", "published")):
            self.assertRegex(self.text, rf"\n  {event}:( #[^\n]*)?\n    types: \[{types}\]\n")
        self.assertRegex(self.text, r"\n  workflow_dispatch:\n")  # by hand, with no inputs
        ons = re.findall(r"^  ([a-z_]+):", self.text.split("\npermissions:")[0], re.M)
        self.assertEqual(ons, ["issues", "issue_comment", "release", "workflow_dispatch"])


if __name__ == "__main__":
    unittest.main()
