# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
# `dev install` opens Claude Desktop's installer for devkit's extension when a person is at the Mac to click Install,
# whatever its stdin is (the wizard runs it with /dev/null), and says how to install it by hand otherwise. In a test
# sandbox only a stand-in `open` ever runs, never this Mac's, so no test shows the developer the real app. The
# wizard's summary names the outcome.
# Run: python3 -m unittest tests.test_desktop_open -v
import contextlib
import io
import os
import shlex
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import _hermetic  # noqa: E402

_hermetic.activate()
sys.path.insert(0, str(ROOT / "lib"))

from devkit import core, desktop, setup, tui, ui, wizard  # noqa: E402

MANUAL = "double-click it, or drag it onto Claude Desktop → Settings → Extensions"


class _Terminal(io.StringIO):
    def isatty(self):
        return True


class _Desktop(unittest.TestCase):
    """setup_desktop with an extension to install: a made-up Claude.app and bundle, nothing real behind them."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.app = self.root / "Claude.app"
        (self.app / "Contents").mkdir(parents=True)
        self.bundle = self.root / "devkit-1.0.0.mcpb"
        self.bundle.write_bytes(b"PK")
        for p in (mock.patch.dict(core.CFG, {"agents": {"claude": True, "codex": False}}),
                  mock.patch.object(setup, "CLAUDE_APP", self.app),
                  mock.patch.object(desktop, "status", return_value={"installed": False}),
                  mock.patch.object(desktop, "pack", return_value={"bundle": str(self.bundle)}),
                  mock.patch.dict(os.environ, {"DEVKIT_JOB": ""}),
                  mock.patch.object(setup, "_QUIET", [False]),
                  mock.patch.object(setup, "FAILED", [])):
            p.start()
            self.addCleanup(p.stop)

    def install(self, person=True, tty=False) -> str:
        """What the desktop part of `dev install` says. person: core.set_by_developer's verdict; tty: whether stdin
        is a terminal (the wizard's `dev install` has /dev/null)."""
        with mock.patch.object(core, "set_by_developer", lambda *a, **k: person), \
                mock.patch("sys.stdin", _Terminal() if tty else io.StringIO()), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            setup.setup_desktop()
        return ui.ANSI_RE.sub("", out.getvalue())

    def stand_ins(self, open_script=None, link=None) -> Path:
        """A folder of stand-ins, first on PATH and named in DEVKIT_TEST_PATH, with an `open` that runs
        `open_script` (LOG names the file its calls go to) or is a link to `link`. -> the log. The folder is below
        the run's home, which a sandbox always has below the temporary folders; TMPDIR may not be (dev test prove
        gives each run one in the dev root)."""
        folder = Path(tempfile.mkdtemp(prefix="stand-ins-", dir=os.environ["HOME"]))
        self.addCleanup(shutil.rmtree, folder, True)
        log = folder / "open.log"
        program = folder / "open"
        if link:
            program.symlink_to(link)
        else:
            program.write_text("#!/bin/sh\n" + open_script.replace("LOG", shlex.quote(str(log))))
            program.chmod(0o755)
        p = mock.patch.dict(os.environ, {
            "DEVKIT_TEST_PATH": os.pathsep.join(x for x in (str(folder), os.environ.get("DEVKIT_TEST_PATH")) if x),
            "PATH": f"{folder}{os.pathsep}{os.environ.get('PATH', '')}"})
        p.start()
        self.addCleanup(p.stop)
        # nothing runs unless the sandbox honors the folder: else no stand-in would be tried at all
        self.assertIn(os.path.realpath(folder), [os.path.realpath(x) for x in core.sandbox_path()])
        return log


def _opens(calls) -> list:
    """The calls of `sh` that ran an `open`, by any path."""
    return [c for c in calls if c and os.path.basename(str(c[0])) == "open"]


class StandInOpenTests(_Desktop):
    def test_a_stand_in_open_shows_the_installer_in_a_test_sandbox(self):
        log = self.stand_ins('printf "%s\\n" "$@" > LOG\n')
        said = self.install()
        self.assertEqual(log.read_text().splitlines(), ["-a", str(self.app), str(self.bundle)])
        self.assertIn(f"{tui.plain(ui.OK)} opened {core.tilde(self.bundle)} in Claude Desktop: click Install", said)

    def test_an_open_that_fails_says_why_and_how_to_install_by_hand(self):
        self.stand_ins('echo "Unable to find application named example" >&2\nexit 1\n')
        said = self.install()
        failed = [ln for ln in said.splitlines() if ln.strip().startswith(tui.plain(ui.FAIL))]
        self.assertEqual(len(failed), 1, said)
        self.assertIn("Unable to find application named example", failed[0])
        self.assertIn(MANUAL, failed[0])
        self.assertNotIn("opened", said)
        self.assertEqual(len(setup.FAILED), 1)  # a problem of the install: the wizard and dev doctor see it


class SandboxGateTests(_Desktop):
    def test_this_macs_open_never_runs_in_a_test_sandbox(self):
        self.assertTrue(core.sandbox_path(), "the run is not a test sandbox")
        for label in ("no stand-in for open", "a stand-in that links to the system's open",
                      "a test whose sandbox devkit does not honor"):
            with self.subTest(label), mock.patch.object(setup, "sh", lambda argv, **k: ran.append(argv) or (0, "", "")):
                ran = []
                if label == "a stand-in that links to the system's open":
                    self.stand_ins(link="/usr/bin/open")
                with mock.patch.object(core, "sandbox_path", return_value=[]) if label.startswith("a test whose") \
                        else contextlib.nullcontext():  # DEVKIT_TEST_PATH stays set, as in every test
                    said = self.install()
                self.assertEqual(_opens(ran), [])
                self.assertIn(f"open {core.tilde(self.bundle)} to install it in Claude Desktop: {MANUAL}", said)


class PersonPresentTests(_Desktop):
    """When devkit runs for real (no DEVKIT_TEST_PATH, no sandbox), the rule is whether a person is at the Mac to
    click Install, never stdin. `sh` records the calls: nothing runs."""

    def setUp(self):
        super().setUp()
        self.ran = []
        for p in (mock.patch.object(core, "sandbox_path", return_value=[]),
                  mock.patch.dict(os.environ, {"DEVKIT_TEST_PATH": ""}),
                  mock.patch.object(setup, "sh", lambda argv, **k: self.ran.append([str(a) for a in argv])
                                    or (0, "", ""))):
            p.start()
            self.addCleanup(p.stop)

    def test_a_person_gets_the_installer_though_stdin_is_not_a_terminal(self):
        said = self.install(person=True, tty=False)
        self.assertEqual(_opens(self.ran), [["/usr/bin/open", "-a", str(self.app), str(self.bundle)]])
        self.assertIn("click Install", said)

    def test_nobody_to_click_install_gets_the_manual_step(self):
        for label, person, job in (("an agent's run with a terminal on stdin", False, ""),
                                   ("a scheduled job", True, "sync")):
            with self.subTest(label), mock.patch.dict(os.environ, {"DEVKIT_JOB": job}):
                self.ran.clear()
                said = self.install(person=person, tty=True)
                self.assertEqual(_opens(self.ran), [])
                self.assertIn(f"open {core.tilde(self.bundle)} to install it in Claude Desktop: {MANUAL}", said)


class WizardSummaryTests(_Desktop):
    """The wizard shows what the desktop part of its `dev install` did, as that part printed it."""

    def configure(self, person) -> tuple:
        w = wizard._Wizard(tui.Terminal(fin=io.StringIO(), fout=io.StringIO(), reader=tui.KeyReader.from_bytes(b"")),
                           skip_packages=True)
        w.a = {}

        def child(argv, on_line=None, *args, **kwargs):
            for line in self.install(person=person).splitlines():
                on_line(line)
            return 0
        cl = mock.Mock()
        with mock.patch.object(wizard, "_exec", side_effect=child):
            self.assertIsNone(w._configure(cl, 0))
        run = wizard.SetupRun({"steps": [dict(id="configure", title="Set up devkit", required=True, state="done",
                                              detail=cl.finish.call_args[0][2], **w.extra.get("configure", {}))]})
        lines, _ = wizard.summary_lines(run, 140, log="setup.log", installer="")
        shown = [tui.plain(ln) for ln in cl.finish.call_args[0][3]] if len(cl.finish.call_args[0]) > 3 else []
        return [tui.plain(ln) for ln in lines], shown

    def test_the_summary_names_the_extensions_outcome(self):
        for label, person, mark, said in (("opened", True, ui.OK, "click Install"), ("by hand", False, ui.WARN, MANUAL)):
            with self.subTest(label):
                if person:
                    self.stand_ins('exit 0\n')
                summary, checklist = self.configure(person)
                at = [n for n, ln in enumerate(summary) if "Claude Desktop extension" in ln]
                self.assertEqual(len(at), 1, "\n".join(summary))
                self.assertTrue(summary[at[0]].strip().startswith(tui.plain(mark)), summary[at[0]])
                row = " ".join(ln.strip() for ln in summary[at[0]:at[0] + 4])  # a long row wraps under its name
                self.assertIn(said, row)
                self.assertTrue(any(said in ln for ln in checklist), checklist)


if __name__ == "__main__":
    unittest.main()
