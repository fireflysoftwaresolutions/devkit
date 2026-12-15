# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# Who runs a call, on the process shapes the hosts really have. Claude Desktop's Code tab runs Claude Code from a
# program path with a space in it (…/Library/Application Support/Claude/claude-code-fixed/a/claude.app/Contents/MacOS/
# claude), and `ps` prints a process's arguments joined by spaces, so that path is several words. devkit reads a
# process's program from the kernel (its argument list whole, the path it was started from, its executable), never by
# trying words of its command line on disk: the PreToolUse hook pins each call's token to the agent process it finds,
# and the nested-session rule needs every agent above a session, so a parent devkit cannot read counts as one there.
# The sessions run in agent hosts of their own, with real processes (tests/test_acceptance_crew_sessions.py).
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_identity_hosts -v (and with /usr/bin/python3, for Python 3.9)
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import _hermetic  # noqa: E402

_hermetic.activate()
sys.path.insert(0, str(ROOT / "lib"))

from devkit import approvals, core  # noqa: E402
from devkit import progress as pg  # noqa: E402
from _hermetic import agent_program  # noqa: E402
from test_acceptance_crew_sessions import S1, Crew, Host, Session  # noqa: E402
from test_pre_tool_hook import TANK as TANK_ID, PreToolCase  # noqa: E402

# Claude Desktop 19.9903's Code tab, below the user's home, and the arguments it starts Claude Code with
DESKTOP = Path("Library", "Application Support", "Claude", "claude-code-fixed", "a", "claude.app", "Contents", "MacOS",
               "claude")
DESKTOP_ARGS = ("--output-format stream-json --verbose --input-format stream-json --effort=high "
                "--model=claude-opus-5-5 --permission-prompt-tool=stdio")
# Claude Desktop's helper processes' executable (below a test's folder: a test never starts the real one)
HELPER = Path("Applications", "Claude.app", "Contents", "Frameworks", "Claude Helper.app", "Contents", "MacOS",
              "Claude Helper")
MEMBER = "a5f247ce6e1693117"  # a crew member's agent id, as Claude Code gives it


def plant_first_word(path: Path):
    # an empty file where the program path's first word, read alone, would be (…/Library/Application)
    first = Path(str(path).split(" ", 1)[0])
    first.parent.mkdir(parents=True, exist_ok=True)
    first.write_text("")


def started(test, argv, executable_=None) -> int:
    # a process whose argument list, argv[0] included, is `argv`, started from `executable_` (default argv[0], which
    # sh replaces itself with: tests/_sandbox.py refuses a program named after an agent that this process starts from
    # outside the temporary folders through a link), once it runs that program; ended with the test
    if executable_ is None:
        argv = ["/bin/sh", "-c", 'exec "$0" "$@"', *argv]
    p = subprocess.Popen(argv, executable=executable_, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)

    def end():
        if p.poll() is None:
            p.kill()
        p.wait()
    test.addCleanup(end)
    if executable_ is None:  # Popen returns once sh runs, before sh replaces itself with the program
        shell, until = os.path.realpath("/bin/sh"), time.time() + 10
        while core.exe_path(p.pid) == shell and p.poll() is None and time.time() < until:
            time.sleep(0.01)
    return p.pid


def line_of(pid) -> str:
    return subprocess.run(["ps", "-o", "args=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()


class AgentProgramTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=_hermetic.home_base())  # a system temporary folder (tests/_sandbox.py)
        self.addCleanup(tmp.cleanup)
        self.root = Path(os.path.realpath(tmp.name))

    # the Code tab and a terminal claude in a home folder with a space: each program path is read whole, from the
    # kernel, and an empty file planted at the path's first word changes nothing
    def test_a_program_path_with_spaces_is_read_whole_from_the_kernel(self):
        for program in (self.root / DESKTOP, self.root / "Ana Maria" / ".local" / "share" / "claude" / "versions" /
                        "2.1.346"):
            with self.subTest(program=str(program)[len(str(self.root)):]):
                agent_program(program)
                plant_first_word(program)
                pid = started(self, [str(program), "-c", "sleep 30; :", *DESKTOP_ARGS.split()])
                self.assertTrue(core.is_agent_process(line_of(pid), pid))

    # a process that only calls itself claude (`exec -a claude`, argv[0]) is no agent: the kernel's executable path
    # says what it runs
    def test_a_process_named_claude_by_its_argv0_alone_is_no_agent(self):
        for argv0 in ("claude", str(self.root / DESKTOP)):
            with self.subTest(argv0=argv0[-30:]):
                pid = started(self, [argv0, "-c", "sleep 30; :"], "/bin/bash")
                self.assertFalse(core.is_agent_process(line_of(pid), pid))

    # a process started from a link named claude is no agent either: the link names the path it started from, and
    # its executable, the one the link points at, is a shell
    def test_a_process_started_from_a_link_named_claude_is_no_agent(self):
        for name in ("claude", "codex"):
            with self.subTest(name=name):
                link = self.root / "links" / name
                link.parent.mkdir(exist_ok=True)
                os.symlink("/bin/bash", link)
                pid = started(self, [str(link), "-c", "sleep 30; :"])
                self.assertFalse(core.is_agent_process(line_of(pid), pid))

    # Claude Desktop's helper processes are no agents, though the first word of their path ends in Claude (each in a
    # Claude.app of its own: macOS refuses changes inside a bundle once a program in it has run)
    def test_claude_desktops_helper_processes_are_no_agents(self):
        for program in (HELPER, Path(str(HELPER).replace("Claude Helper", "Claude Helper (Plugin)"))):
            with self.subTest(program=program.name):
                root = Path(tempfile.mkdtemp(dir=str(self.root)))
                pid = started(self, [str(agent_program(root / program)), "-c", "sleep 30; :",
                                     "--type=gpu-process"])
                self.assertFalse(core.is_agent_process(line_of(pid), pid))

    # an agent whose program file was deleted while it runs (an update) is one devkit cannot tell: the kernel keeps
    # no executable path for it, and the path it started from proves nothing alone; a caller that must not miss an
    # agent counts it (core.agent_process None), one that trusts an agent never does
    @unittest.skipUnless(shutil.which("cc"), "needs a C compiler for a program of its own")
    def test_an_agent_whose_program_file_was_deleted_is_unknown(self):
        source = self.root / "sleeper.c"
        source.write_text('#include <unistd.h>\nint main(void) { write(1, "r", 1); sleep(30); return 0; }\n')
        program = self.root / "App Support" / "claude.app" / "Contents" / "MacOS" / "claude"
        program.parent.mkdir(parents=True)
        subprocess.run(["cc", "-o", str(program), str(source)], check=True, capture_output=True)
        p = subprocess.Popen([str(program)], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)
        self.addCleanup(lambda: (p.kill(), p.wait(), p.stdout.close()))
        self.assertEqual(p.stdout.read(1), b"r")  # it runs its own code: macOS ends one whose file goes while it loads
        pid = p.pid
        program.unlink()
        line = line_of(pid)
        self.assertIsNone(core.agent_process(line, pid), (line, core.proc_args(pid), core.exe_path(pid)))
        self.assertFalse(core.is_agent_process(line, pid))

    # a process devkit cannot read from the kernel, whose program path may have spaces, is unknown: never an agent
    # for a call's identity, and one a nested session's check counts (core.agent_process None); a command line read
    # alone keeps its first word
    def test_a_program_devkit_cannot_read_from_the_kernel_is_unknown(self):
        gone = subprocess.Popen(["/bin/sleep", "0"])
        gone.wait()
        line = f"{self.root / DESKTOP} {DESKTOP_ARGS}"
        self.assertIsNone(core.agent_process(line, gone.pid))
        self.assertFalse(core.is_agent_process(line, gone.pid))
        self.assertFalse(core.agent_process("bash -c 'sleep 1'", gone.pid))
        self.assertTrue(core.is_agent_process("claude --resume"))
        self.assertFalse(core.is_agent_process(line))


class DesktopCodeTabTests(Crew):
    # A Claude Desktop Code-tab conversation: Claude Code runs from the app's own copy, whose path has a space
    def desktop(self, sid=S1) -> Session:
        program = agent_program(self.home / DESKTOP)
        self.hosts["desktop"] = Host(self, str(program), self.env)
        s = Session(self, self.hosts["desktop"], "claude", sid, self.api)
        s.start()
        return s

    def test_the_tech_lead_starts_and_changes_a_run(self):
        s = self.desktop()
        s.ok("progress", "start", "Invoice export", "--plan", "api=30m [backend]; ui=30m [frontend]")
        s.ok("progress", "add", "docs=10m")
        self.assertEqual([st["name"] for st in s.run_doc()["plan"]], ["api", "ui", "docs"])
        self.assertEqual(self.audit("caller.token-unpinned"), [])

    def test_a_crew_member_records_its_step_and_asks_for_a_decision(self):
        self.config(max_parallel=2, reserve=0)
        s = self.desktop()
        self.staff(s, "Invoice export", "api=30m [backend]; ui=30m [frontend]",
                   (MEMBER, "tank", "Tank", "api", "backend"))
        s.ok("progress", "note", "the CSV writer streams", member=MEMBER, member_type="devkit:tank")
        s.ok("crew", "ask", "--decision", "Which export format?", "--options", "A: CSV | B: XLSX", "--recommend", "A",
             member=MEMBER, member_type="devkit:tank")
        s.ok("progress", "step", "the API streams CSV", "--check", "✓ 12 tests pass", member=MEMBER,
             member_type="devkit:tank")
        self.assertEqual(s.step_state("api"), "done")
        self.assertEqual([d.get("question") for d in s.run_doc().get("decisions") or []], ["Which export format?"])
        self.assertEqual(self.audit("caller.token-unpinned"), [])

    # a crew member's shell in session `s` starts `claude -p`; with exec_ the shell replaces itself with it -> its pid
    def nested_claude(self, s, exec_=False) -> int:
        cmd = "exec -a claude /bin/sleep 20" if exec_ else "(exec -a claude /bin/sleep 20); :"
        rid = s.host.send(["/bin/bash", "-c", cmd], s.repo)
        host, end, found = self.hosts["desktop"].proc.pid, time.time() + 15, None
        while found is None and time.time() < end:
            procs = pg._ps()
            for pid, (_, args) in procs.items():
                at, seen = pid, 0
                while args == "claude 20" and at in procs and at != host and seen < 8:
                    at, seen = procs[at][0], seen + 1
                if args == "claude 20" and at == host:
                    found = pid
            time.sleep(0.05)
        self.assertIsNotNone(found, "the member's claude -p did not start")

        def end_it():
            try:
                os.kill(found, signal.SIGKILL)
            except OSError:
                pass
            s.host.wait(rid)
        self.addCleanup(end_it)
        return found

    # does the session of agent process `pid` read as nested, with the Mac's session records?
    def reads_nested(self, pid) -> bool:
        rec = {"agent": "claude", "session": "nested-1", "pid": pid, "pid_start": approvals.pid_start(pid),
               "surface": "cli"}
        sessions = self.state / "sessions"
        (sessions / "claude-nested-1.json").write_text(json.dumps(rec))
        with mock.patch.object(pg, "SESSIONS", sessions):
            return pg.nested(rec)

    # an empty file planted at the first word of the Code tab's program path changes nothing: the tech lead still
    # changes the run, and a `claude -p` a crew member's shell starts reads as nested (its prompts are no developer's)
    def test_a_file_planted_at_the_program_paths_first_word_changes_nothing(self):
        plant_first_word(self.home / DESKTOP)
        s = self.desktop()
        s.ok("progress", "start", "Invoice export", "--plan", "api=30m [backend]")
        self.assertTrue(self.reads_nested(self.nested_claude(s)))

    # a Code-tab session recorded before devkit read the tab's program path holds Claude.app's pid, a parent of the
    # tab's Claude Code that is no session's own process (here the test process stands in for it); at its next
    # prompt, or at the next shell call in it, it claims its own process again, so a `claude -p` that a member's
    # shell exec'd below it reads as nested
    def test_an_execd_nested_claude_below_an_old_style_record_is_nested(self):
        s = self.desktop()
        record = self.state / "sessions" / f"claude-{s.sid}.json"
        for heal in ("prompt", "shell call"):
            with self.subTest(heal=heal):
                doc = json.loads(record.read_text())
                doc.update(pid=os.getpid(), pid_start=approvals.pid_start(os.getpid()))  # as an older devkit left it
                record.write_text(json.dumps(doc))
                if heal == "prompt":
                    s.prompt("Go on with the export")
                else:
                    s.begin("exec claude -p 'review the diff'", member=MEMBER, member_type="devkit:tank")
                self.assertEqual(json.loads(record.read_text()).get("pid"), self.hosts["desktop"].proc.pid)
                self.assertTrue(self.reads_nested(self.nested_claude(s, exec_=True)))

    # a record names its process by pid and the kernel's start time: one whose start is another process's (an ended
    # session whose pid the Code tab's Claude Code took) makes no session below it nested, while the right one does,
    # whatever time zone the process that asks runs in (`ps` prints start times in the caller's TZ); a record that
    # keeps no kernel start time cannot tell another process from its own, so it counts
    def test_a_record_whose_process_started_at_another_time_is_no_parent(self):
        import time as clock
        s = self.desktop()
        child = self.nested_claude(s)
        record = self.state / "sessions" / f"claude-{s.sid}.json"
        doc = json.loads(record.read_text())
        for zone in ("Asia/Tokyo", "UTC"):
            with self.subTest(zone=zone), mock.patch.dict(os.environ, {"TZ": zone}):
                clock.tzset()
                self.assertTrue(self.reads_nested(child))
        clock.tzset()
        self.assertIsInstance(doc.get("pid_started"), float)
        record.write_text(json.dumps(dict(doc, pid_started=doc["pid_started"] - 3600)))
        self.assertFalse(self.reads_nested(child))
        legacy = {k: v for k, v in doc.items() if k != "pid_started"}
        record.write_text(json.dumps(dict(legacy, pid_start="Thu Jan  1 00:00:00 2026")))
        self.assertTrue(self.reads_nested(child))

    # a hook that runs outside the session's agent process, with a time zone of its own, still reads as not below
    # it: the start time it compares is the kernel's, never a time string `ps` prints in the caller's zone. It runs
    # below an agent of its own, so that rule, not the one for a hook with no agent above it, is what refuses it
    def test_a_hook_outside_the_sessions_agent_is_refused_whatever_its_time_zone(self):
        from test_acceptance_crew_sessions import HOOK_BOOT
        s = self.desktop()
        payload = s.payload("UserPromptSubmit", prompt="Go on", prompt_id="tz-forged")
        argv = _hermetic.below_agent("claude", [sys.executable, "-I", "-S", "-c", HOOK_BOOT, ROOT / "lib", "prompt",
                                                "claude", self.spawns], self.home / "agent-bin")
        r = subprocess.run(argv, input=json.dumps(payload), capture_output=True, text=True,
                           env=dict(self.env, TZ="Pacific/Kiritimati"), cwd=str(s.repo), timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        refused = self.audit("caller.hook-refused")
        self.assertEqual([a.get("ref", {}).get("session") for a in refused], [s.sid])
        self.assertTrue(refused[0].get("detail", "").startswith("it does not run below its session's agent process"),
                        refused[0].get("detail"))

    # a record another session id superseded (a compaction, or a process of the developer's that forged a session
    # start) takes its process back at the main session's next prompt or shell call: only the live conversation makes
    # those, so the record that took the process over gives it up; a crew member's call heals nothing
    def test_a_superseded_record_heals_at_the_main_sessions_next_prompt_or_shell_call(self):
        s = self.desktop()
        host = self.hosts["desktop"].proc.pid
        record = self.state / "sessions" / f"claude-{s.sid}.json"
        other = self.state / "sessions" / "claude-c0ffee00-1234-4abc-8def-00112233aa99.json"
        for event in ("member call", "prompt", "main call"):
            with self.subTest(event=event):
                doc = json.loads(record.read_text())
                doc["pid_superseded"] = doc.pop("pid", host)
                doc.update(superseded_by="c0ffee00-1234-4abc-8def-00112233aa99", superseded_at=time.time())
                record.write_text(json.dumps(doc))
                other.write_text(json.dumps({"agent": "claude", "session": "c0ffee00-1234-4abc-8def-00112233aa99",
                                             "pid": host, "pid_start": doc.get("pid_start"),
                                             "started": time.time(), "surface": "cli"}))
                if event == "member call":
                    s.sh("git status --short", member=MEMBER, member_type="devkit:tank")
                elif event == "prompt":
                    s.prompt("Go on with the export")
                else:
                    s.sh("git status --short")
                healed, taken = json.loads(record.read_text()), json.loads(other.read_text())
                if event == "member call":
                    self.assertEqual((healed.get("pid"), taken.get("pid")), (None, host))
                else:
                    self.assertEqual((healed.get("pid"), healed.get("superseded_by")), (host, None))
                    self.assertEqual((taken.get("pid"), taken.get("superseded_by")), (None, s.sid))


class MemberWaitTests(PreToolCase):
    # A crew member asks the tech lead to run a command only the tech lead may run, quoting it, and waits for the
    # answer in the same foreground call. While that call is open, the tech lead runs the command: it is the tech
    # lead's, never the member's whose open call holds the same words
    def test_the_tech_leads_command_is_its_own_while_a_member_waits_quoting_it(self):
        for agent in ("claude", "codex"):
            with self.subTest(agent=agent):
                if agent == "codex":
                    self.codex_policy("never")  # Codex stamps every call where it never asks
                s = self.lead_on(agent)
                s.ok("progress", "add", "ci-redirect=10m")
                ask = ('dev crew ask "Please run dev progress begin ci-redirect for the release" && '
                       'dev watch --wait --for me --timeout 0.05')
                c = s.begin(ask, member=TANK_ID, member_type="tank" if agent == "codex" else "devkit:tank")
                env = dict(s.exports, **({"CODEX_THREAD_ID": s.sid} if agent == "codex" else {}))
                waiting = s.host.send(["/bin/bash", "-c", c["ran"]], s.repo, env=env)
                s.ok("progress", "begin", "ci-redirect")
                r = s.host.wait(waiting)
                c.update(rc=r["rc"], out=r["out"], err=r["err"])
                s.finish(c)
                self.assertEqual(s.step_state("ci-redirect"), "running")
                self.assertEqual(self.audit("caller.refused"), [])
                self.assertIn("Please run dev progress begin ci-redirect for the release",
                              [m.get("text") for m in s.messages() if m.get("to") == "main"])


if __name__ == "__main__":
    unittest.main()
