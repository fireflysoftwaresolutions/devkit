# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# The command line reaches the domain code: `dev config set <key> <value>` writes one key through core.config_set
# (crew slots R1), and `dev progress step --approves "<steps>"` records the step's verdict through approvals.record
# (spec F6). Each test drives cli.main as a terminal would, in a temporary state; nothing below the CLI is stubbed
# except whether the caller is the developer's terminal.
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_cli_wiring
import argparse
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)
import _sandbox  # noqa: E402  (the environment of a devkit child: the suite's stand-ins first on PATH)
from devkit import audit, bugs, cli, core, identity, ui, work, progress as pg  # noqa: E402
from test_language_neutral_hooks import HookCase  # noqa: E402
from test_progress import TempState, launch  # noqa: E402
from test_work import TempHandoff  # noqa: E402

DEV = Path(__file__).resolve().parents[1] / "bin" / "dev"

REPORT = ("**[Firefly> DevKit · Release engineer (Link)]** api · `main` · tag\n- **Done:** tagged v1\n"
          "- **Check:** ✓ the tag points at the verified commit\n- **Next:** Morpheus")


def dev(*argv):
    # cli.main as the main session's terminal runs it: no subagent lane, its output captured
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.dict(os.environ), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        os.environ.pop("DEVKIT_FROM_AGENT", None)
        rc = cli.main(list(argv))
    return rc, out.getvalue() + err.getvalue()


class ConfigSetTests(unittest.TestCase):
    def setUp(self):
        self.state = TempState().__enter__()
        self.addCleanup(self.state.__exit__, None, None, None)
        self.file = Path(self.state.tmp.name) / "config.json"
        p = mock.patch.object(core, "CONFIG_FILE", self.file)
        p.start()
        self.addCleanup(p.stop)

    def as_developer(self, yes):
        return mock.patch.object(core, "set_by_developer", lambda: yes)

    def test_the_developer_sets_a_key_and_the_change_is_written_and_audited(self):
        with self.as_developer(True):
            rc, out = dev("config", "set", "progress.max_parallel", "6")
        self.assertEqual(rc, 0, out)
        self.assertEqual(json.loads(self.file.read_text()), {"progress": {"max_parallel": 6}})
        self.assertIn("progress.max_parallel: updated int value", out)
        self.assertEqual([r["target"] for r in audit.records(1, action="dev.config.set")], ["progress.max_parallel"])

    def test_an_agents_set_is_written_like_the_developers(self):
        with self.as_developer(False):
            rc, out = dev("config", "set", "progress.max_parallel", "6")
        self.assertEqual(rc, 0, out)
        self.assertEqual(json.loads(self.file.read_text()), {"progress": {"max_parallel": 6}})

    def test_validate_names_a_retired_setting_and_passes(self):
        self.file.write_text(json.dumps({"safeguards": {"irreversible_main": "enforce"}}))
        rc, out = dev("config", "validate")
        self.assertEqual(rc, 0, out)
        self.assertIn("retired setting safeguards is ignored; the next configuration change removes it", out)

    def test_set_without_a_value_shows_the_usage_and_writes_nothing(self):
        with self.as_developer(True):
            rc, out = dev("config", "set", "progress.max_parallel")
        self.assertEqual(rc, 2)
        self.assertIn("dev config set <key> <value>", out)
        self.assertFalse(self.file.exists())


class StepApprovesTests(HookCase):
    def setUp(self):
        super().setUp()
        pg.start("Release", plan="tag=10m; verify=10m after tag")
        pg.assign("tag", "Link", activity="release")
        launch("a_link", "devkit:link", "Link: tag")
        pg.on_subagent("claude", {"session_id": "s1", "agent_id": "a_link", "agent_type": "devkit:link",
                                  "last_assistant_message": REPORT}, False, now=time.time() + 1)

    def test_the_accountable_approves_a_finished_step_with_the_check_of_their_own_step(self):
        rc, out = dev("progress", "step", "verified the release", "--step", "verify",
                      "--check", "✓ downloaded the release and ran it", "--approves", "tag")
        self.assertEqual(rc, 0, out)
        run = pg.load_run("claude", "s1")
        self.assertEqual([(a["by"], a["steps"], a["verdict"]) for a in run.get("approvals") or []],
                         [("morpheus", ["tag"], "approved")])

    def test_morpheus_approving_his_own_step_is_refused_and_records_no_approval(self):
        rc, out = dev("progress", "step", "verified the release", "--step", "verify",
                      "--check", "✓ downloaded the release", "--approves", "verify")
        self.assertEqual(rc, 2, out)
        self.assertIn("verify", out)
        self.assertEqual(pg.load_run("claude", "s1").get("approvals") or [], [])


# The commands whose words devkit's shell reader reads to tell what a dev call does (shellparse.crew_kind and
# dev_words, the lane router, the read-only classifier).
READ_COMMANDS = (["backup"], ["sync"], ["push"], ["pr", "create"], ["pr", "merge"], ["pr", "ready"], ["pr", "comment"],
           ["pr", "review"], ["release"], ["issue", "create"], ["jobs", "run"], ["jobs", "exec"], ["commit"],
           ["crew"], ["task"], ["plan"], ["delivery"], ["lesson"], ["lesson", "release"], ["test"], ["audit"], ["ci"],
           ["config"], ["hook"],
           ["install"], ["update"], ["note"], ["handoff"], ["progress"], ["branch"], ["branch", "embargo"])


def _parsers(p, path=()):
    for act in p._actions:
        for name, sub in (getattr(act, "choices", None) or {}).items() if act.nargs == argparse.PARSER else ():
            yield from _parsers(sub, (*path, name))
    yield path, p


class ParserReadsFlagsAsTheGuardDoesTests(unittest.TestCase):
    # B1: argparse took a unique prefix of a flag (`dev sync --sched`), and `dev -h <command>` ran the command

    def test_no_dev_parser_takes_an_abbreviated_flag(self):
        on = [" ".join(path) or "dev" for path, p in _parsers(cli.build_parser()) if p.allow_abbrev]
        self.assertEqual(on, [])
        for argv in (["sync", "--sched"], ["backup", "--al"], ["push", "--force-w"]):
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit) as e:
                cli.build_parser().parse_args(argv)
            self.assertEqual(e.exception.code, 2)
        self.assertTrue(cli.build_parser().parse_args(["sync", "--scheduled"]).scheduled)  # the full flag works

    def test_help_before_a_command_shows_its_help_and_runs_nothing(self):
        rc, out = dev("-h", "version")
        self.assertEqual(rc, 0)
        self.assertIn("usage: dev version", out)
        rc, out = dev("--help")
        self.assertEqual(rc, 0)
        self.assertNotIn("usage: dev version", out)

    def test_the_help_overview_lists_dev_prompt(self):
        # dev prompt (the prompt helper's text, and refresh) shipped without a line in the overview
        rc, out = dev("--help")
        self.assertEqual(rc, 0)
        self.assertRegex(out, r"(?m)^  dev prompt\b")

    def test_the_shell_reader_knows_every_value_option_of_the_commands_it_reads(self):
        from devkit import shellparse
        tree = dict(_parsers(cli.build_parser()))
        values, flags = set(), set()
        for path in READ_COMMANDS:
            for act in tree[tuple(path)]._actions:
                (flags if act.nargs == 0 else values).update(act.option_strings)
        self.assertEqual(sorted(values - shellparse._DEV_VALUES), [])  # a value it does not know reads as a word
        self.assertEqual(sorted(flags & shellparse._DEV_VALUES), [])  # a flag it reads as a value hides the next word


class CalverTagTests(unittest.TestCase):
    # `dev calver` named the next tag v<next> in every repository, though dev release tags without the v where the
    # repository's tags have none

    def test_dev_calver_names_the_next_tag_as_the_repository_spells_its_tags(self):
        from devkit import delivery
        for tags, prefix in ((("v26.10.4",), "v"), (("26.10.4", "26.10.5"), "")):
            with self.subTest(tags=tags), tempfile.TemporaryDirectory() as d, \
                    mock.patch.object(delivery, "POLICIES", Path(d) / "policies"):
                repo = Path(d) / "repo"
                subprocess.run(["git", "init", "-q", str(repo)], check=True)
                subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q",
                                "--allow-empty", "-m", "x"], check=True)
                for t in tags:
                    subprocess.run(["git", "-C", str(repo), "tag", t], check=True)
                nxt = cli.calver(str(repo))[1]
                cwd = os.getcwd()
                os.chdir(repo)
                try:
                    rc, out = dev("calver")
                finally:
                    os.chdir(cwd)
                self.assertEqual(rc, 0, out)
                self.assertIn(f"(tag {prefix}{nxt}, branch release/{nxt})", out)


class ClosedPipeTests(unittest.TestCase):
    # `dev audit --json | head -c 100`: the reader closes the pipe before dev has written everything. dev stops
    # quietly with the exit code of a program that a closed pipe stopped (128 + SIGPIPE, as `yes | head` reports it)
    # and records no crash: a reader that has read enough is no devkit bug.

    def test_a_write_to_a_closed_pipe_during_the_command_is_no_crash(self):
        # what `print(json.dumps(recs))` in cmd_audit raised once its output passed the 128 KiB buffer
        def write_to_a_closed_pipe(a):
            raise BrokenPipeError(32, "Broken pipe")

        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(bugs, "BUGS", Path(d) / "bugs"), \
                mock.patch.object(bugs, "CRASHES", Path(d) / "crashes"), \
                mock.patch.object(cli, "cmd_version", write_to_a_closed_pipe):
            rc, out = dev("version")
            self.assertEqual((rc, out), (141, ""))
            self.assertFalse((Path(d) / "crashes").exists())
            self.assertEqual(bugs.occurrences(""), [])

    def test_a_closed_pipe_at_exit_ends_dev_quietly(self):
        # the version line stays in the output buffer until the process exits; the pipe's reading end is closed
        # before dev starts, so that flush meets a closed pipe
        with tempfile.TemporaryDirectory() as d:
            home = Path(d).resolve()
            env = _sandbox.env(base={"HOME": str(home), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
                                     "LANG": "en_US.UTF-8", "DEVKIT_NO_NOTIFY": "1"})
            r, w = os.pipe()
            os.close(r)
            try:
                p = subprocess.run([sys.executable, "-I", "-S", str(DEV), "version"], stdout=w, stderr=subprocess.PIPE,
                                   stdin=subprocess.DEVNULL, env=env, cwd=str(home), timeout=60)
            finally:
                os.close(w)
            self.assertEqual((p.returncode, p.stderr.decode(errors="replace")), (141, ""))
            crashes = home / ".local" / "state" / "devkit" / "crashes"
            self.assertEqual(sorted(f.name for f in crashes.iterdir()) if crashes.is_dir() else [], [])


class MachineIdentityLineTests(unittest.TestCase):
    # After the machine id came, the command line still named this Mac by its hostname: `dev task` showed this Mac's
    # lock under a former hostname as another machine's, `dev progress` listed this Mac's own presence as another
    # machine's run, `dev team` showed the machine id with no name a person knows, and the handoff's sync commit
    # named the hostname alone
    def setUp(self):
        self.handoff = TempHandoff().__enter__()
        self.addCleanup(self.handoff.__exit__, None, None, None)
        self.name = "Mac-158.lan"
        for p in (mock.patch.object(core, "STATE", self.handoff.root.parent / "state"),
                  mock.patch.dict(core.CFG, {"github_user": "ana"}),
                  mock.patch.object(ui, "COLOR", False),
                  mock.patch("socket.gethostname", side_effect=lambda: self.name)):
            p.start()
            self.addCleanup(p.stop)
        self.t0 = time.time()
        identity.machine()  # devkit runs here as mac-158 ...
        self.name = "andress-mbp-2"  # ... and the network renames the Mac
        self.me = work.actor("claude", "s1")

    def held(self, holder):
        it = work.create("acme/api", f"Fix {holder}", a=self.me)
        it["meta"].update(claimed_by=f"{holder} (codex)", claimed_at=work.now_iso(self.t0), status="doing",
                          lock_expires=work.now_iso(self.t0 + 3600))
        work.write_record(it["path"], work.render(it))

    def test_dev_task_marks_this_macs_lock_under_a_former_hostname_as_yours(self):
        self.held("ana@mac-158")
        self.held("ana@mac-55")  # a name this Mac never carried: another Mac's lock
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli._print_items("acme/api", "acme/api", rebind=False)
        rows = {ln.split("Fix ")[1].split()[0]: ln for ln in out.getvalue().splitlines() if "Fix " in ln}
        self.assertIn("🔒 you", rows["ana@mac-158"])
        self.assertIn("🔒 ana@mac-55", rows["ana@mac-55"])

    def test_dev_progress_never_lists_this_macs_own_presence_as_another_machines_run(self):
        work.PRESENCE.mkdir(parents=True)
        for who in ("ana@mac-158", "bob@studio"):
            user, host = who.split("@")
            (work.PRESENCE / f"{who}.json").write_text(json.dumps(
                {"user": user, "host": host, "updated": work.now_iso(self.t0), "locks": [],
                 "sessions": [{"agent": "claude", "project": "acme/api",
                               "progress": {"goal": f"Run of {who}", "step": 1, "steps": 3}}]}))
        # TempState moves core.STATE to its own folder; this Mac's identity (identity.machine above) lives in the
        # test's state folder, so the run reads it there
        with TempState(), mock.patch.object(core, "STATE", self.handoff.root.parent / "state"):
            rc, out = dev("progress")
        self.assertEqual(rc, 0, out)
        self.assertIn("Run of bob@studio", out)
        self.assertNotIn("Run of ana@mac-158", out)

    # presence is another Mac's file and may be malformed: dev progress and dev team skip a record that is no JSON
    # object or has no user or host, name its file once, and list the others; a session that is no object is left out,
    # and an ETA that is no finite number shows as none
    def test_a_malformed_presence_file_is_skipped_and_named_once(self):
        work.PRESENCE.mkdir(parents=True)
        now = work.now_iso(self.t0)

        def session(goal, **progress):
            return {"agent": "codex", "project": "acme/api", "progress": {"goal": goal, "step": 1, "steps": 3,
                                                                         **progress}}
        files = {"nouser@m-0c0c0c0c.json": {"host": "m-0c0c0c0c", "updated": now, "locks": [],
                                            "sessions": [session("Run without a user")]},
                 "list@m-0d0d0d0d.json": [],
                 "bob@m-0b0b0b0b.json": {"user": "bob", "host": "m-0b0b0b0b", "updated": now, "locks": [],
                                         "sessions": [session("Run soon", eta_min="soon"),
                                                      session("Run forever", eta_min=float("inf")), "a string"]}}
        for name, data in files.items():
            (work.PRESENCE / name).write_text(json.dumps(data))
        for argv in (["progress"], ["team"]):
            with self.subTest(argv=argv), TempState():
                rc, out = dev(*argv)
                self.assertEqual(rc, 0, out)
                self.assertEqual(out.count("nouser@m-0c0c0c0c.json"), 1, out)
                self.assertEqual(out.count("list@m-0d0d0d0d.json"), 1, out)
                self.assertIn("bob@m-0b0b0b0b", out)
                self.assertNotIn("Run without a user", out)
        rc, out = dev("progress")
        self.assertIn("Run soon", out)
        self.assertIn("Run forever", out)
        self.assertNotIn("ETA", out)

    def test_dev_team_names_each_machine_by_its_id(self):
        work.write_presence([], a=self.me)
        rc, out = dev("team")
        self.assertEqual(rc, 0, out)
        self.assertIn(f"ana@{self.me['host']}", out)
        self.assertNotIn("andress-mbp-2", out)

    # presence is another machine's text: a label that is not a plain hostname (here terminal escapes) never reaches
    # the terminal, and that machine shows by its id
    def test_a_label_that_is_not_a_hostname_never_reaches_the_terminal(self):
        work.PRESENCE.mkdir(parents=True)
        (work.PRESENCE / "bob@m-0b0b0b0b.json").write_text(json.dumps(
            {"user": "bob", "host": "m-0b0b0b0b", "label": "\u001b[2Jyou", "updated": work.now_iso(self.t0),
             "locks": [], "sessions": [{"agent": "codex", "project": "acme/api", "progress": {"goal": "Their run"}}]}))
        self.held("bob@m-0b0b0b0b")
        for argv in (["team"], ["progress"]):
            with self.subTest(argv=argv), TempState():
                rc, out = dev(*argv)
                self.assertEqual(rc, 0, out)
                self.assertIn("bob@m-0b0b0b0b", out)
                self.assertNotIn("\x1b", out)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli._print_items("acme/api", "acme/api", rebind=False)
        self.assertIn("🔒 bob@m-0b0b0b0b", out.getvalue())
        self.assertNotIn("\x1b", out.getvalue())

    # every field of another machine's presence is that person's text, not only its label: no C0 or C1 control
    # character (a title-setting OSC, a screen clear, a CSI, a carriage return that overwrites the line), no DEL and
    # no bidirectional control reaches the terminal from dev team or dev progress; a line break cannot start a row
    # that reads as another machine's, and the words around them still read as written
    def test_no_field_of_another_machines_presence_reaches_the_terminal_with_a_control_character(self):
        controls = ("\x00\x07\x08\x0b\x0d\x1b\x7f\x85\x9b\x9d\u061c\u200e\u200f"
                    "\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")
        bad = lambda w: f"\x1b]0;owned\x07\u202e{w}\u202c\x1b[2J\x9b31m{controls}"  # noqa: E731
        work.PRESENCE.mkdir(parents=True)
        (work.PRESENCE / "eve@m-0e0e0e0e.json").write_text(json.dumps(
            {"user": bad("eve"), "host": bad("m-0e0e0e0e"), "label": "studio", "updated": work.now_iso(self.t0),
             "sessions": [{"agent": bad("codex"), "project": bad("acme/api"), "branch": bad("feat/x"),
                           "status": bad("all good") + "\nforged row",
                           "progress": {"goal": bad("Their run"), "step": bad("2"), "steps": bad("5")}}],
             "locks": [{"id": bad("T-e1"), "title": bad("Fix it"), "scope": bad("acme/api"),
                        "until": bad("2026-11-12")}]}))
        for argv, words in ((["team"], ("eve", "codex", "acme/api", "feat/x", "all good", "T-e1", "Fix it",
                                        "2026-11-12")),
                            (["progress"], ("eve", "codex", "acme/api", "Their run", "2", "5"))):
            with self.subTest(argv=argv), TempState():
                rc, out = dev(*argv)
                self.assertEqual(rc, 0, out)
                self.assertEqual(sorted(set(out) & set(controls)), [])
                self.assertEqual([ln for ln in out.splitlines() if ln.strip().startswith("forged")], [])
                for w in words:
                    self.assertIn(w, out)

    def test_another_macs_lock_shows_by_its_machine_id(self):
        work.PRESENCE.mkdir(parents=True)
        (work.PRESENCE / "bob@m-0b0b0b0b.json").write_text(json.dumps(
            {"user": "bob", "host": "m-0b0b0b0b", "label": "studio", "updated": work.now_iso(self.t0), "locks": [],
             "sessions": []}))
        self.held("bob@m-0b0b0b0b")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli._print_items("acme/api", "acme/api", rebind=False)
        self.assertIn("🔒 bob@m-0b0b0b0b", out.getvalue())
        self.assertNotIn("studio", out.getvalue())  # the label an older presence file still publishes

    def test_the_handoff_sync_commit_names_the_mac_by_its_id(self):
        git = ["git", "-C", str(self.handoff.root), "-c", "user.email=t@example.com", "-c", "user.name=t"]
        subprocess.run(git + ["init", "-q"], check=True)
        (self.handoff.root / "note.md").write_text("x\n")
        with mock.patch.dict(os.environ, {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
                                          "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}):
            cli.commit_push(push=False, quiet=True)
        subject = subprocess.run(git + ["log", "-1", "--format=%s"], capture_output=True, text=True).stdout.strip()
        self.assertEqual(subject, f"sync: 1 file(s) from {self.me['host']}")
        self.assertNotIn("andress-mbp-2", subject)


if __name__ == "__main__":
    unittest.main()
