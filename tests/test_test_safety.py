# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# The suite's safety net keeps this Mac's real codex, claude, brew and gh out of every test (tests/_sandbox.py):
# devkit keeps the stand-ins of DEVKIT_TEST_PATH ahead of Homebrew's folders only in a test sandbox (a temporary HOME
# and temporary folders), the test process and devkit's children start the stand-ins, the audit hook refuses and
# records a start of one of the four from anywhere else, and an older devkit copy runs through a launcher that does
# the same for code that predates the switch.
#
# No test here starts a real program: a "real" codex is a script in a temporary folder that the test treats as outside
# the stand-ins, and the one check on Homebrew's own codex only resolves it.
#
# Tests carry comments, not docstrings (`dev test prove` leaves out tests with one).
# Run: python3 -m unittest tests.test_test_safety
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _hermetic  # noqa: E402
import _sandbox  # noqa: E402
from devkit import core  # noqa: E402

FAKE_REAL = '#!/bin/sh\necho ran > "$(dirname "$0")/ran"\n'  # what a start of the "real" program leaves behind

# A test module run on its own, in a process of its own: one test calls devkit code that starts a "real" codex, which
# the net refuses and devkit's core.sh turns into exit code 127, so the test itself sees nothing wrong; the other
# starts nothing of the four.
ONE_MODULE = '''
import os, sys, unittest
from unittest import mock
sys.path[:0] = [{tests!r}, {lib!r}]
import _hermetic
_hermetic.activate()
import _sandbox
from devkit import core


class Tiny(unittest.TestCase):
    def test_a_devkit_call_that_starts_the_real_codex(self):
        allowed = tuple(os.environ["DEVKIT_TEST_PATH"].split(os.pathsep))
        with mock.patch.object(_sandbox, "ALLOWED", allowed):
            rc = core.sh(["codex", "login"], env=dict(os.environ, PATH={folder!r} + ":/usr/bin:/bin"))[0]
        self.assertEqual(rc, 127)

    def test_a_quiet_one(self):
        self.assertEqual(core.sh(["true"])[0], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
'''


# The same, with the devkit call that trips the net at another place of the module: its import, a module or class
# fixture. `trip()` is that call; BODY is replaced by the module's tests and fixtures.
FIXTURE_MODULE = '''
import os, sys, unittest
from unittest import mock
sys.path[:0] = [TESTS, LIB]
import _hermetic
_hermetic.activate()
import _sandbox
from devkit import core


def trip():
    allowed = tuple(os.environ["DEVKIT_TEST_PATH"].split(os.pathsep))
    with mock.patch.object(_sandbox, "ALLOWED", allowed):
        core.sh(["codex", "login"], env=dict(os.environ, PATH=FOLDER + ":/usr/bin:/bin"))

BODY

if __name__ == "__main__":
    unittest.main(verbosity=2)
'''
QUIET = "class A(unittest.TestCase):\n    def test_quiet(self):\n        pass\n"


def ignores_case() -> bool:
    with tempfile.TemporaryDirectory() as d:
        Path(d, "probe").touch()
        return os.path.exists(os.path.join(d, "PROBE"))


class Folders(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(os.path.realpath(tmp.name))
        self.home = self.root / "home"
        self.home.mkdir()

    def real_codex(self) -> Path:
        return self.real("codex")

    def real(self, tool) -> Path:
        # a "real" tool: outside the stand-in folders, and it leaves a file when it runs
        folder = self.root / "opt-homebrew-bin"
        folder.mkdir(exist_ok=True)
        (folder / tool).write_text(FAKE_REAL)
        (folder / tool).chmod(0o755)
        return folder / tool

    def keep_violations(self):
        # the refusals a test provokes on purpose are its own, not the run's
        seen = list(_hermetic.state()["violations"])
        self.addCleanup(lambda: _hermetic.state()["violations"].__setitem__(slice(None), seen))


class SandboxPathTests(Folders):
    def test_the_stand_in_folders_come_first_with_a_temporary_home(self):
        stubs = _sandbox.stand_ins(self.root / "stubs")
        env = {"HOME": str(self.home), "DEVKIT_TEST_PATH": f"{stubs}{os.pathsep}{self.root / 'more'}"}
        self.assertEqual(core.sandbox_path(env), [str(stubs), str(self.root / "more")])

    def test_a_real_home_ignores_the_variable(self):
        stubs = _sandbox.stand_ins(self.root / "stubs")
        for home in ("/Users/ada", "/home/ada", "", "/tmp/../Users/ada"):
            with self.subTest(home=home):
                self.assertEqual(core.sandbox_path({"HOME": home, "DEVKIT_TEST_PATH": str(stubs)}), [])

    def test_a_folder_outside_the_temporary_folders_voids_the_whole_variable(self):
        stubs = _sandbox.stand_ins(self.root / "stubs")
        (self.root / "link").symlink_to("/usr/bin")  # a temporary name for a folder that is not temporary
        climb = str(self.root) + "/.." * len(self.root.parts) + "/usr/local/bin"  # a temporary start, then out
        for outside in ("/opt/homebrew/bin", str(self.root / "link"), climb, "rel"):
            with self.subTest(outside=outside):
                env = {"HOME": str(self.home), "DEVKIT_TEST_PATH": f"{stubs}{os.pathsep}{outside}"}
                self.assertEqual(core.sandbox_path(env), [])


class RunTests(unittest.TestCase):
    def test_the_test_process_finds_the_run_s_stand_ins_though_devkit_is_imported(self):
        folder = os.environ["DEVKIT_TEST_PATH"].split(os.pathsep)[0]
        for tool in _sandbox.TOOLS:
            with self.subTest(tool=tool):
                self.assertEqual(shutil.which(tool), os.path.join(folder, tool))


class ChildTests(Folders):
    def test_a_devkit_child_starts_the_stand_in_though_homebrew_is_first_on_its_path(self):
        # PATH as the old tests gave it: Homebrew first. The child starts codex only once it resolves to the stand-in,
        # so this test never starts the real one, with or without the net.
        stubs = _sandbox.stand_ins(self.root / "stubs")
        env = _sandbox.env({"HOME": str(self.home), "PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"},
                           stubs=[stubs])
        code = ("import json, shutil, sys; sys.path.insert(0, sys.argv[1]); from devkit import core; "
                "w = shutil.which('codex'); "
                "print(json.dumps([w, core.sh(['codex', 'login']) if w == sys.argv[2] else None]))")
        p = subprocess.run([sys.executable, "-I", "-S", "-c", code, str(TREE / "lib"), str(stubs / "codex")],
                           env=env, capture_output=True, text=True, timeout=60, cwd=str(self.home))
        found, ran = json.loads(p.stdout)
        self.assertEqual(found, str(stubs / "codex"), p.stderr)
        self.assertEqual(ran[0], 1)
        self.assertIn("stand-in of devkit's tests", ran[2])

    def test_a_tool_the_test_left_out_stays_absent_in_a_devkit_child(self):
        # a Mac without Homebrew: the test's own stand-ins lack brew, and devkit adds none of Homebrew's folders back
        stubs = _sandbox.stand_ins(self.root / "stubs")
        (stubs / "brew").unlink()
        env = _sandbox.env({"HOME": str(self.home), "PATH": "/usr/bin:/bin"}, stubs=[stubs], run=False)
        code = ("import json, os, shutil, sys; sys.path.insert(0, sys.argv[1]); from devkit import core; "
                "print(json.dumps([os.environ['PATH'], shutil.which('brew')]))")
        p = subprocess.run([sys.executable, "-I", "-S", "-c", code, str(TREE / "lib")], env=env, capture_output=True,
                           text=True, timeout=60, cwd=str(self.home))
        path, brew = json.loads(p.stdout)
        self.assertEqual(path, f"{stubs}:/usr/bin:/bin", p.stderr)
        self.assertIsNone(brew)


class TripwireTests(Folders):
    def setUp(self):
        super().setUp()
        self.stubs = _sandbox.stand_ins(self.root / "stubs")
        self.codex = self.real_codex()
        # only the stand-ins count as allowed here: the folder of the "real" codex is a temporary one too
        narrow = mock.patch.object(_sandbox, "ALLOWED", (str(self.stubs),))
        narrow.start()
        self.addCleanup(narrow.stop)
        self.keep_violations()

    def refused(self, start):
        before = len(_hermetic.state()["violations"])
        with self.assertRaises(PermissionError) as cm:
            start()
        self.assertFalse((self.codex.parent / "ran").exists(), "the real codex ran")
        self.assertEqual(len(_hermetic.state()["violations"]), before + 1)
        self.assertIn(str(self.codex), _hermetic.state()["violations"][-1])
        return str(cm.exception)

    def test_a_subprocess_start_by_name_or_by_path_is_refused_and_recorded(self):
        env = {"HOME": str(self.home), "PATH": f"{self.codex.parent}:/usr/bin:/bin"}
        message = self.refused(lambda: subprocess.run(["codex", "login"], env=env, capture_output=True))
        self.assertIn("tests/_sandbox.py", message)
        self.refused(lambda: subprocess.run([str(self.codex)], env=env, capture_output=True))
        self.refused(lambda: subprocess.run(["/usr/bin/env", "X=1", "codex"], env=env, capture_output=True))

    def test_a_shell_line_that_starts_it_is_refused(self):
        # shell=True and os.system on purpose, with constant lines: the tripwire must see what a shell line starts
        env = {"HOME": str(self.home), "PATH": f"{self.codex.parent}:/usr/bin:/bin"}
        self.refused(lambda: subprocess.run("true && codex login", shell=True, env=env, capture_output=True))
        self.refused(lambda: subprocess.run(["/bin/bash", "-euc", "cd /; codex"], env=env, capture_output=True))
        self.refused(lambda: os.system(f"'{self.codex}' login"))

    def test_posix_spawn_is_refused(self):
        env = {"HOME": str(self.home), "PATH": f"{self.codex.parent}:/usr/bin:/bin"}
        self.refused(lambda: os.posix_spawn(str(self.codex), [str(self.codex)], env))
        self.refused(lambda: os.posix_spawnp("codex", ["codex"], env))

    def test_os_exec_is_refused_before_it_replaces_the_process(self):
        r, w = os.pipe()
        pid = os.fork()
        if pid == 0:  # the child reports the refusal; were it not refused, the fake codex would run in its place
            os.close(r)
            try:
                os.execve(str(self.codex), [str(self.codex)], {"HOME": str(self.home)})
            except PermissionError as e:
                os.write(w, str(e).encode()[:500])
            finally:
                os._exit(0)
        os.close(w)
        with os.fdopen(r) as f:
            said = f.read()
        os.waitpid(pid, 0)
        self.assertIn(str(self.codex), said)
        self.assertFalse((self.codex.parent / "ran").exists(), "the real codex ran")

    def test_a_start_of_a_stand_in_or_of_another_program_is_allowed(self):
        env = {"HOME": str(self.home), "PATH": f"{self.stubs}:{self.codex.parent}:/usr/bin:/bin"}
        self.assertEqual(subprocess.run(["codex", "login"], env=env, capture_output=True).returncode, 1)
        self.assertEqual(subprocess.run(["true"], env=env).returncode, 0)

    @unittest.skipUnless(os.access("/opt/homebrew/bin/codex", os.X_OK), "needs Homebrew's codex on this Mac")
    def test_homebrew_s_own_codex_is_outside_what_a_test_may_start(self):
        # only resolved, never started
        why = _sandbox.refusal("subprocess.Popen", ("codex", ["codex", "login"], None, {"PATH": "/opt/homebrew/bin"}),
                               allowed=_sandbox.TEMP_ROOTS)
        self.assertIn(os.path.realpath("/opt/homebrew/bin/codex"), why)


class ShellLineTests(Folders):
    # the tripwire reads which program each command of a shell line runs; it only resolves, it starts nothing
    def setUp(self):
        super().setUp()
        self.stubs = _sandbox.stand_ins(self.root / "stubs")
        self.codex, self.gh = self.real("codex"), self.real("gh")

    def why(self, line):
        env = {"PATH": f"{self.codex.parent}:/usr/bin:/bin"}
        return _sandbox.refusal("subprocess.Popen", (None, ["/bin/sh", "-c", line], None, env),
                                allowed=(str(self.stubs),))

    def test_a_program_after_if_then_elif_or_else_is_seen(self):
        for line in ("if codex login; then :; fi", "if false; then codex login; fi",
                     "if false; then :; elif codex login; then :; fi", "if false; then :; else codex login; fi"):
            with self.subTest(line):
                self.assertIn(str(self.codex), self.why(line))

    def test_a_program_after_a_negation_is_seen(self):
        self.assertIn(str(self.gh), self.why("! gh auth status"))

    def test_a_program_after_while_until_or_do_is_seen(self):
        for line in ("while gh run list; do break; done", "until gh run list; do :; done",
                     "while false; do codex login; done"):
            with self.subTest(line):
                self.assertIn(str(self.gh if "gh" in line else self.codex), self.why(line))

    def test_a_program_in_a_command_substitution_of_an_assignment_is_seen(self):
        for line in ("x=$(gh api user)", "x=`gh api user`", "A=1 x=$(gh api user) true"):
            with self.subTest(line):
                self.assertIn(str(self.gh), self.why(line))

    @unittest.skipUnless(ignores_case(), "needs a file system that ignores case, as macOS's does")
    def test_a_program_named_in_another_case_is_seen(self):
        # macOS finds codex as Codex: the name is the same program
        self.assertIn(str(self.codex.parent), self.why("Codex login"))
        self.assertIn(str(self.gh.parent), self.why("GH auth status"))
        start = ("CODEX", ["CODEX"], None, {"PATH": str(self.codex.parent)})
        self.assertIn(str(self.codex.parent), _sandbox.refusal("subprocess.Popen", start, allowed=(str(self.stubs),)))

    def test_a_keyword_or_a_tool_s_name_as_an_argument_is_not_a_program(self):
        for line in ("echo if gh", "echo while codex", "grep -c gh /dev/null", "x=gh true", "ifgh=1 true"):
            with self.subTest(line):
                self.assertEqual("", self.why(line))


class DevkitChildTests(Folders):
    def setUp(self):
        super().setUp()
        self.keep_violations()

    # a devkit child whose environment the test built from scratch would put Homebrew's folders first again: one
    # without DEVKIT_TEST_PATH and with a temporary HOME is refused before it starts, by any way of starting devkit
    def test_a_devkit_child_whose_environment_leaves_out_the_net_is_refused(self):
        scratch = {"HOME": str(self.home), "PATH": "/usr/bin:/bin"}
        code = f"import sys; sys.path.insert(0, {str(TREE / 'lib')!r}); from devkit import core"
        starts = {"bin/dev": [str(TREE / "bin" / "dev"), "version"],
                  "-m devkit": [sys.executable, "-I", "-m", "devkit.cli", "version"],
                  "-c": [sys.executable, "-I", "-S", "-c", code]}
        for name, argv in starts.items():
            with self.subTest(name):
                with self.assertRaises(PermissionError) as cm:
                    subprocess.run(argv, env=scratch, capture_output=True, timeout=60, cwd=str(self.home))
                self.assertIn("_sandbox.env()", str(cm.exception))
        # the same child with the net's variables starts, and so does another program with the scratch environment
        p = subprocess.run(starts["-c"], env=_sandbox.env(scratch), capture_output=True, text=True, timeout=60,
                           cwd=str(self.home))
        self.assertEqual(0, p.returncode, p.stderr)
        self.assertEqual(0, subprocess.run(["/usr/bin/true"], env=scratch, cwd=str(self.home)).returncode)

    # the starts below use -I, so a child the net let through could not import devkit and would do nothing
    def refused(self, start):
        with self.assertRaises(PermissionError) as cm:
            start()
        self.assertIn("_sandbox.env()", str(cm.exception))

    def test_a_python_program_whose_code_imports_devkit_is_a_devkit_child(self):
        scratch = {"HOME": str(self.home), "PATH": "/usr/bin:/bin"}
        script = self.home / "driver.py"
        script.write_text("import sys\nfrom devkit import wizard\n")
        other = self.home / "other.py"
        other.write_text("import json\nprint('devkit')\n")
        py = sys.executable
        for argv in ([py, "-I", str(script)], [py, "-I", "-X", "utf8", "driver.py"],
                     [py, "-I", "-c", "import importlib; importlib.import_module('devkit.core')"],
                     [py, "-I", "-c", "__import__('devkit.cli')"]):
            with self.subTest(argv[-1]):
                self.refused(lambda: subprocess.run(argv, env=scratch, capture_output=True, timeout=60,
                                                    cwd=str(self.home)))
        p = subprocess.run([py, "-I", str(other)], env=scratch, capture_output=True, text=True, timeout=60,
                           cwd=str(self.home))
        self.assertEqual(0, p.returncode, p.stderr)

    def test_a_shell_line_that_runs_devkit_is_a_devkit_child(self):
        scratch = {"HOME": str(self.home), "PATH": f"{TREE / 'bin'}:/usr/bin:/bin"}  # dev: this tree's bin/dev
        py = sys.executable
        for line in (f"'{py}' -I -m devkit.cli version", "cd / && dev version", "x=1; nohup dev version"):
            with self.subTest(line):
                self.refused(lambda: subprocess.run(["/bin/sh", "-c", line], env=scratch, capture_output=True,
                                                    timeout=60, cwd=str(self.home)))
                # nosemgrep: subprocess-shell-true -- a constant line of this test, which the net must refuse unrun
                self.refused(lambda: subprocess.run(line, shell=True, env=scratch, capture_output=True,
                                                    timeout=60, cwd=str(self.home)))
        p = subprocess.run(["/bin/sh", "-c", "echo dev; echo -m devkit"], env=scratch, capture_output=True, text=True,
                           timeout=60, cwd=str(self.home))
        self.assertEqual(["dev", "-m devkit"], p.stdout.split("\n")[:2], p.stderr)
        # a `dev` of the test's own (a shell stand-in, as the completion tests use) is not devkit
        own = self.home / "own-bin"
        own.mkdir()
        (own / "dev").write_text("#!/bin/sh\necho stand-in dev\n")
        (own / "dev").chmod(0o755)
        p = subprocess.run(["/bin/sh", "-c", "COMP_WORDS=(dev task); dev"], env=dict(scratch, PATH=f"{own}:/usr/bin"),
                           capture_output=True, text=True, timeout=60, cwd=str(self.home))
        self.assertEqual("stand-in dev\n", p.stdout, p.stderr)

    def test_env_that_clears_the_environment_or_drops_the_net_starts_devkit_without_it(self):
        py = sys.executable
        for argv in (["env", "-i", f"HOME={self.home}", py, "-I", "-m", "devkit.cli", "version"],
                     ["/usr/bin/env", "-u", "DEVKIT_TEST_PATH", py, "-I", "-m", "devkit.cli", "version"],
                     ["nohup", "env", "-", "PATH=/usr/bin:/bin", py, "-I", "-m", "devkit.cli", "version"]):
            with self.subTest(argv[:3]):
                self.refused(lambda: subprocess.run(argv, capture_output=True, timeout=60, cwd=str(self.home)))
        self.refused(lambda: os.system(f"env -i HOME='{self.home}' '{py}' -I -m devkit.cli version >/dev/null 2>&1"))
        # env that keeps the net, or names it again in the environment it builds, is no such start
        for argv in (["env", "-u", "FOO", py, "-I", "-m", "devkit.cli", "version"],
                     ["env", "-i", f"HOME={self.home}", f"DEVKIT_TEST_PATH={os.environ['DEVKIT_TEST_PATH']}", py,
                      "-I", "-m", "devkit.cli", "version"]):
            with self.subTest(argv[:3]):
                p = subprocess.run(argv, capture_output=True, text=True, timeout=60, cwd=str(self.home))
                self.assertIn("No module named 'devkit'", p.stderr)  # it started; -I keeps devkit out of its reach


class OneModuleRunTests(Folders):
    # a test whose devkit call starts a real program fails itself, in a run of its module alone (no test_zz there),
    # though devkit turned the refusal into an exit code; the other test of the module passes
    def test_a_devkit_call_that_trips_the_net_fails_its_own_test(self):
        codex = self.real_codex()
        module = self.root / "one" / "test_one.py"
        module.parent.mkdir()
        module.write_text(ONE_MODULE.format(tests=str(TREE / "tests"), lib=str(TREE / "lib"),
                                            folder=str(codex.parent)))
        p = subprocess.run([sys.executable, "-I", str(module)], env=_sandbox.env({"HOME": str(self.home),
                                                                                    "PATH": "/usr/bin:/bin"}),
                           capture_output=True, text=True, timeout=120, cwd=str(module.parent))
        self.assertEqual(1, p.returncode, p.stderr)
        self.assertIn("FAILED (failures=1)", p.stderr)
        self.assertRegex(p.stderr, r"test_a_quiet_one \(.*\) \.\.\. ok")
        failure = p.stderr.split("\nFAIL: ", 1)[-1]
        self.assertTrue(failure.startswith("test_a_devkit_call_that_starts_the_real_codex"), p.stderr)
        self.assertIn(str(codex), failure)
        self.assertFalse((codex.parent / "ran").exists(), "the real codex ran")


class FixtureHitTests(Folders):
    # a devkit call that trips the net outside a test method (the module's import, setUpModule, setUpClass,
    # tearDownClass, tearDownModule) still fails a run of the module alone: the next test that ends reports it, and the
    # run itself fails for a hit no test was left to report
    def run_module(self, body):
        base = Path(tempfile.mkdtemp(dir=str(self.root)))  # one per run: a "real" codex and the module
        codex = base / "bin" / "codex"
        codex.parent.mkdir()
        codex.write_text(FAKE_REAL)
        codex.chmod(0o755)
        module = base / "one" / "test_one.py"
        module.parent.mkdir()
        source = FIXTURE_MODULE.replace("TESTS", repr(str(TREE / "tests"))).replace("LIB", repr(str(TREE / "lib")))
        module.write_text(source.replace("FOLDER", repr(str(codex.parent))).replace("BODY", body))
        p = subprocess.run([sys.executable, "-I", str(module)], env=_sandbox.env({"HOME": str(self.home),
                                                                                    "PATH": "/usr/bin:/bin"}),
                           capture_output=True, text=True, timeout=120, cwd=str(module.parent))
        self.assertFalse((codex.parent / "ran").exists(), "the real codex ran")
        return p, codex

    def test_a_hit_before_a_test_starts_fails_the_next_test_that_ends(self):
        bodies = {
            "the module's import": "trip()\n\n" + QUIET,
            "setUpModule": "def setUpModule():\n    trip()\n\n" + QUIET,
            "setUpClass": QUIET + "\n    @classmethod\n    def setUpClass(cls):\n        trip()\n",
            "tearDownClass of an earlier class": (
                "class A(unittest.TestCase):\n    def test_first(self):\n        pass\n\n"
                "    @classmethod\n    def tearDownClass(cls):\n        trip()\n\n\n"
                "class B(unittest.TestCase):\n    def test_quiet(self):\n        pass\n"),
        }
        for where, body in bodies.items():
            with self.subTest(where):
                p, codex = self.run_module(body)
                self.assertEqual(1, p.returncode, p.stderr)
                self.assertIn("FAILED (failures=1)", p.stderr)
                failure = p.stderr.split("\nFAIL: ", 1)[-1]
                self.assertTrue(failure.startswith("test_quiet"), p.stderr)
                self.assertIn("before it started", failure)
                self.assertIn(str(codex), failure)

    def test_a_hit_after_the_last_test_fails_the_run(self):
        bodies = {
            "tearDownClass of the last class": QUIET + "\n    @classmethod\n    def tearDownClass(cls):\n        trip()\n",
            "tearDownModule": QUIET + "\n\ndef tearDownModule():\n    trip()\n",
        }
        for where, body in bodies.items():
            with self.subTest(where):
                p, codex = self.run_module(body)
                self.assertEqual(1, p.returncode, p.stderr)
                self.assertRegex(p.stderr, r"test_quiet \(.*\) \.\.\. ok")
                self.assertIn("FAILED (errors=1)", p.stderr)
                error = p.stderr.split("\nERROR: ", 1)[-1]
                self.assertIn("after the last test", error.splitlines()[0])
                self.assertIn(str(codex), error)


class OwnStandInsTests(unittest.TestCase):
    # a process with no run's variable makes stand-ins of its own, and removes them when it exits
    def test_the_stand_ins_a_process_makes_for_itself_are_removed_at_exit(self):
        code = (f"import sys; sys.path.insert(0, {str(TREE / 'tests')!r}); import _sandbox; "
                "print(_sandbox.run_folders()[0])")
        env = {k: v for k, v in os.environ.items() if k != "DEVKIT_TEST_PATH"}
        p = subprocess.run([sys.executable, "-I", "-S", "-c", code], env=env, capture_output=True, text=True,
                           timeout=60)
        self.assertEqual(0, p.returncode, p.stderr)
        folder = p.stdout.strip()
        self.assertIn("devkit-stand-ins-", folder)
        self.assertFalse(os.path.exists(folder), f"{folder} is still there")


class OlderCopyTests(Folders):
    def test_an_older_copy_runs_through_the_launcher_with_the_stand_ins_first_and_its_escapes_logged(self):
        # an older devkit whose core.py puts its own folders first, as devkit did before DEVKIT_TEST_PATH
        codex = self.real_codex()
        copy = self.root / "copy"
        (copy / "lib" / "devkit").mkdir(parents=True)
        (copy / "bin").mkdir()
        shutil.copy(TREE / "bin" / "dev", copy / "bin" / "dev")
        (copy / "lib" / "devkit" / "__init__.py").write_text("")
        # its core.py also keeps a copy of the environment from then for the commands it runs, as GIT_ENV does
        (copy / "lib" / "devkit" / "core.py").write_text(
            f"import os\nos.environ['PATH'] = {str(codex.parent)!r} + ':' + os.environ.get('PATH', '')\n"
            "GIT_ENV = dict(os.environ, LC_ALL='C')\n")
        (copy / "lib" / "devkit" / "cli.py").write_text(
            "import shutil, subprocess, sys\nfrom . import core\n\n\ndef main():\n"
            "    print(shutil.which('codex'))\n"
            "    print(subprocess.run(['codex', 'app-server'], env=core.GIT_ENV, capture_output=True).returncode)\n"
            f"    for argv in ([{str(codex)!r}], [sys.executable, '-I', '-S', sys.argv[0]]):\n"
            "        try:\n            subprocess.run(argv, capture_output=True)\n"
            "        except PermissionError:\n            print('refused')\n    return 0\n")
        log = self.root / "trips.jsonl"
        stubs = _sandbox.stand_ins(self.root / "stubs")
        env = _sandbox.env({"HOME": str(self.home), "PATH": "/usr/bin:/bin"}, stubs=[stubs],
                           DEVKIT_TEST_TRIPWIRE=str(log))
        p = subprocess.run(_sandbox.boot(copy / "bin" / "dev", "x"), env=env, capture_output=True, text=True,
                           timeout=60, cwd=str(self.home))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.split(), [str(stubs / "codex"), "1", "refused", "refused"])  # 1: the stand-in
        self.assertFalse((codex.parent / "ran").exists(), "the real codex ran")
        trips = [json.loads(ln)["why"] for ln in log.read_text().splitlines()]
        self.assertEqual(len(trips), 2, trips)
        self.assertIn(str(codex), trips[0])
        self.assertIn("devkit", trips[1])



class BackgroundPipelineTests(unittest.TestCase):
    # The detached-sync guard reads a shell line only (_hermetic.detached_sync on an audit event's arguments): it
    # starts nothing. The `dev` is this checkout's bin/dev, which imports devkit.
    dev = str(TREE / "bin" / "dev")

    def sync(self, shell, line):
        return _hermetic.detached_sync("subprocess.Popen", (shell, [shell, "-c", line], None, None))

    def test_every_command_of_a_pipeline_sent_to_the_background_is_detached(self):
        for line in (f"{self.dev} sync 2>&1 | tee log &", f"{self.dev} sync | cat &",
                     f"{self.dev} sync | cat & echo queued"):
            with self.subTest(line=line):
                self.assertRegex(self.sync("/bin/sh", line), r"^dev sync\b")
        # the same pipelines in the foreground, and an & that only redirects or chains, start no detached sync
        for line in (f"{self.dev} sync 2>&1 | tee log", f"{self.dev} sync >&2 | cat; echo done &",
                     f"{self.dev} sync && echo done &&  true"):
            with self.subTest(line=line):
                self.assertEqual("", self.sync("/bin/sh", line))

    def test_an_ampersand_joined_to_the_next_separator_still_sends_the_command_to_the_background(self):
        # the shell splitter joins & with a new line, a ) or a ; into one token: each is still a background
        for line in (f"{self.dev} sync &\necho queued", f"({self.dev} sync &)", f"{self.dev} sync &; echo queued",
                     f"({self.dev} sync)&"):
            with self.subTest(line=line):
                self.assertRegex(self.sync("/bin/sh", line), r"^dev sync\b")
        self.assertEqual("", self.sync("/bin/sh", f"{self.dev} sync &&\necho done"))

    def test_an_ampersand_before_a_redirect_sends_the_command_to_the_background(self):
        self.assertRegex(self.sync("/bin/bash", f"{self.dev} sync &2>/dev/null"), r"^dev sync\b")

    def test_ampersand_greater_is_a_background_under_sh_and_a_redirect_under_bash_and_zsh(self):
        self.assertRegex(self.sync("/bin/sh", f"{self.dev} sync &>/dev/null"), r"^dev sync\b")
        self.assertRegex(self.sync("/bin/dash", f"{self.dev} sync &>/dev/null"), r"^dev sync\b")
        self.assertRegex(_hermetic.detached_sync("os.system", (f"{self.dev} sync &>/dev/null",)), r"^dev sync\b")
        for shell in ("/bin/bash", "/bin/zsh"):
            with self.subTest(shell=shell):
                self.assertEqual("", self.sync(shell, f"{self.dev} sync &>/dev/null"))



def _helper_modules() -> list:
    """The test modules other code imports by name (`from test_work import TwoMacs`): a probe imports them by path."""
    import re
    names = set()
    for f in sorted((TREE / "tests").glob("*.py")):
        names |= set(re.findall(r"(?m)^\s*(?:from (test_\w+) import|import (test_\w+))",
                                f.read_text(encoding="utf-8")))  # inside a test too
    return sorted({a or b for a, b in names})


class HelperImportIsolationTests(unittest.TestCase):
    # tests/__init__.py isolates the run only when the suite runs as a package. A probe, or a module that imports a
    # helper by path (sys.path.insert(0, "tests"); from test_work import TwoMacs), ran against the real home: a probe
    # wrote the real handoff's audit policy, and a handoff push scenario wrote "the handoff push failed" into the
    # session records of live sessions. Every helper module isolates the run when it is imported.
    def test_a_probe_that_imports_a_helper_by_path_gets_the_temporary_home(self):
        # the probe's own home stands for the developer's (the run refuses a start with the real one)
        real = tempfile.mkdtemp(prefix="probe-home-", dir=_hermetic.home_base())
        self.addCleanup(shutil.rmtree, real, True)
        env = {k: v for k, v in os.environ.items() if k != _hermetic.MARK}  # a probe outside the run
        env["HOME"] = real
        code = ("import json, sys; sys.path.insert(0, sys.argv[1]); import test_work; from pathlib import Path; "
                "from devkit import core; print(json.dumps([str(Path.home()), str(core.STATE), str(core.HANDOFF)]))")
        p = subprocess.run([sys.executable, "-c", code, str(TREE / "tests")], env=env, capture_output=True, text=True,
                           timeout=120, cwd=str(TREE))
        self.assertEqual(0, p.returncode, p.stderr[-2000:])
        home, state, handoff = json.loads(p.stdout.strip().splitlines()[-1])
        self.assertNotEqual(os.path.realpath(home), os.path.realpath(real))
        self.assertIn("devkit-hermetic-", home)
        for path in (state, handoff):
            self.assertTrue(path.startswith(home), (path, home))

    def test_every_helper_module_isolates_the_run_before_it_imports_devkit(self):
        import re
        late = []
        for name in _helper_modules():
            text = (TREE / "tests" / f"{name}.py").read_text(encoding="utf-8")
            if not re.search(r"(?m)^\s*(?:from devkit\b|import devkit\b|import subprocess\b)", text):
                continue  # data only (test_language_samples): it reaches no home
            first_devkit = re.search(r"(?m)^(?:from devkit\b|import devkit\b)", text)
            # its own activation, or an import of a helper module that activates (checked here too)
            isolates = re.search(r"(?m)^_hermetic\.activate\(\)|^import _hermetic\b|^from test_\w+ import|"
                                 r"^import test_\w+", text)
            if not isolates or (first_devkit and first_devkit.start() < isolates.start()):
                late.append(name)
        self.assertEqual([], late)


if __name__ == "__main__":
    unittest.main()
