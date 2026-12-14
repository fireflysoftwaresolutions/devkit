# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
#
# `dev visual scrub` (store.scrub_hosts, lib/devkit/visual/store.py) takes the hostnames out of the visual records
# that devkit wrote before it named each Mac by its machine id: an audit's and a capture's `by.host`, a capture's
# `image.where`, and the `host` of a history entry that share wrote. A hostname often names the person whose Mac it
# is, and the records sync to the handoff repository. Each record then names its Mac by machine id when the evidence
# tells which Mac took it, and names no Mac otherwise:
#   - this Mac, when the record is this user's and this Mac carried that hostname when the record was written
#     (identity.was_this_mac) or the capture's picture is in this Mac's store;
#   - another Mac, when the other records of the same agent session name one machine id (a session runs on one Mac;
#     a shell's session, `human-shell-<pid>`, does not count, since pids repeat across Macs);
#   - no Mac at all otherwise.
# It is a dry run until --apply, writes through the store's own record writer (store._update, under each record's
# lock), and a second run changes nothing. Each test builds the records by hand in a temporary handoff repository
# and state folder (tests/test_visual_store.py's StoreCase), so it needs no browser.
# Tests carry comments, not docstrings: `dev test prove` leaves out tests with a docstring.
# Run: python3 -m unittest tests.test_visual_scrub
import contextlib
import io
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import _hermetic  # noqa: E402

_hermetic.activate()
sys.path.insert(0, str(ROOT / "lib"))

from devkit import cli, identity  # noqa: E402
from devkit.visual import commands, store  # noqa: E402
import test_visual_store as base  # noqa: E402

P = base.P
HOST = base.HOST  # this Mac's hostname in these tests
OTHER = "bobs-macbook-pro-2"  # another Mac's hostname, which this Mac never carried
SHA = "ab" * 32
ANSI = re.compile(r"\x1b\[[0-9;]*m")


class ScrubCase(base.StoreCase):
    def capture(self, cid, host, *, session="claude-s1", user="devuser", taken="2026-11-20T10:00:00Z", sha=SHA,
                project=P):
        rec = {"id": cid, "kind": "web", "audit": None, "taken": taken,
               "by": {"member": None, "user": user, "host": host, "session": session},
               "image": {"sha256": sha, "width": 390, "height": 844,
                         "where": f"local:{host}" if host else None}}
        store.save(project, rec)
        return rec

    def audit(self, aid, host, *, session="claude-s1", history=()):
        rec = {"id": aid, "scope": "screen", "question": "Is it usable?", "taken": "2026-11-20T09:00:00Z",
               "by": {"member": None, "user": "devuser", "host": host, "session": session}, "passes": {},
               "signals": [], "history": list(history)}
        store.save(P, rec)
        return rec

    def text(self, rid, project=P):
        folder = {"VA": "audits", "VC": "captures", "VF": "findings"}[rid[:2]]
        return (store.records_dir(project) / folder / f"{rid}.json").read_text()

    def macs(self, cid):
        rec = self.record(cid)
        return rec["by"]["host"], rec["image"]["where"]


class ScrubTest(ScrubCase):
    # this Mac carried HOST when it took the capture, and the capture is this user's: it names this Mac's id
    def test_a_capture_this_mac_took_under_its_hostname_names_this_macs_machine_id(self):
        self.capture("VC-aaaaaa000001", HOST)
        out = store.scrub_hosts([P], apply=True)
        self.assertEqual(self.macs("VC-aaaaaa000001"), ("m-test0001", "local:m-test0001"))
        self.assertNotIn(HOST, self.text("VC-aaaaaa000001"))
        self.assertTrue(store.taken_here(self.record("VC-aaaaaa000001")))
        self.assertEqual(out["counts"], {"this Mac": 1, "session": 0, "none": 0})

    # this Mac never carried OTHER, but the picture is in its store and the capture is this user's
    def test_a_capture_whose_picture_is_in_this_macs_store_names_this_mac(self):
        self.capture("VC-aaaaaa000002", OTHER)
        store._private_write(self.local / "blobs" / f"{SHA}.png", b"picture")
        store.scrub_hosts([P], apply=True)
        self.assertEqual(self.macs("VC-aaaaaa000002"), ("m-test0001", "local:m-test0001"))

    # the same hostname and picture, but another user's capture: this Mac's evidence holds only for this user
    def test_another_users_capture_is_never_taken_for_this_macs(self):
        self.capture("VC-aaaaaa000003", HOST, user="bob", session="claude-bob")
        store._private_write(self.local / "blobs" / f"{SHA}.png", b"picture")
        store.scrub_hosts([P], apply=True)
        self.assertEqual(self.macs("VC-aaaaaa000003"), (None, None))

    # the session's other records name m-studio01, so the session ran there, and so was this capture taken
    def test_a_capture_takes_the_machine_id_its_session_names_elsewhere(self):
        self.capture("VC-aaaaaa000004", OTHER, session="claude-s2")
        self.capture("VC-aaaaaa000005", "m-studio01", session="claude-s2", sha="cd" * 32)
        out = store.scrub_hosts([P], apply=True)
        self.assertEqual(self.macs("VC-aaaaaa000004"), ("m-studio01", "local:m-studio01"))
        self.assertEqual(out["counts"], {"this Mac": 0, "session": 1, "none": 0})

    # a session runs on one Mac, so the one Mac its other records name outweighs this Mac's own evidence: a picture
    # here may have been synced or copied in, and another Mac may have carried the same hostname
    def test_the_mac_its_session_names_outweighs_a_picture_or_a_hostname_of_this_mac(self):
        self.capture("VC-aaaaaa000018", OTHER, session="claude-s5")
        store._private_write(self.local / "blobs" / f"{SHA}.png", b"picture")
        self.capture("VC-aaaaaa000019", HOST, session="claude-s5", sha="12" * 32)
        self.capture("VC-aaaaaa000020", "m-studio01", session="claude-s5", sha="cd" * 32)
        out = store.scrub_hosts([P], apply=True)
        self.assertEqual([self.macs(c) for c in ("VC-aaaaaa000018", "VC-aaaaaa000019")],
                         [("m-studio01", "local:m-studio01")] * 2)
        self.assertEqual(out["counts"], {"this Mac": 0, "session": 2, "none": 0})

    # a session whose records name two Macs tells nothing, and neither does a shell's, whose pid repeats across
    # Macs: the hostname goes, and the record names no Mac
    def test_a_hostname_no_evidence_ties_to_one_mac_is_dropped(self):
        self.capture("VC-aaaaaa000006", OTHER, session="claude-s3")
        self.capture("VC-aaaaaa000007", "m-studio01", session="claude-s3", sha="cd" * 32)
        self.capture("VC-aaaaaa000008", "m-studio02", session="claude-s3", sha="ef" * 32)
        self.capture("VC-aaaaaa000009", OTHER, session="human-shell-4242")
        self.capture("VC-aaaaaa000010", "m-studio01", session="human-shell-4242", sha="cd" * 32)
        out = store.scrub_hosts([P], apply=True)
        self.assertEqual([self.macs(c) for c in ("VC-aaaaaa000006", "VC-aaaaaa000009")], [(None, None)] * 2)
        self.assertNotIn(OTHER, self.text("VC-aaaaaa000006") + self.text("VC-aaaaaa000009"))
        self.assertEqual(out["counts"], {"this Mac": 0, "session": 0, "none": 2})

    # an audit's `by.host`, and the host of a history entry that share wrote, go the same way
    def test_an_audit_and_a_shared_history_entry_lose_the_hostname_too(self):
        self.audit("VA-aaaaaa000001", HOST, history=[{"at": "2026-11-20T11:00:00Z", "by": "devuser",
                                                      "change": "shared", "why": None, "host": OTHER}])
        store.scrub_hosts([P], apply=True)
        rec = self.record("VA-aaaaaa000001")
        self.assertEqual(rec["by"]["host"], "m-test0001")
        self.assertNotIn("host", rec["history"][0])
        self.assertNotIn(OTHER, self.text("VA-aaaaaa000001"))

    # nothing is written until --apply; the second run finds nothing to change and leaves every byte as it was
    def test_the_scrub_writes_only_with_apply_and_a_second_run_changes_nothing(self):
        self.capture("VC-aaaaaa000011", HOST)
        self.capture("VC-aaaaaa000012", "m-test0001", sha="cd" * 32)
        first = self.text("VC-aaaaaa000011")
        dry = store.scrub_hosts([P])
        self.assertEqual((dry["applied"], [r["id"] for r in dry["records"]]), (False, ["VC-aaaaaa000011"]))
        self.assertEqual(self.text("VC-aaaaaa000011"), first)
        store.scrub_hosts([P], apply=True)
        written = self.text("VC-aaaaaa000011")
        again = store.scrub_hosts([P], apply=True)
        self.assertEqual((again["records"], self.text("VC-aaaaaa000011")), ([], written))

    # without a machine id, devkit cannot tell this Mac's records from another Mac's: it refuses and says how to
    # get one, and writes nothing
    def test_the_scrub_refuses_on_a_mac_without_a_machine_id(self):
        self.capture("VC-aaaaaa000013", HOST)
        before = self.text("VC-aaaaaa000013")
        self.patched(identity, "machine", new=lambda now=None: identity.Machine(HOST, HOST, {HOST: [[0, 4e9]]}))
        with self.assertRaisesRegex(store.VisualError, "machine id"):
            store.scrub_hosts([P], apply=True)
        self.assertEqual(self.text("VC-aaaaaa000013"), before)


class ScrubCommandTest(ScrubCase):
    def setUp(self):
        super().setUp()
        self.patched(commands, "_project", new=lambda a: getattr(a, "project", None) or P)

    def dev(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            a = cli.parse(["visual", *argv])
            rc = a.fn(a)
        return rc, ANSI.sub("", out.getvalue()), ANSI.sub("", err.getvalue())

    # the command says what it would change, per project and by the evidence, and never prints a hostname
    def test_dev_visual_scrub_counts_what_it_would_change_and_prints_no_hostname(self):
        self.capture("VC-aaaaaa000014", HOST)
        self.capture("VC-aaaaaa000015", OTHER, session="claude-s9")
        rc, out, err = self.dev("scrub", "-p", P)
        self.assertEqual(rc, 0, err)
        self.assertIn(f"{P}: 2 records name a Mac by its hostname → this Mac (m-test0001): 1 · the Mac of its "
                      "session: 0 · no Mac: 1", out)
        self.assertIn(f"Nothing was written. Write it: dev visual scrub --apply -p {P}", out)
        self.assertNotIn(HOST, out + err)
        self.assertNotIn(OTHER, out + err)
        self.assertEqual(self.record("VC-aaaaaa000015")["by"]["host"], OTHER)

    # --all scrubs every project the handoff repository holds visual records of, in one run
    def test_dev_visual_scrub_all_apply_scrubs_every_project(self):
        self.capture("VC-aaaaaa000016", HOST)
        self.capture("VC-aaaaaa000017", HOST, project="acme/payroll")
        rc, out, err = self.dev("scrub", "--all", "--apply")
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.macs("VC-aaaaaa000016"), ("m-test0001", "local:m-test0001"))
        payroll = json.loads(self.text("VC-aaaaaa000017", "acme/payroll"))
        self.assertEqual(payroll["by"]["host"], "m-test0001")
        for project in ("acme/billing", "acme/payroll"):
            self.assertIn(f"{project}: 1 record named a Mac by its hostname → this Mac (m-test0001): 1 · the Mac of "
                          "its session: 0 · no Mac: 0", out)


if __name__ == "__main__":
    unittest.main()
