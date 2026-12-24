# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""dev docs check never reports success when it cannot read a checker's output (lesson: hidden failures)."""
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)

from devkit import core, docs, plans, work  # noqa: E402


class ValeOutputTests(unittest.TestCase):
    def run_check(self, stdout, stderr):
        d = tempfile.mkdtemp()
        Path(d, "README.md").write_text("# Title\n\nText.\n")
        Path(d, ".vale.ini").write_text("StylesPath = s\n")
        saved = (core.have, docs.subprocess.run)
        core.have = lambda tool: tool == "vale"

        def fake_run(args, **kw):
            return subprocess.CompletedProcess(args, 1, stdout=stdout, stderr=stderr)
        docs.subprocess.run = fake_run
        try:
            with redirect_stdout(io.StringIO()) as out:
                rc = docs.check(Path(d), prose=True)
        finally:
            core.have, docs.subprocess.run = saved
        return rc, out.getvalue()

    def test_unreadable_output_fails(self):
        rc, out = self.run_check("not json at all", "")
        self.assertNotEqual(rc, 0)
        self.assertIn("error", out)

    def test_skipped_files_fail(self):
        rc, out = self.run_check("{}", "E201 Invalid front matter in plugin/commands/x.md")
        self.assertNotEqual(rc, 0)

    # Vale writes a file it cannot read as a JSON object on stderr. The check printed one line of it, `"Code": "E201",`,
    # without the file or the reason, so people looked for a missing .vale.ini instead of the front matter.
    def test_a_file_vale_stops_on_is_named_with_its_line_and_reason(self):
        stop = json.dumps({"Line": 1, "Path": "plans/acme/x.md", "Code": "E201", "Span": 1,
                           "Text": "yaml: line 2: mapping values are not allowed in this context"}, indent=2)
        rc, out = self.run_check("{}", stop)
        self.assertNotEqual(rc, 0)
        self.assertIn("plans/acme/x.md:1: vale E201: yaml: line 2: mapping values are not allowed in this context", out)
        self.assertNotIn('"Code"', out)

    def test_clean_output_passes(self):
        rc, _ = self.run_check("{}", "")
        self.assertEqual(rc, 0)

    def test_error_alerts_fail(self):
        alert = '{"README.md": [{"Line": 3, "Span": [1, 4], "Severity": "error", "Check": "Google.Latin", ' \
                '"Message": "Use for example"}]}'
        rc, out = self.run_check(alert, "")
        self.assertNotEqual(rc, 0)
        self.assertIn("Google.Latin", out)

    # 192 findings with 22 errors listed 40 warnings and none of the errors: the list was sorted by file and cut at 40
    def test_every_error_is_listed_before_the_warnings_and_left_out_warnings_are_counted(self):
        def alert(line, severity, check):
            return {"Line": line, "Span": [1, 4], "Severity": severity, "Check": check, "Message": "m"}
        data = {"A.md": [alert(n, "warning", "Google.Will") for n in range(1, 61)],
                "B.md": [alert(n, "error", f"Google.Err{n}") for n in range(1, 23)],
                "C.md": [alert(1, "warning", "Google.Late")]}
        rc, out = self.run_check(json.dumps(data), "")
        self.assertNotEqual(rc, 0)
        self.assertIn("83 finding(s), 22 error(s)", out)
        listed = [ln.strip() for ln in out.splitlines() if re.match(r"\s{4}\S+\.md:\d+:\d+: ", ln)]
        errors = [ln for ln in listed if ": error " in ln]
        self.assertEqual(len(errors), 22)
        first_warning = next(k for k, ln in enumerate(listed) if ": warning " in ln)
        self.assertTrue(all(listed.index(e) < first_warning for e in errors), listed[:25])
        self.assertEqual(sum(1 for ln in listed if ": warning " in ln), 40)
        self.assertRegex(out, r"21 more warning\(s\) in 2 file\(s\) not listed: vale --config \S+ "
                              r"--minAlertLevel warning A\.md C\.md")


class FileSetTests(unittest.TestCase):
    # Vale checked the Markdown of a gitignored folder (a nested _inputs folder of text made from spreadsheets) and of
    # paths in .git/info/exclude, and failed the check on them: the file list came from walking the folder, not from
    # git. Every checker gets one list: the tracked files and the untracked ones git does not ignore.
    def checkout(self, d) -> Path:
        root = Path(d).resolve()

        def git(*args):
            subprocess.run(["git", "-C", str(root), "-c", "user.name=Ana", "-c", "user.email=ana@example.com", *args],
                           check=True, capture_output=True, text=True)
        git("init", "-q")
        files = {".gitignore": "_inputs/\n*.draft.md\n", "README.md": "# Title\n", "docs/old.md": "# Old\n",
                 "client/_inputs/kept.md": "# Kept\n", "docs/guide.md": "# Guide\n",
                 "client/_inputs/sheet.md": "# Sheet\n", "notes.draft.md": "# Draft\n", "private/x.md": "# X\n",
                 ".vale.ini": "StylesPath = s\n"}
        for name, text in files.items():
            Path(root, name).parent.mkdir(parents=True, exist_ok=True)
            Path(root, name).write_text(text)
        Path(root, ".git", "info", "exclude").write_text("private/\n")
        git("add", ".gitignore", "README.md", "docs/old.md")
        git("add", "-f", "client/_inputs/kept.md")  # tracked, though its folder is ignored: git shows it
        git("commit", "-q", "-m", "docs")
        Path(root, "docs", "old.md").unlink()  # tracked, deleted here: nothing to check
        return root

    def files_each_checker_gets(self, root, paths=None, code=0):
        seen = {}
        saved = (core.have, docs.subprocess.run)
        core.have = lambda tool: tool in ("markdownlint-cli2", "lychee", "vale")
        real_run = subprocess.run

        def record(args, cwd=None, **kw):
            if args[0] == "git":  # devkit's own reads of the checkout run for real
                return real_run(args, cwd=cwd, **kw)
            seen[args[0]] = [a for a in args if a.endswith(".md")]
            return subprocess.CompletedProcess(args, 0, "{}", "")
        docs.subprocess.run = record
        try:
            with redirect_stdout(io.StringIO()) as out:
                rc = docs.check(root, paths=paths)
        finally:
            core.have, docs.subprocess.run = saved
        self.assertEqual(rc, code, out.getvalue())
        self.output = out.getvalue()
        return seen

    # The Markdown checkers read the files of test fixture folders while the diagram check left them out, and the
    # diagram check did not run at all on named folders. One rule for every checker, named in the output: a test
    # fixture is what a test loads, not a page or picture a reader sees.
    def test_every_checker_leaves_out_the_same_test_fixtures_and_says_so(self):
        plain = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><rect width="10" height="10"/></svg>'
        with tempfile.TemporaryDirectory() as d:
            root = self.checkout(d)
            for name, text in {"tests/fixtures/broken.md": "no title\n", "pkg/testdata/case.md": "# Case\n",
                               "src/__fixtures__/x.md": "# X\n", "docs/images/a.svg": plain,
                               "tests/fixtures/b.svg": plain}.items():
                Path(root, name).parent.mkdir(parents=True, exist_ok=True)
                Path(root, name).write_text(text)
            whole = self.files_each_checker_gets(root, code=1)
            whole_output = self.output
            named = self.files_each_checker_gets(root, paths=[str(root / "docs"), str(root / "tests")], code=1)
            named_output = self.output
        markdown = ["README.md", "client/_inputs/kept.md", "docs/guide.md"]
        self.assertEqual(whole, {"markdownlint-cli2": markdown, "lychee": markdown, "vale": markdown})
        self.assertEqual(named, {c: ["docs/guide.md"] for c in ("markdownlint-cli2", "lychee", "vale")})
        for out in (whole_output, named_output):
            self.assertIn("Diagrams · 1 SVG(s)", out)
            self.assertIn("docs/images/a.svg: ", out)
            self.assertNotIn("b.svg", out)
            self.assertIn("test fixtures (fixtures, __fixtures__, testdata)", out)

    def test_every_checker_gets_the_tracked_files_and_the_untracked_ones_git_does_not_ignore(self):
        with tempfile.TemporaryDirectory() as d:
            root = self.checkout(d)
            seen = self.files_each_checker_gets(root)
        expected = ["README.md", "client/_inputs/kept.md", "docs/guide.md"]
        self.assertEqual(seen, {"markdownlint-cli2": expected, "lychee": expected, "vale": expected})

    def test_a_named_folder_leaves_out_what_git_ignores_in_it(self):
        with tempfile.TemporaryDirectory() as d:
            root = self.checkout(d)
            seen = self.files_each_checker_gets(root, paths=[str(root / "client")])
        expected = ["client/_inputs/kept.md"]
        self.assertEqual(seen, {"markdownlint-cli2": expected, "lychee": expected, "vale": expected})


class LinterLaunchTests(unittest.TestCase):
    # dev docs crashed with OSError in docs._run: a file list past the system's argument limit (E2BIG), and a linter
    # on PATH that cannot start (a missing interpreter: ENOENT), raised out of the check as a traceback. Stand-in
    # linters in the test's folder record the files each call gets; the system runs them, so its limits apply.
    STAND_IN = ('#!/bin/sh\nfor a in "$@"; do case "$a" in *.md) echo "$a" >> "$LINT_LOG/${0##*/}";; esac; done\n'
                '[ "${0##*/}" = vale ] && echo "{}"\nexit 0\n')

    def run_check(self, root: Path, broken=()):
        import os
        from unittest import mock
        stand_ins, logs = root.parent / "bin", root.parent / "logs"
        stand_ins.mkdir()
        logs.mkdir()
        for tool in ("markdownlint-cli2", "lychee", "vale"):
            (stand_ins / tool).write_text("#!/nonexistent/interpreter\n" if tool in broken else self.STAND_IN)
            (stand_ins / tool).chmod(0o755)
        Path(root, ".vale.ini").write_text("StylesPath = s\n")
        # only the system's folders after the stand-ins: a start that fails moves on to the next folder on PATH, and
        # this Mac's real linters must not be there
        env = {"PATH": os.pathsep.join([str(stand_ins), "/usr/bin", "/bin"]), "LINT_LOG": str(logs)}
        with mock.patch.dict(os.environ, env), redirect_stdout(io.StringIO()) as out:
            try:
                rc = docs.check(root)
            except OSError as e:
                self.fail(f"dev docs check crashed: {e!r}")
        return rc, out.getvalue(), {f.name: sorted(f.read_text().splitlines()) for f in logs.iterdir()}

    def test_a_file_list_past_the_argument_limit_is_checked_in_parts(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d, "repo")
            root.mkdir()
            names = sorted(f"{'a' * 200}{i}.md" for i in range(6000))  # about 1.2 MB of names; macOS allows 1 MB
            for name in names:
                (root / name).write_text("# Title\n")
            rc, out, seen = self.run_check(root)
        self.assertEqual(rc, 0, out[-2000:])
        self.assertEqual(seen, {"markdownlint-cli2": names, "lychee": names, "vale": names})

    def test_a_linter_that_cannot_start_fails_the_check_by_name_and_the_others_still_run(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d, "repo")
            root.mkdir()
            (root / "README.md").write_text("# Title\n")
            rc, out, seen = self.run_check(root, broken=("markdownlint-cli2", "vale"))
        self.assertEqual(rc, 1, out)
        self.assertRegex(out, r"markdownlint-cli2 could not run: .*No such file or directory")
        self.assertRegex(out, r"vale could not run: .*No such file or directory")
        self.assertEqual(seen, {"lychee": ["README.md"]})


A = {"user": "ana", "host": "mbp1", "agent": "claude", "session": "s1"}
# Google's rule that a project slug such as firefly-weave trips, so the check runs offline with no style download
LY_HYPHENS = ("extends: existence\nmessage: \"'%s' doesn't need a hyphen.\"\nlevel: error\nnonword: true\n"
              "tokens:\n  - '\\b[^\\s-]+ly-\\w+'\n")


@unittest.skipUnless(shutil.which("markdownlint-cli2") and shutil.which("vale"),
                     "needs markdownlint-cli2 and vale on PATH: npm i -g markdownlint-cli2; brew install vale")
class PlansFolderTests(unittest.TestCase):
    # `dev docs check` on a handoff plans folder failed the files devkit itself wrote: markdownlint counted the
    # front-matter title of a design note adopted by `dev plan revise` as a second top-level heading (MD025), Vale
    # stopped on a title with a colon (E201: the front matter was not YAML) and checked the front matter's record
    # fields as prose (the project slug in `scope:`).
    def test_a_plan_and_an_adopted_design_note_devkit_wrote_pass(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve()
            styles = root / "styles"
            (styles / "write-good").mkdir(parents=True)
            (styles / "Google").mkdir()
            (styles / "Google" / "LyHyphens.yml").write_text(LY_HYPHENS)
            handoff = root / ".handoff"
            handoff.mkdir()
            saved = (core.HANDOFF, work.HANDOFF, work.ITEMS, plans.PLANS, plans.HANDOFF, docs.VALE_STYLES, docs.VALE_INI)
            core.HANDOFF = work.HANDOFF = plans.HANDOFF = handoff
            work.ITEMS, plans.PLANS = handoff / "items", handoff / "plans"
            docs.VALE_STYLES, docs.VALE_INI = styles, root / "vale.ini"
            try:
                plans.new("acme/firefly-weave", "Bug sweep 26.11.28: the bugs the sessions hit", a=A)
                note = plans.PLANS / "acme" / "firefly-weave" / "design" / "grid" / "README.md"
                note.parent.mkdir(parents=True)
                note.write_text("# Grid mockups\n\nStatic mockups of the grid, for the product owner.\n")
                plans.revise(note, "adopted the design note", a=A)
                with redirect_stdout(io.StringIO()) as out:
                    rc = docs.check(plans.PLANS / "acme" / "firefly-weave")
            finally:
                (core.HANDOFF, work.HANDOFF, work.ITEMS, plans.PLANS, plans.HANDOFF, docs.VALE_STYLES,
                 docs.VALE_INI) = saved
        self.assertIn("Markdown structure · 2 file(s)", out.getvalue())
        self.assertEqual(rc, 0, out.getvalue())


class ValeConfigTests(unittest.TestCase):
    # A plan's record fields (its id, scope, status, who and when) are data, not prose: devkit's Vale configuration
    # leaves each of them out, and keeps the title, which a reader sees, checked.
    def test_every_plan_record_field_but_the_title_is_left_out_of_the_prose_check(self):
        text = (core.DEVKIT_HOME / "config" / "docs" / "vale.ini").read_text()
        core_options = text.split("\n[", 1)[0]  # Vale reads IgnoredScopes only above the first [section]
        line = next(ln for ln in core_options.splitlines() if ln.startswith("IgnoredScopes"))
        scopes = [s.strip() for s in line.split("=", 1)[1].split(",")]
        self.assertTrue({"code", "tt"} <= set(scopes), scopes)  # Vale's own defaults, which the setting replaces

        def ignored(field):
            return any(f"text.frontmatter.{field}".startswith(s) for s in scopes)
        self.assertEqual([f for f in plans.FIELDS if f != "title" and not ignored(f)], [])
        self.assertFalse(ignored("title"))


class ValeConfigPerCopyTests(unittest.TestCase):
    # dev docs check run from a branch checkout rewrote the Vale config under ~/.local/share/devkit/vale with that
    # branch's rules, and every session's docs check, which runs the pinned copy, read them until its next run. Each
    # copy below is a real devkit library in its own folder, run as a child process with HOME in the test's folder.
    SETUP = ("import sys; sys.path.insert(0, sys.argv[1]); from devkit import docs; "
             "ok = docs.ensure_vale(); print(docs.VALE_INI if ok else 'no vale')")

    def copy_of_devkit(self, home: Path, rule: str) -> Path:
        shutil.copytree(core.DEVKIT_HOME / "lib", home / "lib",
                        ignore=shutil.ignore_patterns("__pycache__", "visual", "web", "art"))
        (home / "config" / "docs").mkdir(parents=True)
        template = (core.DEVKIT_HOME / "config" / "docs" / "vale.ini").read_text()
        (home / "config" / "docs" / "vale.ini").write_text(template + rule + "\n")
        return home

    def test_a_checkouts_docs_check_writes_its_own_vale_config_and_leaves_the_installed_copys(self):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import _sandbox
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve()
            user = root / "home"
            styles = user / ".local" / "share" / "devkit" / "vale" / "styles"
            for package in ("Google", "write-good"):  # already synced: no download
                (styles / package).mkdir(parents=True)
            stand_ins = root / "bin"
            stand_ins.mkdir()
            (stand_ins / "vale").write_text("#!/bin/sh\nexit 0\n")
            (stand_ins / "vale").chmod(0o755)
            installed = self.copy_of_devkit(root / "releases" / "26.11.27-b72ab90", "Google.Quotes = NO")
            checkout = self.copy_of_devkit(root / "worktrees" / "fix-docs", "Google.Quotes = YES")
            env = _sandbox.env(stubs=[stand_ins], HOME=user)

            def setup(copy: Path) -> Path:
                r = subprocess.run([sys.executable, "-I", "-c", self.SETUP, str(copy / "lib")], env=env, cwd=root,
                                   capture_output=True, text=True, timeout=60)
                self.assertEqual(r.returncode, 0, r.stderr)
                return Path(r.stdout.strip().splitlines()[-1])

            installed_ini = setup(installed)
            checkout_ini = setup(checkout)
            self.assertNotEqual(installed_ini, checkout_ini)
            self.assertIn("Google.Quotes = NO", installed_ini.read_text())  # the installed copy's rules, as it wrote
            self.assertIn("Google.Quotes = YES", checkout_ini.read_text())
            self.assertIn(f"StylesPath = {styles}", checkout_ini.read_text())  # the style packages stay shared


class SvgTests(unittest.TestCase):
    # The diagram rules (a title for people who cannot see the picture, no scripts) are for the images a reader sees.
    # A test fixture is a deliberately plain image a test loads, so the check fails a page's diagram without a title
    # and passes the same image under a test fixtures folder.
    def test_a_docs_image_without_a_title_fails_and_a_test_fixture_image_does_not(self):
        plain = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><rect width="10" height="10"/></svg>'
        saved = core.have
        core.have = lambda tool: False  # no markdownlint, link checker or vale: only the image rules run
        try:
            # the folders above the checkout never count: a checkout under testdata/ or a managed worktree
            # (.worktrees/) still has its docs images checked
            for checkout, where, failing in (("", "docs/images/a.svg", True), ("", "tests/fixtures/visual/b.svg", False),
                                             ("", "test/fixtures/c.svg", False), ("", "src/__fixtures__/d.svg", False),
                                             ("", "pkg/testdata/e.svg", False), ("testdata/repo", "docs/f.svg", True),
                                             (".worktrees/repo/feat-x", "docs/g.svg", True)):
                with self.subTest(checkout=checkout, where=where), tempfile.TemporaryDirectory() as d:
                    root = Path(d, checkout)
                    root.mkdir(parents=True, exist_ok=True)
                    Path(root, "README.md").write_text("# Title\n\nText.\n")
                    Path(root, where).parent.mkdir(parents=True)
                    Path(root, where).write_text(plain)
                    with redirect_stdout(io.StringIO()) as out:
                        rc = docs.check(root)
                    self.assertEqual((rc != 0, "no <title>" in out.getvalue()), (failing, failing), out.getvalue())
        finally:
            core.have = saved


class InterfaceImages(unittest.TestCase):
    """An icon of the interface is no picture of the documentation: it needs no <title>, and nothing else is waived."""
    SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">%s<path d="M1 1h4"/></svg>'

    def check(self, files, named=()):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name, text in files.items():
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).write_text(text)
            with redirect_stdout(io.StringIO()) as out:
                rc = docs._diagram_checks(root, [Path(s) for s in docs.doc_files(root, None, ".svg")],
                                          [str(root / n) for n in named])
            return rc, out.getvalue()

    def test_icons_no_page_shows_need_no_title(self):
        failed, out = self.check({"ui/icons/door.svg": self.SVG % "", "ui/icons/key.svg": self.SVG % "",
                                  "README.md": "# Lockers\n"})
        self.assertFalse(failed, out)
        self.assertIn("2 of them no page shows", out)

    def test_a_picture_of_the_documentation_still_needs_its_title(self):
        cases = {"in a docs folder": ({"docs/images/flow.svg": self.SVG % ""}, ()),
                 "shown by a page": ({"art/flow.svg": self.SVG % "", "README.md": "![Flow](art/flow.svg)\n"}, ()),
                 "drawn from a spec": ({"art/flow-dark.svg": self.SVG % "", "specs/flow.json": "{}"}, ()),
                 "with text": ({"art/flow.svg": self.SVG % '<text font-size="14">Open</text>'}, ()),
                 "named by the developer": ({"ui/icons/door.svg": self.SVG % ""}, ["ui/icons/door.svg"])}
        for name, (files, named) in cases.items():
            with self.subTest(name):
                failed, out = self.check(files, named)
                self.assertTrue(failed, out)
                self.assertIn("no <title>", out)

    def test_an_icon_with_a_script_still_fails(self):
        failed, out = self.check({"ui/icons/door.svg": self.SVG % "<script>open()</script>"})
        self.assertTrue(failed)
        self.assertIn("contains <script>", out)


if __name__ == "__main__":
    unittest.main()
