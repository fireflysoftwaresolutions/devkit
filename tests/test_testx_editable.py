# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""`dev test prove` in a project installed in editable mode: the run without the change imports the copy's sources, in
the tests' process and in every process they start, and never the checkout's. The installs are written by hand as uv,
hatchling and setuptools write them (a .pth path, or an import hook with a console script), so no tool or network is
needed. Hermetic: tiny git repositories in temporary folders (test_testx.Env).
Run: python3 -m unittest tests.test_testx_editable -v"""
import json
import os
import sys
import unittest
import venv
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _hermetic  # noqa: E402,F401  (activates the run's sandbox before devkit is first imported)

from devkit import testx  # noqa: E402
from test_testx import Env, dev, edit  # noqa: E402

BASE = {
    ".gitignore": "__pycache__/\n.venv/\n",
    "src/lockers/__init__.py": "",
    "src/lockers/size.py": "def fits(width):\n    return width < 10\n\n\ndef main():\n    print(fits(10))\n",
    "tests/__init__.py": "",
    "tests/test_old.py": "import unittest\nimport lockers\n",
}
WIDER = {"src/lockers/size.py": BASE["src/lockers/size.py"].replace("<", "<=")}
SAYS = "from {name}.size import main; main()"
TESTS = """
    import os
    import subprocess
    import sys
    import unittest
    from pathlib import Path


    class T(unittest.TestCase):
        def says(self, *argv, **kw):
            return subprocess.run([str(x) for x in argv], capture_output=True, text=True, **kw).stdout.strip()

        def test_import(self):
            from lockers.size import fits
            self.assertTrue(fits(10))

        def test_child(self):
            self.assertEqual(self.says(sys.executable, "-c", "from lockers.size import main; main()"), "True")

        def test_child_with_an_environment_of_its_own(self):
            self.assertEqual(self.says(sys.executable, "-c", "from lockers.size import main; main()", env={}), "True")

        def test_isolated_child_elsewhere(self):
            self.assertEqual(self.says(sys.executable, "-I", "-c", "from lockers.size import main; main()",
                                       cwd=Path(sys.executable).parent), "True")

        def test_console_script(self):
            self.assertEqual(self.says(Path(sys.executable).parent / "lockers", env={}), "True")
    """
# what setuptools (`__editable___x_finder.py`) and hatchling (`_editable_impl_x.py`, with the editables package) install
# when no folder on the path holds the package under its name
HOOK = """import importlib.util, sys
MAPPING = {name!r}: {folder!r}


class Finder:
    @classmethod
    def find_spec(cls, name, path=None, target=None):
        if name in MAPPING:
            return importlib.util.spec_from_file_location(name, MAPPING[name] + "/__init__.py")


sys.meta_path.append(Finder)
""".replace("MAPPING = {name!r}: {folder!r}", "MAPPING = {{{name!r}: {folder!r}}}")


def environment(r):
    venv.create(r / ".venv", with_pip=False, symlinks=True)
    return next((r / ".venv" / "lib").glob("python*/site-packages"))


def install(r, site, name, kind):
    """An editable install of the package `name` in the environment whose site-packages is `site`, and its script."""
    if kind == "path":
        (site / f"_editable_impl_{name}.pth").write_text(f"{r / 'src'}\n")
    else:
        hook = {"setuptools hook": f"__editable___{name}_0_finder", "hatchling hook": f"_editable_impl_{name}"}[kind]
        head, _, tail = HOOK.partition("\n\n\n")
        (site / f"{hook}.py").write_text(head.format(name=name, folder=str(r / "src" / name)) + "\n\n\n" + tail)
        (site / f"{hook}.pth").write_text(f"import {hook}\n")
    script = r / ".venv" / "bin" / name
    script.write_text(f"#!{r / '.venv' / 'bin' / 'python'}\n{SAYS.format(name=name)}\n")
    script.chmod(0o755)


def held(folder):
    """Every file and link below `folder`, with what it holds."""
    return {p: os.readlink(p) if p.is_symlink() else p.read_bytes()
            for p in Path(folder).rglob("*") if p.is_symlink() or p.is_file() and p.suffix != ".pyc"}


def prove(r):
    rc, out, err = dev(r, "prove", "--json", "--runs", "1")
    if not out.strip():
        raise AssertionError(err)
    data = json.loads(out)
    return rc, {t["id"].rpartition(".")[2]: t["verdict"] for t in data["tests"]}, data


class EditableInstallTests(unittest.TestCase):
    def test_a_changed_module_is_undone_for_the_tests_and_for_every_child_they_start(self):
        for kind in ("path", "setuptools hook", "hatchling hook"):
            with self.subTest(kind), Env() as e:
                r = e.repo(BASE)
                install(r, environment(r), "lockers", kind)
                edit(r, {**WIDER, "tests/test_size.py": TESTS})
                before = held(r / ".venv")
                rc, found, data = prove(r)
                self.assertEqual({"proves the change"}, set(found.values()), found)
                self.assertEqual((0, 5), (rc, len(found)))
                self.assertEqual([], data["imports"]["from_checkout"])
                self.assertEqual(before, held(r / ".venv"))  # the checkout's own environment stays as it was

    # the checkout keeps the new package, which its environment names: the run without the change must not find it
    # there, and the changed module beside it is still proven
    def test_a_package_the_change_adds_is_gone_without_the_change(self):
        new = {"src/invoices/__init__.py": "", "src/invoices/size.py": WIDER["src/lockers/size.py"]}
        for kind in ("path", "setuptools hook", "hatchling hook"):
            with self.subTest(kind), Env() as e:
                r = e.repo(BASE)
                site = environment(r)
                install(r, site, "lockers", "path")
                edit(r, {**WIDER, **new, "tests/test_size.py": TESTS,
                         "tests/test_new.py": "import unittest\n\n\nclass N(unittest.TestCase):\n    def test_new(self):\n"
                                              "        import invoices\n        from invoices.size import fits\n"
                                              "        self.assertTrue(invoices and fits(10))\n"})
                install(r, site, "invoices", kind)
                rc, found, data = prove(r)
                self.assertEqual("cannot be proven: imports a file the change adds", found.pop("test_new"))
                self.assertEqual({"proves the change"}, set(found.values()), found)
                self.assertEqual((0, []), (rc, data["imports"]["from_checkout"]))

    def test_a_child_that_skips_the_environment_s_startup_still_has_no_record(self):
        with Env() as e:
            r = e.repo(BASE)
            install(r, environment(r), "lockers", "path")
            edit(r, {**WIDER, "tests/test_size.py": TESTS.replace(
                '"-I", "-c", "from lockers.size import main; main()"', '"-S", "-c", "print(True)"')})
            rc, found, _ = prove(r)
            self.assertEqual((2, {testx._NO_IMPORT_RECORD}), (rc, set(found.values())))


class CopiedEnvironmentTests(unittest.TestCase):
    def test_a_folder_the_copy_does_not_hold_stays_the_checkout_s(self):
        with Env() as e:
            r = e.repo(dict(BASE, **{".gitignore": "__pycache__/\n.venv/\ngenerated/\n"}))
            (r / "generated").mkdir()
            site = environment(r)
            outside = e.root / "elsewhere"
            (site / "all.pth").write_text(f"# paths\n{r / 'src'}\n{r / 'generated'}\n{outside}\n")
            dest = e.root / "copy"
            testx._copy_worktree(str(r), str(dest))
            copied = next((dest / ".venv" / "lib").glob("python*/site-packages")) / "all.pth"
            self.assertEqual(["# paths", str(dest / "src"), str(r / "generated"), str(outside)],
                             copied.read_text().splitlines())

    def test_uv_run_never_writes_into_the_environment_and_path_names_the_copy_s(self):
        with Env() as e:
            r = e.repo(BASE)
            environment(r)
            dest = e.root / "copy"
            made = testx._copy_worktree(str(r), str(dest))
            old = os.environ["PATH"]
            self.addCleanup(os.environ.__setitem__, "PATH", old)
            os.environ["PATH"] = f"{r / '.venv' / 'bin'}{os.pathsep}/usr/bin"
            self.assertEqual({"UV_NO_SYNC": "1", "PATH": f"{dest / '.venv' / 'bin'}{os.pathsep}/usr/bin"},
                             {k: v for k, v in testx._venv_settings(str(r), str(dest), made).items() if k != "VIRTUAL_ENV"})


if __name__ == "__main__":
    unittest.main()
