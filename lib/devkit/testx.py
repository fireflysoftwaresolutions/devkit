# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""`dev test`: the tests that failed last time, then the tests a change can affect, and proof that new tests test it.

  dev test                       1) the last failures (stop if one still fails)  2) the blast radius of the changes;
                                 on a branch WIDE_CHANGES files from its base that reaches WIDE_TESTS test files, only
                                 the tests of the uncommitted changes, and it says so (--affected runs them all)
  dev test run [paths…]          --failed · --affected · --all · --since REF · --runner NAME · --json; with none of
                                 them, what plain `dev test` runs, started on a wide branch too
  dev test plan [--all]          what would run, why (changed file → tests), the estimate; runs nothing
  dev test prove [tests…]        each new or changed test (each case of a parametrized one) passes N times with the
                                 change and fails without it; tests no runner here can run are listed, not fatal
  dev test audit …               tests that cannot fail (testaudit.py)

Blast radius (`blast_radius`): build, dependency, lock, test-config, shared-fixture and CI files mean "all"; docs mean
"none"; a test file selects itself; a source file selects the tests that depend on it through a static graph
(Python imports parsed with `ast`, JS/TS import/require with relative, index and tsconfig-alias resolution,
Java/Kotlin/PHP class-name references, Go package imports), plus the name convention (foo.py ↔ test_foo.py). A file
nothing maps to widens to the tests of its directory or package, up to "all"; it never selects nothing.

Runners: pytest, unittest, jest, vitest, node (`node --test`, for a package.json test script that runs node, when node
is on the PATH; a plain test script counts as one test, which fails when it exits non-zero; none for a script with a
build step before its tests or a node option devkit does not know written without `=`), maven, gradle, go, phpunit,
pest.

Results: JUnit XML (pytest, node, maven, gradle, phpunit/pest), `go test -json`, jest/vitest JSON and unittest's own
output.
A selection that runs zero tests is a selection problem (exit 2), never a pass.

Recorded per project in STATE/tests/<project>.json: the last failures, durations per test file or class, the last
full-run duration, the tree and the time. Python 3.9 compatible, stdlib only.
"""
from __future__ import annotations

import argparse
import ast
import bisect
import contextlib
import fcntl
import fnmatch
import functools
import glob
import hashlib
import io
import json
import os
import posixpath
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import tokenize
import urllib.parse
import warnings
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace

from . import core, ui

TMP_ROOT = None          # parent of `dev test prove` copies; None means core.TMP_ROOT (tests redirect it)
AUDIT_MODULE = "testaudit"
PROVE_MINUTES = 10       # `dev test prove`: how long each run may take (--timeout)
RUNS = 5                 # `dev test prove`: green runs a new test needs with the change present
WIDE_CHANGES = 100       # plain `dev test` does not start the blast radius of a branch with this many changed files…
WIDE_TESTS = 50          # …when it reaches this many test files; it runs those of the uncommitted changes instead

PY_EXT = {".py"}
JS_EXT = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts", ".vue", ".svelte"}
JVM_EXT = {".java", ".kt", ".groovy", ".scala"}
LANGS = {**{e: "py" for e in PY_EXT}, **{e: "js" for e in JS_EXT}, **{e: "jvm" for e in JVM_EXT},
         ".go": "go", ".php": "php"}
RUNNER_LANG = {"pytest": "py", "unittest": "py", "jest": "js", "vitest": "js", "node": "js", "playwright": "js",
               "ng": "js", "maven": "jvm", "gradle": "jvm", "go": "go", "phpunit": "php", "pest": "php"}
SKIP_SEGMENTS = {"node_modules", "vendor", ".venv", "venv", "site-packages", ".git"}
DEP_DIRS = ("node_modules", ".venv", "venv", "vendor")


# --------------------------------------------------------------------------- conventions

_TEST_DIRS = {"test", "tests", "__tests__", "spec", "specs", "testdata", "e2e"}


def _split(path: str):
    p = path.replace("\\", "/")
    name = p.rsplit("/", 1)[-1]
    stem, ext = os.path.splitext(name)
    return p, name, stem, ext.lower()


def _runnable(path: str) -> bool:
    """A file a test runner executes as tests (not a helper or data file next to them)."""
    p, name, stem, ext = _split(path)
    if ext == ".py":
        return name.startswith("test_") or stem.endswith("_test") or name == "tests.py"
    if ext in JS_EXT:
        return bool(re.search(r"\.(test|spec)$", stem)) or "/__tests__/" in "/" + p
    if ext in JVM_EXT:
        return bool(re.search(r"(Test|Tests|IT|ITCase)$", stem) or re.match(r"Test[A-Z]", stem))
    if ext == ".go":
        return stem.endswith("_test")
    if ext == ".php":
        return stem.endswith("Test")
    return False


def is_test_file(path) -> bool:
    """Test code, helpers or data, by the conventions of every stack (test_*.py, *.spec.ts, src/test/java/**, …)."""
    p = str(path).replace("\\", "/")
    if p.startswith("./"):
        p = p[2:]
    return _runnable(p) or _in_test_folder(p)


def _in_test_folder(p: str) -> bool:
    """In a folder of tests (tests/, __tests__/, src/test/, …): test code, helpers or data, whatever the name."""
    return any(seg in _TEST_DIRS for seg in p.split("/")[:-1]) or \
        bool(re.search(r"(^|/)src/[A-Za-z]*[tT]est[A-Za-z]*/", p))


_GLOBAL_NAMES = {
    "pom.xml": "build file", "build.gradle": "build file", "build.gradle.kts": "build file",
    "settings.gradle": "build file", "settings.gradle.kts": "build file", "gradle.properties": "build file",
    "libs.versions.toml": "dependency catalog", "mvnw": "build wrapper", "mvnw.cmd": "build wrapper",
    "gradlew": "build wrapper", "gradlew.bat": "build wrapper", "package.json": "package manifest",
    "package-lock.json": "lockfile", "npm-shrinkwrap.json": "lockfile", "pnpm-lock.yaml": "lockfile",
    "pnpm-workspace.yaml": "workspace file", "yarn.lock": "lockfile", "bun.lockb": "lockfile", "bun.lock": "lockfile",
    ".npmrc": "package manager config", ".yarnrc": "package manager config", ".yarnrc.yml": "package manager config",
    "pyproject.toml": "project file", "setup.py": "project file", "setup.cfg": "project file", "tox.ini": "test config",
    "noxfile.py": "test config", "pytest.ini": "test config", "Pipfile": "dependency file", "Pipfile.lock": "lockfile",
    "poetry.lock": "lockfile", "uv.lock": "lockfile", "go.mod": "module file", "go.sum": "lockfile",
    "go.work": "workspace file", "go.work.sum": "lockfile", "composer.json": "dependency file",
    "composer.lock": "lockfile", "conftest.py": "shared fixtures", "Pest.php": "test config",
    "bootstrap.php": "test bootstrap", "Makefile": "build file", "justfile": "build file", "Taskfile.yml": "build file",
    ".python-version": "toolchain version", ".nvmrc": "toolchain version", ".node-version": "toolchain version",
    ".tool-versions": "toolchain version", ".babelrc": "test config", ".swcrc": "test config",
    "Jenkinsfile": "CI file", ".gitlab-ci.yml": "CI file", "azure-pipelines.yml": "CI file",
    "bitbucket-pipelines.yml": "CI file", ".travis.yml": "CI file",
}
_GLOBAL_GLOBS = (
    ("requirements*.txt", "dependency file"), ("requirements*.in", "dependency file"),
    ("constraints*.txt", "dependency file"), ("jest.config.*", "test config"), ("jest.setup.*", "test setup"),
    ("jest.preset.*", "test config"), ("vitest.config.*", "test config"), ("vitest.setup.*", "test setup"),
    ("vitest.workspace.*", "test config"), ("vite.config.*", "build config"), ("setupTests.*", "test setup"),
    ("setup-tests.*", "test setup"), ("test-setup.*", "test setup"), ("tsconfig*.json", "compiler config"),
    ("jsconfig*.json", "compiler config"), ("phpunit*.xml", "test config"), ("phpunit*.xml.dist", "test config"),
    (".env.test*", "test environment"), ("babel.config.*", "test config"), ("karma.conf.*", "test config"),
    ("docker-compose*.y*ml", "test services"), ("compose*.y*ml", "test services"), ("Dockerfile*", "container build"),
)
_GLOBAL_PREFIX = ((".github/workflows/", "CI file"), (".github/actions/", "CI file"), (".circleci/", "CI file"),
                  (".buildkite/", "CI file"), (".gitlab/", "CI file"))
_SUPPORT_DIRS = {"support", "fixtures", "__fixtures__", "__mocks__", "testutils", "test-utils", "test_utils",
                 "testing", "helpers", "mocks", "factories", "stubs", "testlib", "resources"}


def _global_reason(p: str):
    """Why a change to `p` can affect every test, or None."""
    p, name, _, ext = _split(p)
    segs = p.split("/")
    for prefix, why in _GLOBAL_PREFIX:
        if p.startswith(prefix):
            return why
    if name in _GLOBAL_NAMES:
        return _GLOBAL_NAMES[name]
    for pat, why in _GLOBAL_GLOBS:
        if fnmatch.fnmatchcase(name, pat):
            return why
    if ".mvn" in segs[:-1] or "/gradle/wrapper/" in "/" + p:
        return "build wrapper"
    if "requirements" in segs[:-1] and ext in (".txt", ".in"):
        return "dependency file"
    if is_test_file(p):
        dirs = segs[:-1]
        if name == "__init__.py" and any(s in _TEST_DIRS for s in dirs):
            return "test package"
        if any(s in _SUPPORT_DIRS for s in dirs) or re.search(r"(^|/)src/test[A-Za-z]*/resources/", p) or \
                re.search(r"(^|/)src/testFixtures/", p):
            return "shared test support"
    return None


_DOC_EXT = {".md", ".mdx", ".rst", ".adoc", ".txt", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".ico", ".webp",
            ".avif", ".pdf", ".drawio", ".excalidraw", ".mp4", ".mov", ".webm"}
_DOC_NAME = re.compile(r"(?i)^(licen[cs]e|notice|changelog|changes|history|authors|contributors|contributing|"
                       r"code_of_conduct|security|codeowners|readme|support|funding)(\..*)?$")
_DOC_PREFIX = ("docs/", "doc/", "documentation/", ".vscode/", ".idea/", ".devcontainer/", ".github/ISSUE_TEMPLATE/")
_DOC_FILES = {".gitignore", ".gitattributes", ".editorconfig", ".mailmap"}
_TOOL_GLOBS = (".eslintrc*", "eslint.config.*", ".eslintignore", ".prettierrc*", "prettier.config.*", ".prettierignore",
               ".stylelintrc*", "stylelint.config.*", "ruff.toml", ".ruff.toml", ".flake8", "mypy.ini", ".mypy.ini",
               ".pylintrc", "pylintrc", ".markdownlint*", ".vale.ini", ".golangci.y*ml", "phpstan*.neon*",
               "psalm.xml*", ".php-cs-fixer*", "pint.json", "checkstyle*.xml", "spotbugs*.xml", "pmd*.xml",
               ".pre-commit-config.y*ml", ".gitleaks.toml", ".gitleaksignore", ".commitlintrc*",
               "commitlint.config.*", ".lintstagedrc*", "renovate.json*", ".releaserc*", "release-please-config.json",
               ".release-please-manifest.json", "cliff.toml", ".yamllint*", ".hadolint.y*ml", ".shellcheckrc",
               ".spectral.y*ml", "biome.json*", ".browserslistrc", ".dockerignore", "dependabot.y*ml", ".coveragerc")
_TOOL_PREFIX = (".husky/", ".vale/", ".github/CODEOWNERS", ".github/FUNDING", ".github/labeler", ".github/release")


def _is_doc(p: str) -> bool:
    p, name, _, ext = _split(p)
    return ext in _DOC_EXT or bool(_DOC_NAME.match(name)) or name in _DOC_FILES or p.startswith(_DOC_PREFIX)


def _conventional_doc(p: str) -> bool:
    """Docs nobody's code reads: docs/, README, LICENSE, CHANGELOG, …"""
    p, name, _, _ = _split(p)
    return p.startswith(_DOC_PREFIX) or bool(_DOC_NAME.match(name)) or name in _DOC_FILES


def _tool_config(p: str) -> bool:
    p, name, _, _ = _split(p)
    return p.startswith(_TOOL_PREFIX) or any(fnmatch.fnmatchcase(name, g) for g in _TOOL_GLOBS)


def _lang(p: str):
    return LANGS.get(_split(p)[3])


# --------------------------------------------------------------------------- the repository, read once per call


def _git(top, *args, timeout=60) -> str:
    rc, out, _ = core.git(top, *args, timeout=timeout)
    return out if rc == 0 else ""


def _ls(top, *flags) -> list:
    """The files git lists. An untracked folder that is a git repository of its own is listed as one name that ends
    with "/", never its files: they are not this repository's, so it is left out."""
    out = _git(top, "ls-files", "-z", *flags)
    return [f for f in out.split("\0") if f and not f.endswith("/") and not (SKIP_SEGMENTS & set(f.split("/")[:-1]))]


_NAME_TOKEN = re.compile(r"(?<![\w.-])([\w-]+(?:\.[\w-]+)+)(?![\w-])")


class _Repo:
    """The files of a work tree (tracked and untracked, not ignored) with lazily read contents."""

    def __init__(self, top, extra=()):
        self.top = str(top)
        listed = _ls(self.top, "-co", "--exclude-standard")
        deleted = set(_ls(self.top, "-d"))
        self.existing = [f for f in dict.fromkeys(listed) if f not in deleted]
        self.ex = set(self.existing)
        self.all = self.ex | set(extra)
        self._text, self._graphs = {}, {}
        self._runners = None
        self._pytest = {}  # folder -> the pytest collection rules that govern it (_pytest_rules)
        self.listed = {}  # file -> whether its runner's listing holds it (dev test --listed): the runner's word
        self.tests = sorted(f for f in self.existing if self.runnable(f))
        if listing_on():
            self._apply_listing()

    def _apply_listing(self):
        """Which files hold tests, as each runner that can list says (list_tests): its listing replaces the file-name
        rules for the files of its language under its root, except in a folder it lists whole (a package that fails
        to import), where the file rules decide."""
        for r in self.runners():
            files = list_tests(self.top, r, self)
            if files is None:
                continue
            folders = [x for x in files if x.endswith("/")]  # their files are tests by the file rules
            for f in self.existing:
                if _lang(f) == r["lang"] and _under(f, r["root"]) and owner(self.runners(), f) is r:
                    self.listed[f] = f in files or (any(f.startswith(d) for d in folders) and self.runnable(f))
            r["selection"] = "listed"
        self.tests = sorted(f for f in self.existing if self.runnable(f))

    def runnable(self, f) -> bool:
        """A file a runner here executes as tests: named as one (_runnable) and, for Python, one pytest's own
        configuration collects. pytest collects any file named on its command line, so devkit applies its testpaths
        and python_files itself: a production module named test_… outside them is no test. With the runner's
        listing (dev test --listed), the listing decides."""
        if f in self.listed:
            return self.listed[f]
        if not _runnable(f):
            return False
        if not f.endswith(".py"):
            return True
        return _pytest_collects(self._pytest_rules(f.rpartition("/")[0]), f)

    def is_test(self, f) -> bool:
        """Test code, helpers or data (is_test_file), except a module named as a test that no runner here collects
        outside a folder of tests: that is production code."""
        return (self.runnable(f) or _in_test_folder(f)) if _runnable(f) else is_test_file(f)

    def _pytest_rules(self, d):
        """The pytest configuration nearest to folder `d`, from `d` up to the top (_pytest_config)."""
        if d not in self._pytest:
            here = _pytest_config(self.top, d)
            self._pytest[d] = here if here or not d else self._pytest_rules(d.rpartition("/")[0])
        return self._pytest[d]

    def text(self, rel) -> str:
        if rel not in self._text:
            try:
                with open(os.path.join(self.top, rel), "rb") as fh:
                    data = fh.read(2_000_000)
                self._text[rel] = data.decode("utf-8", "replace") if b"\0" not in data[:4096] else ""
            except OSError:
                self._text[rel] = ""
        return self._text[rel]

    def by_lang(self, lang) -> list:
        return [f for f in self.existing if _lang(f) == lang]

    def names(self) -> dict:
        """File-name-like tokens (body.md, skill-rules.json) -> code files that contain them; built once."""
        if "names" not in self._graphs:
            idx = {}
            for f in self.existing:
                if _lang(f):
                    for tok in set(_NAME_TOKEN.findall(self.text(f))):
                        idx.setdefault(tok, set()).add(f)
            self._graphs["names"] = idx
        return self._graphs["names"]

    def runners(self) -> list:
        if self._runners is None:
            self._runners = detect(self.top, self)
        return self._runners

    def graph(self, lang):
        if lang not in self._graphs:
            self._graphs[lang] = {"py": _py_graph, "js": _js_graph, "go": _go_graph}[lang](self)
        return self._graphs[lang]


# --------------------------------------------------------------------------- the runner's own listing

LISTING_SECONDS = 300  # a listing that takes longer is no listing: the file rules decide
_LIST_CONFIGS = ("pytest.ini", ".pytest.ini", "pyproject.toml", "setup.cfg", "tox.ini", "conftest.py", "package.json",
                 "angular.json") + tuple(f"{t}.config.{e}" for t in ("vitest", "vite", "jest", "playwright")
                                         for e in ("ts", "js", "mjs", "cjs", "mts", "cts"))


def listing_on() -> bool:
    """dev test --listed, or config test.listing: the runners' own listings say which files hold tests."""
    return os.environ.get("DEVKIT_TEST_LISTING") == "1" or bool((core.CFG.get("test") or {}).get("listing"))


def _list_key(top, runner, repo, argv=()) -> str:
    """What a runner's listing depends on: the runner and its command, the listing command devkit runs (its script:
    a devkit that lists otherwise lists again) and devkit's version, its configuration files (their text, conftest
    files too) and the names of the files of its language under its root (a new test file lists again)."""
    h = hashlib.sha256(json.dumps([runner["name"], runner["root"], runner.get("exec"), [str(x) for x in argv],
                                   core.VERSION]).encode())
    for f in repo.existing:
        if _under(f, runner["root"]) and (f.rpartition("/")[2] in _LIST_CONFIGS or _lang(f) == runner["lang"]):
            h.update(f.encode() + b"\0")
            if f.rpartition("/")[2] in _LIST_CONFIGS:
                h.update(repo.text(f).encode("utf-8", "replace") + b"\0")
    return h.hexdigest()


# a module that fails to import is listed as unittest.loader's stand-in test named after the module: it is a test file
# that fails, so it is listed by the file its name finds; a package that fails to import hides its modules, so it is
# listed as its folder (a trailing separator), whose files the file rules decide
_LIST_UNITTEST = """import importlib.util, json, os, sys, unittest
start, top = sys.argv[1], sys.argv[2]
suite = unittest.TestLoader().discover(start, top_level_dir=top)
out = set()
def walk(s):
    for x in s:
        if isinstance(x, unittest.TestSuite):
            walk(x)
        elif type(x).__module__ != "unittest.loader":
            out.add(sys.modules[type(x).__module__].__file__)
        else:
            try:
                spec = importlib.util.find_spec(x._testMethodName)
            except Exception:
                spec = None
            if spec is not None and spec.submodule_search_locations:
                out.update(os.path.join(p, "") for p in spec.submodule_search_locations)
            elif spec is not None and spec.origin:
                out.add(spec.origin)
walk(suite)
print(json.dumps(sorted(out)))
"""


def _list_command(top, runner) -> tuple:
    """(argv, folder, parse(output, folder) -> absolute paths) of a runner's listing, or None."""
    name, ex, root = runner["name"], list(runner.get("exec") or []), _rootdir(top, runner)

    def lines(text, rx):
        return [m.group(1) for m in re.finditer(rx, text)]

    def json_files(text):
        found = []

        def walk(x):
            if isinstance(x, dict):
                if isinstance(x.get("file"), str):
                    found.append(x["file"])
                for v in x.values():
                    walk(v)
            elif isinstance(x, list):
                for v in x:
                    walk(v)
        try:
            walk(json.loads(text[text.find("[") if text.lstrip().startswith("[") else text.find("{"):]))
        except ValueError:
            return None
        return found
    if name == "pytest":
        # a listing names its files from pytest's rootdir, wherever the command ran
        return _pytest_exec(top, runner) + ["--collect-only", "-q", "-p", "no:cacheprovider"] + \
            _pytest_suite(top, runner), root, \
            lambda out, d: [os.path.join(_pytest_rootdir(top, d), x)
                            for x in dict.fromkeys(lines(out, r"(?m)^([^\s:]+\.py)::"))]
    if name == "unittest":
        start = runner.get("start") or "."
        level = "." if runner.get("package") else start
        return [runner.get("python") or sys.executable, "-c", _LIST_UNITTEST, start, level], root, \
            lambda out, d: json.loads(out.strip().splitlines()[-1]) if out.strip() else None
    if name == "vitest":
        return ex + ["list", "--filesOnly", "--json"], root, \
            lambda out, d: [os.path.join(d, x) for x in json_files(out) or []] if json_files(out) is not None else None
    if name == "playwright":
        return ex + ["--list", "--reporter=json"], root, _playwright_files
    if name == "jest":
        return ex + ["--listTests"], root, lambda out, d: [x.strip() for x in out.splitlines() if x.strip().startswith("/")]
    return None


def _playwright_files(out, d):
    """The spec files of `playwright test --list --reporter=json`: each suite's file, relative to config.rootDir."""
    try:
        data = json.loads(out[out.find("{"):])
    except ValueError:
        return None
    base = ((data.get("config") or {}).get("rootDir") if isinstance(data, dict) else None) or d
    return [os.path.join(base, s["file"]) for s in data.get("suites") or [] if isinstance(s, dict) and s.get("file")]


def list_tests(top, runner, repo=None):
    """The files (relative to the top) that `runner`'s own listing says hold tests, or None when it cannot list them
    (no listing for the runner, or the listing failed). Cached in devkit's state by _list_key."""
    top = str(top)
    repo = repo or _Repo(top)
    cmd = _list_command(top, runner)
    if cmd is None:
        return None
    key = _list_key(top, runner, repo, cmd[0])
    cache = core.STATE / "test-lists" / f"{project_key(top)[1]}--{hashlib.sha256((runner['root'] + runner['name']).encode()).hexdigest()[:12]}.json"
    held = core.read_json(cache, {}) or {}
    if held.get("key") == key and isinstance(held.get("files"), list):
        return set(held["files"])
    from . import identity
    argv, folder, parse = cmd
    env = dict(identity.runner_env(dict(os.environ)), PYTHONDONTWRITEBYTECODE="1", CI="1")
    t0 = time.time()
    try:
        p = subprocess.run([str(x) for x in argv], cwd=folder, env=env, capture_output=True, text=True,
                           errors="replace", timeout=LISTING_SECONDS)
    except (OSError, subprocess.TimeoutExpired):
        return None
    try:
        found = parse(p.stdout, folder) if p.returncode in (0, 5) else None
    except (ValueError, IndexError, KeyError):
        found = None
    if found is None:
        return None
    real_top = os.path.realpath(top)
    # a folder (a trailing separator) keeps its trailing slash: the file rules decide its files
    files = sorted({os.path.relpath(os.path.realpath(x), real_top).replace(os.sep, "/") + "/" * x.endswith(os.sep)
                    for x in found if os.path.realpath(x).startswith(real_top + os.sep)})
    cache.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{cache.stem}-", suffix=".tmp", dir=str(cache.parent))
    try:  # written whole, then moved in place: a reader never sees half of it
        with os.fdopen(fd, "w") as fh:
            json.dump({"key": key, "files": files, "secs": round(time.time() - t0, 2), "at": time.time()}, fh)
        os.replace(tmp, cache)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return set(files)


# --------------------------------------------------------------------------- changed files


_STACK_REFS = ("refs/heads/release", "refs/heads/integration", "refs/remotes/origin/release",
               "refs/remotes/origin/integration")


def base_ref(top, since=None):
    """-> (commit sha or None, label): the merge-base with origin/<default>, or `since`. A branch cut from a release or
    integration branch that the default branch does not have yet starts where it left that branch (_stack_base)."""
    if since:
        sha = _git(top, "rev-parse", "--verify", "-q", f"{since}^{{commit}}")
        return (sha or None), since
    refs = []
    head = _git(top, "symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD")
    refs += [head] if head else []
    refs += ["origin/main", "origin/master"]
    current = _git(top, "branch", "--show-current")
    refs += [b for b in ("main", "master") if b != current]
    for ref in refs:
        if _git(top, "rev-parse", "--verify", "-q", f"{ref}^{{commit}}"):
            mb = _git(top, "merge-base", "HEAD", ref)
            if mb:
                return _stack_base(top, ref, mb, current) or (mb, ref)
    return None, "HEAD"


def _stack_base(top, default, mb, current):
    """The release or integration branch, here or on origin, that this branch was cut from while `default` does not
    have it yet -> (its merge-base with HEAD, its name), the nearest one when there are several; None when there is
    none. Against `default`, such a branch's change would hold the whole release: the copy without the change would
    lose the release's code, and the release's own tests would count as this branch's. The branch itself and its copy
    on origin are left out, and so is one that went on past HEAD: it holds this branch (merged it), not the other way
    round. One that points at HEAD is the branch this one was just cut from, before its first commit."""
    own = {f"refs/heads/{current}", f"refs/remotes/origin/{current}"} if current else set()
    upstream = _git(top, "rev-parse", "-q", "--symbolic-full-name", "@{upstream}") if current else ""
    own |= {upstream} if upstream else set()
    names = _git(top, "for-each-ref", f"--no-merged={default}", "--format=%(refname)", *_STACK_REFS).split()
    tip = _git(top, "rev-parse", "HEAD")
    best = None
    for ref in [n for n in names if n not in own]:
        fork = _git(top, "merge-base", "HEAD", ref)
        if not fork or fork == mb or (fork == tip and _git(top, "rev-parse", ref) != tip):
            continue
        if core.git(top, "merge-base", "--is-ancestor", mb, fork)[0] != 0:
            continue
        ahead = int(_git(top, "rev-list", "--count", f"{fork}..HEAD") or 0)
        if best is None or ahead < best[0]:
            best = (ahead, fork, ref.split("/", 2)[2])
    return (best[1], best[2]) if best else None


def changed_files(top, since=None) -> list:
    """Files changed against the base (base_ref: the merge-base with origin/<default>, the release or integration
    branch this one was cut from, or `since`), plus staged, unstaged and untracked
    (not ignored) files; deleted files included. Paths relative to the repository top, sorted."""
    top = str(top)
    base, _ = base_ref(top, since)
    out = set()
    if base:
        out.update(_git(top, "diff", "--name-only", "--no-renames", "-z", base).split("\0"))
    elif _git(top, "rev-parse", "--verify", "-q", "HEAD"):
        out.update(_git(top, "diff", "--name-only", "--no-renames", "-z", "HEAD").split("\0"))
    else:
        out.update(_git(top, "diff", "--name-only", "--no-renames", "-z", "--cached").split("\0"))
    out.update(_ls(top, "-o", "--exclude-standard"))
    return sorted(f for f in out if f)


def _lane_layers(top):
    """The scope of the crew lane that runs this command -> (layers of globs, the folder they count from), as
    `dev commit` finds and counts it (gitx._commit_lane): DEVKIT_FROM_AGENT or the member the call ledger names, its
    globs and those of the open steps it owns, inside its parents', counted from the checkout the scope was given in.
    ([], "") in the main session, a developer's shell, or a lane without a scope."""
    from types import SimpleNamespace
    from . import gitx, lanescope
    lane = gitx._commit_lane(SimpleNamespace(top=str(top)))
    if not lane or not lane[1]:
        return [], ""
    _, layers, base = lane
    # the globs name files of the run's repository: in another one (dev test -p, a suite's temporary repositories)
    # they say nothing about what changed. Another checkout of the same repository is the lane's, and this one's
    # changes are not
    if os.path.realpath(base) != os.path.realpath(str(top)) and \
            lanescope._common_dir(base) != lanescope._common_dir(str(top)):
        return [], ""
    return layers, base


def lane_files(top, files) -> tuple:
    """`files` (relative to `top`) split by the scope of the crew lane that runs this command -> (inside, outside).
    In a shared checkout the other lanes' changes are theirs to test: a member's unscoped `dev test` and
    `dev test prove` take the changed files of its own scope. Outside a lane, or when the lane cannot be read, all
    files are inside."""
    from . import lanescope
    try:
        layers, base = _lane_layers(top)
    except Exception as e:  # an unreadable run must not stop the tests: they run as outside a lane
        print(ui.dim(f"could not read this crew lane's scope ({type(e).__name__}: {e}): taking every changed file"),
              file=sys.stderr)
        return list(files), []
    if not layers:
        return list(files), []
    inside = [f for f in files if all(lanescope.scope_holds(f, top, layer, base=base) for layer in layers)]
    return inside, [f for f in files if f not in set(inside)]


def _outside_note(outside) -> None:
    if outside:
        print(ui.dim(f"left out {len(outside)} changed file(s) outside this crew lane's scope, another lane's work "
                     f"({', '.join(outside[:3])}{' …' if len(outside) > 3 else ''}): dev test run <test files> runs "
                     "them"), file=sys.stderr)


# --------------------------------------------------------------------------- runner detection


def _read(path) -> str:
    try:
        return Path(path).read_text(errors="replace")
    except OSError:
        return ""


def _pm_exec(top, root, tool) -> list:
    d = Path(top) / root
    stop = Path(top).resolve()
    pkg = core.read_json(d / "package.json", {}) or {}
    pm_field = str(pkg.get("packageManager") or "")
    while True:
        if (d / "pnpm-lock.yaml").exists() or pm_field.startswith("pnpm"):
            return ["pnpm", "exec", tool]
        if (d / "yarn.lock").exists() or pm_field.startswith("yarn"):
            return ["yarn", tool]
        if (d / "bun.lockb").exists() or (d / "bun.lock").exists() or pm_field.startswith("bun"):
            return ["bunx", tool]
        if (d / "package-lock.json").exists():
            break
        if d.resolve() == stop or d.parent == d:
            break
        d = d.parent
    return ["npx", "--no-install", tool]


def _py_env(top, root):
    """The Python environment of the package at `root`: the nearest folder from it up to the repository's top with a
    .venv or a uv.lock (a uv workspace keeps one lock at its root for all its members) -> (that .venv's python, False),
    (None, True) for a uv.lock without a .venv beside it, or (None, False) when neither is there."""
    stop, d = Path(top).resolve(), (Path(top) / root).resolve()
    while True:
        py = d / ".venv" / "bin" / "python"
        if py.exists():
            return str(Path(top) / os.path.relpath(py, stop)), False
        if (d / "uv.lock").exists():
            return None, True
        if d == stop or stop not in d.parents:
            return None, False
        d = d.parent


# node's options that take a value, written `--opt value` or `--opt=value`, and its switches, which take none (any
# `--no-…` is a switch too). An option in neither set, written without `=`, may own the next word: see _node_args.
_NODE_VALUE = {"--import", "--require", "-r", "--loader", "--experimental-loader", "--conditions", "-C", "--env-file",
               "--env-file-if-exists", "--input-type", "--experimental-default-type", "--disable-warning",
               "--unhandled-rejections", "--title", "--max-old-space-size", "--stack-size", "--test-name-pattern",
               "--test-skip-pattern", "--test-concurrency", "--test-timeout", "--test-shard", "--test-reporter",
               "--test-reporter-destination", "--test-coverage-include", "--test-coverage-exclude",
               "--test-coverage-lines", "--test-coverage-branches", "--test-coverage-functions", "--test-isolation",
               "--experimental-test-isolation", "--test-global-setup", "--watch-path", "--watch-kill-signal"}
_NODE_SWITCH = {"--test", "--test-only", "--test-force-exit", "--test-update-snapshots", "--experimental-test-coverage",
                "--experimental-test-module-mocks", "--experimental-test-snapshots", "--watch",
                "--watch-preserve-output", "--enable-source-maps", "--experimental-strip-types",
                "--experimental-transform-types", "--experimental-vm-modules", "--experimental-require-module",
                "--experimental-detect-module", "--experimental-sqlite", "--experimental-websocket",
                "--experimental-global-navigator", "--preserve-symlinks", "--preserve-symlinks-main", "--expose-gc",
                "--trace-warnings", "--trace-deprecation", "--trace-uncaught", "--throw-deprecation",
                "--pending-deprecation", "--abort-on-uncaught-exception", "--inspect", "--inspect-brk"}


def _node_args(args):
    """node's arguments -> ([(option, its words)], the words after the options), or None when an option devkit does
    not know is written without `=`: its value may be the next word, so what the call runs is unknown. Options end at
    the first other word (`--` ends them too): after it, `node --test` takes paths and globs, and a script its own
    arguments. node reads `_` in an option's name as `-`."""
    opts, i = [], 0
    while i < len(args):
        x = args[i]
        if x == "--":
            i += 1
            break
        if x == "-" or not x.startswith("-"):
            break
        name = x.split("=", 1)[0]
        name = name[:2] + name[2:].replace("_", "-")
        if name in _NODE_VALUE and "=" not in x:
            opts.append((name, args[i:i + 2]))
            i += 2
            continue
        if "=" not in x and name not in _NODE_SWITCH and not name.startswith("--no-"):
            return None
        opts.append((name, [x]))
        i += 1
    return opts, args[i:]


# A pipe or a redirect outside quotes and escapes (group 1): `node --test | tee out.txt`, `node --test > out.txt`
_SHELL_IO = re.compile(r"""'[^']*'|"(?:\\.|[^"\\])*"|\\.|([|<>])""")


def _node_suite(script: str):
    """A package test script that runs node -> (node's own flags, what it runs), or None. `node --test [flags]
    [paths or globs]` gives its flags and paths ([] for node's own discovery); plain `node <test script>` calls joined
    by `&&` give their scripts, which `node --test` runs as one test each (a script fails when it exits non-zero). The
    flags are those of the first call that runs tests, `node --test` or a plain script (`node --import tsx a.test.ts`).

    None when devkit cannot run what the script runs: a step before the tests (a build such as `tsc`, or a node
    script that is no test) would be skipped and leave the tests to run on stale output, a node option devkit does
    not know, written without `=`, leaves the paths unknown, and a pipe or a redirect on the tests (`| tee out.txt`,
    `> out.txt`, `< input`) sends their output elsewhere or feeds them input. A step after the tests changes nothing
    they run."""
    flags, suite, tested, runs, before = [], [], False, False, False
    for part in re.split(r"&&|\|\||;", script or ""):
        try:
            words = shlex.split(part)
        except ValueError:
            return None
        while words and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", words[0]):  # FOO=1 node …
            words.pop(0)
        if not words:
            continue
        node = os.path.basename(words[0]) in ("node", "node.exe")
        parsed = _node_args(words[1:]) if node else ([], [])
        if parsed is None:
            return None
        opts, rest = parsed
        test = any(n == "--test" for n, _ in opts)
        script_test = node and not test and bool(rest) and _lang(rest[0]) == "js" and is_test_file(rest[0])
        if not (test or script_test):  # another command, or a script that is no test (a build, another framework)
            before = True
            continue
        if before or any(m.group(1) for m in _SHELL_IO.finditer(part)):
            return None
        runs = True
        # a test script of its own (the words after it are its arguments), or node --test's paths and globs
        suite += [rest[0]] if script_test else [x for x in rest if not x.startswith("-")]
        # the flags of the first node call that runs tests (a loader, an env file); never a watch or a reporter
        if not tested:
            tested = True
            flags += [w for n, ws in opts if n != "--test" and not n.startswith(("--test-reporter", "--watch"))
                      for w in ws]
    return (flags, suite) if runs else None


def _outermost(dirs) -> list:
    """Directories not nested inside another one of the set ('' is the top)."""
    out = []
    for d in sorted(dirs, key=lambda x: (x.count("/"), x)):
        if not any(o == "" or d == o or d.startswith(o + "/") for o in out):
            out.append(d)
    return out


def detect(top, repo=None) -> list:
    """Test runners of the repository and its subprojects: [{name, root ('.' = top), lang, exec, …}]."""
    top = str(top)
    repo = repo or _Repo(top)
    by_dir = {}
    for f in repo.existing:
        d, _, b = f.rpartition("/")
        if not ({"testdata", "fixtures", "__fixtures__"} | _SUPPORT_DIRS) & set(d.split("/")):  # sample projects
            by_dir.setdefault(d, set()).add(b)
    has = lambda d, *names: any(n in by_dir.get(d, ()) for n in names)  # noqa: E731
    rel = lambda d: d or "."  # noqa: E731
    absd = lambda d: os.path.join(top, d) if d else top  # noqa: E731
    found = []

    # Python
    py_tests = [f for f in repo.tests if f.endswith(".py")]
    roots = [d for d in by_dir if has(d, "pyproject.toml", "setup.cfg", "setup.py", "pytest.ini", "tox.ini")]
    if py_tests and not any(f.startswith(r + "/") or r == "" for f in py_tests for r in roots):
        roots.append("")
    for d in sorted(set(roots)):
        mine = [f for f in py_tests if d == "" or f.startswith(d + "/")]
        texts = " ".join(_read(os.path.join(absd(d), n)) for n in ("pyproject.toml", "setup.cfg", "tox.ini"))
        texts += " ".join(_read(os.path.join(top, f)) for f in repo.existing
                          if f.rpartition("/")[0] == d and fnmatch.fnmatchcase(f.rpartition("/")[2], "requirements*.txt"))
        conftest = any(f.endswith("conftest.py") and (d == "" or f.startswith(d + "/")) for f in repo.existing)
        pytest = has(d, "pytest.ini") or "[tool.pytest" in texts or "[tool:pytest]" in texts or "[pytest]" in texts \
            or conftest or re.search(r"(?m)^\s*[\"']?pytest\b", texts) is not None
        above = _pytest_above(repo, d, mine)
        if not (pytest or mine):
            continue
        venv, uv = _py_env(top, d)
        py = venv or sys.executable
        start = next((s for s in ("tests", "test") if any(f.startswith((d + "/" if d else "") + s + "/")
                                                         for f in mine)), ".")
        unit = {"name": "unittest", "root": rel(d), "lang": "py", "exec": [py, "-m", "unittest"], "python": py,
                "start": start,
                "package": start != "." and os.path.isfile(os.path.join(absd(d), start, "__init__.py"))}
        if pytest or above is not None:
            ex = [py, "-m", "pytest"]
            if uv and shutil.which("uv"):
                ex = ["uv", "run", "pytest"]
            found.append({"name": "pytest", "root": rel(d), "lang": "py", "exec": ex, "python": py})
            if above is not None:
                found[-1]["run_from"] = rel(above)
                if not pytest:  # nothing in the package itself says pytest: a declared unittest call wins (_declare)
                    found[-1]["or_unittest"] = unit
        else:
            found.append(unit)

    # A Python project nested in a pytest runner's folder has a runner of its own: pytest run there for the whole suite
    # (no file arguments) would walk into it and collect its tests in the outer process
    py_roots = [x["root"] for x in found if x["lang"] == "py"]
    for x in found:
        if x["name"] == "pytest":
            x["nested"] = sorted(r if x["root"] == "." else r[len(x["root"]) + 1:] for r in py_roots
                                 if r != x["root"] and _under(r, x["root"]))

    # Node: jest or vitest per package.json
    for d in sorted(d for d in by_dir if has(d, "package.json")):
        pkg = core.read_json(os.path.join(absd(d), "package.json"), {}) or {}
        deps = {**(pkg.get("dependencies") or {}), **(pkg.get("devDependencies") or {})}
        scripts = pkg.get("scripts") or {}
        script = str(scripts.get("test") or "")
        names = by_dir.get(d, set())
        tool = None
        if re.search(r"\bvitest\b", script):
            tool = "vitest"
        elif re.search(r"\bjest\b", script):
            tool = "jest"
        elif "vitest" in deps or any(n.startswith("vitest.") for n in names):
            tool = "vitest"
        elif "jest" in deps or any(n.startswith("jest.config") for n in names) or "jest" in pkg:
            tool = "jest"
        # npm runs a pretest script (a build) before the test script; devkit runs node itself and would skip it
        node = None if tool or scripts.get("pretest") or not shutil.which("node") else _node_suite(script)
        if tool:
            found.append({"name": tool, "root": rel(d), "lang": "js", "exec": _pm_exec(top, d, tool)})
        elif node:
            found.append({"name": "node", "root": rel(d), "lang": "js", "exec": ["node"] + node[0] + ["--test"],
                          "suite": node[1]})

    # Playwright: the specs of a playwright.config's testDir folders run with Playwright, not with the package's unit
    # runner, which excludes them. A config without testDir finds specs from its own folder: there, only the specs that
    # import @playwright/test are Playwright's.
    for d in sorted(d for d in by_dir if any(n in by_dir[d] for n in _PW_CONFIGS)):
        text = _js_code(_read(os.path.join(absd(d), next(n for n in _PW_CONFIGS if n in by_dir[d]))))
        named = ["/".join(re.findall(r"""['"`]([^'"`]+)['"`]""", m.group(1))) for m in _PW_TESTDIR.finditer(text)]
        # a testDir held in a variable names no folder; one that is the config's own folder searches as none does
        dirs = sorted({_folder(d, x) for x in named if x} - {None, d})
        pw = {"name": "playwright", "root": rel(d), "lang": "js", "exec": _pm_exec(top, d, "playwright") + ["test"],
              "claims": dirs}
        if not dirs:
            pw["specs"] = sorted(f for f in repo.tests if _lang(f) == "js" and _under(f, rel(d)) and
                                 _uses_playwright(repo, f))
        found.append(pw)

    # Angular: a project whose test target is the unit-test builder with its Vitest runner runs through `ng test`, which
    # builds the specs with the workspace's TypeScript paths, setup files and providers (bare vitest loses them). It
    # runs the specs under its source root and those its include option names elsewhere.
    for d in sorted(d for d in by_dir if has(d, "angular.json")):
        ws = _json_loose(_read(os.path.join(absd(d), "angular.json")))
        projects = ws.get("projects") if isinstance(ws, dict) else None
        for name, proj in sorted(projects.items() if isinstance(projects, dict) else ()):
            targets = (proj.get("architect") or proj.get("targets")) if isinstance(proj, dict) else None
            target = targets.get("test") if isinstance(targets, dict) else None
            opts = target.get("options") if isinstance(target, dict) else None
            opts = opts if isinstance(opts, dict) else {}
            if not isinstance(target, dict) or target.get("builder") != "@angular/build:unit-test" or \
                    (opts.get("runner") or "vitest") != "vitest":
                continue
            src = str(proj.get("sourceRoot") or posixpath.join(str(proj.get("root") or ""), "src"))
            include = [p for p in opts.get("include") or ("**/*.spec.ts", "**/*.test.ts") if isinstance(p, str)]
            claims = sorted({_folder(d, posixpath.join(src, p)) for p in include} - {None})  # file patterns
            found.append({"name": "ng", "root": rel(d), "lang": "js", "project": name, "claims": claims,
                          "exec": _pm_exec(top, d, "ng") + ["test", name]})

    # Maven and Gradle: the outermost build of each tree
    for d in _outermost([d for d in by_dir if has(d, "pom.xml")]):
        found.append({"name": "maven", "root": rel(d), "lang": "jvm",
                      "exec": ["./mvnw"] if has(d, "mvnw") else ["mvn"]})
    for d in _outermost([d for d in by_dir if has(d, "build.gradle", "build.gradle.kts", "settings.gradle",
                                                    "settings.gradle.kts")]):
        found.append({"name": "gradle", "root": rel(d), "lang": "jvm",
                      "exec": ["./gradlew"] if has(d, "gradlew") else ["gradle"]})

    # Go modules
    for d in sorted(d for d in by_dir if has(d, "go.mod")):
        m = re.search(r"(?m)^\s*module\s+(\S+)", _read(os.path.join(absd(d), "go.mod")))
        found.append({"name": "go", "root": rel(d), "lang": "go", "exec": ["go", "test"],
                      "module": m.group(1) if m else ""})

    # PHP
    for d in sorted(d for d in by_dir if has(d, "composer.json")):
        comp = core.read_json(os.path.join(absd(d), "composer.json"), {}) or {}
        deps = {**(comp.get("require") or {}), **(comp.get("require-dev") or {})}
        pest = "pestphp/pest" in deps or (d + "/tests/Pest.php" if d else "tests/Pest.php") in repo.ex
        if pest:
            found.append({"name": "pest", "root": rel(d), "lang": "php", "exec": ["vendor/bin/pest"]})
        elif "phpunit/phpunit" in deps or has(d, "phpunit.xml", "phpunit.xml.dist", "phpunit.dist.xml"):
            found.append({"name": "phpunit", "root": rel(d), "lang": "php", "exec": ["vendor/bin/phpunit"]})
    return _declare(top, found, by_dir)


def _pytest_above(repo, d, mine):
    """The folder above package `d` whose pytest runs the package's test files `mine`, or None when `d` runs its own.
    A package with no pytest configuration of its own takes the nearest one above it, as pytest does. That folder runs
    the package's tests when its testpaths hold them, or when it is a uv workspace that has the package as a member:
    their imports and ids then start there (`packages.a.tests.helpers`). Any other package runs in its own folder."""
    rules = repo._pytest_rules(d) if d else None
    if not rules or rules[0] == d or not any(repo._pytest_rules(f.rpartition("/")[0]) == rules for f in mine):
        return None
    base, testpaths, _ = rules
    if testpaths:  # the files of `mine` are inside them: a file outside is no test here (_pytest_collects)
        return base
    text = _read(os.path.join(repo.top, base, "pyproject.toml"))
    rel = d[len(base) + 1:] if base else d

    def named(key):
        return any(_glob_re(g.strip("/")).fullmatch(rel) for g in _toml_strings(text, ("tool.uv.workspace",), key) or ())
    return base if named("members") and not named("exclude") else None


def declared(top, by_dir=None) -> list:
    """The test commands the project declares, in the order they decide: [{command, cwd, source}] from the test_gate
    of its delivery policy (dev delivery), then the run steps of its CI workflows (as dev ci reads them), then each
    package.json's test script."""
    top = str(top)
    out = []
    try:
        from . import delivery
        policy = delivery.load(delivery.scope_for(top)) or {}
    except Exception:  # noqa: BLE001 - a project outside the registry or a broken policy declares nothing
        policy = {}
    for cmd in policy.get("test_gate") or []:
        if isinstance(cmd, str):
            out.append({"command": cmd, "cwd": top, "source": "delivery policy test_gate"})
    try:
        from . import gitx
        jobs = gitx.plan(top) if os.path.isdir(os.path.join(top, ".github", "workflows")) else []
    except Exception:  # noqa: BLE001 - a workflow dev ci cannot read declares nothing
        jobs = []
    for j in jobs:
        for st in j.get("steps") or []:
            if st.get("run"):
                cwd = st.get("cwd") or "."
                out.append({"command": st["run"], "cwd": cwd if os.path.isabs(cwd) else os.path.join(top, cwd),
                            "source": f"CI .github/workflows/{j.get('file')} › {j.get('id') or j.get('job')} › "
                                      f"{st.get('name') or st['run'].splitlines()[0][:40]}"})
    for d in sorted(d for d, names in (by_dir or {}).items() if "package.json" in names):
        pkg = core.read_json(os.path.join(top, d, "package.json"), {}) or {}
        if str((pkg.get("scripts") or {}).get("test") or "").strip():
            out.append({"command": "npm test", "cwd": os.path.join(top, d) if d else top,
                        "source": f"{d + '/' if d else ''}package.json test script"})
    return out


_BARE_PYTHON = re.compile(r"python[\d.]*|py")


def _declare(top, found, by_dir=None) -> list:
    """Each runner found takes the command the project declares for it (declared: the first that is a plain call of
    the same runner at the same root, testx.recognize), and says where it came from: source "declared" with
    declared_by, or "inferred". A bare `python` of a CI step is the interpreter devkit found here, as the CI's
    setup-python is there."""
    decls = []
    for decl in declared(top, by_dir):
        r = recognize(decl["command"], decl["cwd"], top)
        if r:
            decls.append((r, decl))
    for x in found:
        unit = x.pop("or_unittest", None)
        if unit and any((r["name"], r["root"]) == ("unittest", x["root"]) for r, _ in decls):
            x.clear()
            x.update(unit)
        x["source"], x["declared_by"] = "inferred", ""
        for r, decl in decls:
            if r["name"] != x["name"] or r["root"] != x["root"]:
                continue
            ex = list(r["exec"])
            if ex and _BARE_PYTHON.fullmatch(os.path.basename(ex[0])) and x["exec"][:2] == ["uv", "run"]:
                # a uv project without a .venv: its interpreter is uv's, not the one devkit runs on
                ex[:1] = ["uv", "run", "python"]
            elif ex and _BARE_PYTHON.fullmatch(os.path.basename(ex[0])) and x.get("python"):
                ex[0] = x["python"]
            elif ex and ex[0] in ("pytest", "py.test") and x["name"] == "pytest":
                # a bare pytest is the CI environment's: here that is the pytest devkit runs for this project (its
                # .venv's interpreter, or uv run in a uv project), not PATH's pytest
                ex[:1] = list(x["exec"])
            if x["lang"] == "py" or r["name"] in ("go", "maven", "gradle"):
                x["exec"] = ex
            for k in ("start", "package", "scope", "env", "argv"):
                if r.get(k) not in (None, [], {}):
                    x[k] = r[k]
            x.update(source="declared", declared_by=decl["source"], declared=decl["command"])
            x.pop("run_from", None)  # the project says where this package's tests run: in its own folder
            break
    return found


def _under(path: str, root: str) -> bool:
    return root in (".", "") or path == root or path.startswith(root.rstrip("/") + "/")


def _claim(r, path):
    """How closely runner `r` claims test file `path` -> (depth, specific) or None. A runner runs the tests under its
    root, as deep as that root; a runner that names its own folders (Playwright's testDir, an Angular project's
    source root) runs only the tests under them, as deep as the folder, and wins a tie over its package's runner. A
    claim with a wildcard (an Angular include pattern) holds the files it matches, as deep as its literal folder."""
    if not _under(path, r["root"]):
        return None
    if "claims" not in r:
        return len(r["root"]) if r["root"] != "." else 0, 0
    hits = [len(c) for c in r["claims"] if not _GLOB_HEAD.search(c) and _under(path, c)]
    hits += [len(_glob_dir(c)) for c in r["claims"] if _GLOB_HEAD.search(c) and _glob_re(c).fullmatch(path)]
    hits += [len(path)] if path in r.get("specs", ()) else []
    return (max(hits), 1) if hits else None


def owner(runners, path):
    """The runner that runs test file `path`: same language, the one that claims it most closely (_claim)."""
    lang = _lang(path)
    cands = [(c, r) for r in runners if r["lang"] == lang for c in [_claim(r, path)] if c is not None]
    return max(cands, key=lambda x: x[0])[1] if cands else None


_PW_CONFIGS = tuple(f"playwright.config.{e}" for e in ("ts", "js", "mjs", "cjs", "mts", "cts"))
_PW_TESTDIR = re.compile(r"""\btestDir\s*:\s*([^,\n}]*)""")
_GLOB_HEAD = re.compile(r"[*?\[{]")


def _glob_dir(g: str) -> str:
    """The literal folder a file pattern starts with ('' when its first segment has a wildcard)."""
    return _GLOB_HEAD.split(g)[0].rpartition("/")[0]


def _glob_re(g: str):
    """A file pattern as tools such as Angular's include read it -> a regex for paths: `*` and `?` stay inside one
    segment, `**` spans any number of them (none too), `{a,b}` is either, `[…]` one character of a set."""
    out, i, n = [], 0, len(g)
    while i < n:
        ch = g[i]
        if g.startswith("**/", i):
            out.append("(?:[^/]*/)*")
            i += 3
            continue
        if g.startswith("**", i):
            out.append(".*")
            i += 2
            continue
        if ch == "*":
            out.append("[^/]*")
        elif ch == "?":
            out.append("[^/]")
        elif ch == "{" and "}" in g[i:]:
            j = g.index("}", i)
            out.append("(?:" + "|".join(re.escape(x) for x in g[i + 1:j].split(",")) + ")")
            i = j + 1
            continue
        elif ch == "[" and "]" in g[i + 1:]:
            j = g.index("]", i + 1)
            body = g[i + 1:j]
            out.append("[" + ("^" + body[1:] if body.startswith("!") else body) + "]")
            i = j + 1
            continue
        else:
            out.append(re.escape(ch))
        i += 1
    return re.compile("".join(out))


def _js_code(text: str) -> str:
    """JavaScript or TypeScript source without its comments (line and block), strings kept: a commented-out setting
    or import is no setting. A comment's line breaks stay, so line numbers and line-anchored patterns hold."""
    out, i, n, quote = [], 0, len(text), None
    while i < n:
        ch = text[i]
        if quote:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 1
            elif ch == quote or (ch == "\n" and quote != "`"):
                quote = None
        elif ch in "'\"`":
            quote = ch
            out.append(ch)
        elif text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
            continue
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            end = n if j < 0 else j + 2
            out.append("\n" * text.count("\n", i, end) or " ")
            i = end
            continue
        else:
            out.append(ch)
        i += 1
    return "".join(out)


_JS_TYPE_ONLY = re.compile(r"""^(?:import|export)\s+type\b""")
_JS_ONLY_NAMED = re.compile(r"""^(?:import|export)\s*\{([^}]*)\}\s*from\b""")  # no default or namespace import


def _js_value_specs(code: str) -> list:
    """The modules JS/TS `code` loads at run time: every import, export … from, require and dynamic import, except
    those that bring in types only (import type, export type … from, import { type A, type B } from), which the
    compiler erases."""
    out = []
    for m in _JS_SPEC.finditer(code):
        stmt = m.group(0)
        if _JS_TYPE_ONLY.match(stmt):
            continue
        named = _JS_ONLY_NAMED.match(stmt)
        names = [x.split() for x in named.group(1).split(",") if x.strip()] if named else []
        if names and all(x[0] == "type" for x in names):
            continue  # every name in the braces is a type (`import {} from` still loads the module)
        out.append(m.group(1))
    return out


def _uses_playwright(repo, f, seen=None) -> bool:
    """Does JavaScript file `f` load @playwright/test at run time, itself or through the local modules it loads (a
    fixtures file that extends Playwright's test)? A type imported from it, directly or by a helper, loads nothing."""
    seen = set() if seen is None else seen
    if f in seen:
        return False
    seen.add(f)
    specs = _js_value_specs(_js_code(repo.text(f)))
    if any(s == "@playwright/test" or s.startswith("@playwright/test/") for s in specs):
        return True
    d = f.rpartition("/")[0]
    return any(_uses_playwright(repo, t, seen) for s in specs if s.startswith(".")
               for t in _js_candidates(repo, posixpath.join(d, s)))


def _folder(base, path):
    """`path`, relative to folder `base` of the top, as a folder relative to the top ('' for the top itself; None
    outside the top or for an absolute path)."""
    if path.startswith("/"):
        return None
    p = posixpath.normpath(posixpath.join(base or ".", path))
    return None if p == ".." or p.startswith("../") else "" if p == "." else p


# --------------------------------------------------------------------------- Python import graph

_PY_DYN = re.compile(r"""(?:import_module|__import__)\(\s*['"]([\w.]+)['"]""")


_PY_STMT = re.compile(r"(?:^|[;:]\s*)((?:from\s+[.\w]+\s+)?import\s.*)$")


def _py_stmts(text: str) -> list:
    """Import statements, line by line (only lines that mention import; parenthesised and continued ones joined)."""
    out, lines, i = [], text.split("\n"), 0
    while i < len(lines):
        ln = lines[i]
        i += 1
        if "import" not in ln:
            continue
        m = _PY_STMT.search(ln.strip())
        if not m:
            continue
        stmt = m.group(1)
        if "(" in stmt and ")" not in stmt:
            while i < len(lines) and ")" not in lines[i - 1]:
                stmt += " " + lines[i].strip()
                i += 1
        while stmt.endswith("\\") and i < len(lines):
            stmt = stmt[:-1] + " " + lines[i].strip()
            i += 1
        out.append(stmt)
    if "import_module" in text or "__import__" in text:
        out += [f"import {m.group(1)}" for m in _PY_DYN.finditer(text)]
    return out


def _py_nodes(text: str) -> list:
    """Import statements of a Python file: found line by line, then parsed with ast (fast on big trees)."""
    if "import" not in text:
        return []
    stmts = _py_stmts(text)
    nodes = []
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            nodes = list(ast.parse("\n".join(stmts)).body)
        except (SyntaxError, ValueError):
            for st in stmts:
                try:
                    nodes += ast.parse(st).body
                except (SyntaxError, ValueError):
                    continue
    return [n for n in nodes if isinstance(n, (ast.Import, ast.ImportFrom))]


def _py_rooted(f: str, files) -> str:
    """The name Python imports `f` by from its root: lib/devkit/core.py -> devkit.core (lib/ is not a package)."""
    dirs = f.split("/")[:-1]
    name = [] if f.endswith("/__init__.py") or f == "__init__.py" else [f.rsplit("/", 1)[-1][:-3]]
    i = len(dirs)
    while i > 0 and "/".join(dirs[:i]) + "/__init__.py" in files:
        i -= 1
    return ".".join(dirs[i:] + name)


def _py_graph(repo) -> dict:
    files = [f for f in repo.all if f.endswith(".py")]
    index, rooted = {}, {}
    for f in files:
        parts = f[:-3].split("/")
        if parts[-1] == "__init__":
            parts = parts[:-1]
        for i in range(len(parts)):
            index.setdefault(".".join(parts[i:]), set()).add(f)
        rooted[f] = _py_rooted(f, repo.all)
    rev = {}
    for f in files:
        if f not in repo.ex:
            continue
        for node in _py_nodes(repo.text(f)):
            for t in _py_targets(repo, f, node, index, rooted):
                if t != f:
                    rev.setdefault(t, set()).add(f)
    return rev


def _py_targets(repo, f, node, index, rooted=None) -> set:
    out = set()
    if isinstance(node, ast.ImportFrom) and node.level:
        base = f.split("/")[:-1]
        base = base[:len(base) - (node.level - 1)] if node.level > 1 else base
        mod = (node.module or "").split(".") if node.module else []
        stem = "/".join(base + mod)
        cands = [stem + ".py", (stem + "/" if stem else "") + "__init__.py"]
        for a in node.names:
            sub = (stem + "/" if stem else "") + a.name
            cands += [sub + ".py", sub + "/__init__.py"]
        return {c for c in cands if c in repo.all}
    if isinstance(node, ast.Import):
        mods = [a.name for a in node.names]
    else:
        mods = [f"{node.module}.{a.name}" for a in node.names] + [node.module or ""]
    here = f.rpartition("/")[0]
    for m in mods:
        parts = [p for p in m.split(".") if p]
        for i in range(len(parts), 0, -1):
            name = ".".join(parts[:i])
            cands = index.get(name)
            if not cands or name == "__main__":
                continue
            exact = {c for c in cands if (rooted or {}).get(c) == name}
            if exact:
                out |= exact
            elif i >= 2:  # a dotted name matched by its tail: namespace packages, sys.path tricks
                out |= cands
            else:  # a bare name: only a sibling module (a script importing its neighbour)
                out |= {c for c in cands if c.rpartition("/")[0] == here}
    return out


# --------------------------------------------------------------------------- JS/TS import graph

_JS_SPEC = re.compile(r"""(?:\bimport\s*(?:[^'"`;()]*?\bfrom\s*)?|\bexport\s+[^'"`;()]*?\bfrom\s*|\brequire\s*\(\s*"""
                      r"""|\bimport\s*\(\s*|\b(?:jest|vi)\.(?:mock|doMock|unmock|requireActual|importActual)\s*\(\s*)"""
                      r"""['"]([^'"\n]+)['"]""")
_JS_TRY = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts", ".vue", ".svelte", ".json")


def _json_loose(text: str):
    """JSON with // and /* */ comments and trailing commas (tsconfig)."""
    out, i, n, in_str = [], 0, len(text), False
    while i < n:
        ch = text[i]
        if in_str:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 1
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
            out.append(ch)
        elif text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
            continue
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        else:
            out.append(ch)
        i += 1
    try:
        return json.loads(re.sub(r",\s*([}\]])", r"\1", "".join(out)))
    except ValueError:
        return None


def _js_aliases(repo) -> list:
    """[(dir, prefix, [target dirs])] from tsconfig/jsconfig paths and baseUrl, plus the @/ and ~/ → src/ habit."""
    out = []
    for f in repo.existing:
        name = f.rpartition("/")[2]
        if not re.fullmatch(r"(tsconfig|jsconfig)[\w.-]*\.json", name):
            continue
        d = f.rpartition("/")[0]
        data = _json_loose(repo.text(f)) or {}
        co = data.get("compilerOptions") or {}
        base = os.path.normpath(os.path.join(d, co.get("baseUrl") or ".")).replace("\\", "/")
        base = "" if base == "." else base
        for key, targets in (co.get("paths") or {}).items():
            pre = key[:-1] if key.endswith("*") else key
            tdirs = [os.path.normpath(os.path.join(base, str(t).rstrip("*"))).replace("\\", "/") +
                     ("/" if str(t).endswith("/*") else "") for t in targets or []]
            out.append((d, pre, tdirs))
        if co.get("baseUrl"):
            out.append((d, "", [base + "/" if base else ""]))
    for r in repo.runners():
        if r["lang"] == "js":
            d = "" if r["root"] == "." else r["root"]
            src = (d + "/" if d else "") + "src/"
            out += [(d, "@/", [src]), (d, "~/", [src])]
    return out


def _js_candidates(repo, base: str) -> list:
    base = os.path.normpath(base).replace("\\", "/")
    out = [base] if base in repo.all else []
    stem, ext = os.path.splitext(base)
    if ext in (".js", ".jsx", ".mjs", ".cjs"):
        out += [stem + e for e in (".ts", ".tsx", ".mts", ".cts") if stem + e in repo.all]
    out += [base + e for e in _JS_TRY if base + e in repo.all]
    out += [base + "/index" + e for e in _JS_TRY if base + "/index" + e in repo.all]
    return out


def _js_graph(repo) -> dict:
    aliases = _js_aliases(repo)
    pkgs = {}
    for f in repo.existing:
        if f.rpartition("/")[2] == "package.json":
            name = (core.read_json(os.path.join(repo.top, f), {}) or {}).get("name")
            if name:
                pkgs[name] = f.rpartition("/")[0]
    rev = {}
    for f in repo.existing:
        if _lang(f) != "js":
            continue
        d = f.rpartition("/")[0]
        for spec in _JS_SPEC.findall(repo.text(f)):
            if spec.startswith("."):
                targets = _js_candidates(repo, os.path.join(d, spec))
            else:
                targets = []
                for adir, pre, tdirs in aliases:
                    if (adir == "" or f.startswith(adir + "/")) and pre and spec.startswith(pre):
                        for t in tdirs:
                            targets += _js_candidates(repo, t + spec[len(pre):])
                    elif (adir == "" or f.startswith(adir + "/")) and not pre:
                        targets += _js_candidates(repo, tdirs[0] + spec)
                pkg = next((n for n in pkgs if spec == n or spec.startswith(n + "/")), None)
                if pkg is not None:
                    targets.append("@pkg:" + pkgs[pkg])
            for t in targets:
                if t != f:
                    rev.setdefault(t, set()).add(f)
    return rev


# --------------------------------------------------------------------------- Go package graph

_GO_IMPORT = re.compile(r'(?m)^\s*import\s*(?:\((.*?)\)|((?:[\w.]+\s+)?"[^"]+"))', re.S)


def _go_graph(repo) -> dict:
    mods = {}
    for f in repo.existing:
        if f.rpartition("/")[2] == "go.mod":
            m = re.search(r"(?m)^\s*module\s+(\S+)", repo.text(f))
            if m:
                mods[m.group(1)] = f.rpartition("/")[0]
    rev = {}
    for f in repo.existing:
        if not f.endswith(".go"):
            continue
        d = f.rpartition("/")[0]
        for block, single in _GO_IMPORT.findall(repo.text(f)):
            for ip in re.findall(r'"([^"]+)"', block or single):
                mod = max((m for m in mods if ip == m or ip.startswith(m + "/")), key=len, default=None)
                if mod is None:
                    continue
                sub = ip[len(mod):].lstrip("/")
                target = "/".join(x for x in (mods[mod], sub) if x)
                if target != d:
                    rev.setdefault(target, set()).add(d)
    return rev


# --------------------------------------------------------------------------- dependents


def _closure(rev: dict, starts, extra=None) -> set:
    seen, todo = set(starts), list(starts)
    while todo:
        x = todo.pop()
        nxt = set(rev.get(x, ()))
        if extra:
            nxt |= extra(x)
        for y in nxt - seen:
            seen.add(y)
            todo.append(y)
    return seen


def _name_closure(repo, starts, lang) -> set:
    """Java/Kotlin/PHP: files that mention a changed class by its simple name, transitively."""
    files = repo.by_lang(lang)
    seen = set(starts)
    frontier = {_split(s)[2] for s in starts}
    used = set()
    while frontier:
        used |= frontier
        rx = re.compile(r"\b(?:" + "|".join(map(re.escape, sorted(frontier))) + r")\b")
        new = [f for f in files if f not in seen and rx.search(repo.text(f))]
        seen.update(new)
        frontier = {_split(f)[2] for f in new} - used
    return seen


def _dependents(repo, starts) -> set:
    """Every file that depends on one of `starts` through code the graphs can see (starts included)."""
    out = set(starts)
    by = {}
    for s in starts:
        by.setdefault(_lang(s), []).append(s)
    if by.get("py"):
        out |= _closure(repo.graph("py"), by["py"])
    if by.get("js"):
        rev = repo.graph("js")
        pkg_dirs = sorted({k[5:] for k in rev if k.startswith("@pkg:")})

        def via_pkg(x):
            return set().union(*[rev.get("@pkg:" + d, set()) for d in pkg_dirs if d == "" or x.startswith(d + "/")])

        out |= {x for x in _closure(rev, by["js"], via_pkg if pkg_dirs else None) if not x.startswith("@pkg:")}
    for lang in ("jvm", "php"):
        if by.get(lang):
            out |= _name_closure(repo, by[lang], lang)
    if by.get("go"):
        dirs = _closure(repo.graph("go"), {s.rpartition("/")[0] for s in by["go"]})
        out |= {f for f in repo.existing if f.endswith(".go") and f.rpartition("/")[0] in dirs}
    return out


_GENERIC = {"__init__.py", "__main__.py", "main.go", "doc.go", "index.js", "index.ts", "index.tsx", "index.jsx",
            "index.mjs", "index.vue", "mod.rs", "main.py", "app.py"}


def _distinctive(name: str) -> bool:
    stem, ext = os.path.splitext(name)
    return name not in _GENERIC and (len(name) >= 5 if ext else len(name) >= 4)


def _named_in(repo, name, among) -> set:
    """Files of `among` that contain `name` as a word-like token (an index once many names are asked)."""
    repo.lookups = getattr(repo, "lookups", 0) + 1
    if "." in name and (repo.lookups > 25 or "names" in repo._graphs):
        return set(repo.names().get(name, ())) & set(among)
    rx = re.compile(r"(?<![\w.-])" + re.escape(name) + r"(?![\w-])")
    return {f for f in among if name in repo.text(f) and rx.search(repo.text(f))}


def _uncommented(text, lang) -> str:
    """Source without its comments, and Python without its docstrings and any other string that stands alone as a
    statement: both are prose for a reader, and no code reads what they name. Python that does not parse keeps them,
    and so does Python with a carriage return that ends no line, where the parser and the tokenizer count other
    lines."""
    if lang != "py":
        return _js_code(text)  # the comments of JavaScript, Java, Kotlin, Go and PHP read alike
    if _UNSEEN_BREAK.search(text):
        return text
    try:
        gone = [(t.start, t.end) for t in tokenize.generate_tokens(io.StringIO(text).readline)
                if t.type == tokenize.COMMENT]
        tree = ast.parse(text)
    except (tokenize.TokenError, SyntaxError, ValueError):
        return text
    lines = io.StringIO(text).readlines()  # the lines the tokenizer counted

    def column(row, offset):  # the parser counts a column in bytes of UTF-8, the tokenizer in characters
        return len(lines[row - 1].encode("utf-8")[:offset].decode("utf-8", "ignore"))
    gone += [((n.lineno, column(n.lineno, n.col_offset)), (n.end_lineno, column(n.end_lineno, n.end_col_offset)))
             for n in ast.walk(tree) if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant) and
             isinstance(n.value.value, str)]
    for (row, a), (end, b) in sorted(gone, reverse=True):  # from the end: a removal moves no span before it
        lines[row - 1:end] = [lines[row - 1][:a] + "\n" * (end - row) + lines[end - 1][b:]]
    return "".join(lines)


def _referencing(repo, p) -> list:
    """Code files that name `p` (its basename) as a string: loaders, templates, fixtures. A document's name in a
    comment points a reader to it, and no code reads it there."""
    name = p.rpartition("/")[2]
    if not _distinctive(name):
        return []
    out = _named_in(repo, name, [f for f in repo.existing if _lang(f)]) - {p}
    if _is_doc(p):
        rx = re.compile(r"(?<![\w.-])" + re.escape(name) + r"(?![\w-])")
        out = {f for f in out if rx.search(_uncommented(repo.text(f), _lang(f)))}
    if (_lang(p) is None or _lang(p) == "js") and repo.by_lang("js"):
        out |= set(repo.graph("js").get(p, ()))
    return sorted(out)


def _convention(repo, p) -> set:
    _, name, stem, ext = _split(p)
    lang = _lang(p)
    names = set()
    if lang == "py":
        names = {f"test_{stem}.py", f"{stem}_test.py"}
    elif lang == "js":
        names = {f"{stem}.{k}{e}" for k in ("test", "spec") for e in JS_EXT}
    elif lang == "jvm":
        names = {f"{stem}{k}{e}" for k in ("Test", "Tests", "IT", "ITCase") for e in JVM_EXT} | \
                {f"Test{stem}{e}" for e in JVM_EXT}
    elif lang == "go":
        names = {f"{stem}_test.go"}
    elif lang == "php":
        names = {f"{stem}Test.php"}
    out = {t for t in repo.tests if t.rpartition("/")[2] in names}
    if lang == "js":
        out |= {t for t in repo.tests if "/__tests__/" in "/" + t and _split(t)[2] == stem}
    return out


def _mentions(repo, p) -> set:
    name = p.rpartition("/")[2]
    if not _distinctive(name):
        return set()
    return _named_in(repo, name, repo.tests) - {p}


def _root_of(repo, p) -> str:
    """The deepest runner root containing `p` ('.' when none or the top)."""
    roots = [r["root"] for r in repo.runners() if r["root"] != "." and _under(p, r["root"])]
    return max(roots, key=len) if roots else "."


def _mirrors(rel_dir: str) -> list:
    segs = [s for s in rel_dir.split("/") if s]
    out = []
    if "main" in segs and "src" in segs:
        i = segs.index("main")
        out.append("/".join(segs[:i] + ["test"] + segs[i + 1:]))
    for t in ("tests", "test", "spec", "__tests__"):
        out.append("/".join([t] + segs))
        if len(segs) > 1 and segs[0] in ("src", "lib", "app", "pkg", "internal"):
            out.append("/".join([t] + segs[1:]))
    return out


def _widen(repo, p, why):
    """No test maps to `p`: the tests that walk a folder holding it, else the tests of its directory or package, then
    its parents', up to its runner (all)."""
    walked = _walked_by(repo, p)
    if walked:
        return "some", walked, f"{why}: {len(walked)} test file(s) read the folder it is in", None
    root = _root_of(repo, p)
    rootd = "" if root == "." else root
    d = p.rpartition("/")[0]
    while d != rootd and (rootd == "" or d.startswith(rootd + "/")) and d:
        rel = d[len(rootd) + 1:] if rootd else d
        dirs = [d] + [(rootd + "/" if rootd else "") + m for m in _mirrors(rel)]
        sel = {t for t in repo.tests if any(t.startswith(x + "/") for x in dirs)}
        if sel:
            return "some", sel, f"{why}: widened to the tests under {d}/", None
        d = d.rpartition("/")[0]
    where = f"the tests of {root}/" if rootd else "all tests"
    return "all", set(), f"{why}: widened to {where}", root


# A test that walks a folder (Path.rglob/glob/iterdir/walk, os.walk/listdir/scandir, glob.glob) reads every file under
# it without importing one. The folder is the quoted path the test names on the line of the walk, written whole
# (os.walk('lib/devkit')) or joined with / ((ROOT / "lib" / "devkit").rglob("*.py")).
_TREE_WALK = re.compile(r"\.(?:r?glob|iterdir|walk)\(|\bos\.(?:walk|listdir|scandir)\(|\bglob\.i?glob\(")
_QUOTED_CHAIN = re.compile(r"""(?:(['"])[\w.-]+(?:/[\w.-]+)*\1\s*/\s*)*(['"])[\w.-]+(?:/[\w.-]+)*\2""")
_QUOTED = re.compile(r"""(['"])([\w./-]+)\1""")


def _tree_readers(repo) -> dict:
    """Test file -> the folders of this repository it walks (see _TREE_WALK); built once per repository."""
    if "trees" not in repo._graphs:
        dirs = set()
        for f in repo.existing:
            d = f.rpartition("/")[0]
            while d and d not in dirs:
                dirs.add(d)
                d = d.rpartition("/")[0]
        out = {}
        for t in repo.tests:
            text = repo.text(t)
            lines = [ln for ln in text.splitlines() if _TREE_WALK.search(ln)] if _TREE_WALK.search(text) else []
            if not lines:
                continue
            root = _root_of(repo, t)
            found = set()
            for m in _QUOTED_CHAIN.finditer("\n".join(lines)):  # the folder named on the walk's own line
                d = "/".join(q[1].strip("/") for q in _QUOTED.findall(m.group(0))).strip("/")
                for c in ((d, f"{root}/{d}") if root != "." else (d,)):
                    if c in dirs:
                        found.add(c)
            if found:
                out[t] = found
        repo._graphs["trees"] = out
    return repo._graphs["trees"]


def _walked_by(repo, p) -> set:
    """The tests that walk a folder containing `p` (_tree_readers)."""
    return {t for t, ds in _tree_readers(repo).items() if t != p and any(p.startswith(d + "/") for d in ds)}


def _quoted_by(repo, p) -> set:
    """The tests of the code files that name `p` by its whole path in quotes: a script that reads that file at run
    time (scripts/security_corpus.py quotes reviewed lines of lib/devkit/state.py), and tests that quote it."""
    quoters = [f for f in repo.existing if f != p and _lang(f) and (f"'{p}'" in repo.text(f) or f'"{p}"' in repo.text(f))]
    out = {t for t in _dependents(repo, quoters) if t in repo.tests}
    for f in quoters:
        out |= _mentions(repo, f)
    return out - {p}


def _one(repo, p):
    """-> (mode, tests, why, scope) for one changed file, with the tests that walk a folder holding it."""
    mode, sel, why, scope = _one_file(repo, p)
    if mode == "all":
        return mode, sel, why, scope
    walked = _walked_by(repo, p) - sel
    if not walked:
        return mode, sel, why, scope
    note = f"{len(walked)} test file(s) read the folder it is in"
    if mode == "some" and sel:
        return "some", sel | walked, f"{why}; {note}", scope
    return "some", walked, note, None  # what nothing else selected, or a doc's "no tests", is these tests


def _one_file(repo, p):
    """-> (mode, tests, why, scope) for one changed file."""
    g = _global_reason(p)
    d = p.rpartition("/")[0]
    if g and p.endswith(".py") and p.rpartition("/")[2] != "conftest.py" and \
            (d + "/__init__.py" if d else "__init__.py") in repo.all:
        g = None  # setup.py, noxfile.py inside a package: a module like any other
    if g:
        return "all", set(), f"{g}: every test can depend on it", _root_of(repo, p)
    if repo.is_test(p):
        if repo.runnable(p):
            return ("some", {p}, "test file", None) if p in repo.ex else ("some", set(), "deleted test file", None)
        if p in repo.ex and _node_script(repo, repo.runners(), p):  # a plain script node --test runs as a test
            return "some", {p}, "test script", None
        if _lang(p):
            sel = {t for t in _dependents(repo, [p]) if t in repo.tests}
            return ("some", sel, f"test helper used by {len(sel)} test file(s)", None) if sel else \
                _widen(repo, p, "test helper")
        refs = _referencing(repo, p)
        sel = {t for t in _dependents(repo, refs) if t in repo.tests} if refs else set()
        return ("some", sel, f"test data read by {refs[0]}", None) if sel else _widen(repo, p, "test data")
    if _tool_config(p):
        return "some", set(), "tool configuration (lint, format, release): runs no tests", None
    if _is_doc(p):
        refs = [] if _conventional_doc(p) else _referencing(repo, p)
        sel = {t for t in _dependents(repo, refs) if t in repo.tests} if refs else set()
        if sel:
            return "some", sel, f"read by {refs[0]}", None
        return "none", set(), "docs: no tests", None
    if _lang(p):
        sel = {t for t in _dependents(repo, [p]) if t in repo.tests} | _convention(repo, p) | _mentions(repo, p) | \
            _quoted_by(repo, p)
        sel.discard(p)
        if sel:
            return "some", sel, f"{len(sel)} test file(s) depend on it", None
        return _widen(repo, p, "no test imports or names it")
    refs = _referencing(repo, p)
    sel = {t for t in _dependents(repo, refs) if t in repo.tests} if refs else set()
    if sel:
        return "some", sel, f"read by {refs[0]}", None
    return _widen(repo, p, "nothing references it by name")


def blast_radius(top, changed) -> dict:
    """-> {"mode": "none"|"some"|"all", "tests": [...], "reasons": [[file, why], ...], "all_roots": [...]}.

    "all" when a global file changed (the reasons name it first; `all_roots` says which runner roots, '.' = every
    runner); "none" when only docs changed; otherwise the test files the changes can affect. Never narrows on doubt."""
    top = str(top)
    changed = sorted({(c[2:] if c.startswith("./") else c).replace("\\", "/") for c in changed or [] if c})
    if not changed:
        return {"mode": "none", "tests": [], "reasons": [], "all_roots": [], "by_file": {}}
    repo = _Repo(top, extra=changed)
    tests, firsts, rest, roots = set(), [], [], []
    modes, by_file = set(), {}
    for p in changed:
        mode, sel, why, scope = _one(repo, p)
        modes.add(mode)
        tests |= sel
        by_file[p] = sorted(sel)
        (firsts if mode == "all" else rest).append([p, why])
        if mode == "all" and scope not in roots:
            roots.append(scope)
    mode = "all" if "all" in modes else "some" if "some" in modes else "none"
    if "." in roots:
        roots = ["."]
    return {"mode": mode, "tests": sorted(tests), "reasons": firsts + rest, "all_roots": roots, "by_file": by_file}


# --------------------------------------------------------------------------- commands


def _toml_strings(text, sections, key):
    """The string or array of strings of `key` in the first of TOML `sections` of `text` that has it, or None. Enough
    TOML for pytest's testpaths and python_files on every Python devkit runs on (tomllib needs 3.11)."""
    for section in sections:
        m = re.search(r"(?m)^\[" + re.escape(section) + r"\][ \t]*(?:#.*)?$", text)
        if not m:
            continue
        body = re.split(r"(?m)^\[", text[m.end():], maxsplit=1)[0]
        v = re.search(r"(?m)^[ \t]*" + re.escape(key) + r"""[ \t]*=[ \t]*(\[(?:[^]"'#]|"[^"\n]*"|'[^'\n]*'|#[^\n]*)*\]"""
                      r"""|"[^"\n]*"|'[^'\n]*')""", body)
        if v:
            return [a or b for a, b, comment in re.findall(r"""("[^"\n]*")|('[^'\n]*')|(#[^\n]*)""", v.group(1))
                    if not comment for a, b in [(a[1:-1], b[1:-1])]]
    return None


def _ini_strings(text, section, key):
    """The whitespace-separated values of `key` in INI `section` of `text` (pytest.ini, tox.ini, setup.cfg), or
    None."""
    import configparser
    cp = configparser.RawConfigParser(strict=False)
    try:
        cp.read_string(text)
    except configparser.Error:
        return None
    return cp.get(section, key).split() if cp.has_option(section, key) else None


def _pytest_config(top, d):
    """The pytest configuration in folder `d` (relative to `top`), from the first file pytest reads there ->
    (d, [testpaths that exist] or None, [python_files] or None), or None when `d` has none. pytest collects from its
    folder when no testpath exists, so testpaths that match nothing count as none."""
    here = os.path.join(top, d) if d else top
    for name, section in _PYTEST_CONFIGS:
        path = os.path.join(here, name)
        text = _read(path)
        if not (os.path.isfile(path) and (not section or section in text)):  # pytest.ini counts even when empty
            continue
        if name == "pyproject.toml":
            pick = lambda k: _toml_strings(text, ("tool.pytest.ini_options", "tool.pytest"), k)  # noqa: E731
        else:
            ini = "tool:pytest" if name == "setup.cfg" else "pytest"
            pick = lambda k: _ini_strings(text, ini, k)  # noqa: E731
        testpaths = [re.sub(r"^(?:\./)+", "", t.replace("\\", "/")).strip("/") for t in pick("testpaths") or ()]
        if "" in testpaths or "." in testpaths or not any(glob.glob(os.path.join(here, t)) for t in testpaths):
            testpaths = None
        return d, testpaths, pick("python_files")
    return None


def _pytest_collects(rules, f) -> bool:
    """Whether pytest, run with no file arguments, collects test file `f` (relative to the top) under `rules`
    (_pytest_config): inside one of its testpaths (shell patterns allowed), named as one of its python_files."""
    if not rules:
        return True
    base, testpaths, python_files = rules
    rel = f[len(base) + 1:] if base else f
    name = rel.rpartition("/")[2]
    if python_files and not any(fnmatch.fnmatch(name, pat) if "/" not in pat else
                                fnmatch.fnmatch(rel, pat) or fnmatch.fnmatch(rel, "*/" + pat) for pat in python_files):
        return False
    if testpaths:
        parts = rel.split("/")
        heads = ["/".join(parts[:i]) for i in range(1, len(parts) + 1)]  # app, app/x, app/x/test_y.py
        return any(fnmatch.fnmatch(h, t) for t in testpaths for h in heads)
    return True


def _rootdir(top, runner) -> str:
    """The folder the runner's command runs in, which its file arguments and ids start from: its own (`root`), or the
    one above it whose pytest runs its tests (`run_from`, _pytest_above)."""
    root = runner.get("run_from") or runner["root"]
    return top if root in (".", "") else os.path.join(top, root)


def _pytest_rootdir(top, folder) -> str:
    """The folder pytest names its tests from (its rootdir) when it runs in `folder`: the nearest one up to the top
    that configures pytest, else `folder`. A JUnit report names a test from there, wherever the command ran."""
    top, d = os.path.normpath(str(top)), os.path.normpath(str(folder))
    while d == top or d.startswith(top + os.sep):
        if _pytest_config(d, ""):
            return d
        if d == top:
            break
        d = os.path.dirname(d)
    return str(folder)


def _pytest_exec(top, runner) -> list:
    """The runner's pytest command as it runs in _rootdir: `uv run` there still takes the package's environment."""
    ex = list(runner.get("exec") or [])
    if runner.get("run_from") and ex[:2] == ["uv", "run"]:
        ex[2:2] = ["--project", os.path.relpath(os.path.join(top, runner["root"]), _rootdir(top, runner))]
    return ex


def _pytest_suite(top, runner) -> list:
    """The arguments of the runner's whole pytest suite: none in its own folder; run from a folder above, the package's
    folder, or the testpaths inside it."""
    if not runner.get("run_from"):
        return []
    here = _rootdir(top, runner)
    mine = os.path.relpath(os.path.join(top, runner["root"]), here).replace("\\", "/")
    paths = [os.path.relpath(p, here).replace("\\", "/") for t in (_pytest_config(here, "") or ("", None, None))[1] or ()
             for p in sorted(glob.glob(os.path.join(here, t)))]
    inside = [p for p in dict.fromkeys(paths) if _under(p, mine)]
    return [mine] if not inside or any(_under(mine, p) for p in paths) else inside


def _pytest_arg(top, runner, i) -> str:
    """A test id as an argument of the runner's pytest. A module that did not load is recorded by its file, relative to
    the top, and the command may run in another folder."""
    return _rel(top, runner, _id(i)) if isinstance(i, dict) and i.get("file") == _id(i) else _id(i)


def _rel(top, runner, f) -> str:
    return os.path.relpath(os.path.join(top, f), _rootdir(top, runner)).replace("\\", "/")


def _id(x):
    return x["id"] if isinstance(x, dict) else str(x)


def _jvm_class(relpath: str) -> str:
    """src/test/java/com/acme/FooTest.java → com.acme.FooTest."""
    p = relpath.replace("\\", "/")
    m = re.search(r"(?:^|/)src/[^/]+/(?:java|kotlin|groovy|scala)/(.+)\.\w+$", p)
    return (m.group(1) if m else os.path.splitext(p)[0].rsplit("/", 1)[-1]).replace("/", ".")


def _gradle_project(top, runner, f) -> str:
    """The Gradle project path (:api, '' for the root) that owns file `f` (relative to the top)."""
    root = _rootdir(top, runner)
    d = os.path.dirname(os.path.join(top, f))
    while os.path.abspath(d).startswith(os.path.abspath(root)) and os.path.abspath(d) != os.path.abspath(root):
        if any(os.path.exists(os.path.join(d, b)) for b in ("build.gradle", "build.gradle.kts")):
            return ":" + os.path.relpath(d, root).replace(os.sep, ":")
        d = os.path.dirname(d)
    return ""


def build_command(top, runner, files=(), ids=(), report=None, related=(), all_=False) -> dict:
    """The runner command for a selection: test `files` (relative to the top), runner `ids` (or failure dicts),
    `related` source files (jest --findRelatedTests / vitest related) or everything (`all_`).
    -> {"argv", "cwd", "env", "report"}."""
    top = str(top)
    name, ex = runner["name"], list(runner["exec"])
    files, ids, related = list(files), list(ids), list(related)
    rel = [_rel(top, runner, f) for f in files]
    env, names, only = {}, [], ""
    if name == "pytest":  # the whole suite leaves out the nested Python projects, which their own runners run
        mine = os.path.join(top, runner["root"])
        argv = _pytest_exec(top, runner) + ["-q"] + ([f"--junitxml={report}"] if report else []) + \
            ([f"--ignore={os.path.relpath(os.path.join(mine, n), _rootdir(top, runner))}"
              for n in runner.get("nested", ())] + _pytest_suite(top, runner) if all_ else
             rel + [_pytest_arg(top, runner, i) for i in ids])
    elif name == "unittest":
        start = runner.get("start") or "."
        sdir = os.path.join(_rootdir(top, runner), start)
        env["PYTHONPATH"] = os.pathsep.join([os.path.normpath(sdir)] + [p for p in [os.environ.get("PYTHONPATH")] if p])
        if all_:
            argv = ex + ["discover", "-v", "-s", start] + (["-t", "."] if runner.get("package") else [])
        else:
            names = [_ut_module(runner, r) for r in rel] + [_ut_name(runner, _id(i)) for i in ids]
            argv = ex + ["-v"] + names
    elif name == "jest":
        argv = ex + ["--ci", "--json"] + ([f"--outputFile={report}"] if report else [])
        if related:
            argv += ["--findRelatedTests"] + [_rel(top, runner, f) for f in related]
        elif not all_:
            argv += rel + sorted({_rel(top, runner, _id(i).split("::")[0]) for i in ids})
    elif name == "vitest":
        out = ["--reporter=default", "--reporter=json"] + ([f"--outputFile.json={report}"] if report else [])
        if related:
            argv = ex + ["related", "--run"] + out + [_rel(top, runner, f) for f in related]
        else:
            argv = ex + ["run"] + out + ([] if all_ else rel + sorted({_rel(top, runner, _id(i).split("::")[0])
                                                                        for i in ids}))
    elif name == "node":  # readable output on stdout, the JUnit report in a file; the whole suite is the script's
        out = ["--test-reporter=spec", "--test-reporter-destination=stdout", "--test-reporter=junit",
               f"--test-reporter-destination={report}"] if report else []
        picked = [] if all_ else rel + sorted({_rel(top, runner, _id(i).split("::")[0]) for i in ids} - set(rel))
        argv = ex + out + (list(runner.get("suite") or []) if all_ else picked)
        if len(picked) == 1:  # Node before 24 names no file in its JUnit cases: the one file run is theirs
            only = os.path.join(_rootdir(top, runner), picked[0])
    elif name == "playwright":  # file arguments filter the specs; the JUnit report goes to the file its variable names
        if report:
            env["PLAYWRIGHT_JUNIT_OUTPUT_FILE"] = env["PLAYWRIGHT_JUNIT_OUTPUT_NAME"] = report
        argv = ex + ["--reporter=list,junit" if report else "--reporter=list"]
        if not all_:
            argv += rel + sorted({_rel(top, runner, _id(i).split("::")[0]) for i in ids} - set(rel))
            titles = [_id(i).split("::", 1)[1].rsplit(" › ", 1)[-1] for i in ids if "::" in _id(i)]
            if titles and not rel:  # a recorded failure reruns by its title
                argv += ["--grep", "|".join(_js_regex(t) for t in dict.fromkeys(titles))]
    elif name == "ng":  # the Angular unit-test builder, its Vitest runner's JSON report in a file
        env["NG_CLI_ANALYTICS"] = "false"
        argv = ex + ["--watch=false"] + (["--reporters=default", "--reporters=json", f"--output-file={report}"]
                                         if report else [])
        if not all_:
            for f in rel + sorted({_rel(top, runner, _id(i).split("::")[0]) for i in ids} - set(rel)):
                argv += ["--include", f]
            full = [_id(i).split("::", 1)[1] for i in ids if "::" in _id(i)]
            if full and not rel:  # a recorded failure reruns by its full name
                argv += ["--filter", "|".join(_js_regex(n) for n in dict.fromkeys(full))]
    elif name == "maven":
        if runner.get("argv"):  # a CI step's own command: keep its goals and flags, add the selection
            ex = list(runner["argv"])
        if all_:
            argv = ex if runner.get("argv") else ex + ["-B", "verify"]
        else:
            names = [os.path.splitext(r.rsplit("/", 1)[-1])[0] for r in rel] + [_id(i) for i in ids]
            names = list(dict.fromkeys(names))
            its = [n for n in names if re.search(r"(IT|ITCase)(#|$)", n)]
            units = [n for n in names if n not in its]
            goal = [] if runner.get("argv") else ["-B", "verify"]
            if its:
                argv = ex + goal + ["-Dtest=" + (",".join(units) or "NoUnitTestsSelected_devkit"),
                             "-Dit.test=" + ",".join(its), "-Dsurefire.failIfNoSpecifiedTests=false",
                             "-Dfailsafe.failIfNoSpecifiedTests=false"]
            else:
                goal = [] if runner.get("argv") else ["-B", "test"]
                argv = ex + goal + ["-Dtest=" + ",".join(units), "-Dsurefire.failIfNoSpecifiedTests=false"]
    elif name == "gradle":
        if all_:
            argv = ex + ["test"]
        else:
            groups = {}
            for f, r in zip(files, rel):
                groups.setdefault(_gradle_project(top, runner, f), []).append(_jvm_class(r))
            for i in ids:
                f = i.get("file") if isinstance(i, dict) else None
                proj = _gradle_project(top, runner, f) if f else None
                groups.setdefault(proj, []).append(_id(i))
            argv = list(ex)
            for proj, filters in groups.items():
                argv.append("test" if proj is None else f"{proj}:test")
                for flt in dict.fromkeys(filters):
                    argv += ["--tests", flt]
    elif name == "go":
        argv = ex + ["-json"]
        if all_:
            argv.append("./...")
        else:
            dirs = {("./" + os.path.dirname(r)) if os.path.dirname(r) else "." for r in rel}
            tests = []
            for i in ids:
                d, _, t = _id(i).partition(":")
                d = _rel(top, runner, d) if d else "."
                dirs.add("./" + d if d != "." else ".")
                tests.append(t.split("/")[0] if t else None)
            if tests and None not in tests:
                argv += ["-run", "^(" + "|".join(dict.fromkeys(tests)) + ")$"]
            argv += sorted(dirs)
    elif name in ("phpunit", "pest"):
        argv = ex + (["--log-junit", report] if report else [])
        if not all_:
            if len(rel) == 1 and not ids:
                argv.append(rel[0])
            else:
                pats = [os.path.splitext(r.rsplit("/", 1)[-1])[0] for r in rel]
                pats += [_id(i).rsplit("\\", 1)[-1] for i in ids]
                argv += ["--filter", "(" + "|".join(dict.fromkeys(pats)) + ")"]
    else:
        raise ValueError(f"unknown runner {name}")
    return {"argv": argv, "cwd": _rootdir(top, runner), "env": env, "report": report, "names": names, "only": only}


# --------------------------------------------------------------------------- results


def _js_regex(text: str) -> str:
    """`text` as a JavaScript regular expression that matches it literally."""
    return re.sub(r"[.*+?^${}()|[\]\\/]", lambda m: "\\" + m.group(0), text)


def _pytest_module(rootdir, rel) -> str:
    """The name pytest's default import mode imports test file `rel` (relative to `rootdir`) by: its file name, after
    the names of the packages (folders with an __init__.py) that hold it."""
    parts = rel.replace("\\", "/").split("/")
    i = len(parts) - 1
    while i > 0 and os.path.isfile(os.path.join(rootdir, *parts[:i], "__init__.py")):
        i -= 1
    return ".".join(parts[i:-1] + [re.sub(r"\.py$", "", parts[-1])])


_IMPORTLIB = re.compile(r"--import-mode(?:=|[\s\"',]+)importlib\b")
# pytest's configuration files in the order it picks the first one, each with the section that makes it pytest's
_PYTEST_CONFIGS = (("pytest.ini", ""), (".pytest.ini", ""), ("pyproject.toml", "[tool.pytest"), ("tox.ini", "[pytest]"),
                   ("setup.cfg", "[tool:pytest]"))


def _pytest_importlib(top, runner, env=None) -> bool:
    """Does pytest import this runner's tests in importlib mode: on its command, in PYTEST_ADDOPTS, or in the addopts
    of the configuration file pytest reads (the first of pytest.ini, .pytest.ini, pyproject.toml, tox.ini and
    setup.cfg that configures pytest, in the runner's folder or the nearest one above it that has one)?"""
    if _IMPORTLIB.search(" ".join(str(x) for x in runner.get("exec") or ())) or \
            _IMPORTLIB.search((env or {}).get("PYTEST_ADDOPTS") or os.environ.get("PYTEST_ADDOPTS") or ""):
        return True
    root = _pytest_rootdir(top, _rootdir(top, runner))
    for name, section in _PYTEST_CONFIGS:
        text = _read(os.path.join(root, name))
        if text and (not section or section in text):
            return bool(_IMPORTLIB.search(text))
    return False


def _pytest_buckets(top, runner, files, ids) -> list:
    """Test files (relative to the top) and node ids -> [(files, ids)], as few sets as possible in which no two test
    files share the name pytest imports them by."""
    rootdir = _rootdir(top, runner)
    buckets = []  # [({module name: its file}, files, ids)]
    for kind, item, rel in [("f", f, _rel(top, runner, f)) for f in files] + \
                           [("i", i, _pytest_arg(top, runner, i).split("::")[0]) for i in ids]:
        mod = _pytest_module(rootdir, rel)
        b = next((b for b in buckets if b[0].get(mod, rel) == rel), None)
        if b is None:
            b = ({}, [], [])
            buckets.append(b)
        b[0][mod] = rel
        (b[1] if kind == "f" else b[2]).append(item)
    return [(fs, i_s) for _, fs, i_s in buckets]


def _case(id_, file, line, status, message="", secs=0.0, name=""):
    return {"id": id_, "file": file, "line": line, "status": status, "message": (message or "")[:300],
            "secs": round(float(secs or 0), 3), "name": name or id_}


# an assertion failure as each runner words it: an AssertionError (Python, node:assert, chai and vitest), pytest's
# rewritten assert, pytest's own Failed (pytest.raises or pytest.warns that saw nothing, pytest.fail; never one that
# says Timeout, as pytest-timeout's "Failed: Timeout >1.0s" and "Failed: Timeout (>1.0s) from pytest-timeout." do,
# which check nothing of the test), an expect of jest or Playwright (a timed-out one too, and jest's
# expect.assertions(n) and expect.hasAssertions() that counted too few), JUnit 5's AssertionFailedError
_ASSERTION = re.compile(r"(?:E\s+)?(?:(?:[\w.]+\.)?(?:AssertionError|AssertionFailedError|JestAssertionError)\b|"
                        r"(?:_pytest\.outcomes\.)?Failed:(?!\s*Timeout\b)|assert\b|(?:Error:\s*)?"
                        r"(?:Timed out \d+ms waiting for )?expect(?:\.\w+)*\()")
_RAISED = re.compile(r"(?:E\s+)?([A-Za-z_$][\w$.]*?)(?:\s*\[[^\]\n]*\])?:(?:\s|$)")


def _failure_of(message, error=False) -> str:
    """What a failed case's message says it failed on (a case's "failure"): "assertion" for an assertion failure, else
    the name of what it raised as the message opens with it (TypeError, json.decoder.JSONDecodeError), or "an error"
    when it names none. `error`: the runner reported an error rather than a failure, which is never an assertion."""
    msg = ui.ANSI_RE.sub("", message or "").strip()
    if _ASSERTION.match(msg) and not error:
        return "assertion"
    m = _RAISED.match(msg)
    return m.group(1) if m and m.group(1) not in ("AssertionError", "assert") else "an error"


def _relto(top, path) -> str:
    if not path:
        return ""
    p = str(path)
    if os.path.isabs(p):
        try:
            r = os.path.relpath(os.path.realpath(p), os.path.realpath(top))
        except ValueError:
            return p
        return p if r.startswith("..") else r.replace("\\", "/")
    return os.path.normpath(p).replace("\\", "/")


def _first_line(text: str, skip=()) -> str:
    for ln in (text or "").splitlines():
        ln = ui.ANSI_RE.sub("", ln).strip()
        if ln and ln not in skip:
            return ln
    return ""


def _defined(path, name) -> bool:
    """Whether Python file `path` defines a function or method `name` in its own text."""
    return bool(name.isidentifier() and re.search(rf"(?m)^[ \t]*(?:async[ \t]+)?def {name}[ \t]*\(", _read(path)))


def _pytest_around(body, name, path) -> bool:
    """A failure pytest reports for the test itself though none of its frames is the test's: pytest runs a TestCase's
    setUp, tearDown and cleanups inside the call. The traceback names each frame's function (its `def` line, or `in
    name`); without one (--tb=line), or when the file does not define the test, nothing is known."""
    names = {next(g for g in m if g) for m in re.findall(
        r"(?m)^\s*(?:async )?def (\w+)\(|^\S+:\d+: in (\w+)$|^[\s|]*File \".+\", line \d+, in (\w+)$", body or "")}
    bare = name.split("[")[0]
    return bool(names) and bare not in names and _defined(path, bare)


_JS_FRAME = re.compile(r"\s*at (?:async )?(?:([^\n()]*?) \()?(?:async )?(?:file://)?(/[^\n()]+?):(\d+):(\d+)\)?\s*$")
_JS_HOOK_CALL = re.compile(r"(?<![\w$])(?:before|after)(?:Each|All)\s*\(")


def _js_in_hook(said, top) -> bool:
    """Whether every error in a JavaScript or TypeScript failure's text happened in a hook (beforeEach, afterAll, …):
    the outermost frame of its stack in the project's own files is inside a hook's call, or is a function that a hook
    takes by its name. A stack with no such frame says nothing, and counts as the test's."""
    real_top, stacks, last = os.path.realpath(str(top)), [], None
    for ln in ui.ANSI_RE.sub("", said or "").splitlines():
        m = _JS_FRAME.match(ln)
        if not m:
            last = None if ln.strip() else last
            continue
        if last is None:
            last = []
            stacks.append(last)
        path = os.path.realpath(m.group(2))
        if path.startswith(real_top + os.sep) and "/node_modules/" not in path and os.path.isfile(path):
            last.append((path, int(m.group(3)), int(m.group(4)), m.group(1) or ""))
    ends = [x[-1] for x in stacks if x]

    def hooked(path, line, col, name):
        text = _read(path)
        masked, starts = _js_mask(text), _line_starts(text)
        at = starts[line - 1] + col - 1 if 0 < line <= len(starts) else -1
        if any(m.start() <= at <= _js_close(masked, m.end() - 1) for m in _JS_HOOK_CALL.finditer(masked)):
            return True
        name = re.split(r"[.\s]", name.strip())[-1]
        return bool(name) and any(re.match(rf"\s*{re.escape(name)}\s*[,)]", masked[m.end():m.end() + 200])
                                  for m in _JS_HOOK_CALL.finditer(masked))
    return bool(ends) and all(hooked(*x) for x in ends)


_JVM_HOOK = r"@(?:Before|After)(?:Each|All|Class|Method)?\b(?!\w)[^;{}]*?"


def _jvm_in_hook(body, test, base, top) -> bool:
    """Whether a JUnit failure happened in a method the framework calls around the test: the outermost frame of its
    stack in the project's classes is no frame of the test method, and its source marks that method @BeforeEach,
    @AfterEach, @BeforeAll, @AfterAll (JUnit 4: @Before, @After, @BeforeClass, @AfterClass)."""
    stack = re.split(r"(?m)^\s*(?:Caused by|Suppressed): ", body or "")[0]
    found = None
    for cls, method, src in re.findall(r"(?m)^\s*at (?:\S*/)?(\S+)\.([^.()\n]+)\(([^():\n]+):\d+\)", stack):
        path = os.path.join(top, _jvm_file(cls, base, top, os.path.splitext(src)[1]))
        if os.path.isfile(path):
            found = re.sub(r"^lambda\$(.+)\$\d+$", r"\1", method), path
    if not found or found[0] == test:
        return False
    return bool(re.search(_JVM_HOOK + r"[\s`]" + re.escape(found[0]) + r"`?\s*\(", _read(found[1])))


def _pytest_file(parts, base, top, home) -> tuple:
    """The test file a dotted name of pytest's JUnit report starts with -> (its path relative to `base`, the folder
    the command ran in, how many of `parts` name it), or None. The name starts at pytest's rootdir (`home`), which is
    a folder above `base` when the configuration is there: read from `base`, `packages/a/tests/…` would double."""
    for root in dict.fromkeys((home, str(base), str(top))):
        for i in range(len(parts), 0, -1):
            path = os.path.join(root, *parts[:i]) + ".py"
            if os.path.isfile(path):
                return os.path.relpath(path, base).replace("\\", "/"), i
    return None


def _pytest_id(cls: str, name: str, base: str, top: str, home: str):
    parts = cls.split(".") if cls else []
    hit = _pytest_file(parts, base, top, home)
    if hit:
        return "::".join([hit[0]] + parts[hit[1]:] + [name]), _relto(top, os.path.join(base, hit[0]))
    guess = "/".join(parts) + ".py" if parts else ""
    return "::".join([x for x in [guess, name] if x]), _relto(top, os.path.join(base, guess)) if guess else ""


def _jvm_file(cls: str, base: str, top: str, ext_hint: str = "") -> str:
    outer = cls.split("$")[0]
    rel = outer.replace(".", "/")
    exts = sorted((".java", ".kt", ".groovy", ".scala"), key=lambda e: e != ext_hint)
    for ext in exts:
        for src in ("src/test/java", "src/test/kotlin", "src/test/groovy", "src/test/scala",
                    "src/integrationTest/java", "src/integrationTest/kotlin"):
            cand = os.path.join(base, src, rel + ext)
            if os.path.exists(cand):
                return _relto(top, cand)
    return rel + ".java"


# What XML allows before the root element besides a document type declaration: a byte order mark, then whitespace, the
# XML declaration, processing instructions, and comments
_XML_PROLOG = re.compile(r"\ufeff?(?:\s+|<\?.*?\?>|<!--.*?-->)*", re.S)


def _junit_root(text):
    """The root element of a JUnit XML report, or None. A report never declares a document type, and the entities of
    one would expand while it is read (external entities, billion laughs): a declaration anywhere in the prolog, after
    comments of any length, refuses the report. `<!DOCTYPE` in a failure's text, after the prolog, is only text."""
    text = text.decode("utf-8", "replace") if isinstance(text, bytes) else (text or "")
    if text.startswith("<!", _XML_PROLOG.match(text).end()):
        return None
    try:
        return ET.fromstring(text)
    except ET.ParseError:
        return None


def parse_junit(text, top, base, runner) -> list:
    """JUnit XML (pytest --junitxml, surefire/failsafe, gradle test-results, phpunit --log-junit) -> cases."""
    root = _junit_root(text)
    if root is None:
        return []
    out = []
    home = _pytest_rootdir(top, base) if runner == "pytest" else ""  # the folder its names start from
    for tc in root.iter("testcase"):
        name = tc.get("name") or ""
        cls = tc.get("classname") or tc.get("class") or ""
        bad = tc.find("failure")
        bad = bad if bad is not None else tc.find("error")
        status = "failed" if bad is not None else "skipped" if tc.find("skipped") is not None else "passed"
        body = (bad.text or "") if bad is not None else ""
        msg = _first_line(bad.get("message") or "") if bad is not None else ""
        line = None
        module = _pytest_file(name.split("."), base, top, home) if runner == "pytest" and not cls and bad is not None \
            and name else None
        unloaded = bool(module and module[1] == len(name.split(".")))
        if unloaded:
            # a module pytest could not collect: no class, named by its dotted module; the error is in the body
            file = _relto(top, os.path.join(base, module[0]))
            id_ = file
            hits = re.findall(r"(?m)^(\S+?\.py):(\d+):", body)
            pick = [h for h in hits if file.endswith(re.sub(r"^(?:\./)+", "", h[0]))]
            line = int(pick[-1][1]) if pick else None
            errs = re.findall(r"(?m)^E\s+(\S.*)$", body)
            msg = errs[-1].strip() if errs else msg
        elif runner == "pytest":
            id_, file = _pytest_id(cls, name, base, top, home)
            if tc.get("file"):
                file = _relto(top, os.path.join(home, tc.get("file")))
            hits = re.findall(r"(?m)^(\S+?\.py):(\d+):", body)
            pick = [h for h in hits if file.endswith(re.sub(r"^(?:\./)+", "", h[0]))] or hits
            line = int(pick[-1][1]) if pick else (int(tc.get("line")) + 1 if tc.get("line", "").isdigit() else None)
        elif runner in ("maven", "gradle"):
            meth = re.sub(r"\(.*$", "", name)
            if bad is not None and meth in ("", "initializationError", "executionError"):
                meth = ""  # the class itself: its @BeforeAll failed, and no test of it ran
            id_ = cls if not meth and bad is not None else f"{cls}#{meth}" if runner == "maven" else f"{cls}.{meth}"
            simple = cls.split(".")[-1].split("$")[0]
            m = re.search(r"\(" + re.escape(simple) + r"(\.(?:java|kt|groovy|scala)):(\d+)\)", body)
            file = _jvm_file(cls, base, top, m.group(1) if m else "")
            line = int(m.group(2)) if m else None
        else:  # phpunit, pest
            klass = tc.get("class") or cls.replace(".", "\\")
            id_ = f"{klass}::{name}"
            fabs = tc.get("file") or ""
            file = _relto(top, fabs)
            hits = re.findall(re.escape(fabs) + r":(\d+)", body) if fabs else []
            line = int(hits[-1]) if hits else (int(tc.get("line")) if (tc.get("line") or "").isdigit() else None)
            if not msg:
                msg = _first_line(re.sub(re.escape(fabs) + r":\d+", "", body) if fabs else body, skip=(id_,))
        if bad is not None and not msg:
            msg = _first_line(body)
        out.append(_case(id_, file, line, status, msg, tc.get("time") or 0, name))
        if unloaded:
            out[-1]["unloaded"] = True  # the file did not load, so none of its tests ran (_load_failures)
        if bad is not None:
            out[-1]["failure"] = _failure_of(msg, error=bad.tag == "error")
            if runner in ("maven", "gradle") and re.search(r"(?:Assertion\w*Error|MultipleFailuresError|ComparisonFailure)$",
                                                           bad.get("type") or ""):
                out[-1]["failure"] = "assertion"  # its message is the assertion's own words, the class is beside it
            if runner == "pytest" and not module and (
                    bad.tag == "error" or _pytest_around(body, name, os.path.join(top, file))) or \
                    runner in ("maven", "gradle") and _jvm_in_hook(body, meth, base, top):
                out[-1]["stopped"] = "setup"  # pytest's error is a fixture's, in setup or teardown: never the body's
    return out


def parse_playwright_junit(text, top, base, runner) -> list:
    """Playwright's JUnit report -> cases. A case's classname is its file relative to the testDir it was found in, its
    name the describe titles and the test's title joined by ' › '; the file is the one of the runner's test folders
    (`base`, the config's folder, without one) that holds it."""
    root = _junit_root(text)
    if root is None:
        return []
    dirs = [os.path.join(top, c) for c in runner.get("claims") or ()] or [base]
    out = []
    for tc in root.iter("testcase"):
        name, cls = tc.get("name") or "", tc.get("classname") or ""
        fabs = next((p for p in (os.path.join(d, cls) for d in dirs) if os.path.isfile(p)), os.path.join(dirs[0], cls))
        file = _relto(top, fabs)
        bad = tc.find("failure")
        bad = bad if bad is not None else tc.find("error")
        status = "failed" if bad is not None else "skipped" if tc.find("skipped") is not None else "passed"
        body = (bad.text or "") if bad is not None else ""
        hits = re.findall(re.escape(fabs) + r":(\d+):\d+", body)
        kind = (bad.get("type") or "") if bad is not None else ""
        # a release that types no failure (1.55 writes FAILURE) gives the test's place as its message: the error is in
        # the failure's text
        said = next((x.strip() for x in body.splitlines() if _ASSERTION.match(x.strip()) or _RAISED.match(x.strip())),
                    "") if kind in ("", "FAILURE") else ""
        msg = _first_line(said or bad.get("message") or body) if bad is not None else ""
        out.append(_case(f"{file}::{name}", file, int(hits[-1]) if hits else None, status, msg,
                         tc.get("time") or 0, name))
        if bad is not None:
            # a release that types its failures (1.64 does) names an expect matcher (expect.toBe) or an AssertionError,
            # an assertion, or what the test raised
            out[-1]["failure"] = ("assertion" if re.match(r"expect\.|(?:[\w.]+\.)?AssertionError$", kind) else
                                  kind if kind not in ("", "FAILURE", "Error") else
                                  _failure_of(msg, error=bad.tag == "error"))
            if _js_in_hook(body, top):
                out[-1]["stopped"] = "setup"
    return out


def parse_node_junit(text, top, base, only="") -> list:
    """node --test --test-reporter=junit -> cases. A node:test case is `<file>::<title>`, inside its describe blocks
    joined by ' > '; a file that runs no node:test case (a plain script) is one case named by its path, which fails
    when the script exits non-zero. `base` is the folder node ran in. Node before 24 writes no `file` on a case:
    `only`, the absolute path of the one file node ran, stands in (run_tests runs node once per file for that)."""
    root = _junit_root(text)
    if root is None:
        return []
    out = []

    def case(tc, path):
        name, fabs = tc.get("name") or "", tc.get("file") or only or ""
        file = _relto(top, fabs)
        whole = bool(fabs) and not path and os.path.realpath(os.path.join(base, name)) == os.path.realpath(fabs)
        full = " > ".join(path + [name])
        bad = tc.find("failure")
        bad = bad if bad is not None else tc.find("error")
        status = "failed" if bad is not None else "skipped" if tc.find("skipped") is not None else "passed"
        msg, line, failure = "", None, ""
        if bad is not None:  # node ends an assertion's first line in ':' and gives the values (or a diff) after it
            lines = [ln.strip() for ln in (bad.get("message") or bad.text or "").splitlines() if ln.strip()]
            vals = [ln for ln in lines[1:] if ln != "+ actual - expected"][:2] if lines[:1] and \
                lines[0].endswith(":") else []
            msg = " ".join(lines[:1] + vals)
            code = re.search(r"\bexitCode: (\d+)", bad.text or "") if whole else None
            msg = f"the script exited {code.group(1)}" if code else msg
            # the message leaves out what the test raised; the failure's text names it as its cause
            cause = re.search(r"\bcause: ([A-Za-z_$][\w$.]*)", bad.text or "")
            failure = (f"exit code {code.group(1)}" if code else
                       ("assertion" if cause.group(1) == "AssertionError" else cause.group(1)) if cause else
                       _failure_of(msg))
            m = re.search(re.escape(fabs) + r":(\d+):\d+", bad.text or "") if fabs else None
            line = int(m.group(1)) if m else None
        out.append(_case(file if whole else f"{file}::{full}", file, line, status, msg, tc.get("time") or 0,
                         file if whole else full))
        if bad is not None:
            out[-1]["failure"] = failure
            # node names what stopped a test: its hook, or its suite, which ended before it (a `before` that failed)
            if bad.get("type") in ("hookFailed", "cancelledByParent"):
                out[-1]["stopped"] = "setup"

    def walk(el, path):
        for ch in el:
            if ch.tag == "testsuite":
                walk(ch, path + [ch.get("name") or ""])
            elif ch.tag == "testcase":
                case(ch, path)

    walk(root, [] if root.tag == "testsuites" else [root.get("name") or ""])
    return out


def parse_go_json(text, top, runner) -> list:
    """`go test -json` events -> cases (one per top-level test; a package that failed without one is a case)."""
    module, root = runner.get("module") or "", runner.get("root") or "."

    def pkgdir(pkg: str) -> str:
        pkg = re.sub(r"\s*\[.*\]$", "", pkg or "")
        sub = pkg[len(module):].lstrip("/") if module and (pkg == module or pkg.startswith(module + "/")) else pkg
        return os.path.normpath(os.path.join(root, sub)).replace("\\", "/") if sub else (root if root != "." else ".")

    tests, pkgs = {}, {}
    for ln in (text or "").splitlines():
        try:
            ev = json.loads(ln)
        except ValueError:
            continue
        if not isinstance(ev, dict):
            continue
        act, pkg, test = ev.get("Action"), ev.get("Package") or ev.get("ImportPath") or "", ev.get("Test")
        rec = tests.setdefault((pkg, test), {"status": None, "out": [], "secs": 0}) if test else \
            pkgs.setdefault(pkg, {"status": None, "out": [], "secs": 0})
        if act in ("output", "build-output"):
            rec["out"].append(ev.get("Output") or "")
        elif act in ("pass", "fail", "skip"):
            rec["status"], rec["secs"] = act, ev.get("Elapsed") or 0
    out = []
    failed_pkgs = set()
    for (pkg, test), rec in tests.items():
        if "/" in test:
            continue
        d = pkgdir(pkg)
        status = {"pass": "passed", "skip": "skipped"}.get(rec["status"], "failed")
        file, line, msg = d, None, ""
        for o in rec["out"]:
            m = re.match(r"^\s+([\w.\-]+_test\.go):(\d+): ?(.*)", o)
            if m:
                file, line, msg = f"{d}/{m.group(1)}" if d != "." else m.group(1), int(m.group(2)), m.group(3).strip()
                break
        if status == "failed":
            failed_pkgs.add(pkg)
            msg = msg or _first_line("".join(o for o in rec["out"] if not o.startswith(("=== ", "--- "))))
        out.append(_case(f"{d}:{test}", file, line, status, msg, rec["secs"], test))
    for pkg, rec in pkgs.items():
        if rec["status"] == "fail" and pkg not in failed_pkgs:
            d = pkgdir(pkg)
            text_ = "".join(rec["out"])
            m = re.search(r"(?m)^(?:\./)?([\w./\-]+\.go):(\d+)(?::\d+)?:", text_)
            file = os.path.normpath(os.path.join(root, m.group(1))).replace("\\", "/") if m else d
            msg = _first_line("\n".join(x for x in text_.splitlines()
                                        if not re.match(r"^(FAIL|ok|#)\s", x.strip())))
            out.append(_case(d, file, int(m.group(2)) if m else None, "failed", msg, rec["secs"], d))
    return sorted(out, key=lambda c: c["id"])


_JEST_STATUS = {"passed": "passed", "failed": "failed", "pending": "skipped", "skipped": "skipped", "todo": "skipped",
                "disabled": "skipped", "focused": "passed"}


def parse_jest_json(text, top) -> list:
    """jest --json / vitest --reporter=json -> cases."""
    try:
        data = json.loads(text) if isinstance(text, str) else text
    except ValueError:
        i = (text or "").find("{")
        try:
            data = json.loads(text[i:]) if i >= 0 else {}
        except ValueError:
            return []
    out = []
    for tr in (data or {}).get("testResults") or []:
        fabs = tr.get("name") or tr.get("testFilePath") or ""
        file = _relto(top, fabs)
        ars = tr.get("assertionResults") or []
        if not ars and tr.get("status") == "failed":
            # the file failed before any of its tests ran (an import or a syntax error): Jest puts a heading of its
            # own above the error, which says nothing about it
            said = tr.get("message") or tr.get("failureMessage")
            out.append(_case(file, file, None, "failed", _first_line(said, skip=("● Test suite failed to run",)), 0,
                             file))
            out[-1]["failure"] = _failure_of(out[-1]["message"])
            out[-1]["unloaded"] = True
        for ar in ars:
            full = ar.get("fullName") or " ".join((ar.get("ancestorTitles") or []) + [ar.get("title") or ""])
            msgs = "\n".join(ar.get("failureMessages") or [])
            m = re.search(re.escape(fabs) + r":(\d+):\d+", msgs) if fabs else None
            line = int(m.group(1)) if m else ((ar.get("location") or {}).get("line"))
            out.append(_case(f"{file}::{full}", file, line, _JEST_STATUS.get(ar.get("status"), "failed"),
                             _first_line(msgs), (ar.get("duration") or 0) / 1000.0, full))
            if out[-1]["status"] == "failed":
                out[-1]["failure"] = _failure_of(out[-1]["message"])
                if ar.get("failureMessages") and all(_js_in_hook(x, top) for x in ar["failureMessages"]):
                    out[-1]["stopped"] = "setup"
    return out


_UT_HEAD = re.compile(r"^(FAIL|ERROR|UNEXPECTED SUCCESS): (\S+) \(([\w.]+)\)(.*)$")
# A test's line in the verbose list: `name (id) ... `, then what the test itself writes to stderr, then its result;
# alone on its line when a docstring line follows (`Its docstring. ... `)
_UT_START = re.compile(r"^(\S+) \(([\w.]+)\)(?:(?: [^\n]*?)?? \.\.\. (.*)|\s*)$")
# a test that starts right after one that wrote no result (Python 3.9 prints none for a test whose subtests failed)
_UT_NEXT = re.compile(r"^([A-Za-z_]\w*) \(([\w.]+)\) \.\.\. (.*)$")
# the result, the last thing written for a test, glued to its stderr when that ends without a newline
_UT_STATUS = re.compile(r"(ok|FAIL|ERROR|expected failure|unexpected success|skipped(?: '.*'| \".*\")?)\s*$")
_UT_STOP = re.compile(r"^(?:[=-]{20,}\s*$|Ran \d+ tests? in )")
_UT_FRAME = re.compile(r'^\s*File "(.+?)", line (\d+), in ')
_UT_AT = re.compile(r'^\s*File "(.+?)", line (\d+)\s*$')  # where a syntax error is, in its traceback
_UT_AROUND = re.compile(r", in (?:async)?(?:setUp|SetUp|tearDown|TearDown)\s*$")
_UT_LOADER = ("unittest.loader._FailedTest", "unittest.loader.ModuleImportFailure")


def _ut_id(name: str, paren: str, names=None) -> str:
    """A result's test id. A test unittest could not load carries only the last part of what it tried (test_x);
    `names`, the names asked for in order, gives the full one back: the first unused name with that part."""
    if paren.startswith(_UT_LOADER):
        for i, asked in enumerate(names or []):
            if name == asked or name in asked.split("."):
                return names.pop(i)
        return name
    if name in ("setUpClass", "tearDownClass", "setUpModule", "tearDownModule"):
        return paren
    return paren if paren.endswith("." + name) else f"{paren}.{name}"


def _ut_not_found(id_: str, message: str) -> bool:
    """unittest could not find the test named `id_` itself (its module or an attribute on the way is missing), as
    opposed to a test module that exists and fails to import."""
    parts = id_.split(".")
    m = re.match(r"(?:ModuleNotFoundError|ImportError): No module named '([\w.]+)'", message or "")
    if m:
        return parts[:len(m.group(1).split("."))] == m.group(1).split(".")
    m = re.match(r"AttributeError: .* has no attribute '(\w+)'", message or "")
    return bool(m) and m.group(1) in parts[1:]


def _ut_file(top, runner, id_: str) -> str:
    # ids are dotted from the start folder, or from the runner's root when the start folder is a package
    start = os.path.join(_rootdir(top, runner), runner.get("start") or ".")
    bases = [_rootdir(top, runner), start] if runner.get("package") else [start]
    parts = id_.split(".")
    for base in bases:
        for i in range(len(parts), 0, -1):
            cand = os.path.join(base, *parts[:i]) + ".py"
            if os.path.exists(cand):
                return _relto(top, cand)
    return ""


def _ut_results(lines) -> list:
    """The verbose list of a unittest run -> [(name, id in parentheses, result)]. Everything a test writes between its
    name and its result (its own stderr, which devkit reads with stdout) belongs to it; the result is what ends it."""
    out, cur, body, doc = [], None, [], False

    def close():
        said = [b for b in body if b.strip()]
        m = _UT_STATUS.search(said[-1]) if cur and said else None
        if m:
            out.append((cur[0], cur[1], m.group(1)))

    for ln in lines:
        m = _UT_START.match(ln)
        if m:
            close()
            cur, rest = (m.group(1), m.group(2)), m.group(3)
            while rest is not None and (n := _UT_NEXT.match(rest)):
                cur, rest = (n.group(1), n.group(2)), n.group(3)
            body, doc = ([] if rest is None else [rest]), rest is None
        elif _UT_STOP.match(ln):
            close()
            cur, body, doc = None, [], False
        elif cur:
            body.append(ln.split(" ... ", 1)[1] if doc and " ... " in ln else ln)
            doc = False
    close()
    return out


def parse_unittest(text, top, runner, names=()) -> list:
    """unittest's verbose output (3.9 and 3.11+ formats) -> cases, failures with file:line and the error line.
    `names` are the test names the command asked for: a test unittest could not load is reported by one of them,
    and marked `not_found` when the name itself no longer exists (renamed or deleted)."""
    lines = (text or "").splitlines()
    cases, pending = {}, list(names)
    for name, paren, st in _ut_results(lines):
        id_ = _ut_id(name, paren, pending)
        status = ("passed" if st == "ok" else "expected_failure" if st == "expected failure" else
                  "skipped" if st.startswith("skipped") else "failed")
        cases[id_] = _case(id_, _ut_file(top, runner, id_), None, status, "", 0, name)
    i, pending = 0, list(names)
    while i < len(lines):
        m = _UT_HEAD.match(lines[i])
        if not m:
            i += 1
            continue
        id_ = _ut_id(m.group(2), m.group(3), pending)
        j = i + 1
        while j < len(lines) and re.fullmatch(r"-{20,}", lines[j]) is None:
            j += 1
        body = []
        j += 1
        while j < len(lines) and not re.fullmatch(r"[=-]{20,}", lines[j]):
            body.append(lines[j])
            j += 1
        # an exception group (asyncio.TaskGroup) is printed as a tree: `  | ` before the group's own traceback, and
        # deeper before its members'. Without that first margin the group reads as any other error; its members do not
        grouped = any(b.startswith("  + Exception Group Traceback") for b in body)
        if grouped:
            body = [re.sub(r"^  [|+] ?", "", b) for b in body]
        frames = [(k, fm) for k, fm in ((k, _UT_FRAME.match(b)) for k, b in enumerate(body)) if fm]
        mine = [(k, fm) for k, fm in frames if not _relto(top, fm.group(1)).startswith(("/", ".."))]
        file, line = _ut_file(top, runner, id_), None
        if mine:
            file, line = _relto(top, mine[-1][1].group(1)), int(mine[-1][1].group(2))
        after = frames[-1][0] + 1 if frames else 0
        msg = next((b.strip() for b in body[after:] if b.strip() and not b.startswith((" ", "\t"))), "") or \
            _first_line("\n".join(b for b in body if not b.startswith("Traceback")))
        prev = cases.get(id_)
        # where the last traceback starts: a method unittest calls around the test is no failure of the test's body
        last = max([k for k, b in enumerate(body) if b.startswith(("Traceback (most recent call last)",
                                                                       "Exception Group Traceback"))], default=0)
        mine_ = [body[k] for k, _ in frames if k > last]
        around = _UT_AROUND.search(mine_[0]) if mine_ else None
        # a test whose method its file defines has a frame of its own in any failure of its body; a cleanup's has none
        # (unittest prints no traceback at all when the cleanup is its own method, such as self.assertEqual)
        if not around and m.group(1) != "UNEXPECTED SUCCESS" and not m.group(3).startswith(_UT_LOADER) and _defined(
                os.path.join(top, _ut_file(top, runner, id_)), m.group(2)):
            around = not any(b.rstrip().endswith(f", in {m.group(2)}") for b in mine_)
        if around and prev and prev["status"] == "failed" and prev["message"] and not prev.get("stopped"):
            i = j  # the test's own failure is already here: its tearDown's comes on top
            continue
        cases[id_] = _case(id_, file or (prev or {}).get("file", ""), line, "failed", msg, 0, m.group(2))
        if around:
            cases[id_]["stopped"] = "setup"
        # FAIL: the test's assertion failed; ERROR: it raised something else
        cases[id_]["failure"] = ("assertion" if m.group(1) == "FAIL" else "an unexpected success"
                                 if m.group(1) == "UNEXPECTED SUCCESS" else _failure_of(msg, error=True))
        if grouped and any(re.match(r"\s*\| AssertionError\b", b) for b in body):
            cases[id_]["failure"] = "assertion"  # one that failed in a task
        # The innermost traceback may be production code. Keep the selected test's origin separate so proof
        # attribution does not replace its own error with another failure from the same test module.
        cases[id_]["test_file"] = _ut_file(top, runner, id_)
        if m.group(3).startswith(_UT_LOADER):
            cases[id_]["load_failed"] = True  # the test never ran: its module could not be imported or found
            at = [s for s in (_UT_AT.match(b) for b in body) if s and not _relto(top, s.group(1)).startswith(("/", ".."))]
            if at and not mine:  # a syntax error in the module names its place, without a function
                cases[id_]["file"], cases[id_]["line"] = _relto(top, at[-1].group(1)), int(at[-1].group(2))
            if _ut_not_found(id_, msg):
                cases[id_]["not_found"] = True
        i = j
    return sorted(cases.values(), key=lambda c: c["id"])


# --------------------------------------------------------------------------- running

_NO_TESTS = re.compile(r"(?i)(no tests found|no tests to run|no tests ran|ran 0 tests|no tests executed|"
                       r"no test files found|no test suite found|no tests collected)")


def _walk(root, want_dirs):
    """Directories named in `want_dirs` under `root`, without descending into dependency folders or .git."""
    for d, subs, _ in os.walk(root):
        subs[:] = [s for s in subs if s not in SKIP_SEGMENTS and s != "src"]
        if os.path.basename(d) in want_dirs:
            yield d


def _jvm_reports(top, runner, since_ts) -> list:
    """Fresh surefire/failsafe (maven) or test-results (gradle) reports -> cases."""
    root, cases = _rootdir(top, runner), []
    want = {"surefire-reports", "failsafe-reports"} if runner["name"] == "maven" else {"test-results"}
    for d in _walk(root, want):
        for dirpath, _, files in os.walk(d):
            for fn in files:
                path = os.path.join(dirpath, fn)
                if not (fn.startswith("TEST-") and fn.endswith(".xml")):
                    continue
                try:
                    if os.path.getmtime(path) < since_ts - 1:
                        continue
                except OSError:
                    continue
                base = Path(path).parents[2] if runner["name"] == "maven" else Path(path).parents[3]
                cases += parse_junit(_read(path), top, str(base), runner["name"])
    return cases


def _collect(top, runner, cmd, output, t0) -> list:
    name, report = runner["name"], cmd.get("report")
    if name in ("pytest", "phpunit", "pest"):
        return parse_junit(_read(report), top, cmd["cwd"], name) if report and os.path.exists(report) else []
    if name in ("jest", "vitest", "ng"):
        return parse_jest_json(_read(report), top) if report and os.path.exists(report) else []
    if name == "playwright":
        return parse_playwright_junit(_read(report), top, cmd["cwd"], runner) if report and os.path.exists(report) \
            else []
    if name == "node":
        return parse_node_junit(_read(report), top, cmd["cwd"], cmd.get("only") or "") \
            if report and os.path.exists(report) else []
    if name == "unittest":
        return parse_unittest(output, top, runner, cmd.get("names") or ())
    if name == "go":
        return parse_go_json(output, top, runner)
    return _jvm_reports(top, runner, t0)


def _tail_line(output: str) -> str:
    lines = [ui.ANSI_RE.sub("", ln).strip() for ln in (output or "").splitlines()]
    lines = [ln for ln in lines if ln and not re.fullmatch(r"[=\-_*~. ]+", ln)]
    errs = [ln for ln in lines[-40:] if re.search(r"(?i)(error|exception|not found|no such|cannot|failed)", ln)]
    return (errs[0] if errs else lines[-1] if lines else "")[:300]


RUN_WORK = "devkit-run-"  # one test run's own files (command, reports, completion receipt), removed when it ends
_RUN_OWNER = re.compile(r"devkit-run-(\d+)-")


def _tmp_parent() -> Path:
    return Path(TMP_ROOT or core.TMP_ROOT)


def _unattributed_unittest_skips(text, cases) -> int:
    """Python 3.9 reports setup skips without a case name; retain the summary's count without inventing ids."""
    lines = text.rstrip().splitlines()
    summary = re.fullmatch(r"(?:OK|FAILED) \(([^)]*)\)", lines[-1]) if lines else None
    skipped = re.search(r"\bskipped=(\d+)\b", summary.group(1)) if summary else None
    return max(0, int(skipped.group(1)) - sum(c["status"] == "skipped" for c in cases)) if skipped else 0


_UNITTEST_OBSERVER = '''import json, os, sys, unittest

class EachNameLoader(unittest.TestLoader):
    """unittest fails a name alone when its module raises an ImportError, but any other error while the module imports
    (a syntax error, a NameError) ends the run before any test: this fails that name alone too, as discovery does."""
    def loadTestsFromName(self, name, module=None):
        try:
            return super().loadTestsFromName(name, module)
        except unittest.SkipTest as e:
            return unittest.loader._make_skipped_test(name, e, self.suiteClass)
        except Exception:
            case, message = unittest.loader._make_failed_import_test(name, self.suiteClass)
            self.errors.append(message)
            return case

def run_observed_unittest(completion, each_name=False):
    class ObservedProgram(unittest.TestProgram):
        def runTests(self):
            try:
                return super().runTests()
            finally:
                result = getattr(self, "result", None)
                if result is not None:
                    with open(completion["path"], "w", encoding="utf-8") as output:
                        json.dump({"version": 1, "token": completion["token"],
                                   "tests": result.testsRun, "skipped": len(result.skipped),
                                   "successful": result.wasSuccessful(), "stopped": result.shouldStop}, output)
    ObservedProgram(module=None, testLoader=EachNameLoader() if each_name else unittest.defaultTestLoader)
'''


def unittest_completion(work):
    """One invocation's outer-run receipt; test code is trusted, not sandboxed by this observer."""
    return {"path": str(Path(work) / "unittest-completion.json"), "token": os.urandom(16).hex()}


def observe_unittest(argv, work, completion, each_name=False):
    """Keep the interpreter, wrappers and unittest arguments; observe only this launcher's TestProgram. `each_name`:
    a named module that raises while it imports fails its own names, and the others still run (EachNameLoader)."""
    argv = list(argv)
    module = next(i for i in range(len(argv) - 1) if argv[i:i + 2] == ["-m", "unittest"])
    script = Path(work) / "observed_unittest.py"
    script.write_text(_UNITTEST_OBSERVER + f'''
completion = json.loads(sys.argv.pop(1))
sys.path[0] = os.getcwd()
sys.argv[0] = "python -m unittest"
run_observed_unittest(completion, {bool(each_name)!r})
''')
    return argv[:module] + [str(script), json.dumps(completion)] + argv[module + 2:]


def observe_unittest_shell(command, work, completion):
    """Replace only the module words; bash still evaluates the original command's other words. In a multi-line step
    only the test command's line changes."""
    span = _unittest_span(command) if "\n" in command.strip() else None
    if span and span[1] - span[0] < len(command):  # one logical line (a continued one too) is lexed below
        start, end = span
        return command[:start] + observe_unittest_shell(command[start:end], work, completion) + command[end:]
    lexer = shlex.shlex(command, posix=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    words = []
    while True:
        start = lexer.instream.tell()
        word = lexer.get_token()
        if word is None:
            break
        end = lexer.instream.tell()
        while start < end and command[start].isspace():
            start += 1
        while end > start and command[end - 1].isspace():
            end -= 1
        words.append((word, start, end))
    module = next(i for i in range(len(words) - 1)
                  if [words[i][0], words[i + 1][0]] == ["-m", "unittest"])
    observed = observe_unittest(["-m", "unittest"], work, completion)
    return command[:words[module][1]] + shlex.join(observed) + command[words[module + 1][2]:]


_ISOLATED_UNITTEST = '''import json, os, sys, sysconfig, unittest
config = json.loads(open(sys.argv[1], encoding="utf-8").read())
startup = list(sys.path)
stdlib = [os.path.realpath(sysconfig.get_path(p)) for p in ("stdlib", "platstdlib")]
stdlib.append(os.path.join(sys.base_prefix, "lib", "python%d%d.zip" % sys.version_info[:2]))
roots = config["roots"]
eligible = [True]

def allowed(path):
    if not isinstance(path, str):
        return False
    if path.startswith("<") or path in ("built-in", "frozen"):
        return True
    path = os.path.realpath(path or os.getcwd())
    if any(p in ("site-packages", "dist-packages") for p in path.split(os.sep)):
        return False
    return any(path == root or path.startswith(root + os.sep) for root in roots + stdlib)

def observe(event, args):
    if event == "exec" and not allowed(getattr(args[0], "co_filename", None)):
        eligible[0] = False
    elif event == "import" and len(args) > 1 and args[1] and not allowed(args[1]):
        eligible[0] = False
    elif event == "open" and len(args) > 2 and isinstance(args[2], int):
        if args[2] & os.O_ACCMODE != os.O_WRONLY and not allowed(args[0]):
            eligible[0] = False
    elif event in ("subprocess.Popen", "os.system", "os.exec", "os.spawn", "os.posix_spawn", "ctypes.dlopen"):
        eligible[0] = False

sys.addaudithook(observe)
if len(startup) > 64 or not all(allowed(p) for p in startup):
    eligible[0] = False
sys.path[:] = roots + [p for p in startup if allowed(p)]
sys.dont_write_bytecode = True
sys.argv[:] = ["unittest"] + config["args"]
try:
    run_observed_unittest(config["completion"], True)
finally:
    if len(sys.path) > 64 or not all(allowed(p) for p in sys.path):
        eligible[0] = False
    modules = list(sys.modules.items())
    if len(modules) > 4096:
        eligible[0] = False
    for name, module in modules[:4096]:
        if name == "__main__":
            continue
        origin = getattr(module, "__file__", None)
        spec = getattr(module, "__spec__", None)
        origin = origin or getattr(spec, "origin", None)
        if origin and not allowed(origin):
            eligible[0] = False
        paths = list(getattr(module, "__path__", ()))
        if len(paths) > 64 or not all(allowed(p) for p in paths):
            eligible[0] = False
    with open(config["receipt"], "w", encoding="utf-8") as output:
        json.dump({"imports_attested": eligible[0]}, output)
'''


def _direct_unittest(runner):
    return (runner["name"] == "unittest" and runner.get("exec") == [sys.executable, "-m", "unittest"]
            and Path(runner.get("python") or "").resolve() == Path(sys.executable).resolve())


def _isolate_unittest(top, runner, cmd, work, completion):
    """Fixed launcher: no site customization, inherited Python settings or editable-install search paths."""
    if not _direct_unittest(runner):
        raise ValueError("isolated imports require direct unittest on the current interpreter")
    root = Path(top).resolve()
    folder = Path(_rootdir(top, runner)).resolve()
    roots = []
    for path in (folder / (runner.get("start") or "."), folder, folder / "src", root, root / "src"):
        path = path.resolve()
        try:
            path.relative_to(root)
        except ValueError:
            continue  # an editable/symlinked source outside the checkout is not an isolated source root
        if path.is_dir() and str(path) not in roots:
            roots.append(str(path))
    script, config, receipt = work / "isolated_unittest.py", work / "imports.json", work / "import-receipt.json"
    script.write_text(_UNITTEST_OBSERVER + _ISOLATED_UNITTEST)
    config.write_text(json.dumps({"roots": roots, "args": cmd["argv"][3:], "receipt": str(receipt),
                                 "completion": completion}))
    cmd["argv"] = [sys.executable, "-I", "-S", str(script), str(config)]
    return receipt


def run_complete(runner, rc, completion=None, failures=()) -> bool:
    """Whether the runner finished its selection, rather than merely reporting some test results.

    unittest completion belongs to the launcher's TestProgram, never to a nested runner or text a test prints.
    Other runners write no completion receipt: a run that exits 0, or exits 1 with the failures it reports
    (`failures`), finished its selection. A runner that stops at its first failure (failfast) did not.
    """
    if rc != 0 and runner.get("failfast"):
        return False
    if runner["name"] == "unittest":
        if rc not in (0, 1, 5):
            return False
        if (not isinstance(completion, dict) or not isinstance(completion.get("path"), str)
                or not isinstance(completion.get("token"), str) or not completion["token"]):
            return False
        receipt = core.read_json(completion["path"], {})
        if (not isinstance(receipt, dict) or type(receipt.get("version")) is not int or receipt["version"] != 1
                or receipt.get("token") != completion["token"] or type(receipt.get("tests")) is not int
                or receipt["tests"] < 0 or type(receipt.get("skipped")) is not int or receipt["skipped"] < 0
                or type(receipt.get("successful")) is not bool or receipt.get("stopped") is not False):
            return False
        return ((rc == 0 and receipt["successful"]) or (rc == 1 and not receipt["successful"])
                or (rc == 5 and receipt["successful"] and receipt["tests"] == 0 and receipt["skipped"] == 0))
    return rc == 0 or (rc == 1 and bool(failures))


@contextlib.contextmanager
def _raised_signals():
    """While a test run is on, a signal that would end dev at once (Ctrl-C, SIGTERM for a stopped agent task, SIGHUP for
    a closed terminal) is raised in it instead, as gitx._step_shell does: the run is in a session of its own, which the
    signal does not reach, so dev stops it before it ends. Yields the function to call once the run has started: a
    signal that comes before it waits for that call, for a run that has just started has no one else to stop it."""
    import signal
    from .gitx import _signal_exit
    held, on, saved = [], [], {}

    def on_signal(signum, _frame):
        if on:
            raise _signal_exit(signum)
        held.append(signum)

    def started():
        on.append(True)
        if held:
            raise _signal_exit(held[0])
    for sig, default in ((signal.SIGINT, signal.default_int_handler), (signal.SIGTERM, signal.SIG_DFL),
                         (signal.SIGHUP, signal.SIG_DFL)):
        with contextlib.suppress(ValueError, OSError):  # only the main thread can handle a signal
            if signal.getsignal(sig) == default:
                saved[sig] = signal.signal(sig, on_signal)
    try:
        yield started
    finally:
        for sig, handler in saved.items():
            signal.signal(sig, handler)
        if held and not on:  # the run never started
            raise _signal_exit(held[0])


def run_tests(top, runner, files=(), ids=(), related=(), all_=False, env=None, stream=False, log=None,
              timeout=None, isolated_imports=False, own_temp=False) -> dict:
    """Run one selection with one runner; stream the output when asked; parse the results. `own_temp`: the tests get
    a temp folder of their own (TMPDIR, TEMP and TMP), empty when the run starts and removed with it, so what one run
    leaves there never reaches the next (dev test prove's runs).

    -> {runner, root, files, ids, related, all, argv, rc, secs, cases, count, passed, failed, skipped, expected_failure,
        failures, zero (the selection ran no test), complete (the selection finished), crash (no complete result),
        not_found (names asked for that no longer exist), unattributed_skips (native skips with no case identity),
        log}"""
    top = str(top)
    files, ids, related = list(files), list(ids), list(related)
    if runner["name"] == "pytest" and "--continue-on-collection-errors" not in (runner.get("exec") or ()):
        # pytest stops the whole session at a test file it cannot collect (an import or a syntax error): with this
        # it reports that file, and the other tests still run
        runner = dict(runner, exec=list(runner["exec"]) + ["--continue-on-collection-errors"])
    if runner["name"] == "node" and not all_:
        # Node before 24 names no file in its JUnit cases, so a case of a run over several files belongs to none of
        # them: run node once per test file, each case then belongs to its run's file
        targets = list(dict.fromkeys(files + [_id(i).split("::")[0] for i in ids if _id(i).split("::")[0] not in files]))
        if len(targets) > 1:
            parts = []
            for k, f in enumerate(targets):
                part_log = f"{log}.{k}" if log else None
                parts.append(run_tests(top, runner, [f] if f in files else [],
                                       [i for i in ids if _id(i).split("::")[0] == f], env=env, stream=stream,
                                       log=part_log, timeout=timeout, own_temp=own_temp))
            return _merged_runs(parts, files, ids, log)
    if runner["name"] == "pytest" and not related and not _pytest_importlib(top, runner, env):
        # pytest's default import mode imports a test file by its name inside its packages: two test files of one
        # process with the same such name (tests/unit/x/test_api.py, tests/integration/x/test_api.py, no
        # __init__.py) fail to collect. Each set of files with distinct names runs in its own process. In importlib
        # mode no such names clash, and the run stays one, with pytest's own collection for the whole suite.
        if all_:
            repo = _Repo(top)
            picked = [t for t in repo.tests if (owner(repo.runners(), t) or {}).get("root") == runner["root"]
                      and _lang(t) == "py"]
        else:
            picked = files
        buckets = _pytest_buckets(top, runner, picked, [] if all_ else ids)
        if len(buckets) > 1:
            parts = [run_tests(top, runner, fs, i_s, env=env, stream=stream, log=f"{log}.{k}" if log else None,
                               timeout=timeout, own_temp=own_temp) for k, (fs, i_s) in enumerate(buckets)]
            merged = _merged_runs(parts, [] if all_ else files, [] if all_ else ids, log)
            merged["all"] = bool(all_)
            return merged
    # The test process writes the completion receipt here: outside devkit's state folder, which a suite may guard
    # (devkit's own hermetic guard refuses every write below it), so a green run is never reported incomplete
    tmpd = _tmp_parent()
    tmpd.mkdir(parents=True, exist_ok=True)
    sweep_run_folders(tmpd)  # those of killed runs: a run removes its own when it ends
    work = Path(tempfile.mkdtemp(prefix=f"{RUN_WORK}{os.getpid()}-", dir=str(tmpd)))
    report = None
    if runner["name"] in ("pytest", "phpunit", "pest", "node", "playwright"):
        report = str(work / "junit.xml")
    elif runner["name"] in ("jest", "vitest", "ng"):
        report = str(work / "report.json")
    cmd = build_command(top, runner, files, ids, report, related, all_)
    from . import identity
    full_env = dict(os.environ)
    full_env.update(env or {})
    for k, v in cmd["env"].items():
        full_env[k] = v if k != "PYTHONPATH" or not (env or {}).get(k) else v + os.pathsep + env[k]
    full_env = identity.runner_env(full_env)  # the tests are the project's code: a dev command in them names nobody
    if own_temp:
        (work / "tmp").mkdir()
        full_env.update(dict.fromkeys(("TMPDIR", "TEMP", "TMP"), str(work / "tmp")))
    import_receipt = None
    completion = unittest_completion(work) if runner["name"] == "unittest" else None
    if isolated_imports:
        import_receipt = _isolate_unittest(top, runner, cmd, work, completion)
        full_env = {k: v for k, v in full_env.items() if not k.startswith("PYTHON")}
    elif completion:
        cmd["argv"] = observe_unittest(cmd["argv"], work, completion, each_name=True)
    log = Path(log) if log else work / "output.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    out, t0, late = [], time.time(), []  # late: the run was stopped at its limit
    try:
        # Each run gets a session of its own, so its end, its limit (dev ci --run --resume's partial rerun) or a signal
        # to dev stops every process it started, as the full step runner does (gitx._step_shell): stopping only the
        # runner left its workers and the tests' children running, holding the output open. Like every process devkit
        # starts in a session of its own, it never carries the call token (detached_env). Popen takes
        # errors= on every Python devkit runs on (3.9+).
        import threading
        from .gitx import _stop_group
        argv = [str(x) for x in cmd["argv"]]
        with open(log, "w") as fh, _raised_signals() as started, \
                subprocess.Popen(argv, cwd=cmd["cwd"], env=identity.detached_env(full_env),  # nosemgrep: python36-compatibility-Popen1
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
                                 start_new_session=True) as proc:
            timer = None
            if timeout:
                timer = threading.Timer(timeout, lambda: (late.append(True), _stop_group(proc)))
                timer.daemon = True
                timer.start()
            # what the runner leaves running when it ends (a server a test started) stops with it
            ending = threading.Thread(target=lambda: (proc.wait(), _stop_group(proc)), daemon=True)
            ending.start()
            try:
                started()
                for ln in proc.stdout:
                    out.append(ln)
                    fh.write(ln)
                    if stream:
                        sys.stdout.write(ln)
                        sys.stdout.flush()
                rc = proc.wait()
                ending.join()
            except BaseException:
                _stop_group(proc)
                raise
            finally:
                if timer:
                    timer.cancel()
    except OSError as e:
        out.append(f"{cmd['argv'][0]}: {e}\n")
        log.write_text("".join(out))
        rc = 127
    secs = time.time() - t0
    text = "".join(out)
    cases = {}
    for c in _collect(top, runner, cmd, text, t0):
        held = cases.get(c["id"])  # pytest reports a test whose body and teardown both failed twice: the body's stays
        if held is None or c["status"] == "failed" and not (held["status"] == "failed" and c.get("stopped")):
            cases[c["id"]] = c
    # a name asked for that no longer exists (renamed or deleted) selects no test: it is not a failure of this run
    not_found = [c["id"] for c in cases.values() if c.get("not_found")]
    cases = [c for c in cases.values() if not c.get("not_found")]
    imports_attested = bool(import_receipt and
                           (core.read_json(import_receipt, {}) or {}).get("imports_attested") is True)
    failures = [c for c in cases if c["status"] == "failed"]
    unit = runner["name"] == "unittest"
    unattributed = _unattributed_unittest_skips(text, cases) if unit else 0
    complete = run_complete(runner, rc, completion, failures)
    if unit and not complete:
        # Loader diagnostics and nested summaries cannot prove that the outer selection was exhausted.
        not_found = []
    if complete and completion:
        receipt = core.read_json(completion["path"], {})
        unattributed = max(0, receipt["skipped"] - sum(c["status"] == "skipped" for c in cases))
    _remove_tree(work)  # with the tests' own temp folder, whatever they locked in it
    if unit:
        # only the launcher's receipt proves an empty selection: loader text and nested summaries cannot
        zero = not cases and not unattributed and complete
    else:
        # a name that is gone, or a runner that says no test ran, selected nothing whatever its exit code (pytest
        # exits 4 for a node id that no longer exists)
        zero = not cases and (rc in (0, 5) or bool(not_found) or bool(_NO_TESTS.search(text)))
    crash = False
    py = runner.get("exec") or [""]
    if not cases and not unattributed and not zero and runner["name"] == "pytest" and py[1:3] == ["-m", "pytest"] \
            and re.search(r"No module named '?pytest'?(?:\s|$)", text):
        # the environment found for the package lacks pytest: one runner problem, no failure of any test
        crash = True
        failures = [_case(f"pytest:{runner['root']}", "", None, "failed",
                          f"pytest is not installed for {py[0]}: install it in that environment (uv sync, or "
                          f"{py[0]} -m pip install pytest), or give the package a .venv that has it")]
    elif not cases and not unattributed and not zero:
        crash = True
        # A missing outer result is a runner failure, not a new assertion against every requested test.
        units = [f"unittest:{runner['root']}"] if unit else ids or files or [runner["name"]]
        failures = [_case(_id(u), (u.get("file") if isinstance(u, dict) else u if u in files else ""), None,
                          "failed", f"{runner['name']} exited {rc}: {_tail_line(text)}") for u in units]
    elif not zero and ((unit and not complete) or (rc != 0 and not failures and not not_found)):
        # unittest without its receipt, or any runner that failed without naming a failed test
        crash = True
        failures.append(_case(f"{runner['name']}:{runner['root']}", "", None, "failed",
                              f"{runner['name']} exited {rc} without a complete result after {len(cases)} test(s): "
                              f"{_tail_line(text)}"))
    count = len(cases) + unattributed
    complete = complete and not crash
    res = {**({"imports_attested": imports_attested} if isolated_imports else {}),
           "runner": runner["name"], "root": runner["root"], "files": files, "ids": [_id(i) for i in ids],
           "source": runner.get("source") or "inferred", "declared_by": runner.get("declared_by") or "",
           "related": related, "all": bool(all_), "argv": [str(x) for x in cmd["argv"]], "cwd": cmd["cwd"],
           "rc": rc, "secs": round(secs, 2), "cases": cases, "count": count,
           "passed": sum(c["status"] == "passed" for c in cases), "failed": len(failures),
           "skipped": sum(c["status"] == "skipped" for c in cases) + unattributed,
           "unattributed_skips": unattributed, "failures": failures, "zero": zero,
           "expected_failure": sum(c["status"] == "expected_failure" for c in cases),
           "complete": complete, "crash": crash, "not_found": not_found,
           "timed_out": bool(late), "hung": _hung(runner, text) if late else "",
           "log": str(log) if log.parent != work else ""}
    again = _pytest_resolvable(top, runner, cmd["cwd"], files, ids, text) \
        if runner["name"] == "pytest" and rc == 4 and ids and not late else None
    if again:
        second = run_tests(top, runner, again[0], again[1], env=env, stream=stream,
                           log=f"{res['log']}.1" if res["log"] else None, timeout=timeout, own_temp=own_temp)
        return _after_refusal(res, second, files, ids, again[2])
    return res


# pytest's usage error for a node id it cannot resolve, which stops the whole session before any test runs (exit 4),
# with or without --continue-on-collection-errors: "not found" when its module has no such test (renamed or
# deleted), "found no collectors for" when its module did not load
_PYTEST_REFUSED = re.compile(r"(?m)^ERROR: (not found|found no collectors for):? (\S.*?)\s*$")


def _pytest_resolvable(top, runner, cwd, files, ids, output):
    """After pytest refused a selection for node ids it could not resolve (`output`, run in `cwd`): the part of the
    selection that runs -> (files, ids, gone), or None when pytest refused none of `ids` or nothing is left. A test that
    is gone leaves the selection (`gone`); the ids of a module that did not load give way to its file, which then
    reports why it did not load."""
    said = {}
    for m in _PYTEST_REFUSED.finditer(ui.ANSI_RE.sub("", output or "")):
        path, _, name = m.group(2).partition("::")
        said[(os.path.realpath(os.path.join(cwd, path)), name)] = m.group(1)
    gone, keep, files = [], [], list(files)
    for i in ids:
        path, _, name = _pytest_arg(top, runner, i).partition("::")
        how = said.get((os.path.realpath(os.path.join(cwd, path)), name)) if name else None
        if how == "not found":
            gone.append(i)
        elif how:
            files += [f for f in [_relto(top, os.path.join(cwd, path))] if f not in files]
        else:
            keep.append(i)
    return (files, keep, gone) if len(keep) < len(ids) and (files or keep) else None


def _after_refusal(first, second, files, ids, gone) -> dict:
    """The run pytest refused (`first`) and the run of what resolves of its selection (`second`), as one run of the
    selection (run_tests' result): the second's results, both runs' time, commands and output."""
    if first["log"] and second["log"]:
        with contextlib.suppress(OSError):
            with open(first["log"], "a") as fh:
                fh.write(Path(second["log"]).read_text(errors="replace"))
            os.remove(second["log"])
    return {**second, "files": list(files), "ids": [_id(i) for i in ids], "argv": first["argv"] + [";"] + second["argv"],
            "secs": round(first["secs"] + second["secs"], 2), "not_found": [_id(i) for i in gone] + second["not_found"],
            "log": first["log"] or second["log"]}


def _hung(runner, text) -> str:
    """The test that was running when a run was stopped at its limit, as the runner's output names it, or '' when it
    does not (Jest, Vitest, Node and Gradle name a test, or a file, only once it ends)."""
    lines = ui.ANSI_RE.sub("", text or "").splitlines()
    name = runner["name"]
    if name == "unittest":
        ended = {(n, p) for n, p, _ in _ut_results(lines)}
        found = [(m.group(1), m.group(2)) for m in (_UT_START.match(ln) for ln in lines) if m]
        return _ut_id(*found[-1]) if found and found[-1] not in ended else ""
    if name == "pytest":  # -vv writes a test's name when it starts, and its result on the same line when it ends
        m = re.fullmatch(r"(\S+\.py::.+?)\s*", next((ln for ln in reversed(lines) if ln.strip()), ""))
        return m.group(1) if m and not re.search(r" (?:PASSED|FAILED|ERROR|SKIPPED|XFAIL|XPASS)\b", m.group(1)) else ""
    if name == "maven":
        ran = [m.group(1) for m in (re.search(r"\bRunning ([\w.$]+)$", ln.rstrip()) for ln in lines) if m]
        return next((c for c in reversed(ran) if not any(re.search(r"Tests run:.* in " + re.escape(c) + r"$", ln.rstrip())
                                                        for ln in lines)), "")
    if name == "go":
        on = {}
        for ln in lines:
            with contextlib.suppress(ValueError, AttributeError):
                e = core.load_json(ln)
                if e.get("Test") and e.get("Action") in ("run", "pass", "fail", "skip"):
                    on[e["Test"]] = e["Action"]
        return next((t for t, act in reversed(list(on.items())) if act == "run"), "")
    return ""


def _merged_runs(parts, files, ids, log) -> dict:
    """The runs of one selection, one per node test file, as one run (run_tests' result)."""
    if log:
        text = []
        for p in parts:  # a test may have removed the logs, or their folder: the results stand without them
            try:
                text.append(Path(p["log"]).read_text(errors="replace") if p["log"] else "")
                os.remove(p["log"])
            except OSError:
                pass
        try:
            os.makedirs(os.path.dirname(os.path.abspath(log)), exist_ok=True)
            Path(log).write_text("".join(text))
        except OSError:
            log = None
    cases = [c for p in parts for c in p["cases"]]
    failures = [c for p in parts for c in p["failures"]]
    return {**parts[0], "files": list(files), "ids": [_id(i) for i in ids],
            "argv": [x for p in parts for x in p["argv"] + [";"]][:-1],
            "rc": next((p["rc"] for p in parts if p["rc"]), 0), "secs": round(sum(p["secs"] for p in parts), 2),
            "cases": cases, "count": sum(p["count"] for p in parts),
            "passed": sum(p["passed"] for p in parts), "failed": len(failures),
            "skipped": sum(p["skipped"] for p in parts), "failures": failures, "zero": all(p["zero"] for p in parts),
            "expected_failure": sum(p.get("expected_failure", 0) for p in parts),
            "unattributed_skips": sum(p.get("unattributed_skips", 0) for p in parts),
            "complete": all(p.get("complete") is True for p in parts),
            "timed_out": any(p.get("timed_out") for p in parts),
            "hung": next((p.get("hung") or " ".join(p["files"] + p["ids"]) for p in parts if p.get("timed_out")), ""),
            "crash": any(p["crash"] for p in parts), "not_found": [n for p in parts for n in p["not_found"]],
            "log": str(log) if log else ""}


# --------------------------------------------------------------------------- recording


def project_key(top):
    """-> (project id, file-safe key): the same identity devkit uses everywhere (owner/repo, or _local/<name>)."""
    remote = _git(top, "config", "--get", "remote.origin.url")
    common = _git(top, "rev-parse", "--git-common-dir")
    if common and not os.path.isabs(common):
        common = os.path.join(top, common)
    main = Path(common).resolve().parent if common else Path(top)
    pid = core.project_identity(main, remote)[0]
    return pid, re.sub(r"[^A-Za-z0-9._-]+", "__", pid)


def state_path(top) -> Path:
    return core.STATE / "tests" / f"{project_key(top)[1]}.json"


def load_state(top) -> dict:
    data = core.read_json(state_path(top), {})
    return data if isinstance(data, dict) else {}


def _update_state(top, change) -> dict:
    """Read, change and write the project's record under its lock: every worktree and lane of the project shares
    it, so a write never drops another run's results, and readers never see a half-written file."""
    path = state_path(top)
    path.parent.mkdir(parents=True, exist_ok=True)
    with core.Lock(f"tests-{project_key(top)[1]}", wait=30):
        st = load_state(top)
        change(st)
        fd, tmp = tempfile.mkstemp(prefix=f".{path.stem}-", suffix=".tmp", dir=str(path.parent))
        try:
            with os.fdopen(fd, "w") as fh:
                fh.write(json.dumps(st, indent=1))
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
    return st


_UT_DOTTED = re.compile(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*")


def _loadable(runner, root, id_) -> bool:
    """Can `runner` load the test named `id_` again? Not the label of a run that failed with no test to name
    (`unittest:.`, the runner and its folder), and for unittest only a dotted name or a test file."""
    if not id_ or id_ == f"{runner}:{root}":
        return False
    return runner != "unittest" or bool(_UT_DOTTED.fullmatch(id_)) or id_.endswith(".py")


def _rerunnable(res, case) -> bool:
    """A failure can be recorded only with its module or file (a bare unittest name would rerun as a module), and
    only by a name its runner can load."""
    return _loadable(res["runner"], res["root"], case["id"]) and \
        (bool(case["file"]) or res["runner"] != "unittest" or "." in case["id"])


def record(top, results, kind="run") -> dict:
    """Fold run results into the project's record: failures replaced for what ran, durations, full-run time."""
    top = str(top)
    return _update_state(top, lambda st: _fold(top, st, results, kind))


def _fold(top, st, results, kind) -> None:
    st["project"] = project_key(top)[0]
    fails = list((st.get("failures") or {}).get(top) or [])
    from . import gitx
    tree = gitx.work_tree(top) or ""
    now = int(time.time())
    for res in results:
        if res["zero"]:
            continue
        ran_ids = {c["id"] for c in res["cases"]} | set(res["ids"])
        ran_files = set(res["files"]) | {c["file"] for c in res["cases"]}
        unresolved = {c["id"] for c in res["cases"] if c["status"] in ("skipped", "expected_failure")}
        resolved = {c["id"] for c in res["cases"] if c["status"] in ("passed", "failed")}
        keep = []
        for f in fails:
            same = f.get("runner") == res["runner"] and f.get("root") == res["root"]
            # Requested names and files are not execution evidence after interruption. Only an observed passing
            # or failing result may replace an earlier failure; keep everything the runner did not reach.
            if same and res.get("complete") is not True and f.get("id") not in resolved:
                keep.append(f)
                continue
            # A skipped case or unittest setup did not resolve an earlier failure. An explicit result for the
            # method still takes precedence over a skipped teardown of its class or module.
            if same and f.get("id") not in resolved and (res.get("unattributed_skips") or any(
                    f.get("id") == i or (res["runner"] == "unittest" and f.get("id", "").startswith(i + "."))
                    for i in unresolved)):
                keep.append(f)
                continue
            if same and (res["all"] or f.get("id") in ran_ids or (not res["ids"] and f.get("file") in ran_files)):
                continue
            keep.append(f)
        fails = keep + [{"runner": res["runner"], "root": res["root"], "id": c["id"], "file": c["file"],
                         "line": c["line"], "message": c["message"], "ts": now} for c in res["failures"]
                        if _rerunnable(res, c)]
        rk = f"{res['runner']}:{res['root']}"
        durs = st.setdefault("durations", {}).setdefault(rk, {})
        per = {}
        for c in res["cases"]:
            if c["file"]:
                per[c["file"]] = per.get(c["file"], 0) + c["secs"]
        if per and sum(per.values()) > 0:
            durs.update({k: round(v, 3) for k, v in per.items()})
        elif res["files"] and not res["ids"] and res.get("complete") is True:
            durs.update({f: round(res["secs"] / len(res["files"]), 3) for f in res["files"]})
        if res["all"] and res.get("complete") is True:
            st.setdefault("full", {})[rk] = {"secs": res["secs"], "tree": tree, "ts": now,
                                             **{k: res.get(k, 0) for k in
                                                ("count", "passed", "failed", "skipped", "expected_failure",
                                                 "unattributed_skips")}}
    st.setdefault("failures", {})[top] = fails
    st["last"] = {"top": top, "kind": kind, "tree": tree, "ts": now,
                  "complete": all(r.get("complete") is True for r in results),
                  **{k: sum(r.get(k, 0) for r in results) for k in
                     ("count", "passed", "failed", "skipped", "expected_failure", "unattributed_skips")},
                  "secs": round(sum(r["secs"] for r in results), 2)}
    st["tree"], st["ts"] = tree, now


def _forget(top, stale) -> None:
    """Drop recorded failures that no longer select a test (renamed or deleted)."""
    def drop(st):
        fails = (st.get("failures") or {}).get(str(top)) or []
        st.setdefault("failures", {})[str(top)] = [f for f in fails if (f.get("runner"), f.get("root"), f.get("id"))
                                                   not in stale]
    _update_state(top, drop)


def estimate(st, runner, files=(), all_=False, n_files=0):
    """Seconds from history, or None when nothing is known."""
    rk = f"{runner['name']}:{runner['root']}"
    full = (st.get("full") or {}).get(rk)
    durs = (st.get("durations") or {}).get(rk) or {}
    if all_:
        return full["secs"] if full else (round(sum(durs.values()), 1) if durs else None)
    files = list(files)
    known = [durs[f] for f in files if f in durs]
    unknown = len(files) - len(known)
    if unknown and full and n_files:
        return round(sum(known) + unknown * full["secs"] / n_files, 1)
    if durs:  # files never timed: the average of the runner's timed files
        return round(sum(known) + unknown * sum(durs.values()) / len(durs), 1)
    return None


def _fmt(secs) -> str:
    if secs is None:
        return "unknown"
    s = float(secs)
    return f"{s:.1f}s" if s < 60 else f"{int(s) // 60}m{int(s) % 60:02d}s"


# --------------------------------------------------------------------------- output


def _refuse(reason, fix=None, code=2) -> int:
    print(f"{ui.FAIL} {reason}", file=sys.stderr)
    if fix:
        print(f"  {ui.ARROW} {fix}", file=sys.stderr)
    return code


def _label(res) -> str:
    if res["all"]:
        return "all tests"
    if res["related"]:
        return f"related to {len(res['related'])} changed file(s)"
    if res["ids"] and not res["files"]:
        return res["ids"][0] if len(res["ids"]) == 1 else f"{len(res['ids'])} tests"
    fs = res["files"]
    return ", ".join(fs) if len(fs) <= 3 else f"{len(fs)} files"


def _show(res, top):
    ok = not res["failures"] and not res["zero"]
    counts = f"{res['count']} test(s), {res['passed']} passed"
    for key, label in (("failed", "failed"), ("skipped", "skipped"), ("expected_failure", "expected failure(s)")):
        if res.get(key):
            counts += f", {res[key]} {label}"
    mark = (ui.OK if res["passed"] else ui.WARN) if ok else ui.FAIL
    print(f"  {mark} {res['runner']} · {_label(res)} · {counts} · {_fmt(res['secs'])}")
    for c in res["failures"][:10]:
        where = f"{c['file']}:{c['line']}" if c["file"] and c["line"] else c["file"] or c["id"]
        print(f"      {where}  {ui.dim(c['id']) if where != c['id'] else ''}".rstrip())
        if c["message"]:
            print(f"        {c['message'][:200]}")
    if len(res["failures"]) > 10:
        print(f"      … {len(res['failures']) - 10} more")
    if (res["failures"] or res["zero"]) and res["log"]:
        print(ui.dim(f"      full log: {core.tilde(res['log'])}"))


def _load_failures(results) -> list:
    """The failures of runs that are a test file that did not load, so none of its tests ran: a module pytest could
    not collect, a Jest or Vitest file that failed before its tests (both `unloaded`), a name unittest could not load
    from a module that exists (`load_failed`)."""
    return [c for r in results for c in r["failures"] if (c.get("unloaded") or c.get("load_failed")) and c["file"]]


def _say_unloaded(failures) -> str:
    """Print the files of `failures` (_load_failures) with the error each stopped at, on one line -> what to do next:
    "fix it" or "fix them"."""
    files = {}
    for c in failures:
        files.setdefault(c["file"], (f"{c['file']}:{c['line']}" if c["line"] else c["file"], c["message"]))
    n, said = len(files), [f"{where} {msg[:160]}".rstrip() for where, msg in files.values()]
    print(f"{ui.FAIL} {n} test file{' did' if n == 1 else 's did'} not load, so {'its' if n == 1 else 'their'} tests "
          f"did not run: " + "; ".join(said[:3]) + (f"; and {n - 3} more" if n > 3 else ""))
    return "fix it" if n == 1 else "fix them"


def _summary(res) -> dict:
    out = {k: res[k] for k in ("runner", "root", "files", "ids", "related", "all", "argv", "rc", "secs", "count",
                               "passed", "failed", "skipped", "zero", "crash", "log")}
    out["source"], out["declared_by"] = res.get("source") or "inferred", res.get("declared_by") or ""
    out["not_found"] = list(res.get("not_found") or [])
    out["complete"] = res.get("complete") is True
    out["expected_failure"] = res.get("expected_failure", 0)
    out["unattributed_skips"] = res.get("unattributed_skips", 0)
    out["failures"] = [{k: c[k] for k in ("id", "file", "line", "message")} for c in res["failures"]]
    return out


def _zero_problem(res, changed=()) -> int:
    sel = " ".join(shlex.quote(x) for x in res["argv"])
    what = _label(res)
    more = f" · changed: {', '.join(list(changed)[:5])}" if changed else ""
    return _refuse(f"selection problem: {res['runner']} ran 0 tests for {what} (a selector that matches nothing is "
                   f"not a pass)", f"selector: {core.tilde(sel)}{more} · check the names, or see dev test plan")


# --------------------------------------------------------------------------- dev test / dev test run


def _top():
    return _git(os.getcwd(), "rev-parse", "--show-toplevel")


def _runners(top, a):
    found = detect(top)
    want = getattr(a, "runner", None)
    if want:
        found = [r for r in found if r["name"] == want]
    return found


def _has_bin(top, runner, tool) -> bool:
    for d in (Path(_rootdir(top, runner)), Path(top)):
        if (d / "node_modules" / ".bin" / tool).exists():
            return True
    return False


def _group_tests(top, runners, tests, changed=()):
    """Test files -> [(runner, {files, related})]; jest/vitest use their own related mode when installed."""
    groups, orphans = {}, []
    for t in tests:
        r = owner(runners, t)
        if r is None:
            orphans.append(t)
            continue
        groups.setdefault(id(r), (r, []))[1].append(t)
    out = []
    every = {}
    for t in _Repo(top).tests if groups else []:
        o = owner(runners, t)
        if o is not None:
            every.setdefault(id(o), set()).add(t)
    for r, files in groups.values():
        # the selection is the whole suite: run it as one (timed); node's suite is what its test script names, which
        # need not be the files devkit sees, so node always runs the files selected
        if set(files) >= every.get(id(r), {None}) and r["name"] != "node":
            out.append((r, {"all": True, "files": [], "related": []}))
            continue
        rel = []
        if r["name"] in ("jest", "vitest") and _has_bin(top, r, r["name"]):
            rel = [f for f in changed if _lang(f) == "js" and _under(f, r["root"]) and os.path.exists(
                os.path.join(top, f))]
        out.append((r, {"files": [] if rel else sorted(files), "related": rel}))
    return out, orphans


def _unloadable(top, st) -> list:
    """Recorded failures whose names no runner can load (an older devkit recorded them): [(runner, root, id)]."""
    return [(f.get("runner"), f.get("root"), f.get("id")) for f in (st.get("failures") or {}).get(top) or []
            if not _loadable(f.get("runner"), f.get("root"), f.get("id"))]


def _deleted(top, st) -> list:
    """Recorded failures whose test file is gone from the work tree (deleted, or renamed with the file): no run can
    select them again: [(runner, root, id)]."""
    return [(f.get("runner"), f.get("root"), f.get("id")) for f in (st.get("failures") or {}).get(top) or []
            if f.get("file") and not os.path.exists(os.path.join(top, f["file"]))]


def _not_tests(top, st) -> list:
    """Recorded failures in a file named like a test that is no test here (a production module test_x.py outside
    pytest's testpaths, which an older devkit selected and recorded): it is never selected again, and running its
    names by hand fails on fixtures no test gives them: [(runner, root, id)]."""
    fails = [f for f in (st.get("failures") or {}).get(top) or [] if f.get("file") and _runnable(f["file"])
             and os.path.exists(os.path.join(top, f["file"]))]
    if not fails:
        return []
    repo = _Repo(top)
    return [(f.get("runner"), f.get("root"), f.get("id")) for f in fails if not repo.runnable(f["file"])]


def _say_gone(gone) -> None:
    if gone:
        print(f"{ui.WARN} {len(gone)} recorded failure(s) no longer select a test (renamed or deleted): "
              f"forgotten: {', '.join(gone[:5])}" + (f" and {len(gone) - 5} more" if len(gone) > 5 else ""),
              file=sys.stderr)


def _failed_groups(top, runners, st):
    no_test = {i for _, _, i in _not_tests(top, st)}
    fails = [f for f in (st.get("failures") or {}).get(top) or []
             if (not f.get("file") or os.path.exists(os.path.join(top, f["file"])))
             and _loadable(f.get("runner"), f.get("root"), f.get("id")) and f.get("id") not in no_test]
    out = []
    for r in runners:  # runners that share a root (an Angular workspace's projects) take the failures of their files
        mine = [f for f in fails if f.get("runner") == r["name"] and f.get("root") == r["root"] and
                ("claims" not in r or not f.get("file") or owner(runners, f["file"]) is r)]
        if mine:
            out.append((r, mine))
    return out


def _run_step(top, groups, stream, json_out, kind, header):
    if not json_out:
        print(ui.section(header))
    results, empty = [], []
    for r, sel in groups:
        with _run_log(top, r) as log:
            res = run_tests(top, r, files=sel.get("files", ()), ids=sel.get("ids", ()), related=sel.get("related", ()),
                            all_=sel.get("all", False), stream=stream, log=log)
            if res["zero"] and sel.get("empty"):
                empty.append(res)  # every test under its folder is a nested project's, which its own runner runs
                continue
            results.append(res)
            if not json_out:
                _show(res, top)
    return {"kind": kind, "runs": results or empty}


_LOGS_KEPT = 10  # per worktree, runner and root


def _log_path(top, runner, codex=False) -> Path:
    """The stem of a run's log (<folder>/<runner>-<root>; each run adds its time and a unique part): a folder per
    worktree (lanes share the project). Codex's logs have a folder of their own, which the unlocked cleaner of older
    devkit copies does not descend into."""
    key = project_key(top)[1]
    tree = re.sub(r"[^A-Za-z0-9._-]+", "_", os.path.basename(os.path.normpath(str(top))))[:40]
    tree += "-" + hashlib.sha256(os.path.realpath(str(top)).encode()).hexdigest()[:8]
    root = re.sub(r"[^A-Za-z0-9._-]+", "_", runner["root"])
    d = core.STATE / "tests" / "logs" / key / tree
    stem = f"{runner['name']}-{root}"
    return d / "codex" / stem if codex else d / stem


@contextlib.contextmanager
def _run_log(top, runner):
    """Own the run's log until the runner and its report finish: it is created and locked under its folder's lock,
    and retention, under the same lock, removes only completed logs, so a long run keeps its log however many
    shorter runs start and end meanwhile (Codex and every other caller alike)."""
    from . import progress
    agent, _, how = progress.resolve_session(str(top))
    base = _log_path(top, runner, codex=agent == "codex" and how not in ("recency", "shell"))
    base.parent.mkdir(parents=True, exist_ok=True)
    fd = None
    try:
        # Publication and cleaning share a lock, so no cleaner sees a newly created file before its owner locks it.
        with core.file_lock(base.parent) as held:
            if not held:
                raise OSError("test log allocation is busy; retry dev test when the other allocation finishes")
            fd, name = tempfile.mkstemp(prefix=f"{base.name}-{time.strftime('%Y%m%d-%H%M%S')}-",
                                        suffix=".log", dir=str(base.parent))
            log = Path(name)
            fcntl.flock(fd, fcntl.LOCK_EX)
            _prune_logs(base)
        try:
            yield log
        finally:
            with core.file_lock(base.parent) as held:
                if held:
                    # Completed logs age from completion, so a long run keeps its report after shorter peers end.
                    with contextlib.suppress(OSError):
                        os.utime(log, None)
                    os.close(fd)
                    fd = None
                    _prune_logs(base, keep=log)
    finally:
        if fd is not None:
            os.close(fd)  # errors and interrupted runs release ownership too; the next run can prune their logs


def _prune_logs(base, keep=None):
    """Under the directory lock, retain ten completed logs and every live writer (an actual flock, never a PID)."""
    with contextlib.ExitStack() as opened:
        completed = []
        for path in base.parent.glob(f"{base.name}-*.log"):
            try:
                handle = opened.enter_context(path.open("r"))
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                completed.append((path == keep, path.stat().st_mtime_ns, str(path), path))
            except OSError:
                continue  # a live writer or a file that disappeared is not ours to prune
        for _, _, _, path in sorted(completed)[:-_LOGS_KEPT]:
            with contextlib.suppress(OSError):
                path.unlink()


def _emit(data) -> None:
    for s in data.get("steps") or []:
        s["runs"] = [_summary(r) for r in s["runs"]]
    print(json.dumps(data, ensure_ascii=False, indent=1))


def _advice(st, radius, runners, json_out, top, ran=()):
    """The changes can affect every test: say why, what was left out and how long the full run takes."""
    forced = ("every test", "widened to all", "widened to the tests of")
    why = {}
    for f, w in radius["reasons"]:
        if any(x in w for x in forced):
            why.setdefault(w, []).append(f)
    scope = radius.get("all_roots") or ["."]
    scoped = [r for r in runners if "." in scope or r["root"] in scope]
    tests = _Repo(top).tests
    left = [t for t in tests if owner(scoped, t) is not None and t not in set(ran)]
    if not left:
        return None
    est = [estimate(st, r, all_=True) for r in scoped]
    total = None if any(e is None for e in est) else sum(est)
    when = max([((st.get("full") or {}).get(f"{r['name']}:{r['root']}") or {}).get("ts") or 0 for r in scoped] + [0])
    hist = f"~{_fmt(total)} (last full run {core.ago(when)})" if total is not None and when else \
        f"~{_fmt(total)} from recorded durations" if total is not None else "no timing yet"
    causes = "; ".join(f"{fs[0]}" + (f" and {len(fs) - 1} more" if len(fs) > 1 else "") + f" ({w})"
                       for w, fs in list(why.items())[:3])
    text = (f"not run: {len(left)} more test file(s) of the full suite, because of {causes}.\n"
            f"  full suite: {hist} · run it once with `dev test --all`, or `dev ci --run` before the push")
    if not json_out:
        print(f"{ui.WARN} {text}")
    return text


def _reach_cost(top, st, runners, reach) -> str:
    """How long the test files `reach` take, from history, as ` (~3m10s)`; empty when it is not known."""
    repo, secs = _Repo(top), []
    for r in runners:
        mine = [t for t in reach if owner(runners, t) is r]
        if mine:
            secs.append(estimate(st, r, mine, n_files=sum(1 for t in repo.tests if owner(runners, t) is r)))
    return "" if not secs or None in secs else f" (~{_fmt(sum(secs))})"


def _near(top, runners, since) -> tuple:
    """What changed since `since`, inside the lane's scope -> (the changed files, the test files they reach here)."""
    now = lane_files(top, changed_files(top, since))[0]
    return now, [t for t in (blast_radius(top, now)["tests"] if now else []) if owner(runners, t)]


def _wide(top, st, runners, changed, reach, near, json_out) -> str:
    """The branch differs from its base in so many files that they reach a large part of the suite (`reach`, the test
    files a runner here takes), and its uncommitted changes give no small selection to run instead (`near`): say so
    with the estimate and name the commands that run less."""
    _, label = base_ref(top)
    if near:
        mine = f"the {len(near)} test file(s) your uncommitted changes reach: dev test --since HEAD"
    else:
        last = _near(top, runners, "HEAD~1")[1] if _git(top, "rev-parse", "--verify", "-q", "HEAD~1^{commit}") else []
        mine = f"the {len(last)} test file(s) your last commit reaches: dev test --since HEAD~1" if last else \
            "the tests of the files you touched: dev test run <test files>"
    n = len(reach)
    text = (f"not started: this branch differs from {label} in {len(changed):,} file(s), which reach {n} test "
            f"file(s){_reach_cost(top, st, runners, reach)}\n  {ui.ARROW} {mine}\n  {ui.ARROW} or compare with the "
            f"commit your work started from: dev test --since <ref> · all {n} of them: dev test --affected")
    if not json_out:
        print(f"{ui.WARN} {text}", file=sys.stderr)
    return text


def _flow(a, top, runners):
    """dev test / dev test run: failures first, then the affected tests; explicit paths; --all."""
    json_out, stream = a.json, (a.verbose or sys.stdout.isatty()) and not a.json
    st = load_state(top)
    data = {"project": project_key(top)[0], "top": top, "steps": [], "radius": None, "advice": None}
    code = 0

    def finish(rc):
        data["exit"] = rc
        if json_out:
            _emit(data)
        return rc

    paths = list(getattr(a, "paths", None) or [])
    if paths or a.all:
        if a.all:
            held = [owner(runners, t) for t in _Repo(top).tests]
            groups = [(r, {"all": True, "empty": bool(r.get("nested")) and not any(o is r for o in held)})
                      for r in runners]
            kind, header = "all", f"All tests · {len(groups)} runner(s)"
        else:
            groups, bad = _explicit(top, runners, paths)
            if bad:
                return _refuse(f"no test runner for: {', '.join(bad)}", "dev test plan shows the runners found here")
            kind, header = "paths", f"Selected tests · {len(paths)} path(s)"
        step = _run_step(top, groups, stream, json_out, kind, header)
        data["steps"].append(step)
        record(top, step["runs"], kind)
        zero = [r for r in step["runs"] if r["zero"]]
        if zero:
            _zero_problem(zero[0], paths)
            return finish(2)
        return finish(_verdict(step["runs"], json_out, kind))

    only_failed, only_affected = a.failed and not a.affected, a.affected and not a.failed
    if not only_affected:
        bad = _unloadable(top, st)
        if bad:
            _forget(top, set(bad))
            print(f"{ui.WARN} {len(bad)} recorded failure(s) name no test a runner can load: forgotten: "
                  f"{', '.join(i for _, _, i in bad[:5])}" + (f" and {len(bad) - 5} more" if len(bad) > 5 else ""),
                  file=sys.stderr)
        deleted = _deleted(top, st)
        if deleted:
            _forget(top, set(deleted))
        gone = [i for _, _, i in deleted]
        moved = _not_tests(top, st)
        if moved:
            _forget(top, set(moved))
            print(f"{ui.WARN} {len(moved)} recorded failure(s) are in a file that is no test here (outside the "
                  f"runner's test paths): forgotten: {', '.join(i for _, _, i in moved[:5])}"
                  + (f" and {len(moved) - 5} more" if len(moved) > 5 else ""), file=sys.stderr)
        groups = _failed_groups(top, runners, st)
        if not groups:
            _say_gone(gone)
        if not groups and only_failed:
            if not json_out:
                print(f"{ui.OK} no recorded failures for this work tree")
            return finish(0)
        if groups:
            n = sum(len(x[1]) for x in groups)
            step = _run_step(top, [(r, {"ids": fs}) for r, fs in groups], stream, json_out, "failed",
                             f"1 · Last failures · {n} test(s)")
            data["steps"].append(step)
            stale = [r for r in step["runs"] if r["zero"]]
            live = [r for r in step["runs"] if not r["zero"]]
            if stale:
                _forget(top, {(r["runner"], r["root"], i) for r in stale for i in r["ids"]})
            # a live run drops its missing names when it is recorded: they ran and did not fail
            gone += [i for r in stale for i in r["ids"]] + [i for r in live for i in r.get("not_found") or []]
            _say_gone(gone)
            if live:
                record(top, live, "failed")
            if any(r["failures"] for r in live):
                if not json_out:
                    unloaded = _load_failures(live)
                    n = sum(r["failed"] for r in live) - len(unloaded)
                    fix = _say_unloaded(unloaded) if unloaded else ""
                    print(f"{ui.FAIL} {n} test(s) still fail: fix them, then `dev test` again (failures run first)"
                          if n else f"  {ui.ARROW} {fix}, then `dev test` again (failures run first)")
                return finish(1)
            if only_failed:
                return finish(_verdict(live, json_out, "failed"))

    changed, outside = lane_files(top, changed_files(top, a.since))
    if outside:
        data["outside_lane"] = outside
        if not json_out:
            _outside_note(outside)
    radius = blast_radius(top, changed)
    data["radius"] = radius
    if radius["mode"] == "none" or (not radius["tests"] and radius["mode"] != "all"):
        if not json_out:
            why = "; ".join(f"{f}: {w}" for f, w in radius["reasons"][:4]) or "no changes"
            print(f"{ui.OK} nothing to run for the changes: {why}")
        return finish(code)
    groups, orphans = _group_tests(top, runners, radius["tests"], changed)
    reach = [t for t in radius["tests"] if t not in set(orphans)]
    plain = getattr(a, "test_cmd", None) is None and not (a.affected or a.since)  # `dev test run` starts what it selects
    partial_of = 0  # the test files a wide branch reaches, when only those of its uncommitted changes run
    if groups and plain and len(changed) >= WIDE_CHANGES and len(reach) >= WIDE_TESTS:
        now, near = _near(top, runners, "HEAD")
        if not near or len(near) >= WIDE_TESTS:
            data["advice"] = _wide(top, st, runners, changed, reach, near, json_out)
            return finish(2)
        left = [t for t in reach if t not in set(near)]
        partial_of, changed = len(reach), now
        radius = data["radius"] = dict(blast_radius(top, now), mode="some")
        groups, orphans = _group_tests(top, runners, near, now)
        data["partial"] = {"ran": near, "left_out": left}
    if orphans and not json_out:
        print(f"{ui.WARN} no runner here for: {', '.join(orphans[:5])}", file=sys.stderr)
    results = []
    if groups:
        n = len(radius["tests"])
        step = _run_step(top, groups, stream, json_out, "affected",
                         f"{len(data['steps']) + 1} · Affected by {len(changed)} "
                         f"{'uncommitted' if partial_of else 'changed'} file(s) · {n} test file(s)")
        data["steps"].append(step)
        record(top, step["runs"], "affected")
        results = step["runs"]
        zero = [r for r in results if r["zero"]]
        if zero:
            _zero_problem(zero[0], changed)
            return finish(2)
    if radius["mode"] == "all":
        ran = [f for r in results for f in (r["files"] or [])] + \
            ([t for t in _Repo(top).tests for r in results if r["all"] and owner(runners, t) and
              owner(runners, t)["name"] == r["runner"] and owner(runners, t)["root"] == r["root"]])
        data["advice"] = _advice(st, radius, runners, json_out, top, ran)
    if partial_of:
        left = data["partial"]["left_out"]
        data["advice"] = (f"partial: this branch reaches {partial_of} test file(s), too many to start here, so only those "
                          f"of your uncommitted changes ran\n  {ui.ARROW} the other {len(left)}"
                          f"{_reach_cost(top, st, runners, left)}: dev test --affected, or dev ci --run before the push")
        if not json_out:
            print(f"{ui.WARN} {data['advice']}")
    if results:
        return finish(_verdict(results, json_out, "affected", advised=partial_of or radius["mode"] == "all"))
    return finish(code)


def _verdict(results, json_out, kind, advised=False) -> int:
    failed = sum(r["failed"] for r in results)
    count = sum(r["count"] for r in results)
    if failed:
        if not json_out:
            unloaded = _load_failures(results)
            fix = _say_unloaded(unloaded) if unloaded else ""
            failed, count = failed - len(unloaded), count - len(unloaded)
            print(f"{ui.FAIL} {failed} of {count} test(s) failed · fix, then `dev test` (it runs these first)"
                  if failed else f"  {ui.ARROW} {fix}, then `dev test` (it runs these first)")
        return 1
    if not json_out:
        tail = "" if advised or kind == "all" else " · the full suite runs once before the push: dev ci --run"
        passed = sum(r["passed"] for r in results)
        outcomes = f"{passed} test(s) passed"
        for key, label in (("skipped", "skipped"), ("expected_failure", "expected failure(s)")):
            n = sum(r.get(key, 0) for r in results)
            if n:
                outcomes += f" · {n} {label}"
        if not passed:
            outcomes += " · no passing tests; verification is inconclusive"
        print(f"{ui.OK if passed else ui.WARN} {outcomes}{tail}")
    return 0


def _split_lists(paths) -> list:
    """The tests named, with a list passed as one word split into its words. zsh passes an unquoted $VAR whole, so
    `dev test run $MODULES` was one argument holding the list, which ran as one module name that does not exist and
    0 tests. A word with white space that names no file is such a list; white space inside the brackets of a pytest
    id's parameters (`test_add[one two]`) is part of that id."""
    out = []
    for raw in paths:
        words = _words_outside_brackets(raw)
        if len(words) > 1 and not os.path.exists(os.path.abspath(raw)):
            print(ui.dim(f"split one argument into {len(words)} tests (a list in one shell word: in zsh write "
                         f"${{=VAR}} or $(cat file) to pass it as words)"), file=sys.stderr)
            out += words
        else:
            out.append(raw)
    return out


def _words_outside_brackets(text) -> list:
    """`text` split at the white space outside square brackets. A [ that never closes holds no parameters: it is an
    ordinary character, so its word ends at the next white space."""
    # level[k]: the bracket depth before text[k], unclamped; a [ at k closes where the depth first comes back to
    # level[k], which is the next k' > k with the same level (it moves by one at a time)
    level = [0]
    for ch in text:
        level.append(level[-1] + (ch == "[") - (ch == "]"))
    closes, seen = [False] * len(text), set()
    for k in range(len(text), -1, -1):
        if k < len(text):
            closes[k] = text[k] == "[" and level[k] in seen
        seen.add(level[k])
    words, word, depth = [], "", 0
    for i, ch in enumerate(text):
        if ch.isspace() and depth == 0:
            if word:
                words.append(word)
            word = ""
            continue
        if depth or closes[i]:
            depth += (ch == "[") - (ch == "]")
        word += ch
    return words + ([word] if word else [])


def _explicit(top, runners, paths):
    """Paths (files, dirs, ids) relative to the cwd -> runner groups, plus what no runner takes: a path whose real path
    is outside the repository (`../x.test.js`, an absolute path, a symlink out of it) is no test of it."""
    groups, bad = {}, []
    tests = _Repo(top).tests
    real_top = os.path.realpath(top)
    for raw in _split_lists(paths):
        file_part, sep, rest = raw.partition("::")
        absf = os.path.abspath(file_part)
        real = os.path.realpath(absf)
        if real != real_top and not real.startswith(real_top.rstrip(os.sep) + os.sep):
            bad.append(raw)
            continue
        rel = os.path.relpath(absf, top).replace("\\", "/")
        if os.path.isdir(absf):
            picked = [t for t in tests if rel in (".", "") or t.startswith(rel.rstrip("/") + "/")]
            for t in picked:
                r = owner(runners, t)
                if r:
                    groups.setdefault(id(r), (r, {"files": [], "ids": []}))[1]["files"].append(t)
            if not picked:
                bad.append(raw)
            continue
        if os.path.exists(absf):
            r = owner(runners, rel)
            if r is None:
                bad.append(raw)
                continue
            g = groups.setdefault(id(r), (r, {"files": [], "ids": []}))[1]
            if sep:
                g["ids"].append(f"{os.path.relpath(absf, _rootdir(top, r))}::{rest}")
            else:
                g["files"].append(rel)
            continue
        if len(runners) == 1:  # a runner id: test_calc.CalcTests.test_add, com.acme.FooTest#adds, pkg:TestX
            groups.setdefault(id(runners[0]), (runners[0], {"files": [], "ids": []}))[1]["ids"].append(raw)
        else:
            bad.append(raw)
    return list(groups.values()), bad


# --------------------------------------------------------------------------- dev test plan


def _plan(a, top, runners) -> int:
    st = load_state(top)
    pid = project_key(top)[0]
    repo = _Repo(top)
    if a.all:
        rows = []
        for r in runners:
            mine = [t for t in repo.tests if owner(runners, t) is r]
            durs = (st.get("durations") or {}).get(f"{r['name']}:{r['root']}") or {}
            slow = sorted(((durs[t], t) for t in mine if t in durs), reverse=True)[:5]
            rows.append({"runner": r["name"], "root": r["root"], "files": len(mine),
                         "estimate": estimate(st, r, all_=True), "slowest": [[t, s] for s, t in slow],
                         "argv": build_command(top, r, all_=True)["argv"]})
        if a.json:
            print(json.dumps({"project": pid, "runners": rows}, indent=1))
            return 0
        print(ui.section(f"Test suite · {pid}"))
        for row in rows:
            print(f"  {row['runner']} ({row['root']}) · {row['files']} test file(s) · full run ~{_fmt(row['estimate'])}")
            print(ui.dim(f"    $ {core.tilde(' '.join(shlex.quote(x) for x in row['argv']))}"))
            for t, s in row["slowest"]:
                print(f"      {_fmt(s):>7}  {t}")
        if not rows:
            print("  no test runner found")
        return 0
    base, label = base_ref(top, a.since)
    changed, outside = lane_files(top, changed_files(top, a.since))
    if outside and not a.json:
        _outside_note(outside)
    radius = blast_radius(top, changed)
    failed = _failed_groups(top, runners, st)
    groups, orphans = _group_tests(top, runners, radius["tests"], changed)
    runs = []
    for r, sel in groups:
        n_files = sum(1 for t in repo.tests if owner(runners, t) is r)
        cmd = build_command(top, r, files=sel["files"], related=sel["related"], report="<report>",
                            all_=sel.get("all", False))
        runs.append({"runner": r["name"], "root": r["root"], "files": sel["files"], "related": sel["related"],
                     "all": sel.get("all", False), "argv": cmd["argv"], "source": r.get("source") or "inferred",
                     "declared_by": r.get("declared_by") or "",
                     "selection": next((x.get("selection") for x in repo.runners() if (x["name"], x["root"]) ==
                                        (r["name"], r["root"])), None) or "file names",
                     "estimate": estimate(st, r, all_=True) if sel.get("all") else
                     estimate(st, r, sel["files"], n_files=n_files)})
    ests = [x["estimate"] for x in runs]
    total = None if any(e is None for e in ests) else round(sum(ests), 1)
    full = [estimate(st, r, all_=True) for r in runners]
    full_total = None if not full or any(e is None for e in full) else round(sum(full), 1)
    if a.json:
        print(json.dumps({"project": pid, "base": label, "changed": changed, "radius": radius,
                          **({"outside_lane": outside} if outside else {}),
                          "failed": [f for _, fs in failed for f in fs], "runs": runs, "orphans": orphans,
                          "estimate": total, "full_estimate": full_total}, indent=1))
        return 0
    print(ui.section(f"Test plan · {pid} · {len(changed)} changed file(s) against {label}"))
    nf = sum(len(fs) for _, fs in failed)
    print(f"  last failures: {nf} test(s), run first" if nf else "  last failures: none")
    for r, fs in failed:
        for f in fs[:5]:
            print(ui.dim(f"    {r['name']} · {f['id']}"))
    by_file = radius.get("by_file") or {}
    groups_ = {}
    for f, why in radius["reasons"]:
        groups_.setdefault((why, tuple(by_file.get(f) or [])), []).append(f)
    for n, ((why, sel), fs) in enumerate(groups_.items()):
        if n == 15:
            print(ui.dim(f"  … {len(groups_) - 15} more reason(s): dev test plan --json"))
            break
        arrow = ", ".join(sel[:3]) + (f" +{len(sel) - 3}" if len(sel) > 3 else "") if sel else "-"
        more = f" (+{len(fs) - 1} more like it)" if len(fs) > 1 else ""
        print(f"  {fs[0]}{more}  {ui.ARROW} {arrow}  {ui.dim(why)}")
    for x in runs:
        what = "every test (the changes reach all of them)" if x["all"] else \
            f"related to {len(x['related'])} file(s)" if x["related"] else f"{len(x['files'])} file(s)"
        print(f"  would run: {x['runner']} · {what} · ~{_fmt(x['estimate'])}")
        print(ui.dim(f"    $ {core.tilde(' '.join(shlex.quote(y) for y in x['argv']))}"))
        if x["selection"] == "listed":
            print(ui.dim("    tests: as the runner's own listing says (dev test --listed)"))
        print(ui.dim(f"    command: declared by {x['declared_by']}" if x["source"] == "declared" else
                     "    command: inferred from the project's files (no test entry in its delivery policy, CI "
                     "workflow or package.json declares one)"))
    if orphans:
        print(f"  {ui.WARN} no runner for: {', '.join(orphans[:5])}")
    reach = [t for t in radius["tests"] if t not in set(orphans)]
    if runs and not a.since and len(changed) >= WIDE_CHANGES and len(reach) >= WIDE_TESTS:
        print(f"  {ui.WARN} {len(changed):,} changed files reach {len(reach)} test files: plain `dev test` does not "
              f"start them, and runs the tests of your uncommitted changes · all of them: dev test --affected")
    if radius["mode"] == "all":
        print(f"  {ui.WARN} the changes can affect every test (see above); `dev test` runs the selection above "
              f"and says so · full suite ~{_fmt(full_total)}: dev test --all, or dev ci --run before the push")
    elif not runs:
        print("  nothing to run")
    else:
        print(f"  estimate: ~{_fmt(total)} · full suite: ~{_fmt(full_total)}")
    return 0


# --------------------------------------------------------------------------- dev test prove

_GO_UNIT = re.compile(r"^func (Test\w+)\s*\(", re.M)
_JVM_UNIT = re.compile(r"@(?:Test|ParameterizedTest|RepeatedTest|TestFactory|TestTemplate)\b[^\n]*\n(?:\s*@[^\n]*\n)*"
                       r"\s*(?:(?:public|private|protected|internal|open|override|suspend|static|final)\s+)*"
                       r"(?:fun\s+|void\s+|[\w<>\[\],]+\s+)?`?(\w+)`?\s*\(", re.M)
_PHP_UNIT = re.compile(r"(?:(?:@test|#\[Test\])[^\n]*\n(?:[^\n]*\n){0,3}?\s*(?:public\s+)?function\s+(\w+)"
                       r"|function\s+(test\w*)\s*\()", re.M)


_JS_CALL = re.compile(r"^[ \t]*(?:it|test)((?:\s*\.\s*\w+)*)\s*(?=[(`])", re.M)
_JS_TAKES_ARG = {"each", "skipIf", "runIf", "for"}  # it.each(table)(title, …), it.skipIf(cond)(title, …)
# members of test/it that are no test (Playwright's test.describe, test.use, test.step; vitest's test.extend)
_JS_NOT_TEST = {"describe", "use", "step", "extend", "configure", "beforeEach", "afterEach", "beforeAll", "afterAll",
                "info", "setTimeout", "slow", "expect", "scoped", "override"}
_JS_HOOK = re.compile(r"^[ \t]*(?:beforeEach|afterEach|beforeAll|afterAll)\s*\(", re.M)
_JS_DECL = re.compile(r"^[ \t]*(?:export\s+(?:default\s+)?)?(?:(?:async\s+)?function(?:\s*\*)?\s*([A-Za-z_$][\w$]*)"
                      r"|class\s+([A-Za-z_$][\w$]*)|(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*(?::[^=\n]+)?=)", re.M)
_JS_REGEX_BEFORE = set("(,=:[!&|?{};+-*%<>~^") | {""}
# keywords after which a slash opens a regular expression, as after an operator: `return /a*/.test(x)`
_JS_REGEX_AFTER = {"return", "typeof", "instanceof", "in", "of", "new", "delete", "void", "throw", "case", "do", "else",
                   "yield", "await"}


def _js_word_before(text: str, i: int) -> str:
    """The word that ends right before index `i` of `text`, blanks aside, or '' when a member access (`x.return`)."""
    k = i
    while k > 0 and text[k - 1].isspace():
        k -= 1
    j = k
    while j > 0 and (text[j - 1].isalnum() or text[j - 1] in "_$"):
        j -= 1
    return "" if text[j - 1:j] == "." else text[j:k]


@functools.lru_cache(maxsize=16)
def _js_scan(text: str) -> tuple:
    """Where the comments and the literals of JS/TS `text` lie, in one pass -> (comments, literals): comments, [(start,
    end)] of each comment; literals, [(start, end, kind)] of the inside of each string ("string"), template literal
    ("template", its expressions with it) and regular expression ("regex"). A template literal's expressions are read
    as code, their braces, strings, comments and inner templates too, so none of those ends it. A ++ or -- after a
    value is postfix, a value itself: a slash after it divides."""
    comments, literals, i, n, last = [], [], 0, len(text), ""
    templates = []  # each template literal whose expression is being read: [where its inside starts, braces open]
    while i < n:
        c = text[i]
        if c == "`" or c == "}" and templates and not templates[-1][1]:
            # template text, from its backtick or from the brace that ends an expression, to its backtick or a ${
            start = templates.pop()[0] if c == "}" else i + 1
            j = i + 1
            while j < n and text[j] != "`" and not text.startswith("${", j):
                j += 2 if text[j] == "\\" else 1
            if j < n and text[j] != "`":
                templates.append([start, 0])
                i, last = j + 2, "{"
            else:
                literals.append((start, min(j, n), "template"))
                i, last = j + 1, "`"
            continue
        if templates and c in "{}":
            templates[-1][1] += 1 if c == "{" else -1
        if c in "'\"":
            j = i + 1
            while j < n and text[j] != c and text[j] != "\n":
                j += 2 if text[j] == "\\" else 1
            literals.append((i + 1, min(j, n), "string"))
            i, last = j + 1, c
        elif text.startswith("//", i):
            j = text.find("\n", i)
            j = n if j < 0 else j
            comments.append((i, j))
            i = j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            comments.append((i, j))
            i = j
        elif c == "/" and (last in _JS_REGEX_BEFORE or last == "a" and _js_word_before(text, i) in _JS_REGEX_AFTER):
            j, cls = i + 1, False
            while j < n and text[j] != "\n" and (text[j] != "/" or cls):
                if text[j] == "\\":
                    j += 1
                elif text[j] == "[":
                    cls = True
                elif text[j] == "]":
                    cls = False
                j += 1
            literals.append((i + 1, min(j, n), "regex"))
            i, last = j + 1, "/"
        elif c in "+-" and text.startswith(c + c, i):
            post = last in (")", "]") or last == "a" and _js_word_before(text, i) not in _JS_REGEX_AFTER
            i, last = i + 2, ")" if post else c
        else:
            if not c.isspace():
                last = c if not (c.isalnum() or c in "_$") else "a"
            i += 1
    literals += [(start, n, "template") for start, _ in templates]  # templates the text ends inside
    return tuple(comments), tuple(literals)


@functools.lru_cache(maxsize=16)
def _js_mask(text: str, strings: bool = True) -> str:
    """`text` with the insides of its strings, template literals, regular expressions and comments blanked (new lines
    kept): brackets and keywords found in the result are code. With `strings` false only the comments are blanked, so
    the result reads as the code does. Kept for the last texts read: each reader of one text gets the same masked text,
    which the caches keyed by it (_js_closes) then find at once instead of comparing it with an equal copy."""
    comments, literals = _js_scan(text)
    out = list(text)
    for a, b in list(comments) + ([(a, b) for a, b, _ in literals] if strings else []):
        for k in range(a, b):
            if out[k] != "\n":
                out[k] = " "
    return "".join(out)


_JS_BRACKET = re.compile(r"[()\[\]{}]")


@functools.lru_cache(maxsize=16)
def _js_closes(masked: str, typed: bool = True) -> dict:
    """{index of each opening bracket of masked text: the index _js_close gives for it}, in one pass, kept for the last
    texts read, so a reader that asks for many nested brackets reads the text once. A closing bracket that does not
    match the innermost open one ends every bracket open there, as a scan from each of them ends at it. Not `typed`:
    any closing bracket closes the innermost open one, as a count of the depth has it (_js_statement_end)."""
    pairs, out, stack = {"(": ")", "[": "]", "{": "}"}, {}, []
    for m in _JS_BRACKET.finditer(masked):
        k, c = m.start(), m.group()
        if c in pairs:
            stack.append((pairs[c], k))
        elif stack:
            want, i = stack.pop()
            out[i] = k
            if typed and want != c:
                out.update((j, k) for _, j in stack)
                stack.clear()
    out.update((j, len(masked) - 1) for _, j in stack)
    return out


def _js_close(masked: str, at: int) -> int:
    """The index of the bracket closing the one at `at` in masked text (_js_mask), or the end of the text."""
    if 0 <= at < len(masked) and masked[at] in "([{":
        return _js_closes(masked)[at]
    pairs, stack = {"(": ")", "[": "]", "{": "}"}, []
    for k in range(at, len(masked)):
        c = masked[k]
        if c in pairs:
            stack.append(pairs[c])
        elif c in ")]}" and stack:
            if stack.pop() != c:
                return k
            if not stack:
                return k
    return len(masked) - 1


_JS_CODE = re.compile(r"\S")


@functools.lru_cache(maxsize=16)
def _js_went_on(masked: str) -> dict:
    """The statement ends _js_statement_end found in masked text, kept for the last texts read: {(index of a new line
    where a statement went on, index of the last code before it): where that statement ends}."""
    return {}


def _js_statement_end(masked: str, at: int) -> int:
    """The index where the statement starting at `at` ends: a new line outside brackets after a complete expression.
    A bracket is passed over whole, to where the depth falls back (_js_closes), and a run of blanks at once. A
    statement that goes on at a new line ends where any other statement that went on there ended (what follows no
    longer depends on where either started), so the declarations on each line of one long statement read it once."""
    k, n, last, closes = at, len(masked), -1, _js_closes(masked, False)
    went_on, passed = _js_went_on(masked), []

    def end(e):
        for key in passed:
            went_on[key] = e
        return e
    while k < n:
        c = masked[k]
        if c in "([{":
            k = closes[k] + 1
            last = k - 1
            continue
        if c in ")]}":
            return end(k - 1)
        if c == ";":
            return end(k)
        if c == "\n":
            known = last - 1 >= at  # from here on the scan reads as any other that came this far
            if known and (k, last) in went_on:
                return end(went_on[(k, last)])
            m = _JS_CODE.search(masked, k)
            nxt = m.start() if m else n
            if last >= at and not masked[max(at, last - 1):last + 1].endswith((
                    "=", ",", "(", "[", "{", "+", "-", "*", "/", "%", "&", "|", "?", ":", "<", ">", "!", ".", "=>")) and \
                    not masked[nxt:nxt + 2].startswith((".", "?", ":", "+", "-", "*", "/", "&&", "||", "=>")):
                return end(k - 1)
            if known:
                passed.append((k, last))
            k = nxt
            continue
        if not c.isspace():
            last = k
        k += 1
    return end(n - 1)


@functools.lru_cache(maxsize=8)
def _newlines(text: str) -> list:
    """The places of the new lines of `text`, kept for the last texts read, so a line is found without a rescan."""
    return [m.start() for m in re.finditer("\n", text)]


def _line_of(text: str, i: int) -> int:
    return bisect.bisect_left(_newlines(text), max(0, i)) + 1


def _js_units(text: str) -> list:
    """JS/TS tests: [(title, first line, last line)], each to the bracket closing its it()/test() call, so the code
    between two tests (a helper, a describe) belongs to neither. it.each(table)(title) and it.each`table`(title)
    are a unit named by their title template (%i, $a), whose cases _member matches."""
    return [(title, _line_of(text, a), _line_of(text, b)) for title, a, b in _js_test_calls(text, _js_mask(text))]


def _js_test_calls(text: str, masked: str) -> list:
    """The tests of JS/TS text `text` (`masked`: _js_mask of it): [(title, index of its first character, index of the
    bracket closing its call)] in the order of the text."""
    out = []
    for m in _JS_CALL.finditer(masked):
        mods = re.findall(r"\w+", m.group(1))
        if _JS_NOT_TEST & set(mods):
            continue
        k = m.end()
        if mods and mods[-1] in _JS_TAKES_ARG:
            if masked[k] == "`":
                k = masked.find("`", k + 1) + 1
            else:
                k = _js_close(masked, k) + 1
            while k < len(masked) and masked[k].isspace():
                k += 1
            if k <= 0 or k >= len(masked) or masked[k] != "(":
                continue
        if masked[k] != "(":
            continue
        q = k + 1
        while q < len(text) and text[q].isspace():
            q += 1
        if q >= len(text) or text[q] not in "'\"`":
            continue
        close = text.find(text[q], q + 1)
        while close > 0 and text[close - 1] == "\\":
            close = text.find(text[q], close + 1)
        if close < 0:
            continue
        out.append((text[q + 1:close], m.start() + len(m.group(0)) - len(m.group(0).lstrip()), _js_close(masked, k)))
    return out


def _js_support(text: str) -> list:
    """The test support of a JS/TS test file outside its tests: [(name or '', first line, last line)] of its named
    helpers (function, class, const/let/var) and, named '', its hooks (beforeEach, afterAll, …)."""
    masked = _js_mask(text)
    tests = [(s, e) for _, s, e in _js_units(text)]
    out = []
    for m in _JS_DECL.finditer(masked):
        start = _line_of(text, m.start())
        if any(s <= start <= e for s, e in tests):
            continue
        name = next(g for g in m.groups() if g)
        if m.group(3):
            end = _js_statement_end(masked, m.end())
        else:
            brace = masked.find("{", m.end())
            end = _js_close(masked, brace) if brace >= 0 else m.end()
        out.append((name, start, _line_of(text, end)))
    for m in _JS_HOOK.finditer(masked):
        start = _line_of(text, m.start())
        if not any(s <= start <= e for s, e in tests):
            out.append(("", start, _line_of(text, _js_close(masked, m.end() - 1))))
    return out


# a class member's head: its modifiers, then its name (a word, #private, a [computed] key or a quoted one)
_JS_MEMBER = re.compile(r"(?:(?:static|async|get|set|public|private|protected|readonly|override|abstract|declare|"
                        r"accessor)\s+)*\*?\s*(#?[A-Za-z_$][\w$]*|\[|['\"])")
_JS_METHOD = re.compile(r"\s*[?!]?\s*(?:<[^>\n]*>)?\s*\(")  # after a member's name: it is a method
_JS_DECORATOR = re.compile(r"@[\w$.]+")


def _js_class_members(text: str, masked: str, brace: int) -> list | None:
    """The members of the class whose body opens at `brace`, read at the class body's own depth only, so nothing
    inside a member's body (a call in an arrow property, an if block) is one: [(name, first line, last line)], a
    member's decorators included. None when the body holds something no member starts with."""
    close, out, k = _js_close(masked, brace), [], brace + 1
    while True:
        while k < close and (masked[k].isspace() or masked[k] == ";"):
            k += 1
        if k >= close:
            return out
        start = k
        while k < close and masked[k] == "@":  # decorators, each with its arguments
            d = _JS_DECORATOR.match(masked, k)
            k = d.end() if d else k + 1
            if masked[k:k + 1] == "(":
                k = _js_close(masked, k) + 1
            while k < close and masked[k].isspace():
                k += 1
        m = _JS_MEMBER.match(masked, k, close)
        if not m:
            return None
        at, name = m.start(1), m.group(1)
        if name == "[":
            end = _js_close(masked, at)
            name, after = text[at:end + 1], end + 1
        elif name in "'\"":
            end = masked.find(name, at + 1, close)
            name, after = text[at:end + 1], end + 1
        else:
            after = m.end()
        method = _JS_METHOD.match(masked, after, close)
        if method:  # a method: to the end of its body (or of a declaration without one)
            params = _js_close(masked, method.end() - 1)
            body = next((i for i in range(params + 1, close) if masked[i] in "{;"), close - 1)
            end = _js_close(masked, body) if masked[body] == "{" else body
        else:  # a field, a static block: to the end of its statement
            end = _js_statement_end(masked, k)
        out.append((name, _line_of(text, start), _line_of(text, end)))
        k = max(end + 1, k + 1)


def _js_classes(text: str) -> list:
    """The classes outside the tests of a JS/TS test file: [(name, first line, last line, members (see
    _js_class_members))]."""
    masked = _js_mask(text)
    tests = [(s, e) for _, s, e in _js_units(text)]
    out = []
    for m in _JS_DECL.finditer(masked):
        if not m.group(2) or any(s <= _line_of(text, m.start()) <= e for s, e in tests):
            continue
        brace = masked.find("{", m.end())
        if brace >= 0:
            out.append((m.group(2), _line_of(text, m.start()), _line_of(text, _js_close(masked, brace)),
                        _js_class_members(text, masked, brace)))
    return out


def _js_members(text: str) -> dict:
    """The members (methods, fields) of the classes outside the tests of a JS/TS test file: {(class, member): (first
    line, last line)}."""
    return {(c, x): (s, e) for c, _, _, members in _js_classes(text) for x, s, e in members or ()}


def _py_members(text) -> dict:
    """The members (methods, attributes) of the classes without tests of a Python test module: {(class, name):
    (first line, last line)}."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return {}
    fn = (ast.FunctionDef, ast.AsyncFunctionDef)
    out, plain = {}, set()
    for node in tree.body:
        if not isinstance(node, ast.ClassDef):
            continue
        mine = [i for i in node.body if isinstance(i, fn)]
        if _py_test_class(node, plain) and any(i.name.startswith("test") for i in mine):
            continue
        for i in node.body:
            if isinstance(i, (ast.Assign, ast.AnnAssign)):
                names = [t.id for t in (i.targets if isinstance(i, ast.Assign) else [i.target])
                         if isinstance(t, ast.Name)]
            else:
                names = [i.name] if isinstance(i, fn + (ast.ClassDef,)) else []
            first = min([i.lineno] + [d.lineno for d in getattr(i, "decorator_list", [])])
            out.update({(node.name, x): (first, getattr(i, "end_lineno", i.lineno)) for x in names})
    return out


def _py_test_class(node, plain) -> bool:
    """Whether a runner can collect the tests of class `node` of a Python test module. unittest collects a TestCase,
    which always has a base; pytest a class named Test… (or …Test, …Tests where a project sets python_classes). A
    plain class (no base, or only object and the module's other plain classes) named otherwise is a fake or a helper
    whose test_… methods no runner collects. `plain`: the module's plain classes so far, which this one joins."""
    bases = [b.id if isinstance(b, ast.Name) else "" for b in node.bases]
    if all(b == "object" or b in plain for b in bases) and not node.keywords:
        if not (node.name.startswith("Test") or node.name.endswith(("Test", "Tests"))):
            plain.add(node.name)
            return False
    return True


def _units(f, text, functions=True) -> list:
    """Test units of a test file: [(name, first line, last line)]; Python classes add ('Class.*', …) for setUp.
    `functions`: a module-level Python function named test… is a test (pytest's), not a helper (unittest runs none)."""
    lang = _lang(f)
    if lang == "py":
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                tree = ast.parse(text)
        except (SyntaxError, ValueError):
            return []
        fn = (ast.FunctionDef, ast.AsyncFunctionDef)

        def span(n):
            return min([n.lineno] + [d.lineno for d in n.decorator_list]), getattr(n, "end_lineno", n.lineno)

        out, plain = [], set()
        for node in tree.body:
            if isinstance(node, fn) and node.name.startswith("test") and functions:
                out.append((node.name,) + span(node))
            elif isinstance(node, ast.ClassDef) and _py_test_class(node, plain):
                mine = [(f"{node.name}.{i.name}",) + span(i) for i in node.body
                        if isinstance(i, fn) and i.name.startswith("test")]
                if mine:
                    out += mine + [(f"{node.name}.*",) + span(node)]
        return out
    if lang == "js":
        return _js_units(text)
    rx = {"go": _GO_UNIT, "jvm": _JVM_UNIT, "php": _PHP_UNIT}.get(lang)
    if rx is None:
        return []
    starts = []
    for m in rx.finditer(text):
        name = next((g for g in m.groups() if g), None)
        if name:
            starts.append((name, text.count("\n", 0, m.start()) + 1))
    total = text.count("\n") + 1
    return [(n, s, (starts[i + 1][1] - 1) if i + 1 < len(starts) else total) for i, (n, s) in enumerate(starts)]


def _changed_lines(top, base, f) -> set:
    out = _git(top, "diff", "-U0", "--no-color", "--no-ext-diff", base, "--", f)
    lines = set()
    for m in re.finditer(r"(?m)^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", out):
        start, n = int(m.group(1)), int(m.group(2) if m.group(2) is not None else 1)
        lines |= set(range(start, start + n)) if n else {start, start + 1}
    return lines


def _covers(spans):
    """A test of whether a line lies inside one of `spans` ([(first line, last line)]), in logarithmic time: the
    spans sorted by their first line, each with the farthest last line of those up to it."""
    spans = sorted(spans)
    starts, reach, far = [s for s, _ in spans], [], 0
    for _, e in spans:
        far = max(far, e)
        reach.append(far)

    def inside(line) -> bool:
        k = bisect.bisect_right(starts, line) - 1
        return k >= 0 and reach[k] >= line
    return inside


# The rebuild of a changed Python test module for the run without the change. A test module rebuilds only when its
# text outside its tests differs from the base only inside the bodies of helpers both sides hold in the same places
# (_rebuild_helpers): the rebuilt module is then the base text with the tests now spliced in, so outside the tests it
# is the base module byte for byte, whatever a reader takes for a comment, a docstring or layout. The comparison
# reads each side's tests (with the comment and blank lines right above each), its helpers' bodies and its blank lines
# outside every string (_py_layout); any other byte that differs keeps the module as it is now: a comment, a
# docstring, a coding declaration, an import, a statement, a helper's signature. The outline (_py_parts) only names
# the first difference. devkit rebuilds only Python test modules: a JavaScript or TypeScript module that changed
# outside its tests keeps its change (_js_outside_tests).

def _short(code: str) -> str:
    """A line of code as a label names it: at most 60 characters."""
    code = code.strip()
    return code if len(code) <= 60 else code[:59] + "…"


_BODY = "\0"  # a helper's body in the text a rebuild compares (_significant)


def _line_starts(text: str) -> list:
    """The index where each line of `text` starts (lines split at new lines only, as Python and JavaScript count)."""
    return [0] + [i + 1 for i in _newlines(text)]


def _py_layout(text, functions=True):
    """Python test module `text` read for a rebuild -> (tests, bodies, blank), or None when it does not parse. tests:
    [(start, end)] indexes of each test's whole lines with the comment and blank lines right above it, a test being a
    method named test… of a class a runner collects (_py_test_class), or a module-level function so named when
    `functions` (pytest's; unittest runs none); bodies: those of each helper's body (a module-level function or a
    method of a module-level class, outside the tests) whose first statement starts a line after its signature; blank:
    the numbers of the blank lines no string holds."""
    data = text.encode("utf-8", "surrogateescape")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(data)
    except (SyntaxError, ValueError):
        return None
    lines, starts = text.split("\n"), _line_starts(text)
    fn, tests, bodies, plain = (ast.FunctionDef, ast.AsyncFunctionDef), [], [], set()

    def at(ln):
        return starts[ln - 1] if ln <= len(starts) else len(text)

    def after(ln):
        return starts[ln] if ln < len(starts) else len(text)

    def first(n):
        return min([n.lineno] + [d.lineno for d in getattr(n, "decorator_list", [])])

    def walk(body, floor, testing, nested):
        for i, n in enumerate(body):
            prev = body[i - 1].end_lineno if i else floor
            if isinstance(n, fn) and n.name.startswith("test") and testing:
                s = first(n)  # a comment on the first two lines may declare the file's encoding: it stays outside
                while s - 1 > prev and (not lines[s - 2].strip() or s > 3 and lines[s - 2].lstrip().startswith("#")):
                    s -= 1
                tests.append((at(s), after(n.end_lineno)))
            elif isinstance(n, fn):
                b = n.body[0]
                s = first(b)
                col = min([b.col_offset] + [d.col_offset - 1 for d in getattr(b, "decorator_list", [])])
                if s > n.lineno and not lines[s - 1][:col].strip():
                    bodies.append((at(s), after(n.end_lineno)))
            elif isinstance(n, ast.ClassDef) and not nested:
                tested = _py_test_class(n, plain) and any(isinstance(x, fn) and x.name.startswith("test")
                                                           for x in n.body)
                walk(n.body, n.lineno, tested, True)

    walk(tree.body, 0, functions, False)
    code = set()  # the lines a token other than a comment or a new line holds: a string's lines are code
    try:
        for tok in tokenize.tokenize(io.BytesIO(data).readline):
            if tok.type not in (tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT,
                                tokenize.ENCODING, tokenize.ENDMARKER):
                code.update(range(tok.start[0], tok.end[0] + 1))
    except (tokenize.TokenError, SyntaxError, ValueError):
        code = set(range(1, len(lines) + 1))
    blank = {k for k in range(1, len(lines) + 1) if not lines[k - 1].strip() and k not in code}
    return sorted(tests), sorted(bodies), blank


def _js_outside_tests(text) -> list:
    """The lines of JS/TS test module `text` outside its tests, as prove compares a module with its base to tell
    whether it changed outside its tests (_rebuild_helpers): every line but those of a test (the outermost of nested
    ones, from its first line to the line of the bracket that closes its call, with the comment and blank lines right
    above it) and the blank lines no string or template literal holds. A test that shares a line with other code keeps
    its lines, so a change to that code is never taken for the test's."""
    masked, (_, literals) = _js_mask(text), _js_scan(text)
    lines, starts, nl = text.split("\n"), _line_starts(text), _newlines(text)
    inside = set()  # lines that start inside a string or a template literal
    for a, b, kind in literals:
        if kind != "regex":
            k = bisect.bisect_left(nl, a)
            while k < len(nl) and nl[k] < b:
                inside.add(k + 2)
                k += 1
    blank = {k for k in range(1, len(lines) + 1) if not lines[k - 1].strip() and k not in inside}

    def code(k):  # line k as the engine reads its code: strings, literals and comments blanked
        return masked[starts[k - 1]:starts[k - 1] + len(lines[k - 1])]
    tests, edge = set(), -1
    for _, a, b in _js_test_calls(text, masked):
        if a <= edge:
            continue  # inside the test before it
        edge = b
        s, e = _line_of(text, a), _line_of(text, b)
        tail = masked[b + 1:starts[e - 1] + len(lines[e - 1])]
        if masked[starts[s - 1]:a].strip() or tail.strip() not in ("", ";"):
            continue
        while s > 1 and (s - 1 in blank or s - 1 not in inside and not code(s - 1).strip()):
            s -= 1
        tests.update(range(s, e + 1))
    return [lines[k - 1] for k in range(1, len(lines) + 1) if k not in tests and k not in blank]


def _significant(text, layout):
    """`text` as a rebuild compares it (layout: _py_layout) -> (its text without the tests and the blank lines no
    string holds, each helper's body put as _BODY; for each of its characters, the index in `text` right after it), or
    None when a test and a helper's body overlap."""
    tests, bodies, blank = layout
    starts = _line_starts(text)
    cuts = sorted([(a, b, "") for a, b in tests] + [(a, b, _BODY) for a, b in bodies])
    for (_, b, _), (a, _, _) in zip(cuts, cuts[1:]):
        if a < b:
            return None
    spans = _covers([(a, b - 1) for a, b, _ in cuts])
    cuts = sorted(cuts + [(starts[k - 1], starts[k] if k < len(starts) else len(text), "") for k in blank
                          if not spans(starts[k - 1])])
    out, ends, at = [], [], 0
    for a, b, put in cuts:
        if a < at:  # a blank line inside a test's or a body's span
            continue
        out.append(text[at:a])
        ends.extend(range(at + 1, a + 1))
        if put:  # a body of whole lines stays a line of its own
            put += "\n" if text[a - 1:a] in ("", "\n") and text[b - 1:b] == "\n" else ""
            out.append(put)
            ends.extend([b] * len(put))
        at = b
    out.append(text[at:])
    ends.extend(range(at + 1, len(text) + 1))
    return "".join(out), ends


def _differing_line(old_text, now_text, old, now) -> str:
    """The first line where the texts a rebuild compares (_significant) differ, as a reader names it: an added,
    removed or edited comment, blank line or line, with its line (at the base, for one the change removed)."""
    a, b = old[0], now[0]
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    s = a.rfind("\n", 0, i) + 1

    def row(t, k):  # the line of t that starts at index k, and where the next one starts (None past the end)
        if k >= len(t):
            return None, None
        e = t.find("\n", k)
        return (t[k:], None) if e < 0 else (t[k:e], e + 1)
    was, was_next = row(a, s)
    got, got_next = row(b, s)

    def say(verb, line, text, ends, base=False):
        kind = ("comment" if line.strip().startswith("#") else
                "blank line" if not line.strip() else "line")
        where = _line_of(text, ends[s] - 1) if s < len(ends) else text.count("\n") + 1
        shown = f" `{_short(line.replace(_BODY, '…'))}`" if line.strip() else ""
        return f"{verb} {kind}{shown} (line {where}{' at the base' if base else ''})"
    if got is None or was is not None and was_next is not None and row(a, was_next)[0] == got:
        return say("a removed", was, old_text, old[1], True)
    if was is None or got_next is not None and row(b, got_next)[0] == was:
        return say("an added", got, now_text, now[1])
    return say("an edited", got, now_text, now[1])


def _py_parts(text, functions=True):
    """The outline of Python test module `text` that names a rebuild's first difference (_first_difference), or None
    when it does not parse: [(form, name, label, line, span)] for each statement outside the tests (as _py_layout reads
    them), a module-level class as its head, its members one by one and its end. form: what the statement is, a
    helper (a function or method) by its decorators and parameters only, a docstring as itself; name: (kind,
    qualified name) for a helper or a class, None for any other; span: the helper's lines, None for any other."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(text.encode("utf-8", "surrogateescape"))
    except (SyntaxError, ValueError):
        return None
    lines, fn, plain, outline = text.split("\n"), (ast.FunctionDef, ast.AsyncFunctionDef), set(), []

    def span(n):
        return min([n.lineno] + [d.lineno for d in getattr(n, "decorator_list", [])]), n.end_lineno

    def dumps(nodes):
        return tuple(ast.dump(x) for x in nodes)

    def doc(n):
        return isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)

    def walk(body, cls, testing):
        where = f"{cls}." if cls else ""
        for i, n in enumerate(body):
            if isinstance(n, fn) and n.name.startswith("test") and testing:
                continue
            first = _short(lines[n.lineno - 1]) if 0 < n.lineno <= len(lines) else ""
            if isinstance(n, fn):
                head = (type(n).__name__, n.name, ast.dump(n.args), dumps(n.decorator_list),
                        ast.dump(n.returns) if n.returns else "", dumps(getattr(n, "type_params", ())))
                outline.append((("def",) + head, ("def", where + n.name), f"helper `{where}{n.name}`", span(n)[0],
                                span(n)))
            elif isinstance(n, ast.ClassDef) and cls is None:
                tested = _py_test_class(n, plain) and any(isinstance(x, fn) and x.name.startswith("test")
                                                           for x in n.body)
                head = (n.name, dumps(n.bases), dumps(n.keywords), dumps(n.decorator_list),
                        dumps(getattr(n, "type_params", ())))
                outline.append((("class",) + head, ("class", n.name), f"class `{n.name}`", span(n)[0], None))
                walk(n.body, n.name, tested)
                outline.append((("end", n.name), None, f"end of class `{n.name}`", n.end_lineno, None))
            else:
                kind = ("docstring" if i == 0 and doc(n) else
                        "import" if isinstance(n, (ast.Import, ast.ImportFrom)) else "statement")
                outline.append((("code", ast.dump(n)), None, f"{kind} `{first}`", n.lineno, None))

    walk(tree.body, None, functions)
    return outline


def _first_difference(old, now) -> str:
    """The first difference between the outlines `old` (at the base) and `now` (_py_parts), as a reader
    names it: an added, removed or edited helper, class, import or statement, with its line (at the base, for one the
    change removed). Past the items both share at the start and at the end, an item with a name (a helper, a class)
    that only one side holds is added or removed; anything else there is edited."""
    i = 0
    while i < min(len(old), len(now)) and old[i][0] == now[i][0]:
        i += 1
    k = 0
    while k < min(len(old), len(now)) - i and old[-1 - k][0] == now[-1 - k][0]:
        k += 1
    gone, came = old[i:len(old) - k], now[i:len(now) - k]

    def say(verb, item, base=False):
        return f"{verb} {item[2]} (line {item[3]}{' at the base' if base else ''})"
    if not gone:
        return say("an added", came[0])
    if not came:
        return say("a removed", gone[0], True)
    a, b = gone[0], came[0]
    if a[1] is not None and a[1] == b[1]:
        return say("an edited", b)
    if b[1] is not None and b[1] not in {x[1] for x in gone}:
        return say("an added", b)
    if a[1] is not None and a[1] not in {x[1] for x in came}:
        return say("a removed", a, True)
    return say("an edited", b)


# a carriage return without a new line, which ends a line for Python where the rebuild's readers end lines at new lines
# only: it would move what they read, a statement into a helper's body or out of a comment
_UNSEEN_BREAK = re.compile("\r(?!\n)")
# why a JavaScript or TypeScript test module that changed outside its tests keeps its change
_JS_NOT_REBUILT = "devkit rebuilds only Python test modules"


def _rebuild_helpers(f, old_text, text, functions=True) -> dict | None:
    """Python test module `f` (`text`, its text now) rebuilt for the run without the change from `old_text`, its text
    at the base. When its text outside its tests (_py_layout: each test with the comment and blank lines right
    above it) differs from the base only inside the bodies of helpers both sides hold in the same places, and in blank
    lines no string holds, the rebuilt module is the base text with each test now spliced in where the module now has
    it (after the same text outside the tests), and nothing else: outside its tests it is the base module byte for
    byte, which the result is checked to be. Any other difference keeps the module as it is now: a comment, a
    docstring, a coding declaration, an import, a statement, a helper's signature or decorators, a class, a helper
    added, removed or moved. A side that holds a line break its readers do not see (_UNSEEN_BREAK) keeps the module
    too, named by that line break. `functions`: a module-level function named test… is a test (pytest), not a helper
    (unittest). devkit rebuilds only Python test modules: a JavaScript or TypeScript module whose lines outside its
    tests (_js_outside_tests) differ from the base keeps its change, named by _JS_NOT_REBUILT.
    -> None when a side does not parse, or nothing outside the tests differs but blank lines: nothing to rebuild.
    Else {"text": the rebuilt module, or None when the module keeps its change; "first": the first difference that keeps
    it, else ''}."""
    if _lang(f) != "py":
        return None if _js_outside_tests(old_text) == _js_outside_tests(text) else \
            {"text": None, "first": _JS_NOT_REBUILT}
    old, now = _py_layout(old_text, functions), _py_layout(text, functions)
    if old is None or now is None:
        return None
    for t, where in ((text, ""), (old_text, " at the base")):
        m = _UNSEEN_BREAK.search(t)
        if m:
            return {"text": None, "first": f"a carriage return without a new line, a line break the rebuild does not "
                                           f"read (line {t.count(chr(10), 0, m.start()) + 1}{where})"}
    a, b = _significant(old_text, old), _significant(text, now)
    if a is None or b is None:
        return {"text": None, "first": "a test inside a helper's body"}
    if a[0] != b[0]:
        o, n = _py_parts(old_text, functions), _py_parts(text, functions)
        same = o is None or n is None or [x[0] for x in o] == [x[0] for x in n]
        return {"text": None, "first": _differing_line(old_text, text, a, b) if same else _first_difference(o, n)}
    bodies = [old_text[s:e] for s, e in old[1]]
    if bodies == [text[s:e] for s, e in now[1]]:
        return None
    # each test now goes where its place in the compared text puts it in the base: right after the same character
    puts = sorted((a[1][p - 1] if p else 0, k, text[s:e]) for k, (s, e) in enumerate(now[0])
                  for p in [bisect.bisect_left(b[1], s + 1)])
    out, at, k = [], 0, 0
    for s, e in old[0] + [(len(old_text), len(old_text))]:
        while k < len(puts) and puts[k][0] <= s:
            out += [old_text[at:max(at, puts[k][0])], puts[k][2]]
            at = max(at, puts[k][0])
            k += 1
        out.append(old_text[at:s])
        at = e
    rebuilt = "".join(out) + old_text[at:]
    again = _py_layout(rebuilt, functions)
    if again is None or (_significant(rebuilt, again) or ("",))[0] != a[0] or \
            [rebuilt[s:e] for s, e in again[1]] != bodies or \
            [rebuilt[s:e] for s, e in again[0]] != [text[s:e] for s, e in now[0]]:
        return {"text": None, "first": "a helper or a test that shares its lines with other code"}
    return {"text": rebuilt, "first": ""}


def _helper_restore(top, base, f, functions=True) -> dict | None:
    """_rebuild_helpers for test module `f` from its text at `base`; None for a module new since `base`, or neither
    Python nor JavaScript. Both texts are read byte for byte (bytes no UTF-8 reads stay as they are)."""
    if _lang(f) not in ("py", "js"):
        return None
    p = subprocess.run(["git", "-C", top, "cat-file", "blob", f"{base}:{f}"], capture_output=True, env=core.GIT_ENV)
    if p.returncode != 0:
        return None
    try:
        now = Path(top, f).read_bytes()
    except OSError:
        return None
    return _rebuild_helpers(f, p.stdout.decode("utf-8", "surrogateescape"), now.decode("utf-8", "surrogateescape"),
                            functions)


# the test framework calls these members of a test class itself, these module-level helpers of a test module, and
# these JavaScript hooks
_CLASS_CALLED = {"run", "__init__", "__call__", "debug", "setUp", "tearDown", "setUpClass", "tearDownClass",
                 "asyncSetUp", "asyncTearDown", "setup_method", "teardown_method", "setup_class", "teardown_class"}
_MODULE_CALLED = {"setUpModule", "tearDownModule", "setup_module", "teardown_module", "setup_function",
                  "teardown_function", "pytestmark", "load_tests"}
_JS_HOOK_NAMES = {"beforeEach", "afterEach", "beforeAll", "afterAll"}


def _framework_reach(lang, src, name, s, e, cls) -> str:
    """The tests a helper reaches because the test framework calls it, whatever names it: "class" for a member of a
    test class the framework calls (run, __init__, __call__, setUp and its kind, a dunder), "every" for such a
    module-level helper (a module setup, pytestmark, load_tests, a pytest hook, a fixture, which pytest finds by its
    name= alias and a conftest fixture may ask for) and for a JavaScript hook, "" for any other. `src`: the module's
    lines, `s`..`e` the helper's, `cls` its test class or ''."""
    if lang == "js":
        return "every" if not name or name in _JS_HOOK_NAMES else ""
    if cls:
        return "class" if name in _CLASS_CALLED or name[:2] == name[-2:] == "__" else ""
    head = []  # its decorators: the lines before its def
    for line in src[s - 1:e]:
        if line.lstrip().startswith(("def ", "async def ", "class ")):
            break
        head.append(line)
    called = name in _MODULE_CALLED or name.startswith(("pytest_", "__")) or re.search(r"\bfixture\b", "\n".join(head))
    return "every" if called else ""


def _py_support(text, functions=True) -> list:
    """The named test support of a Python test module: [(name, first line, last line, class or '')] of its
    module-level functions that are no tests (all of them unless `functions`, see _units), its assignments and classes
    without tests, and the methods and class attributes of its test classes that are no tests."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return []
    fn = (ast.FunctionDef, ast.AsyncFunctionDef)

    def span(n):
        return min([n.lineno] + [d.lineno for d in getattr(n, "decorator_list", [])]), getattr(n, "end_lineno", n.lineno)

    def names(n):
        if isinstance(n, (ast.Assign, ast.AnnAssign)):
            targets = n.targets if isinstance(n, ast.Assign) else [n.target]
            return [t.id for t in targets if isinstance(t, ast.Name)]
        return [n.name]

    out, plain = [], set()
    for node in tree.body:
        if isinstance(node, fn) and not (node.name.startswith("test") and functions) or \
                isinstance(node, (ast.Assign, ast.AnnAssign)):
            out += [(x, *span(node), "") for x in names(node)]
        elif isinstance(node, ast.ClassDef):
            mine = [i for i in node.body if isinstance(i, fn)]
            if not _py_test_class(node, plain) or not any(i.name.startswith("test") for i in mine):
                out.append((node.name, *span(node), ""))
            else:
                out += [(x, *span(i), node.name) for i in node.body
                        if isinstance(i, fn) and not i.name.startswith("test") or isinstance(i, (ast.Assign, ast.AnnAssign))
                        for x in names(i)]
    return out


def _py_classes(text) -> dict:
    """The classes of a Python test module: {name: (the names of its bases in the module, {member: (first line, last
    line)})}, for its methods and class attributes."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return {}
    out = {}
    for node in tree.body:
        if not isinstance(node, ast.ClassDef):
            continue
        own = {}
        for i in node.body:
            if isinstance(i, (ast.Assign, ast.AnnAssign)):
                names = [t.id for t in (i.targets if isinstance(i, ast.Assign) else [i.target])
                         if isinstance(t, ast.Name)]
            else:
                names = [i.name] if isinstance(i, (ast.FunctionDef, ast.AsyncFunctionDef)) else []
            first = min([i.lineno] + [d.lineno for d in getattr(i, "decorator_list", [])])
            own.update({x: (first, getattr(i, "end_lineno", i.lineno)) for x in names})
        out[node.name] = ([b.id for b in node.bases if isinstance(b, ast.Name)], own)
    return out


def _heirs(classes, src, cls, name) -> set:
    """The classes of a Python test module that run member `name` of class `cls`: `cls` and its subclasses there, at
    any depth, that inherit it; one that defines its own runs the base's only when its own calls it (super(), or
    Base.name). `classes`: _py_classes; `src`: the module's lines."""
    out, todo = {cls}, [cls]
    while todo:
        base = todo.pop()
        for sub, (bases, own) in classes.items():
            if sub in out or base not in bases:
                continue
            if name in own:
                body = "\n".join(src[own[name][0] - 1:own[name][1]])
                if "super(" not in body and not re.search(rf"\b{re.escape(base)}\.{re.escape(name)}\b", body):
                    continue
            out.add(sub)
            todo.append(sub)
    return out


def _body(lines, s, e) -> tuple:
    """Lines s..e of a file as they read: trailing spaces, blank lines and comment-only lines left out."""
    return tuple(x.rstrip() for x in lines[s - 1:e] if x.strip() and not x.strip().startswith(("#", "//")))


def _keyed(units, lines) -> dict:
    """(name, occurrence) -> body, for units that share a name (two describes with an 'adds' each)."""
    out, seen = {}, {}
    for n, s, e in units:
        k = seen[n] = seen.get(n, -1) + 1
        out[(n, k)] = _body(lines, s, e)
    return out


def _changed_units(top, base, f, functions=True):
    """Names of the tests in `f` that are new or changed since `base`; None when the whole file counts.

    A test is changed when its own text differs from the same-named test's at `base` (so a test moved or with new
    tests inserted around it stays unchanged, whatever lines git's diff puts it next to), or when it reaches a test
    helper of the file that changed: a helper it calls, directly or through other helpers; a helper the test framework
    calls (_framework_reach: setUp, run, a beforeEach, a module setup, a fixture), or one such a helper calls, reaches
    every test it runs for. A member of a test class reaches only the tests of its class and of the subclasses that
    inherit it (_heirs), never those of another class with a member of the same name. Only
    a helper the change adds that no test reaches changes no test ([]): one that was there may be reached in ways no
    name shows, so a change to it that no test names counts the whole file, as a change elsewhere (an import) does.
    `functions`: see _units."""
    p = subprocess.run(["git", "-C", top, "cat-file", "blob", f"{base}:{f}"], capture_output=True, env=core.GIT_ENV)
    if p.returncode != 0:
        return None
    old_text = p.stdout.decode("utf-8", "replace")
    text = _read(os.path.join(top, f))
    src = text.splitlines()
    lines = {ln for ln in _changed_lines(top, base, f)  # blank and comment-only lines change no test
             if 0 < ln <= len(src) and src[ln - 1].strip() and not src[ln - 1].strip().startswith(("#", "//"))}
    units = _units(f, text, functions)
    if not lines or not units:
        return None
    tests = [(n, s, e) for n, s, e in units if not n.endswith(".*")]
    old_lines = old_text.splitlines()
    before = _keyed([u for u in _units(f, old_text, functions) if not u[0].endswith(".*")], old_lines)
    now = _keyed(tests, src)
    picked = {k[0] for k, body in now.items() if before.get(k) != body}
    outside = {ln for ln in lines if not any(s <= ln <= e for _, s, e in tests)}
    helpers_only = False  # every changed line outside the tests is inside a helper the change adds
    if outside:
        reached, helpers_only = _helper_callers(f, text, old_text, units, tests, outside, functions)
        picked |= reached
    return sorted(picked) if picked or helpers_only else None


def _helper_callers(f, text, old_text, units, tests, lines, functions=True) -> tuple:
    """The tests of `f` a change to its support reaches (see _changed_units); `lines`: the changed lines outside
    every test. A member of a test class reaches the tests of the classes that run it (_heirs), a module-level helper
    those of every class. -> (the tests, whether every line of `lines` is inside a helper the change adds)."""
    src, lang, classes = text.splitlines(), _lang(f), {}
    if lang == "py":
        support = _py_support(text, functions)
        old = {(c, n): _body(old_text.splitlines(), s, e) for n, s, e, c in _py_support(old_text, functions)}
        members, had = _py_members(text), set(_py_members(old_text))
        classes = _py_classes(text)
    elif lang == "js":
        support = [(n, s, e, "") for n, s, e in _js_support(text)]
        old = {(c, n): _body(old_text.splitlines(), s, e) for n, s, e, c in
               [(n, s, e, "") for n, s, e in _js_support(old_text)]}
        members, had = _js_members(text), set(_js_members(old_text))
    else:
        return {n for n, _, _ in tests}, False  # no helpers read here: every test, as a change outside the tests was
    every, picked, changed = {n for n, _, _ in tests}, set(), set()
    scopes = {}  # test class ('' for the module's own test functions) -> its tests
    for n in every:
        scopes.setdefault(n.rsplit(".", 1)[0] if lang == "py" and "." in n else "", set()).add(n)
    families = {}

    def family(cls, name) -> set:
        """The test classes that run member `name` of class `cls`."""
        if (cls, name) not in families:
            families[cls, name] = _heirs(classes, src, cls, name)
        return families[cls, name]

    def named(names):
        return re.compile(r"(?<![\w$])(?:" + "|".join(map(re.escape, sorted(names))) + r")(?![\w$])")

    covered = set()
    for name, s, e, cls in support:
        mine = {ln for ln in lines if s <= ln <= e}
        if not mine:
            continue
        covered |= mine
        if _framework_reach(lang, src, name, s, e, cls):  # a module-level one reaches every test, a member its class's
            picked |= {n for c in family(cls, name) for n in scopes.get(c, ())} if cls else every
        elif name and old.get((cls, name)) != _body(src, s, e):
            # a helper the change adds is changed too: a test that calls it and did not change called another of
            # that name before (one a base class gives, or one imported)
            changed.add((cls, name))
    for n, s, e in units:  # a change inside a test class outside its tests and named members: all its tests
        if n.endswith(".*") and {ln for ln in lines - covered if s <= ln <= e}:
            picked |= {t for t in every if t.startswith(n[:-1])}
    bodies = ["\n".join(src[s - 1:e]) for _, s, e, _ in support]
    for scope, mine in scopes.items():  # by test class: the changed helpers its tests run, by name
        reach = {name for cls, name in changed if not cls or scope in family(cls, name)}
        if not reach:
            continue
        seen = [i for i, (name, _, _, cls) in enumerate(support) if name and (not cls or scope in family(cls, name))]
        new = set(reach)
        while new:  # helpers that call a changed helper are changed too; setUp and its kind run for every test here
            rx, new = named(new), set()
            for i in seen:
                name, s, e, cls = support[i]
                if name not in reach and rx.search(bodies[i]):
                    new.add(name)
                    if cls and _framework_reach(lang, src, name, s, e, cls):
                        picked |= mine
            reach |= new
        rx = named(reach)
        picked |= {n for n, s, e in tests if n in mine and rx.search("\n".join(src[s - 1:e]))}
    # the helpers the change adds, members of a class without tests too
    added = [(s, e) for name, s, e, cls in support if name and (cls, name) not in old] + \
        [span for k, span in members.items() if k not in had]
    return picked, all(any(s <= ln <= e for s, e in added) for ln in lines)


def _ut_module(runner, rel) -> str:
    """A test file's module name for unittest: from the start folder (test_x), or from the runner's root
    (tests.test_x) when the start folder is a package, which unittest then imports with its __init__.py."""
    start = runner.get("start") or "."
    sub = os.path.relpath(rel, start).replace("\\", "/") if start != "." and not runner.get("package") else rel
    return re.sub(r"\.py$", "", rel if sub.startswith("../") else sub).replace("/", ".")


def _ut_name(runner, id_: str) -> str:
    """A unittest id to run: in a package start folder, an id recorded by its bare module name (test_x.C.t, from a
    run before the folder became a package) gets the package's dotted prefix (tests.test_x.C.t)."""
    if not runner.get("package"):
        return id_
    pkg = os.path.normpath(runner.get("start") or ".").replace("\\", "/").replace("/", ".")
    return id_ if id_ == pkg or id_.startswith(pkg + ".") else f"{pkg}.{id_}"


def _unit_ids(top, runner, f, units):
    rel, n = _rel(top, runner, f), runner["name"]
    if n == "unittest":
        return [f"{_ut_module(runner, rel)}.{u}" for u in units]
    if n == "pytest":
        return [f"{rel}::{u.replace('.', '::')}" for u in units]
    if n == "maven":
        return [f"{_jvm_class(rel)}#{u}" for u in units]
    if n == "gradle":
        return [{"id": f"{_jvm_class(rel)}.{u}", "file": f} for u in units]
    if n == "go":
        return [f"{os.path.dirname(f) or '.'}:{u}" for u in units]
    if n in ("phpunit", "pest"):
        return [f"{_split(f)[2]}::{u}" for u in units]
    return None  # jest/vitest: the file runs, the changed titles are picked from the results


def _norm(i: str) -> str:
    return re.sub(r"(\[.*\]|\(.*\))$", "", i)


def _member(case, f, units, ids):
    """Does a result case belong to the changed tests of file `f`?"""
    if ids:
        cid = case["id"]
        return any(cid == i or _norm(cid) == i or cid.endswith("\\" + i) or cid.startswith(i + "[")
                   for i in (_id(x) for x in ids))
    same = case.get("test_file", case["file"]) == f or (
        f.endswith(".go") and case["file"].startswith((os.path.dirname(f) or ".") + "/"))
    return same and (units is None or any(_title_matches(case["name"], u) for u in units))


_TITLE_SLOT = re.compile(r"%[sdifjoOpc#]|\$[A-Za-z_$][\w$]*(?:\.[\w$]+)*")


def _title_matches(name: str, unit: str) -> bool:
    """Whether a result's name is the test `unit` names: it ends with the title, or, for a title template (it.each's
    %i, %s, $a), with the title its case filled in."""
    if name.endswith(unit):
        return True
    if not _TITLE_SLOT.search(unit):
        return False
    parts = _TITLE_SLOT.split(unit.replace("%%", "\0"))
    rx = ".+?".join(re.escape(x).replace("\0", "%") for x in parts)
    return re.search(r"(?:^|\W)" + rx + r"$", name) is not None


def _copy_files(top) -> list:
    """The files a proof copy holds: HEAD plus uncommitted changes (tracked and untracked, not ignored)."""
    return _ls(top, "-co", "--exclude-standard")


def _dep_folders(top, listed) -> list:
    """The checkout's dependency folders a proof copy links (at the folders of package manifests) -> [relative path]."""
    roots = {""} | {f.rpartition("/")[0] for f in listed if f.rpartition("/")[2] in (
        "package.json", "composer.json", "pyproject.toml", "go.mod", "setup.py", "requirements.txt")}
    return [os.path.join(d, dep) for d in sorted(roots) for dep in DEP_DIRS if os.path.isdir(os.path.join(top, d, dep))]


def _copy_worktree(top, dest, listed=None) -> list:
    """HEAD plus uncommitted changes (tracked and untracked, not ignored); dependency folders are linked, and a virtual
    environment is the copy's own (_copy_venv). `listed`: the files to copy (default _copy_files). -> the dependency
    folders made in `dest`."""
    linked = []
    listed = _copy_files(top) if listed is None else listed
    for f in dict.fromkeys(listed):
        src, dst = os.path.join(top, f), os.path.join(dest, f)
        if not os.path.lexists(src):
            continue
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if os.path.islink(src):
            os.symlink(os.readlink(src), dst)
        elif os.path.isfile(src):
            shutil.copy2(src, dst)
    for rel in _dep_folders(top, listed):
        real, link = os.path.join(top, rel), os.path.join(dest, rel)
        if not os.path.lexists(link):
            os.makedirs(os.path.dirname(link), exist_ok=True)
            if not _copy_venv(top, dest, rel):
                os.symlink(real, link)
            linked.append(link)
    return linked


def _is_venv(path) -> bool:
    return os.path.isfile(os.path.join(path, "pyvenv.cfg")) and bool(glob.glob(glob.escape(str(path)) +
                                                                               "/lib/python*/site-packages"))


def _copy_venv(top, dest, rel) -> bool:
    """Give the copy a virtual environment of its own for the checkout's at `rel` -> whether there is one there.
    An editable install names the checkout's sources: in a .pth line (uv, hatchling, setuptools), or in the module of
    an import hook (`__editable___<name>_finder.py`, `_editable_impl_<name>.py`). A linked environment would run them
    in place of the copy's, where a package the change adds is gone and every child process starts from the
    environment, whatever PYTHONPATH it was given. So its installed packages are links to the checkout's, and the
    files that name a folder of the checkout name the copy's: the .pth files, the hooks and the scripts of bin/. A
    folder the copy does not hold (git ignores it) stays the checkout's."""
    src, out = os.path.join(top, rel), os.path.join(dest, rel)
    if not _is_venv(src):
        return False
    real_src, real_top = os.path.realpath(src), os.path.realpath(top)

    def link(entry, folder):
        to = os.readlink(entry.path) if entry.is_symlink() else ""
        inside = to and not os.path.isabs(to) and os.path.normpath(os.path.join(os.path.relpath(
            os.path.dirname(entry.path), src), to)).split(os.sep)[0] != ".."
        os.symlink(to if inside or os.path.isabs(to) else os.path.abspath(entry.path), os.path.join(folder, entry.name))

    def rewrite(entry, folder, change):
        with open(entry.path, "rb") as fh:
            text = fh.read().decode("utf-8", "surrogateescape")
        path = os.path.join(folder, entry.name)
        with open(path, "wb") as fh:
            fh.write(change(text).encode("utf-8", "surrogateescape"))
        shutil.copymode(entry.path, path)

    def script(text):
        for old in {src, real_src}:
            text = text.replace(old, out)
        return text

    def moved(text):  # each quoted path of the checkout the copy holds: a folder, or a module without its .py
        for old in sorted({str(top), real_top}, key=len, reverse=True):
            text = re.sub(re.escape(old) + r"(?=[/'\"\n]|$)([^'\"\n]*)", lambda m: dest + m.group(1) if any(
                os.path.lexists(dest + m.group(1) + x) for x in ("", ".py")) else m.group(0), text)
        return text

    def path_file(folder):
        def change(text):
            lines = []
            for ln in text.splitlines():
                if ln.strip() and not ln.startswith("#") and not re.match(r"import[ \t]", ln):
                    p = os.path.realpath(os.path.join(folder, ln.strip()))
                    mine = os.path.join(dest, os.path.relpath(p, real_top)) if _under(p, real_top) else ""
                    ln = os.path.normpath(mine) if mine and os.path.lexists(mine) else p
                else:
                    ln = moved(ln)
                lines.append(ln + "\n")
            return "".join(lines)
        return change

    os.makedirs(os.path.join(out, "lib"))
    for entry in os.scandir(src):
        if entry.name not in ("bin", "lib"):
            link(entry, out)
    if os.path.isdir(os.path.join(src, "bin")):
        os.mkdir(os.path.join(out, "bin"))
        for entry in os.scandir(os.path.join(src, "bin")):
            if entry.is_symlink() or not entry.is_file() or entry.stat().st_size > 256 * 1024:
                link(entry, os.path.join(out, "bin"))
            else:
                rewrite(entry, os.path.join(out, "bin"), script)
    for entry in os.scandir(os.path.join(src, "lib")):
        site = os.path.join(entry.path, "site-packages")
        if not os.path.isdir(site) or entry.is_symlink():
            link(entry, os.path.join(out, "lib"))
            continue
        folder = os.path.join(out, "lib", entry.name)
        os.makedirs(os.path.join(folder, "site-packages"))
        for x in os.scandir(entry.path):
            if x.name != "site-packages":
                link(x, folder)
        for x in os.scandir(site):
            if x.name == "__pycache__":  # it may hold the bytecode of a hook that is rewritten here
                continue
            if x.name.endswith(".pth"):
                rewrite(x, os.path.join(folder, "site-packages"), path_file(site))
            elif re.fullmatch(r"_+editable_.*\.py", x.name):
                rewrite(x, os.path.join(folder, "site-packages"), moved)
            else:
                link(x, os.path.join(folder, "site-packages"))
    return True


def _venv_settings(top, dest, venvs) -> dict:
    """The variables that lead a run in the copy to its own environments (`venvs`, their folders in `dest`): PATH and
    VIRTUAL_ENV where they name the checkout's, and `uv run` without its sync, which would write the copy's project
    (at the base, its old lock too) into packages the environment links from the checkout."""
    env = {"UV_NO_SYNC": "1"} if venvs else {}
    for mine in venvs:
        old = os.path.realpath(os.path.join(top, os.path.relpath(mine, dest)))
        for key in ("PATH", "VIRTUAL_ENV"):
            value = env.get(key, os.environ.get(key, ""))
            now = os.pathsep.join(mine + os.path.realpath(p)[len(old):] if p and _under(os.path.realpath(p), old) else p
                                  for p in value.split(os.pathsep))
            if now != value:
                env[key] = now
    return env


def _in_copy(top, dest, venvs, runner) -> dict:
    """`runner` with the copy's environment in place of the checkout's, which detect names by its full path."""
    def mine(word):
        for v in venvs:
            old = os.path.join(str(top), os.path.relpath(v, dest))
            if str(word).startswith(old + os.sep):
                return v + str(word)[len(old):]
        return word
    return {**runner, "exec": [mine(x) for x in runner.get("exec") or ()],
            **({"python": mine(runner["python"])} if runner.get("python") else {})}


def _local_builds(linked):
    """The packages that these virtual environments (.venv, venv) hold as a build of a local folder, not editable: a
    dist-info whose direct_url.json names it -> (the environment, the dist-info, the folder or file it names)."""
    for link in linked:
        if os.path.basename(link) not in (".venv", "venv"):
            continue
        for info in sorted(Path(link).glob("lib/python*/site-packages/*.dist-info")) + \
                sorted(Path(link).glob("Lib/site-packages/*.dist-info")):
            origin = core.read_json(info / "direct_url.json", {}) or {}
            url = str(origin.get("url") or "") if isinstance(origin, dict) else ""
            if url.startswith("file://") and not (origin.get("dir_info") or {}).get("editable"):
                yield link, info, os.path.realpath(urllib.parse.unquote(urllib.parse.urlparse(url).path))


def _built_installs(top, dest, linked, listed) -> tuple:
    """The checkout's own packages that a linked virtual environment holds as a built copy (not editable: `uv sync
    --no-editable`, `pip install .`): site-packages holds the files built from the changed source, and no .pth leads
    Python back to a source folder, so the copy's Python imports that build and the restored code is never run. A
    dist-info whose direct_url.json names a folder of the checkout is one; its RECORD lists the files it installed.
    For each top-level name, the copy's folder that holds the same file (`src` for `src/pkg/mod.py`) goes first on
    PYTHONPATH. -> ([those folders], [(package, environment) no folder of the copy holds])."""
    real_top = os.path.realpath(top)
    have = set(listed)
    out, stuck = [], []
    for link, info, src in _local_builds(linked):
        if os.path.isfile(src):  # a wheel built into the checkout (dist/…whl): its sources are the project's
            src = os.path.dirname(os.path.dirname(src))
        if src != real_top and not src.startswith(real_top + os.sep):
            continue
        project = os.path.relpath(src, real_top).replace(os.sep, "/")
        project = "" if project == "." else project + "/"
        entries = {}  # top-level name -> its shortest installed module path
        for line in _read(info / "RECORD").splitlines():
            f = line.rsplit(",", 2)[0] if line.count(",") >= 2 else line
            head = f.split("/", 1)[0]
            if not f.endswith(".py") or f.startswith("../") or head.endswith((".dist-info", ".data")) or \
                    "__pycache__" in f.split("/"):
                continue
            name = head[:-3] if head.endswith(".py") else head
            if name not in entries or len(f) < len(entries[name]):
                entries[name] = f
        env = os.path.relpath(link, str(dest)).replace(os.sep, "/")
        for name, f in sorted(entries.items()):
            # the copy's file at <project><prefix><f>, the shallowest prefix
            prefixes = sorted((h[len(project):-len(f)] for h in have
                               if h.startswith(project) and (h[len(project):] == f or
                                                             h[len(project):].endswith("/" + f))),
                              key=lambda p: (p.count("/"), p))
            if not prefixes:
                stuck.append({"package": name, "environment": env})
                continue
            mine = os.path.normpath(os.path.join(str(dest), project + prefixes[0]))
            if mine not in out:
                out.append(mine)
    return out, stuck


def _clear_caches(dest) -> None:
    for d, subs, _ in os.walk(dest):
        subs[:] = [s for s in subs if s not in DEP_DIRS and s != ".git"]
        if "__pycache__" in subs:
            shutil.rmtree(os.path.join(d, "__pycache__"), ignore_errors=True)
            subs.remove("__pycache__")


def _restore_base(top, base, dest, files) -> None:
    for f in files:
        dst = os.path.join(dest, f)
        p = subprocess.run(["git", "-C", top, "cat-file", "blob", f"{base}:{f}"], capture_output=True,
                           env=core.GIT_ENV)
        if p.returncode == 0:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            if os.path.islink(dst):
                os.remove(dst)
            with open(dst, "wb") as fh:
                fh.write(p.stdout)
        elif os.path.lexists(dst):
            os.remove(dst)
            # git keeps no empty folder: one left here would still import, as a namespace package
            folder = os.path.dirname(dst)
            while folder.startswith(str(dest) + os.sep) and not os.listdir(folder):
                os.rmdir(folder)
                folder = os.path.dirname(folder)
    _clear_caches(dest)


def _carry_git(top, dest) -> str:
    """Give the copy at `dest` the checkout's git repository, so a test that runs git on its own checkout (its files,
    branch, history or origin) sees in the copy what it sees in the checkout: a clone that shares the checkout's
    objects (no history is copied), with its branches, remote branches and tags, HEAD on the same branch and commit,
    the index at that commit and the checkout's origin URL. The work files stay the copy's. Returns '' when the copy
    has the repository, else why not (the copy then has none)."""
    parent = tempfile.mkdtemp(prefix=f"{PROVE_COPY}git-{os.getpid()}-", dir=os.path.dirname(str(dest)))
    try:
        clone = os.path.join(parent, "c")
        rc, _, err = core.sh(["git", "clone", "-q", "--shared", "--no-checkout", str(top), clone], timeout=120)
        if rc != 0:
            return f"git clone: {err or rc}"
        os.rename(os.path.join(clone, ".git"), os.path.join(str(dest), ".git"))
    finally:
        shutil.rmtree(parent, ignore_errors=True)
    head = _git(top, "rev-parse", "--verify", "-q", "HEAD")
    branch = _git(top, "symbolic-ref", "-q", "HEAD")
    url = _git(top, "config", "--get", "remote.origin.url")
    steps = [["fetch", "-q", "--prune", "--update-head-ok", str(top), "+refs/heads/*:refs/heads/*",
              "+refs/remotes/*:refs/remotes/*", "+refs/tags/*:refs/tags/*"],
             ["symbolic-ref", "HEAD", branch] if branch else ["update-ref", "--no-deref", "HEAD", head],
             ["reset", "-q"],
             ["remote", "set-url", "origin", url] if url else ["remote", "remove", "origin"]]
    for args in steps:
        rc, _, err = core.git(dest, *args, timeout=120)
        if rc != 0:
            shutil.rmtree(os.path.join(str(dest), ".git"), ignore_errors=True)
            return f"git {args[0]}: {err or rc}"
    return ""


_NODE_NAMED = re.compile(r"^test-|[-_]test$|^test$")


def _node_script(repo, runners, f, named=False) -> bool:
    """Does the node runner take `f` as a test although its name has no .test or .spec? node --test runs test-*,
    *-test, *_test and test.* scripts and every script in a test folder. A script there that another file of its
    folder imports or names in quotes is a helper (a harness, a fake binary), unless it is `named` on the command
    line."""
    r = owner(runners, f)
    p, name, stem, ext = _split(f)
    if r is None or r["name"] != "node" or ext not in (".js", ".mjs", ".cjs"):
        return False
    if _NODE_NAMED.search(stem):
        return True
    dirs = set(p.split("/")[:-1])
    if not dirs & {"test", "tests"} or dirs & (_SUPPORT_DIRS | {"fixtures", "__fixtures__", "testdata"}):
        return False
    if named:
        return True
    folder = p.rpartition("/")[0]
    named_by = re.compile(r"[\"'`/]" + re.escape(name) + r"[\"'`]")
    return not any(named_by.search(repo.text(g)) for g in repo.existing
                   if g != p and g.rpartition("/")[0] == folder and _lang(g) == "js")


def _no_runner(a, f) -> str:
    """Why no runner here takes test file `f`, and what would."""
    if getattr(a, "runner", None):
        return f"--runner {a.runner} leaves it out"
    if _lang(f) == "js":
        return "no runner here takes it: node is not on the PATH" if not shutil.which("node") else \
            "no runner here takes it: a package.json test script that runs jest, vitest or node --test makes one, " \
            "unless it builds first (a pretest script, tsc && node --test) or passes a node option devkit does not " \
            "know without `=`"
    return "no runner here takes it (dev test plan lists the runners found)"


_IMPORTS_ADDED = "cannot be proven: imports a file the change adds"
_IMPORT_STOPPED = "cannot be proven: stops at an import without the change"
_SETUP_STOPPED = "cannot be proven: fails in its setup or teardown without the change, not in its body"
_CHILD_STOPPED = "cannot be proven: a process it starts stops at an import without the change"
_HUNG_WITHOUT = "cannot be proven: it was still running when the run without the change reached its time limit"
_CUT_SHORT = "cannot be proven: the run without the change reached its time limit before this test had a result"
_SKIPPED_WITHOUT = "cannot be proven: its runner skips it, or expects its failure, without the change"
# inconclusive outcomes, listed, never red
_CHECKOUT_IMPORT = "cannot be proven: imported the checkout's "  # + the changed files it imported
_NO_IMPORT_RECORD = "cannot be proven: no record of what the run imported"
_NOT_FROM_COPY = "cannot be proven: imported none of the changed files from the copy"
# a test of a module that keeps its change (_rebuild_helpers) that passes without the change: + the module's first
# difference outside its helpers' bodies
_HELPERS_KEPT = "cannot be proven: its module keeps a change outside its helpers' bodies: "
# a test of a JavaScript or TypeScript module that changed outside its tests, which devkit does not rebuild
# (_rebuild_helpers), that passes without the change
_JS_KEPT = "cannot be proven: its module keeps its change: " + _JS_NOT_REBUILT
# a test named for a test helper the change adds that it imports (test_hosts.py for hosts.py), which passes without
# the change: the helper stays in the copy for the tests that use it (_prove), so the test ran it as it is now: + the
# helpers
_ADDED_HELPER_KEPT = "cannot be proven: it tests a test helper the change adds, which the run without the change keeps: "
# a test whose run without the change undid test support it reaches (its module rebuilt, a rebuilt module or a test
# helper file it imports) that fails there on anything but an assertion, and passes once more with that support as it
# is now (_prove): + what it raised
_NOT_ASSERTION = "cannot be proven: without the change it fails on "

_NOT_PROVEN = ("skipped", "expected failure", _IMPORTS_ADDED, _IMPORT_STOPPED, _SETUP_STOPPED, _SKIPPED_WITHOUT,
               _CHILD_STOPPED, _HUNG_WITHOUT, _CUT_SHORT,
               _NO_IMPORT_RECORD, _NOT_FROM_COPY, _JS_KEPT)


def _not_proven(verdict: str) -> bool:
    return verdict in _NOT_PROVEN or verdict.startswith((_CHECKOUT_IMPORT, _HELPERS_KEPT, _NOT_ASSERTION,
                                                         _ADDED_HELPER_KEPT))


# The run without the change records which files each Python process ran: this sitecustomize, first on the copy's
# PYTHONPATH, adds an audit hook before it runs the project's own sitecustomize (the next one on the path). The hook
# sees each code object a module runs (the "exec" event: an import, runpy, a cached .pyc under its source's name), so
# an import inside patch.dict(sys.modules), or one undone before the process ends, is still recorded; and it sees each
# process the run starts: a Python child that skips the recorder (-I, -E or -S, or an environment whose PYTHONPATH
# leaves out the recorder's folder) is written down as unrecorded, since what it imported is unknown; and it sees each
# file opened for reading (the "open" event), so a changed data file the run read from the copy counts as evidence too.
# Each process appends to its own record (<pid>.jsonl) as it goes: a path per line, {"read": <path>}, or
# {"unrecorded": <command>}. The records
# folder and the roots are written into this file, so a suite that clears its environment loses neither.
_IMPORT_RECORDER = """import _thread, json, os, shlex, sys, time

_OUT = %(out)r
_ROOTS = [r.lower() for r in %(roots)r]
_HERE = %(here)r
_BINS = %(bins)r  # the bin folders of the copy's own environments, whose Python starts this recorder without PYTHONPATH
_seen, _read, _opened, _busy = set(), set(), set(), set()  # _read: the files read, resolved; _opened: their
# spellings as opened; _busy: the threads inside the hook, so its own work raises no event
_PY = ("python", "python3", "pythonw")
_SHELLS = ("sh", "bash", "zsh", "dash", "ksh")
_SEPARATORS = (";", "&", "|")
_PRINTERS = ("echo", "printf")  # programs that print their words and start none of them


def _write(item):
    with open(os.path.join(_OUT, "%%d.jsonl" %% os.getpid()), "a") as fh:
        fh.write(json.dumps(item) + "\\n" if item is not None else "")


def _python(word):
    base = os.path.basename(word).lower().removesuffix(".exe")
    return base.rstrip("0123456789.") in _PY or os.path.realpath(word) == os.path.realpath(sys.executable)


def _starts_recorder(word, env):
    \"\"\"Whether the Python `word` names belongs to an environment that starts the recorder by itself.\"\"\"
    if os.sep not in word:
        path = (os.environ if env is None else env).get("PATH", "")
        found = [os.path.join(d, word) for d in path.split(os.pathsep) if d]
        word = next((p for p in found if os.access(p, os.X_OK)), "")
    return bool(word) and os.path.realpath(os.path.dirname(os.path.abspath(word))) in _BINS


def _skips(argv, env):
    \"\"\"Whether the Python command argv (with env, None: this process's) runs without the recorder.\"\"\"
    own = _starts_recorder(argv[0], env)
    i = 1
    while i < len(argv):
        w = argv[i]
        if w == "--check-hash-based-pycs":  # the one long option that takes a value, the next word
            i += 2
            continue
        if not w.startswith("-") or w in ("-", "--") or w.startswith(("-c", "-m", "--")):
            break
        if w.startswith(("-W", "-X")):
            i += 2 if w in ("-W", "-X") else 1  # a separate value is the next word
            continue
        if set(w[1:]) & set("S" if own else "IES"):
            return True
        i += 1
    if own:
        return False
    path = (os.environ if env is None else env).get("PYTHONPATH", "")
    return _HERE not in [os.path.realpath(p) for p in os.fsdecode(path).split(os.pathsep) if p]


def _assignment(w):
    name, eq, _ = w.partition("=")
    return bool(eq) and name.isidentifier()


def _unwrap(argv, env):
    \"\"\"argv without its leading NAME=value words and env wrappers (/usr/bin/env -i A=1 …) -> (argv, the environment
    the rest runs with).\"\"\"
    argv, env = list(argv), dict(os.environ if env is None else env)
    while argv:
        if _assignment(argv[0]):
            k, _, v = argv.pop(0).partition("=")
            env[k] = v
        elif os.path.basename(argv[0]) == "env":
            argv.pop(0)
            while argv and (argv[0].startswith("-") or _assignment(argv[0])):
                w = argv.pop(0)
                if w == "--":
                    break
                if w in ("-", "-i", "--ignore-environment"):
                    env = {}
                elif _assignment(w):
                    k, _, v = w.partition("=")
                    env[k] = v
                elif w.startswith("--unset="):
                    env.pop(w[8:], None)
                elif w in ("-u", "--unset", "-C", "--chdir", "-P") and argv:
                    v = argv.pop(0)
                    if w in ("-u", "--unset"):
                        env.pop(v, None)
                elif w in ("-S", "--split-string") and argv:
                    argv = shlex.split(argv.pop(0)) + argv
        else:
            break
    return argv, env


def _shell_line(argv):
    \"\"\"The command line a shell's argv runs (sh -c, bash -lc, sh -ec), or None.\"\"\"
    i, command = 1, False
    while i < len(argv) and argv[i][:1] in "-+" and argv[i] not in ("-", "--"):
        w = argv[i]
        if w in ("-o", "+o", "-O", "+O", "--rcfile", "--init-file"):  # an option whose value is the next word
            i += 2
            continue
        command = command or (not w.startswith("--") and "c" in w[1:])
        i += 1
    if command and i < len(argv) and argv[i] == "--":  # bash -c -- 'line': the line follows the end of options
        i += 1
    return argv[i] if command and i < len(argv) else None


def _pythons(argv, env, depth=0):
    \"\"\"The Python commands argv starts -> [(argv, environment)].\"\"\"
    argv, env = _unwrap(argv, env)
    if not argv or depth > 4:
        return []
    if _python(argv[0]):
        return [(argv, env)]
    if os.path.basename(argv[0]) in _SHELLS:
        line = _shell_line(argv)
        return _in_line(line, env, depth + 1) if line is not None else []
    if os.path.basename(argv[0]) in _PRINTERS:
        return []
    # a program that runs the rest of its words (timeout 30 python, nice -n 5 python, xargs sh -c …, timeout 30 env -i
    # python): what starts at its first word that is a Python, a shell or env
    for i, w in enumerate(argv[1:], 1):
        if _python(w) or os.path.basename(w) in _SHELLS + ("env",):
            return _pythons(argv[i:], env, depth + 1)
    return []


def _substitutions(line):
    \"\"\"The command lines inside a shell line's $( ) and backticks, outside single quotes: each runs, whatever the
    command around it (echo, printf) does with its output.\"\"\"
    found, i, quote = [], 0, ""
    while i < len(line):
        c = line[i]
        if c == "\\\\" and quote != "'":
            i += 2
            continue
        if c in "'\\"" and quote in ("", c):  # a quote opens, or closes the one open
            quote = "" if quote == c else c
        elif quote != "'" and line.startswith("$(", i):
            depth, j = 0, i + 1
            while j < len(line):
                depth += {"(": 1, ")": -1}.get(line[j], 0)
                if not depth:
                    break
                j += 1
            found.append(line[i + 2:j])
            i = j
        elif quote != "'" and c == "`":
            j = line.find("`", i + 1)
            j = len(line) if j < 0 else j
            found.append(line[i + 1:j])
            i = j
        i += 1
    return found


def _in_line(line, env, depth=0):
    \"\"\"The Python commands a shell line starts: each command of it and of its command substitutions, or the first
    Python word in it (time python, nohup python …).\"\"\"
    if depth > 4:
        return []
    found = [x for inner in _substitutions(line) for x in _in_line(inner, env, depth + 1)]
    spaced = line
    for sep in _SEPARATORS:
        spaced = spaced.replace(sep, " %%s " %% sep)
    try:
        words = shlex.split(spaced)
    except ValueError:
        words = spaced.split()
    commands, here = [], []
    for w in words + [";"]:
        if w in _SEPARATORS:
            commands, here = commands + [here], []
        else:
            here.append(w)
    for c in commands:
        found += _pythons(c, env, depth)
    return found


def _words(x):
    if isinstance(x, (str, bytes, os.PathLike)):
        return [os.fsdecode(x)]
    return [os.fsdecode(w) for w in x or () if isinstance(w, (str, bytes, os.PathLike))]


def _env(e):
    if e is None or not hasattr(e, "items"):
        return None
    return {os.fsdecode(k): os.fsdecode(v) for k, v in e.items() if isinstance(v, (str, bytes))}


def _started(argv, found):
    if any(_skips(a, e) for a, e in found):
        _write({"unrecorded": " ".join(argv)[:300]})


def _test_now():
    \"\"\"The test this process runs now: pytest names it in its environment, unittest by the TestCase on the stack of
    this thread, else of the main one.\"\"\"
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return os.environ["PYTEST_CURRENT_TEST"].rpartition(" (")[0]
    frames = sys._current_frames()
    for f in (frames.get(_thread.get_ident()), frames.get(_MAIN)):
        while f is not None:
            if f.f_code.co_name == "run" and f.f_code.co_filename.endswith(os.path.join("unittest", "case.py")):
                return f.f_locals["self"].id()
            f = f.f_back
    return None


_START, _MAIN = time.time(), _thread.get_ident()


def _hook(event, args):
    me = _thread.get_ident()
    if me in _busy:
        return
    _busy.add(me)
    try:
        if event in ("subprocess.Popen", "os.exec", "os.posix_spawn", "os.spawn", "os.system"):
            now = _test_now()
            if now:
                _write({"spawn": now, "at": time.time()})
        if event == "sys.excepthook" and isinstance(args[2], (ImportError, FileNotFoundError)):
            # the process ends on it: the module it could not import, and the test that started the process
            _write({"died": f"{type(args[2]).__name__}: {args[2]}", "module": getattr(args[2], "name", None) or "",
                    "at": _START, "test": (os.environ.get("PYTEST_CURRENT_TEST") or "").rpartition(" (")[0]})
        if event == "exec":
            f = getattr(args[0], "co_filename", None)
            if isinstance(f, str) and f not in _seen and os.path.isabs(f):
                _seen.add(f)
                real = os.path.realpath(f)
                low = real.lower()
                if any(low == r or low.startswith(r + os.sep) for r in _ROOTS):
                    _write(real)
        elif event == "open" and isinstance(args[0], (str, bytes)) and args[0] not in _opened:
            # a file read for its data (a module's source is the exec event's): {"read": path}. An open that empties
            # the file first (w+, x+, O_TRUNC, O_EXCL) reads none of its old content.
            mode, flags = args[1], args[2] or 0
            reading = ("r" in mode or "a" in mode and "+" in mode) if isinstance(mode, str) else \\
                flags & getattr(os, "O_ACCMODE", 3) != os.O_WRONLY and not flags & (os.O_TRUNC | os.O_EXCL)
            if not reading:
                return
            _opened.add(args[0])  # this spelling was read: the next read of it is the same file
            real = os.path.realpath(os.fsdecode(args[0]))
            low = real.lower()
            if real not in _read and not low.endswith((".py", ".pyc")) and \\
                    any(low.startswith(r + os.sep) for r in _ROOTS):
                _read.add(real)
                _write({"read": real})
        elif event == "subprocess.Popen":
            exe, argv, env = args[0], _words(args[1]), _env(args[3])
            if isinstance(args[1], (str, bytes)):
                _started(argv, _in_line(argv[0], env))
            else:
                exe = _words(exe)[0] if exe is not None and _words(exe) else None
                # executable= runs that program with argv[0] as its name only
                run = [exe] + argv[1:] if exe and argv and _python(exe) and not _python(argv[0]) else argv
                _started(argv, _pythons(run, env))
        elif event in ("os.exec", "os.posix_spawn"):
            argv = _words(args[1])
            _started(argv, _pythons(argv, _env(args[2])))
        elif event == "os.spawn":
            argv = _words(args[2])
            _started(argv, _pythons(argv, _env(args[3])))
        elif event == "os.system":
            argv = _words(args[0])
            _started(argv, _in_line(argv[0], None) if argv else [])
    except Exception:
        pass
    finally:
        _busy.discard(me)


if _OUT and getattr(sys, "_devkit_recorder", "") != _OUT:  # once, however many ways it started
    sys._devkit_recorder = _OUT
    _write(None)
    sys.addaudithook(_hook)


def _project_sitecustomize():
    import importlib.machinery, importlib.util
    for p in list(sys.path):
        if os.path.realpath(p or os.curdir) == _HERE:
            continue
        spec = importlib.machinery.PathFinder.find_spec("sitecustomize", [p or os.curdir])
        if spec and spec.loader and os.path.dirname(os.path.realpath(spec.origin or "")) != _HERE:
            spec.loader.exec_module(importlib.util.module_from_spec(spec))
            break


if __name__ == "sitecustomize":  # started from an environment's .pth, the project's own still runs by itself
    _project_sitecustomize()
"""


def _import_recorder(dest, top, name="imports", venvs=()) -> tuple:
    """A folder with the recorder (_IMPORT_RECORDER) beside the copy, <dest>-<name> -> (folder for PYTHONPATH, records
    folder, environment for the run). The copy's own environments (`venvs`) start it too, from a .pth file, so a child
    that runs their Python without PYTHONPATH (an environment of its own, -I or -E) leaves its record."""
    folder = Path(f"{dest}-{name}")
    records = folder / "records"
    records.mkdir(parents=True, exist_ok=True)
    roots = [os.path.realpath(top), os.path.realpath(dest)]
    (folder / "sitecustomize.py").write_text(_IMPORT_RECORDER % {"out": str(records), "roots": roots,
                                                                 "here": os.path.realpath(folder),
                                                                 "bins": [os.path.realpath(os.path.join(v, "bin"))
                                                                          for v in venvs]})
    start = f"import sys; exec(open({str(folder / 'sitecustomize.py')!r}).read(), {{'__name__': 'devkit_recorder'}})\n"
    for v in venvs:
        for site in glob.glob(glob.escape(str(v)) + "/lib/python*/site-packages"):
            Path(site, "00_devkit_recorder.pth").write_text(start)
    return str(folder), str(records), {}


def _checkout_builds(linked, real_top) -> set:
    """The top-level names a linked virtual environment holds as a built copy of the checkout's own package (a
    dist-info whose direct_url.json names a folder of the checkout, not editable)."""
    names = set()
    for link, info, src in _local_builds(linked):
        if src == real_top or src.startswith(real_top + os.sep) or real_top.startswith(src + os.sep):
            for line in _read(info / "RECORD").splitlines():
                head = line.split(",", 1)[0].split("/", 1)[0]
                if head.endswith(".py") or "/" in line.split(",", 1)[0]:
                    names.add(head[:-3] if head.endswith(".py") else head)
    return names


def _linked_checkout_sources(top, linked, changed) -> list:
    """The changed JS/TS files a linked node_modules reaches in the checkout: the copy links the checkout's
    node_modules, and its links to workspace packages (npm, pnpm and yarn workspaces) resolve there, into the
    checkout's own packages, where the change stays. A run that imports such a package loads the checkout's code."""
    real_top = os.path.realpath(top)
    js = [f for f in changed if _lang(f) == "js"]
    targets = set()
    for link in linked if js else ():
        if os.path.basename(link) != "node_modules":
            continue
        folder = os.path.realpath(link)
        entries = []
        with contextlib.suppress(OSError):
            for entry in os.scandir(folder):
                if entry.name.startswith("@") and entry.is_dir(follow_symlinks=False):
                    with contextlib.suppress(OSError):
                        entries += list(os.scandir(entry.path))
                else:
                    entries.append(entry)
        for entry in entries:
            if entry.is_symlink():
                t = os.path.realpath(entry.path)
                if t.startswith(real_top + os.sep) and "node_modules" not in t[len(real_top):].split(os.sep):
                    targets.add(t)
    return sorted(f for f in js if any(os.path.realpath(os.path.join(top, f)).startswith(t + os.sep)
                                       for t in targets))


def _file_ids(paths) -> dict:
    """The files of `paths` by identity (device, inode) -> {identity: path}: a path in another letter case on a
    case-insensitive disk, or through a link, is the same file."""
    out = {}
    for x in paths:
        with contextlib.suppress(OSError):
            st = os.stat(x)
            out[(st.st_dev, st.st_ino)] = x
    return out


def _dead_children(records, dest, undone) -> dict:
    """The tests whose child process ended because it could not import a module the run undid -> {test: its error}. A
    process that ends on an import error records it, with the time it started; the test is the one its environment
    names (pytest), else the last one that had started a process by then."""
    spawned, died = [], []
    for rec in Path(records).glob("*.jsonl"):
        for line in _read(rec).splitlines():
            with contextlib.suppress(ValueError):
                item = core.load_json(line)
                if isinstance(item, dict) and isinstance(item.get("at"), (int, float)):
                    (died if "died" in item else spawned).append(item)
    spawned.sort(key=lambda x: x["at"])
    out = {}
    for x in died:
        module = "/" + str(x.get("module") or "").replace(".", "/")
        if not (_names_added(x["died"], dest, undone) or module != "/" and any(
                (("/" + f[:-3]).removesuffix("/__init__") + "/").find(module + "/") >= 0 for f in undone if f.endswith(".py"))):
            continue
        test = x.get("test") or next((s["spawn"] for s in reversed(spawned) if s["at"] <= x["at"]), "")
        if test:
            out.setdefault(test, x["died"])
    return out


def _same_test(told, id_) -> bool:
    """Whether a name a test process or its runner gave is the test `id_`. pytest's starts at its rootdir, the id at
    the folder it ran in, so one path may hold more folders than the other."""
    if told == id_:
        return True
    (a, sep, rest), (b, _, other) = told.partition("::"), id_.partition("::")
    return bool(sep) and rest == other and ("/" + a).endswith("/" + b) or bool(sep) and rest == other and \
        ("/" + b).endswith("/" + a)


def _import_evidence(records, top, dest, changed, linked, config=()) -> dict:
    """Where the run without the change imported the changed Python files from -> {from_copy, from_checkout,
    recorded, unrecorded}: from_copy, the files imported from the copy (the change undone), and the changed data files
    it read there; from_checkout, those
    imported from the checkout, where the change stays, or from a built copy of the checkout's package in its
    environment; recorded, how many processes left a record; unrecorded, the Python processes the run started that
    skipped the recorder. Files are compared by identity, not by how their path is spelled. `config`: the names of the
    files the runner itself reads as its configuration, whose reading says nothing about the tests."""
    seen, read, recorded, unrecorded = set(), set(), 0, []
    for rec in sorted(Path(records).glob("*.jsonl")):
        recorded += 1
        for line in _read(rec).splitlines():
            with contextlib.suppress(ValueError):  # the test's own code runs in the process that writes the record
                item = core.load_json(line)
                if isinstance(item, str):
                    seen.add(item)
                elif isinstance(item, dict) and isinstance(item.get("unrecorded"), str):
                    unrecorded.append(item["unrecorded"])
                elif isinstance(item, dict) and isinstance(item.get("read"), str):
                    read.add(item["read"])
    real_top, real_dest = os.path.realpath(top), os.path.realpath(dest)
    builds = _checkout_builds(linked, real_top)
    ids = _file_ids(seen)

    def ran(path):
        with contextlib.suppress(OSError):
            st = os.stat(path)
            return (st.st_dev, st.st_ino) in ids
        return False

    from_copy, from_checkout = [], []
    for f in (x for x in changed if x.endswith(".py")):
        if ran(os.path.join(real_top, f)):
            from_checkout.append(f)
            continue
        inside = [x.split("/site-packages/", 1)[1] for x in seen if "/site-packages/" in x]
        if any(i.split("/", 1)[0].removesuffix(".py") in builds and (f == i or f.endswith("/" + i)) for i in inside):
            from_checkout.append(f)
        elif ran(os.path.join(real_dest, f)):
            from_copy.append(f)
    # a changed data file the run read from the copy is evidence too: the run saw it without the change
    data = _file_ids(read)
    for f in (x for x in changed if not x.endswith(".py") and x.rpartition("/")[2] not in config):
        with contextlib.suppress(OSError):
            st = os.stat(os.path.join(real_dest, f))
            if (st.st_dev, st.st_ino) in data:
                from_copy.append(f)
    linked_js = _linked_checkout_sources(top, linked, changed)
    return {"from_copy": sorted(from_copy), "from_checkout": sorted(from_checkout + linked_js), "recorded": recorded,
            "unrecorded": sorted(set(unrecorded)), "py": sorted(from_checkout), "js": linked_js}
# how a runner says a module or file could not be imported or found
_IMPORT_FAILED = re.compile(r"ModuleNotFoundError|ImportError|No module named|Failed to import|collection failure|"
                            r"Cannot find module|ERR_MODULE_NOT_FOUND|Failed to (?:load|resolve)|could not be resolved")
# a failed assertion that only mentions an import error (ImportError not raised) reached its assertion
_ASSERTION_FAILED = re.compile(r"^(?:E\s+)?(?:[\w.]+\.)?(?:AssertionError\b|assert\b|Expected\b|expect\()")
# a message that opens with an import or collection error: after pytest's `E`, Node's `Error:` or `Error [CODE]:`, or
# an error's module; vite's own words for a module it cannot load or resolve
_IMPORT_STOP = re.compile(r"(?:E\s+)?(?:Error(?:\s*\[\w+\])?:\s*)?(?:[\w.]+\.)?(?:ModuleNotFoundError|ImportError|"
                          r"No module named|Failed to import|collection failure|Cannot find module|"
                          r"ERR_MODULE_NOT_FOUND|Failed to load url|Failed to resolve import)")


def _stopped_at_import(message: str) -> bool:
    """The test stopped at an import or collection error, before any assertion ran: its message opens with one. A
    failure whose message only mentions one ("RuntimeError: Failed to load the settings") reached the code it tests."""
    msg = ui.ANSI_RE.sub("", message or "").strip()
    return bool(msg) and not _ASSERTION_FAILED.match(msg) and bool(_IMPORT_STOP.match(msg))


def _names_added(message, dest, added) -> bool:
    """The test stopped at a Python file of the copy that the change adds and the run undid: an import hook of an
    editable install opens the module it maps, and says that there is no such file."""
    return "FileNotFoundError" in (message or "") and any(
        os.path.join(d, f) in message for f in added if f.endswith(".py") for d in {str(dest), os.path.realpath(dest)})


def _cover(res, f, id_):
    """For test `id_` of file `f`, which has no result of its own in `res`: the failure that stopped it before it ran
    -> ("load", message) when its file or module could not be loaded (a loader or collection failure; a run that
    died before any test reported, as unittest does when a named module raises anything but ImportError, or on an
    import error), ("setup", message) when the class or module setup around it failed, or None. Another test's
    failure, even in the same file, is no evidence about this one."""
    for c in res["cases"]:
        cid = c["id"]
        if c["status"] == "failed" and (cid == f or any(id_.startswith(cid + sep) for sep in (".", "::", "#"))):
            return ("load" if cid == f or c.get("load_failed") else "setup"), c["message"]
    if res["crash"]:
        died = [c["message"] for c in res["failures"]]
        died = [m for m in died if _IMPORT_FAILED.search(m or "")] or (died if not res["cases"] else [])
        if died:
            return "load", died[0]
    return None


def _proof_path(top):
    key = hashlib.sha256(str(Path(top).resolve()).encode()).hexdigest()
    return core.STATE / "lesson-proofs" / f"{key}.json"


PROOF_FILES = 4096
PROOF_BYTES = 64 * 1024 * 1024
_PROOF_CACHES = {".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"}


def _proof_snapshot(top, files=None):
    """A bounded identity of the files a proof copy holds, or unknown ({}). Never follow external dependencies.

    `files`: the copy's list (default _copy_files(top)), so the checkout and its copy are compared over the same files:
    tracked and untracked ones, not ignored ones (build output, local caches), which the copy leaves out. Interpreter
    and tool caches are no input. Linked dependency trees and symbolic links cannot be certified by a checkout-only
    receipt. The bound is work (PROOF_FILES files, PROOF_BYTES bytes), never wall-clock time, so a loaded machine
    gets the same evidence. Hashes stay local.
    """
    root, hashes = Path(top).resolve(), {}
    remaining = PROOF_BYTES
    listed = _copy_files(str(root)) if files is None else list(files)
    if not listed or len(listed) > PROOF_FILES or _dep_folders(str(root), listed):
        return {}
    try:
        for rel in dict.fromkeys(listed):
            parts = rel.split("/")
            if _PROOF_CACHES & set(parts[:-1]) or parts[-1] == ".DS_Store":
                continue
            path = root / rel
            if path.is_symlink():
                return {}
            if not path.exists():
                continue  # deleted in the checkout: the copy leaves it out too
            if not path.is_file() or path.stat().st_size > remaining:
                return {}
            raw = path.read_bytes()
            remaining -= len(raw)
            if remaining < 0:
                return {}
            hashes[rel] = hashlib.sha256(raw).hexdigest()
    except (OSError, ValueError):
        return {}
    return hashes


def _proof_runtime():
    """Identity of the isolated interpreter and fixed launcher; inherited Python settings are not inputs."""
    try:
        executable = str(Path(sys.executable).resolve())
        raw = Path(executable).read_bytes()
        return hashlib.sha256(raw + Path(__file__).read_bytes() +
                              json.dumps([executable, sys.version, "isolated-unittest-v1",
                                          _ISOLATED_UNITTEST]).encode()).hexdigest()
    except OSError:
        return ""


def prevention_proof(top, check: str, scope: str = "", *, cache=None):
    """Return fresh locally generated causal evidence for an exact check; never run a stored reference."""
    from . import state
    memo = {} if cache is None else cache
    key = str(Path(top).resolve())
    if ("receipt", key) not in memo:
        memo["receipt", key] = state.read(_proof_path(top)) or {}
    doc = memo["receipt", key]
    checks = doc.get("checks")
    if not isinstance(checks, dict):
        return None
    item = checks.get(check)
    if not isinstance(item, dict) or (scope and doc.get("scope") != scope):
        return None
    ts = item.get("ts")
    if type(ts) not in (int, float) or not 0 <= time.time() - ts <= 30 * 86400:
        return None
    if "runtime" not in memo:
        memo["runtime"] = _proof_runtime()
    if doc.get("snapshot_version") != 3 or doc.get("isolation") != "isolated-unittest-v1" or \
            doc.get("runtime") != memo["runtime"]:
        return None
    hashes = doc.get("hashes")
    if ("snapshot", key) not in memo:
        memo["snapshot", key] = _proof_snapshot(top)
    if not isinstance(hashes, dict) or not hashes or any(not isinstance(k, str) for k in hashes) or \
            memo["snapshot", key] != hashes:
        return None
    if item.get("without_change") != "failed" or item.get("verdict") != "proves the change":
        return None
    return item


def _record_prevention_proofs(top, rows, hashes, baseline, *, imports_attested=False):
    from . import state
    if not imports_attested or not hashes or _proof_snapshot(top) != hashes:
        return
    runtime = _proof_runtime()
    if not runtime:
        return
    proven = {f"{r['file']}::{r['id']}": dict(r, baseline=baseline, ts=int(time.time()))
              for r in rows if r["verdict"] == "proves the change" and r["without_change"] == "failed"}
    if not proven:
        return
    scope = project_key(top)[0]

    def save(doc):
        old = doc.get("checks") if (doc.get("scope") == scope and doc.get("hashes") == hashes
                                    and doc.get("runtime") == runtime) else {}
        doc.update(scope=scope, hashes=hashes, runtime=runtime, snapshot_version=3,
                   isolation="isolated-unittest-v1",
                   checks=dict(list({**(old or {}), **proven}.items())[-256:]))
    state.update(_proof_path(top), save)
    return True


PROVE_COPY = "devkit-prove-"
_PROVE_OWNER = re.compile(r"devkit-prove-(?:git-)?(\d+)-")
PROVE_COPY_DAYS = 1


_REMOVE_PASSES = 256  # _remove_tree's passes: one per level of folders a stopped test left locked


def _remove_tree(path) -> bool:
    """Remove folder `path` with all it holds, read-only and unreadable folders a test left in it too: a removal
    refused there makes the folder and what failed readable and writable for their owner and is tried again. A pass
    lists a folder only once an earlier one unlocked it, one more level for each folder locked inside another, so the
    passes go on while one unlocks something. Links are removed, never followed. -> whether `path` is gone (a file
    locked beyond its owner's mode, as an immutable flag locks it, keeps it)."""
    unlocked = []  # what this pass gave back to its owner

    def unlock(func, p, _exc):
        for d in (os.path.dirname(p), p):
            try:
                if not os.path.islink(d):
                    mode = os.lstat(d).st_mode & 0o7777
                    if mode | 0o700 != mode:
                        os.chmod(d, mode | 0o700)
                        unlocked.append(d)
            except OSError:
                pass
        if func in (os.unlink, os.remove, os.rmdir):
            try:
                func(p)
            except OSError:
                pass
    for _ in range(_REMOVE_PASSES):  # bounded: a process still running in the copy could keep locking new folders
        if not os.path.lexists(path):
            break
        unlocked.clear()
        shutil.rmtree(path, onerror=unlock)
        if not unlocked:  # each pass unlocks something new or ends
            break
    return not os.path.lexists(path)


def _process_gone(pid) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except (PermissionError, OverflowError):
        return False
    return pid <= 1


def sweep_prove_copies(parent, now=None) -> list:
    """Remove the copies of proof runs that ended without removing their own (a crash, a closed terminal): folders
    named devkit-prove-* in `parent`, older than PROVE_COPY_DAYS, whose run's process is gone. A copy names that
    process (devkit-prove-<pid>-…); an older copy names none, and then only its age counts. -> the removed names."""
    return _sweep(parent, PROVE_COPY, _PROVE_OWNER, now)


def sweep_run_folders(parent, now=None) -> list:
    """Remove the folders of test runs killed before they removed their own (devkit-run-<pid>-…), as
    sweep_prove_copies does for proof copies: older than PROVE_COPY_DAYS, their process gone. -> the removed names."""
    return _sweep(parent, RUN_WORK, _RUN_OWNER, now)


def _sweep(parent, prefix, owner_name, now=None) -> list:
    now, gone = now or time.time(), []
    try:
        entries = list(os.scandir(parent))
    except OSError:
        return []
    for entry in entries:
        if not entry.name.startswith(prefix):
            continue
        try:
            st = entry.stat(follow_symlinks=False)
        except OSError:
            continue
        if not entry.is_dir(follow_symlinks=False) or st.st_uid != os.getuid() or \
                now - st.st_mtime < PROVE_COPY_DAYS * 86400:
            continue
        owner = owner_name.match(entry.name)
        if owner and not _process_gone(int(owner.group(1))):
            continue
        if _remove_tree(entry.path):  # what a stopped test locked in it too
            gone.append(entry.name)
    return gone


def _place(res, members) -> list:
    """The results of a run beside the test file and selection each answers to -> [((file, test id), result)]."""
    hits = []
    for c in res["cases"]:
        for f, units, ids in members:
            if _member(c, f, units, ids):
                hits.append(((f, c["id"]), c))
                break
    return hits


def _run_without(top, base, dest, groups, found, change, env, *, limit, slowest, linked, venvs, listed,
                 isolated) -> SimpleNamespace:
    """The proof's second half, in the copy `dest`: undo the change, run the same tests, and run once more those whose
    failure may come from the test support that was undone.
    -> without: each test's result there; limit: the seconds a run got; evidence and by_file: what the tests imported
    (by_file: a test file's own, when the run's was incomplete); dead: _dead_children; rerun and again_now: the tests
    run once more with the support as it is now, and whether they failed on an assertion there; imports_attested."""
    undo, support, imports_attested = change.undo, change.support, True
    without, by_file, again_now = {}, {}, {}
    for f, text in change.inner.items():  # before _restore_base, which clears the copy's bytecode caches
        Path(dest, f).write_bytes(text.encode("utf-8", "surrogateescape"))
    _restore_base(top, base, dest, undo)
    recorder, records, recorder_env = _import_recorder(dest, top, venvs=venvs)
    bare = dict(env, **recorder_env, PYTHONPATH=os.pathsep.join(
        [p for p in [env.get("PYTHONPATH") or os.environ.get("PYTHONPATH"), recorder] if p]))
    # a run that takes ten times as long without the change hangs: a loop that no longer ends, a wait for nothing
    limit = min(limit, max(60, 10 * slowest))
    for r, sel, members in groups.values():
        res = run_tests(dest, r, files=sel["files"], ids=sel["ids"], env=bare, own_temp=True, timeout=limit,
                        **({"isolated_imports": True} if isolated else {}))
        imports_attested = imports_attested and res.get("imports_attested") is True
        for key, c in _place(res, members):
            without[key] = (c["status"], c["message"], "load" if c.get("load_failed") else c.get("stopped", ""),
                            c.get("failure") or "an error its runner did not name")
        # a test with no result of its own: only a failure that stopped it before it ran says what happened
        # to it; else it did not run, as far as anyone can tell
        for f, units, ids in members:
            for key in [k for k in found if k[0] == f and k not in without]:
                if res["timed_out"]:
                    hung = _same_test(res["hung"], key[1])
                    without[key] = ("timed out" if hung else "stopped", f"stopped after {_fmt(limit)}"
                                    + ("" if hung else f"; still running: {res['hung'] or 'its runner names no test'}"),
                                    "", "")
                    continue
                cover = _cover(res, f, key[1])
                without[key] = ("failed", _tail_line(cover[1]), cover[0], "") if cover else \
                    ("not run", "", "", "")
    by_pytest = any(r["name"] == "pytest" for r, _, _ in groups.values())
    config = [n for n, _ in _PYTEST_CONFIGS] if by_pytest else []
    evidence = _import_evidence(records, top, dest, undo, linked, config)
    dead = _dead_children(records, dest, undo)
    seen = set(_import_evidence(records, top, dest, sorted(support), linked)["from_copy"]) if support else set()
    # a Python child that skipped the recorder leaves the run's record incomplete: run each test file again
    # with a record of its own, so only the files that start such a child lose their proof. Only a Python
    # test file outside --isolated-imports has its verdict read from a record: no other file runs again.
    each = [(r, f, ids) for r, _, ms in groups.values() for f, _, ids in ms]
    if evidence["unrecorded"] and len(each) > 1:
        for n, (r, f, ids) in enumerate(each):
            if _lang(f) != "py" or isolated:
                continue
            recorder, records, recorder_env = _import_recorder(dest, top, f"imports-{n}", venvs)
            one = dict(bare, **recorder_env, PYTHONPATH=os.pathsep.join(
                [p for p in [env.get("PYTHONPATH") or os.environ.get("PYTHONPATH"), recorder] if p]))
            again = run_tests(dest, r, files=[] if ids else [f], ids=list(ids or []), env=one, own_temp=True,
                              timeout=limit)
            by_file[f] = _import_evidence(records, top, dest, undo, linked, config)
            if not any(not c.get("load_failed") for c in again["cases"]):
                # the file did not load this time (the first run left state that stops it): its record says
                # nothing about what its tests import
                by_file[f]["recorded"] = 0
    rerun = {key for key, (st, msg, stop, failure) in without.items()
             if st == "failed" and failure != "assertion" and stop not in ("load", "setup") and
             not _stopped_at_import(msg) and (key[0] in support or change.reaches.get(key[0]) or
                                              _lang(key[0]) == "py" and seen - {key[0]})}
    # a fresh copy, as the first runs had: what a run left in this one (a folder its test stopped before
    # removing) would fail the rerun for a reason that is no part of the change. It sits where this one was,
    # so the PYTHONPATH folders lead into it as they did. A copy that cannot
    # be removed gives no rerun: its tests stay unproven
    if rerun and _remove_tree(dest):
        os.makedirs(dest)
        _copy_worktree(top, dest, listed)
        _carry_git(top, dest)
        _restore_base(top, base, dest, [f for f in undo if f not in support])
        for r, sel, members in groups.values():
            mine = [m for m in members if any(k[0] == m[0] for k in rerun)]
            if not mine:
                continue
            res = run_tests(dest, r, files=[f for f, _, ids in mine if not ids],
                            ids=[i for _, _, ids in mine for i in ids or ()], env=env, own_temp=True, timeout=limit,
                            **({"isolated_imports": True} if isolated else {}))
            # only an assertion failure proves, as in the run without the change: an error there may come from
            # what an earlier run left outside the copy (a folder in the home folder or beside the copy)
            for key, c in _place(res, mine):
                if key in rerun:
                    again_now[key] = again_now.get(key, False) or c["status"] == "failed" and \
                        c.get("failure") == "assertion" and not c.get("load_failed") and \
                        not _stopped_at_import(c["message"])
    return SimpleNamespace(without=without, limit=limit, evidence=evidence, by_file=by_file, dead=dead, rerun=rerun,
                           again_now=again_now, imports_attested=imports_attested)


def _proof_rows(found, ran, change, runs, dest, isolated) -> list:
    """What each test proves, from its runs with the change (`found`) and without it (`ran`, _run_without)."""
    rows = []
    py_undo = any(f.endswith(".py") for f in change.undo)
    for key, rec in sorted(found.items()):
        st, msg, stop, failure = ran.without.get(key, ("not run", "", "", ""))
        p = rec["passes"]
        # Neither a skipped assertion nor an expected failure is a passing run of the changed behavior.
        inconclusive = rec.get("skips", 0) + rec.get("expected_failures", 0) == runs
        # A test proves the change only by its own failure: one that stopped it before it ran (its module did not
        # load, its class setup failed) says nothing about its assertions.
        lang = _lang(rec["file"])
        py = lang == "py" and not isolated
        stayed = ran.evidence["py"] if py else ran.evidence["js"] if lang == "js" else []
        mine = ran.by_file.get(rec["file"], ran.evidence)
        verdict = (("expected failure" if rec.get("expected_failures") else "skipped") if inconclusive else
                   "flaky" if 0 < p < runs else
                   "fails with the change" if p == 0 else
                   _HUNG_WITHOUT if st == "timed out" else _CUT_SHORT if st == "stopped" else
                   # its module ran as it is now, its change outside the helpers' bodies (anywhere outside the tests of
                   # a JavaScript or TypeScript one) in place: a pass says nothing about the change, as only the
                   # production change was undone
                   (_JS_KEPT if lang == "js" else _HELPERS_KEPT + change.kept[rec["file"]])
                   if rec["file"] in change.kept and st == "passed" else
                   # its subject, a test helper the change adds, stayed: it ran as it is now
                   _ADDED_HELPER_KEPT + ", ".join(change.own_kept[rec["file"]])
                   if rec["file"] in change.own_kept and st == "passed" else
                   # the run without the change ran the checkout's changed code: its result says nothing
                   _CHECKOUT_IMPORT + ", ".join(stayed) if stayed else
                   _NO_IMPORT_RECORD if py and py_undo and (not mine["recorded"] or mine["unrecorded"]) else
                   _IMPORTS_ADDED if st == "failed" and (
                       _names_added(msg, dest, change.added) or rec["file"] in change.needs_added and
                       (stop == "load" or _IMPORT_FAILED.search(msg))) else
                   _IMPORT_STOPPED if st == "failed" and (stop == "load" or _stopped_at_import(msg)) else
                   _SETUP_STOPPED if st == "failed" and stop == "setup" else
                   _CHILD_STOPPED if st == "failed" and any(_same_test(t, rec["id"]) for t in ran.dead) else
                   # a failure proves the change only when the changed code it ran came from the copy
                   _NOT_FROM_COPY if st == "failed" and py and py_undo and not mine["from_copy"] else
                   # a test that reached the support the run undid proves the change by an assertion failure, or by
                   # failing once more on an assertion with that support as it is now: anything else it raises (a name
                   # or member only the support's edit gives) says nothing about what it asserts
                   f"{_NOT_ASSERTION}{failure}, not on an assertion"
                   if key in ran.rerun and not ran.again_now.get(key) else
                   "proves the change" if st == "failed" else
                   "does not test the change" if st == "passed" else
                   _SKIPPED_WITHOUT if st in ("skipped", "expected_failure") else "did not run without the change")
        rows.append({"id": rec["id"], "file": rec["file"], "with_change": f"{p}/{runs}", "without_change": st,
                     "verdict": verdict, "message": next(why for t, why in ran.dead.items() if _same_test(t, rec["id"]))
                     if verdict == _CHILD_STOPPED else msg if st in ("failed", "timed out", "stopped") else rec["message"],
                     # no record of a JavaScript run's imports: only the workspace links were checked
                     **({"imports_checked": "workspace links only"} if lang == "js" else {})})
    return rows


def _prove(a, top, runners) -> int:
    base, label = base_ref(top, a.since)
    if not base:
        return _refuse("nothing to compare with: no origin/<default> and no --since", "dev test prove --since <ref>")
    changed = changed_files(top, a.since)
    repo = _Repo(top)
    prod = [f for f in changed if not repo.is_test(f)]
    only = []  # --only: the changed files to undo, every other change stays
    for x in a.only or ():
        rel = os.path.relpath(os.path.abspath(x), top).replace("\\", "/")
        hits = [f for f in changed if _under(f, rel) and not (repo.is_test(f) and repo.runnable(f))]
        if not hits:
            return _refuse(f"--only {x}: no changed file since {label} that a proof can undo",
                           "name the production files, helpers or fixtures of the change (git diff --name-only); the "
                           "tests to prove go before --only: dev test prove <tests> --only <files>")
        only += [f for f in hits if f not in only]
    every = repo.runners()  # a script is a test by the runners found here, whatever --runner leaves out
    scripts = {f for f in changed if f in repo.ex and not repo.runnable(f) and _node_script(repo, every, f)}
    skipped = []  # (file, why): files named that are no test, and tests no runner here can run
    outside = []  # changed tests outside the scope of the crew lane that runs this
    if a.tests:
        tests = []
        for t in _split_lists(a.tests):
            rel = os.path.relpath(os.path.abspath(t), top).replace("\\", "/")
            if rel in repo.ex and (repo.runnable(rel) or _node_script(repo, every, rel, named=True)):
                tests.append(rel)
            else:
                skipped.append((rel, "not a test file here"))
    else:
        # in a crew lane, the changed tests of its own scope; the whole change is still undone, so they run against
        # a consistent base
        tests, outside = lane_files(top, [f for f in changed if f in repo.ex and (repo.runnable(f) or f in scripts)])
    # test helpers, conftest.py, fixtures: part of the change, restored with it
    helpers = [f for f in changed if repo.is_test(f) and not repo.runnable(f) and f not in scripts and f not in tests]
    # helpers defined inside the changed test modules (outside every test): a fix inside their bodies is part of the
    # change too, so such a Python module is rebuilt as the base module with its tests now (_rebuild_helpers); a
    # JavaScript or TypeScript module that changed outside its tests keeps its change
    inner, kept = {}, {}  # kept: the modules that keep their change, each with its first difference
    # a module-level function named test… is a test only where the runner runs one: unittest runs none
    functions = {f: (owner(runners, f) or {}).get("name") != "unittest" for f in tests}
    for f in tests:
        restored = _helper_restore(top, base, f, functions[f])
        if restored is None:
            continue
        if restored["text"] is None:
            kept[f] = restored["first"]
        else:
            inner[f] = restored["text"]
    if only:  # the change under proof is these files: the rest stays, the tests' own helpers too
        prod, helpers = [f for f in prod if f in only], [f for f in helpers if f in only]
        inner, kept = {}, {}
    if not prod and not helpers and not inner and not kept:
        return _refuse(f"no production change to prove against: only test modules changed since {label}",
                       "prove checks that each new test fails without your change (code outside the tests, a test "
                       "helper or a fixture); compare with --since <ref>")
    if not tests and not skipped:
        mine = f" in this crew lane's scope ({len(outside)} outside it)" if outside else ""
        return _refuse(f"no new or changed tests since {label}{mine}",
                       "write the test first, or name it: dev test prove <test file>")
    # A test helper the change adds is test code: it stays in the copy, so the new tests that use it run against the
    # old production code. Only when the helpers are the whole change do they go with it.
    at_base = {f: core.git(top, "cat-file", "-e", f"{base}:{f}")[0] == 0 for f in prod + helpers}
    undo = prod + [h for h in helpers if at_base[h] or not prod]
    # the tests that import a file the change adds cannot reach an assertion without it
    added = [f for f in undo if not at_base[f]]
    needs_added = _dependents(repo, added) if added else set()
    # an added helper that stays is the code its own tests check (test_hosts.py, which imports hosts.py): without the
    # change they run it as it is now, so a pass there says nothing about the change. Test file -> those helpers.
    own_kept = {}
    for h in (h for h in helpers if h not in undo):
        for t in sorted(_convention(repo, h) & _dependents(repo, [h]) & set(tests)):
            own_kept.setdefault(t, []).append(h)
    # the test support the run without the change undoes: the rebuilt modules and the helper files restored. A test
    # that reaches it (its own module, or one it imports, as the import graph or the run's record shows) proves the
    # change by an assertion failure; any other failure there runs once more with the support as it is now, where only
    # an assertion failure proves the production change, and another error or a pass leaves it unproven (a name or
    # member only the support's edit gives says nothing about what the test asserts, and the same error again may come
    # from what the run without the change left outside the copy)
    support = set(inner) | {h for h in undo if h in helpers}
    reaches = {}  # test file -> the support files it imports, by the import graph
    for g in sorted(support):
        for x in _dependents(repo, [g]):
            reaches.setdefault(x, set()).add(g)
    plan, unreached = [], []  # unreached: changed test files whose change reaches none of their tests
    for f in tests:
        r = owner(runners, f)
        if r is None:
            skipped.append((f, _no_runner(a, f)))
            continue
        # a named file too: its new or changed tests (all, when none changed)
        units = _changed_units(top, base, f, functions[f])
        if units == []:  # only helpers no test calls changed: a named file runs all its tests, as before
            if not a.tests:
                unreached.append(f)
                continue
            units = None
        plan.append((r, f, units, _unit_ids(top, r, f, units) if units else None))
    if not plan:
        skipped += [(f, "no test of it changed or calls a helper that changed") for f in unreached]
        return _refuse("nothing to prove here: " + "; ".join(f"{f} ({why})" for f, why in skipped),
                       "dev test plan shows the runners found here")
    isolated = bool(getattr(a, "isolated_imports", False))
    if isolated and not all(_direct_unittest(r) for r, _, _, _ in plan):
        return _refuse("--isolated-imports requires direct unittest on the current interpreter",
                       "ordinary dev test prove still reports causal outcomes for other runners")
    groups = {}
    for r, f, units, ids in plan:
        # a module pytest cannot import (one that imports a file the change adds) stops no other test of the run:
        # run_tests runs every pytest selection on past it
        g = groups.setdefault(id(r), (dict(r, exec=list(r["exec"]) + ["-vvv"]) if r["name"] == "pytest" else r,
                                      {"files": [], "ids": []}, []))
        (g[1]["ids"].extend(ids) if ids else g[1]["files"].append(f))
        g[2].append((f, units, ids))
    runs = max(1, int(a.runs))
    limit, slowest = a.timeout * 60, 0.0  # seconds one run may take; the longest run with the change
    parent = _tmp_parent()
    parent.mkdir(parents=True, exist_ok=True)
    swept = sweep_prove_copies(parent)
    if swept:
        print(ui.dim(f"removed {len(swept)} copies of proof runs that ended, older than a day "
                     f"({', '.join(swept[:3])}{' …' if len(swept) > 3 else ''})"), file=sys.stderr)
    dest = tempfile.mkdtemp(prefix=f"{PROVE_COPY}{os.getpid()}-", dir=str(parent))
    env = {"PYTHONDONTWRITEBYTECODE": "1"}
    found, problem, gitless, built_stuck, ran = {}, None, "", [], None  # ran: _run_without
    change = SimpleNamespace(undo=undo, added=added, needs_added=needs_added, support=support, reaches=reaches,
                             inner=inner, kept=kept, own_kept=own_kept)
    # Ordinary proof execution is unchanged, but its import environment is not attested for lesson suppression.
    listed = _copy_files(top)  # one list: what the copy holds is what the evidence names, on both sides
    proof_hashes = _proof_snapshot(top, listed) if isolated else {}
    imports_attested = isolated

    try:
        linked = _copy_worktree(top, dest, listed)
        venvs = [x for x in linked if not os.path.islink(x)]  # the environments of the copy's own
        if not isolated:
            env.update(_venv_settings(top, dest, venvs))
            groups = {k: (_in_copy(top, dest, venvs, r), sel, members) for k, (r, sel, members) in groups.items()}
        own, built_stuck = _built_installs(top, dest, linked, listed)
        if _proof_snapshot(dest, listed) != proof_hashes:
            proof_hashes = {}  # concurrent edits cannot attest to a different snapshot
        if own:  # the copy's sources before the build of them the environment holds
            env["PYTHONPATH"] = os.pathsep.join(own + [p for p in [os.environ.get("PYTHONPATH")] if p])
        gitless = _carry_git(top, dest)
        answered, first = set(), {}  # selected names some case answered to; each runner's first result
        for n in range(runs):
            for r, sel, members in groups.values():
                res = run_tests(dest, r, files=sel["files"], ids=sel["ids"], env=env, own_temp=True, timeout=limit,
                                **({"isolated_imports": True} if isolated else {}))
                imports_attested = imports_attested and res.get("imports_attested") is True
                if res["zero"] or res["timed_out"]:
                    problem = res
                    break
                slowest = max(slowest, res["secs"])
                first.setdefault(id(r), res)
                for key, c in _place(res, members):
                    rec = found.setdefault(key, {"file": key[0], "id": key[1], "name": c.get("name", ""),
                                                 "passes": 0, "skips": 0, "expected_failures": 0, "message": ""})
                    rec["passes"] += c["status"] == "passed"
                    rec["skips"] += c["status"] == "skipped"
                    rec["expected_failures"] += c["status"] == "expected_failure"
                    rec["message"] = rec["message"] or c["message"]
                # a parametrized test answers by its cases (test_x[a], test_x[b]), never by its bare name
                answered |= {(f, _id(i)) for c in res["cases"] for f, units, ids in members for i in ids or ()
                             if _member(c, f, units, [i])}
            if problem:
                break
        for r, sel, members in groups.values():  # a selected name no case answered to did not run
            res = first.get(id(r))
            for f, units, ids in members:
                for i in [i for i in ids or () if res and (f, _id(i)) not in answered]:
                    cover = _cover(res, f, _id(i))
                    found.setdefault((f, _id(i)), {"file": f, "id": _id(i), "passes": 0,
                                                   "message": cover[1] if cover else "did not run"})
                if not ids and res and not any(k[0] == f for k in found):  # no result is this file's: say so
                    cover = _cover(res, f, f) or ("", res["failures"][0]["message"] if res["crash"] else "did not run")
                    found[(f, f)] = {"file": f, "id": f, "passes": 0, "message": cover[1],
                                     "skips": runs if res.get("unattributed_skips") else 0}
        if not problem:
            ran = _run_without(top, base, dest, groups, found, change, env, limit=limit, slowest=slowest,
                               linked=linked, venvs=venvs, listed=listed, isolated=isolated)
    finally:
        _remove_tree(dest)
        for folder in glob.glob(glob.escape(dest) + "-imports*"):  # the import recorders and their records
            shutil.rmtree(folder, ignore_errors=True)
    if problem and problem["timed_out"]:
        return _refuse(f"the run with the change did not end within {_fmt(limit)} and was stopped · still running: "
                       f"{problem['hung'] or 'one of ' + ', '.join(tests[:5])}",
                       "fix the test that hangs, or give each run more time: --timeout <minutes>", code=1)
    if problem:
        return _zero_problem(problem, tests)
    rows = _proof_rows(found, ran, change, runs, dest, isolated)
    # 0: every test that ran proves the change; 1: one does not; 2: none could be proven (skipped, or it imports a
    # file the change adds)
    red = [x for x in rows if not _not_proven(x["verdict"]) and x["verdict"] != "proves the change"]
    rc = 1 if red or not rows else 0 if any(x["verdict"] == "proves the change" for x in rows) else 2
    prevention_eligible = bool(_record_prevention_proofs(top, rows, proof_hashes, base,
                                                        imports_attested=imports_attested and ran.imports_attested))
    if a.json:
        print(json.dumps({**({"prevention_eligible": prevention_eligible} if isolated else {}),
                          "base": label, "production": prod, "helpers": helpers, **({"only": only} if only else {}),
                          **({"test_module_helpers": sorted(inner)} if inner else {}),
                          **({"test_module_helpers_kept": sorted(kept)} if kept else {}),
                          "git": f"none: {gitless}" if gitless else "carried", "runs": runs, "tests": rows,
                          "imports": {k: ran.evidence[k] for k in ("from_copy", "from_checkout")},
                          **({"unrecorded": ran.evidence["unrecorded"]} if ran.evidence["unrecorded"] else {}),
                          **({"built_installs": built_stuck} if built_stuck else {}),
                          "skipped": [{"file": f, "why": why} for f, why in skipped],
                          **({"outside_lane": outside} if outside else {}),
                          **({"no_changed_tests": unreached} if unreached else {}), "exit": rc}, indent=1))
        return rc
    _print_proof(rows, rc, label, a.since, prod=prod, helpers=helpers, inner=inner, only=only, gitless=gitless,
                 built_stuck=built_stuck, runs=runs, limit=ran.limit, evidence=ran.evidence, outside=outside,
                 unreached=unreached, skipped=skipped, unverified=isolated and not prevention_eligible)
    return rc


def _print_proof(rows, rc, label, since, *, prod, helpers, inner, only, gitless, built_stuck, runs, limit, evidence,
                 outside, unreached, skipped, unverified):
    """What `dev test prove` found, for a person: the tests by verdict, each with why, and what to do next."""
    change = prod + helpers + [f"{f} (its helpers)" for f in sorted(inner)]
    print(ui.section(f"Prove · {len(rows)} new or changed test(s) · change: "
                     f"{', '.join(change[:3])}{' …' if len(change) > 3 else ''}"
                     f"{f' ({len(helpers) + len(inner)} in the tests)' if helpers or inner else ''} "
                     f"(restored from {label} for the last run{', every other change kept' if only else ''})"))
    if gitless:
        print(f"  {ui.WARN} the copy has no git repository ({gitless}): a test that runs git on its checkout fails there")
    for b in built_stuck:
        print(f"  {ui.WARN} {b['environment']} holds a built copy of {b['package']} (not an editable install) that the "
              f"proof copy cannot replace, so its tests run the built code with or without the change and cannot "
              f"prove it: install it editable (uv sync, pip install -e .) or put its source folder on PYTHONPATH")
    ran = [x for x in rows if x["verdict"] not in ("skipped", "expected failure")]
    green = sum(1 for x in ran if x["with_change"] == f"{runs}/{runs}")
    omitted = "".join(f" · {sum(x['verdict'] == v for x in rows)} {label}" for v, label in
                      (("skipped", "skipped"), ("expected failure", "expected failure(s)"))
                      if any(x["verdict"] == v for x in rows))
    mark = (ui.OK if green == len(ran) else ui.FAIL) if ran else ui.WARN
    print(f"  {mark} with the change: {green} of {len(ran)} test(s) passed {runs} of {runs} runs{omitted}")
    if unverified:
        print(f"  {ui.WARN} lesson prevention remains unverified: no causal receipt with attested checkout/stdlib "
              "imports and a current bounded checkout snapshot")
    _outside_note(outside)
    if unreached:
        print(ui.dim(f"  left out, no test of them changed or calls a helper that changed: {', '.join(unreached)}"))
    if skipped:
        print(f"{ui.WARN} not proven, left out because they cannot run here:")
        for f, why in skipped:
            print(f"    {f}  · {why}")
    sections = (("does not test the change", ui.FAIL, "these tests do not test your change (they pass without it):"),
                ("flaky", ui.FAIL, f"flaky with the change (not {runs} of {runs} green):"),
                ("fails with the change", ui.FAIL, "fail with your change present (fix them first):"),
                ("did not run without the change", ui.WARN, "did not run without the change:"),
                ("skipped", ui.WARN, "skipped by their runner, so neither proven nor failing:"),
                ("expected failure", ui.WARN, "expected failures with the change, so not proven:"),
                (_IMPORTS_ADDED, ui.WARN, "cannot be proven: they import a file the change adds, so without the "
                                          "change they stop at the import, before any assertion:"),
                (_IMPORT_STOPPED, ui.WARN, "cannot be proven: without the change they stop at an import or collection "
                                           "error, before any assertion:"),
                (_SETUP_STOPPED, ui.WARN, "cannot be proven: without the change their setup or teardown fails (a "
                                          "fixture, setUp, a class or module setup), not their body:"),
                (_CHILD_STOPPED, ui.WARN, "cannot be proven: without the change a process they start cannot import a "
                                          "changed module, so what they check never ran:"),
                (_HUNG_WITHOUT, ui.WARN, f"cannot be proven: still running when the run without the change was stopped "
                                         f"({_fmt(limit)}; --timeout changes the limit of each run):"),
                (_CUT_SHORT, ui.WARN, "cannot be proven: the run without the change was stopped before they had a result "
                                      "(prove their file without the test that hangs):"),
                (_SKIPPED_WITHOUT, ui.WARN, "cannot be proven: without the change their runner skips them, or expects "
                                            "their failure:"),
                (_NO_IMPORT_RECORD, ui.WARN, "cannot be proven: the run without the change left no record of the "
                                             "files it imported (a Python started with -I, -S or -E, or with a "
                                             "PYTHONPATH without devkit's recorder, skips the record" +
                 (": " + "; ".join(f"`{c}`" for c in evidence["unrecorded"][:3]) if evidence["unrecorded"] else "") +
                 "):"),
                (_HELPERS_KEPT, ui.WARN, "cannot be proven: their module keeps a change outside its helpers' bodies "
                                         "(named below), so the run without the change ran it as it is now, and they "
                                         "pass:"),
                (_JS_KEPT, ui.WARN, "cannot be proven: their JavaScript or TypeScript module changed outside its "
                                    "tests, and devkit rebuilds only Python test modules, so the run without the "
                                    "change ran it as it is now, and they pass:"),
                (_ADDED_HELPER_KEPT, ui.WARN, "cannot be proven: they test a test helper the change adds (named "
                                              "below), which stays for the tests that use it, so the run without the "
                                              "change ran it as it is now, and they pass:"),
                (_NOT_ASSERTION, ui.WARN, "cannot be proven: without the change their test support (their module "
                                          "rebuilt, a rebuilt module or a test helper file they import) came back as "
                                          "at the base, and they fail on an error, not on an assertion, and pass "
                                          "with that support as it is now:"),
                (_NOT_FROM_COPY, ui.WARN, "cannot be proven: the run without the change imported none of the changed "
                                          "Python files from the copy, so nothing shows that it ran the code without "
                                          "the change:"),
                ("proves the change", ui.OK, "fail without the change, as expected:"))
    for stayed, how in ((evidence["py"], "an environment or a .pth that puts the checkout's folder on the path: "
                                         "install the package editable, or point it at the source folder"),
                        (evidence["js"], "node_modules links the workspace package into the checkout: prove the "
                                         "package's own tests, which import it by path")):
        if stayed:
            sections = ((_CHECKOUT_IMPORT + ", ".join(stayed), ui.WARN,
                         f"cannot be proven: without the change they imported the checkout's {', '.join(stayed)}, "
                         f"where the change stays ({how}):"),) + sections
    for verdict, mark, title in sections:
        mine = [x for x in rows if x["verdict"] == verdict or
                verdict in (_HELPERS_KEPT, _NOT_ASSERTION, _ADDED_HELPER_KEPT) and x["verdict"].startswith(verdict)]
        if not mine:
            continue
        print(f"{mark} {title}")
        for x in mine:
            extra = f"  passed {x['with_change'].replace('/', ' of ')} runs" if verdict == "flaky" else \
                f"  · {x['verdict'][len(verdict):]}" if verdict in (_HELPERS_KEPT, _ADDED_HELPER_KEPT) else \
                f"  · {x['message'][:120]}" if x["message"] and verdict != "does not test the change" else ""
            print(f"    {x['file']}{'' if x['id'] == x['file'] else '  ' + x['id']}{extra}")
        if verdict == "proves the change" and any(x.get("imports_checked") for x in mine):
            print(ui.dim("    for JavaScript, prove checks only that no node_modules link resolves a workspace package "
                         "into the checkout: nothing records which files the run without the change imported"))
    if not since and any(x["verdict"] in (_IMPORTS_ADDED, _IMPORT_STOPPED) or
                         x["verdict"].startswith(_ADDED_HELPER_KEPT) for x in rows):
        print(f"  {ui.ARROW} the run without the change is {label}, which lacks everything this branch added. For a later "
              f"change on the branch, name the commit before it: dev test prove --since <ref> (HEAD: the uncommitted "
              f"changes), and with --only <file>… undo only the files you name")
    if rc == 2:
        print(f"{ui.WARN} nothing proven: no new or changed test here could be proven against the change")


# --------------------------------------------------------------------------- dev test audit (testaudit.py)


def _audit_module():
    import importlib
    # AUDIT_MODULE is a constant (the tests swap it for a fake): no user input reaches this import
    return importlib.import_module(f"{__package__}.{AUDIT_MODULE}")  # nosemgrep: non-literal-import


def _audit(a) -> int:
    try:
        mod = _audit_module()
    except ModuleNotFoundError as e:
        if e.name == f"{__package__}.{AUDIT_MODULE}":
            return _refuse(f"dev test audit is not available yet: lib/devkit/{AUDIT_MODULE}.py is missing",
                           "update devkit, or use dev test prove meanwhile")
        return _refuse(f"dev test audit could not load: {e}")
    except Exception as e:  # a broken module must not take `dev test` down with a traceback
        return _refuse(f"dev test audit could not load lib/devkit/{AUDIT_MODULE}.py: {type(e).__name__}: {e}")
    if getattr(a, "audit_placeholder", False):
        from .cli import Parser  # no abbreviated flags, as every dev command
        ap = Parser(prog="dev test audit")
        mod.add_arguments(ap)
        try:
            a = ap.parse_args(a.audit_args or [])
        except SystemExit as e:
            return int(e.code or 0)
    return mod.cmd(a)


# --------------------------------------------------------------------------- CLI


# A subcommand's copy of an option of `dev test` sets it only when written after the subcommand: with a default of its
# own, argparse would reset what `dev test --since REF prove` set before it.
_KEEP = {"default": argparse.SUPPRESS}


def _options(p, paths=False, sub=False):
    keep = _KEEP if sub else {}
    if paths:
        p.add_argument("paths", nargs="*", help="test files, directories or runner ids of this repository (default: "
                                                "failed, then affected)")
    p.add_argument("--failed", action="store_true", help="only the tests that failed last time", **keep)
    p.add_argument("--affected", action="store_true", help="only the tests your changes can affect", **keep)
    p.add_argument("--all", action="store_true", help="the full suite (once, before the push)", **keep)
    p.add_argument("--since", metavar="REF", help="compare with REF instead of the merge-base with origin/<default> "
                   "(or with the release or integration branch this one was cut from)", **keep)
    p.add_argument("--runner", metavar="NAME", help="only this runner: " + ", ".join(RUNNER_LANG), **keep)
    p.add_argument("--json", action="store_true", **keep)
    p.add_argument("-v", "--verbose", action="store_true", help="stream the runner's full output", **keep)
    _listed_option(p, keep)


def _listed_option(p, keep):
    p.add_argument("--listed", action="store_true", help="the files that hold tests are those the runner's own listing "
                   "names (pytest --collect-only, unittest discovery, vitest list, playwright --list), cached; config "
                   "test.listing turns it on for every run", **keep)


def _minutes(text) -> float:
    n = float(text)
    if not 0 < n < float("inf"):
        raise argparse.ArgumentTypeError("a number of minutes above 0")
    return n


def register(add):
    """Add `dev test`. `add(name, fn, help)` returns an argparse subparser; handlers return exit codes."""
    p = add("test", cmd_test, "Tests: last failures first, then what your changes can affect · run · plan · prove · audit")
    _options(p)
    p.add_argument("-p", "--project", help="another project (id or a unique part of its name); put it before the "
                                           "subcommand: dev test -p acme/api plan")
    sp = p.add_subparsers(dest="test_cmd", metavar="run|plan|prove|audit")
    q = sp.add_parser("run", help="run tests: paths, --failed, --affected or --all")
    _options(q, paths=True, sub=True)
    q = sp.add_parser("plan", help="what would run and why (changed file → tests), with the estimate; runs nothing")
    q.add_argument("--all", action="store_true", help="the whole suite: test files, full-run time, slowest files",
                   **_KEEP)
    q.add_argument("--since", metavar="REF", **_KEEP)
    q.add_argument("--runner", metavar="NAME", **_KEEP)
    q.add_argument("--json", action="store_true", **_KEEP)
    _listed_option(q, _KEEP)
    q = sp.add_parser("prove", help="each new or changed test passes N times with the change and fails without it")
    q.add_argument("tests", nargs="*", help="test files (default: the new or changed ones)")
    q.add_argument("--since", metavar="REF", help="the base without your change (default: merge-base with origin, or "
                   "with the release or integration branch this one was cut from)", **_KEEP)
    q.add_argument("--runs", type=int, default=RUNS, metavar="N", help=f"green runs required with the change "
                                                                     f"(default {RUNS})")
    q.add_argument("--only", nargs="+", action="extend", metavar="FILE", help="undo only these changed files (or the "
                   "ones in these folders) and keep every other change, a new module too")
    q.add_argument("--timeout", type=_minutes, default=PROVE_MINUTES, metavar="MIN",
                   help=f"minutes each run may take before it is stopped, with every process it started (default "
                        f"{PROVE_MINUTES}; the run without the change: at most ten times the longest run with it)")
    q.add_argument("--isolated-imports", action="store_true",
                   help="unittest only: disable site and inherited Python paths; attest checkout/stdlib imports "
                        "for lesson prevention receipts (checkout root, src and test folders)")
    q.add_argument("--runner", metavar="NAME", **_KEEP)
    q.add_argument("--json", action="store_true", **_KEEP)
    _listed_option(q, _KEEP)
    q = sp.add_parser("red", help="before the code: each new test fails because the behavior is missing (recorded)")
    q.add_argument("tests", nargs="*", help="test files (default: the new or changed ones)")
    q.add_argument("--since", metavar="REF", help="the base that lacks the new tests (default: as dev test prove)", **_KEEP)
    q.add_argument("--show", action="store_true", help="list the red runs recorded in this checkout")
    q.add_argument("--runner", metavar="NAME", **_KEEP)
    q = sp.add_parser("mutants", help="plant one fault at a time in a file whose mistakes cost most: does a test catch it?")
    q.add_argument("files", nargs="*", help="source files")
    q.add_argument("--tests", nargs="+", metavar="FILE", help="the tests to run (default: those that reach the files)")
    q.add_argument("--lines", metavar="A-B", help="only faults on these lines")
    q.add_argument("--max", type=int, default=80, metavar="N", help="faults planted per file (default 80)")
    q.add_argument("--accept", action="append", metavar="\"ID: WHY\"", help="a survivor no test can tell apart (kept)")
    q.add_argument("--runner", metavar="NAME", **_KEEP)
    try:
        mod = _audit_module()
        q = sp.add_parser("audit", help="tests that cannot fail: no or trivial assertions, skips, sleeps")
        mod.add_arguments(q)
    except Exception:  # not shipped yet (or broken): accept any arguments, explain when run
        q = sp.add_parser("audit", help="tests that cannot fail (testaudit.py)", add_help=False, prefix_chars="+")
        q.add_argument("audit_args", nargs="*")
        q.set_defaults(audit_placeholder=True)
    return ["test"]


def cmd_test(a) -> int:
    sub = getattr(a, "test_cmd", None)
    if getattr(a, "project", None):  # another project (id or a unique part of its name): run from its folder
        from . import cli
        os.chdir(cli._resolve(None, a.project)["path"])
    if sub == "audit":
        return _audit(a)
    if getattr(a, "listed", False):
        os.environ["DEVKIT_TEST_LISTING"] = "1"  # every _Repo of this command, and the dev processes it starts
    top = _top()
    if not top:
        return _refuse("not inside a git repository")
    if getattr(a, "runner", None) and a.runner not in RUNNER_LANG:
        return _refuse(f"unknown runner {a.runner}", "one of: " + ", ".join(RUNNER_LANG))
    runners = _runners(top, a)
    if not runners:
        return _refuse("no test runner found here" + (f" for {a.runner}" if getattr(a, "runner", None) else ""),
                       "supported: " + ", ".join(RUNNER_LANG) + " (node --test, from a package.json test script)")
    if sub == "plan":
        return _plan(a, top, runners)
    if sub == "prove":
        return _prove(a, top, runners)
    if sub == "red":
        from . import redrun
        return redrun.command(a, top, runners)
    if sub == "mutants":
        from . import mutants
        return mutants.command(a, top, runners)
    return _flow(a, top, runners)


# --------------------------------------------------------------------------- CI steps (dev ci --run --resume)

_FAILFAST = {"pytest": {"-x", "--exitfirst", "--maxfail", "--sw", "--stepwise"}, "unittest": {"-f", "--failfast"},
             "jest": {"--bail", "-b"}, "vitest": {"--bail"}, "go": {"-failfast"},
             "phpunit": {"--stop-on-failure", "--stop-on-defect", "--stop-on-error"},
             "pest": {"--stop-on-failure", "--bail"}}
_NARROW = {"pytest": {"-k", "-m", "--lf", "--last-failed", "--ff", "--failed-first", "--deselect", "--co",
                      "--collect-only", "--sw", "--stepwise"},
           "unittest": {"-k", "-p", "--pattern"},
           "jest": {"-t", "--testNamePattern", "-o", "--onlyChanged", "--changedSince", "--shard",
                    "--findRelatedTests", "--listTests", "--watch", "--watchAll"},
           "vitest": {"-t", "--testNamePattern", "--changed", "--shard", "--watch", "related", "list", "bench"},
           "go": {"-run", "-list", "-bench", "-skip"},
           "phpunit": {"--filter", "--group", "--testsuite", "--exclude-group", "--list-tests"},
           "pest": {"--filter", "--group", "--testsuite", "--exclude-group", "--dirty"}}
_PYTEST_VALUE = {"-n", "-p", "--tb", "-c", "--rootdir", "--dist", "--durations", "-o", "--override-ini", "--cov",
                 "--cov-report", "--maxfail", "--junitxml", "--basetemp", "-W", "--log-level", "--timeout", "-r",
                 "--import-mode", "--confcutdir"}
_GO_VALUE = {"-count", "-timeout", "-p", "-parallel", "-tags", "-coverprofile", "-covermode", "-coverpkg", "-cpu",
             "-benchtime", "-shuffle", "-exec", "-o", "-ldflags", "-gcflags", "-mod", "-vet"}
_MVN_VALUE = {"-pl", "--projects", "-P", "--activate-profiles", "-f", "--file", "-s", "--settings", "-T", "--threads",
              "-rf", "--resume-from", "-gs", "--global-settings", "-t", "--toolchains", "-l", "--log-file"}


def _flags(args) -> set:
    return {x.split("=", 1)[0] for x in args if x.startswith("-")}


def _positionals(args, takes_value) -> list:
    out, skip = [], False
    for x in args:
        if skip:
            skip = False
            continue
        if x.startswith("-"):
            skip = x in takes_value
            continue
        out.append(x)
    return out


_SHELL_OPTIONS = {"pipefail", "errexit", "nounset", "xtrace", "verbose"}
_SHELL_WORDS = {"if": "a conditional", "then": "a conditional", "elif": "a conditional", "else": "a conditional",
                "fi": "a conditional", "case": "a conditional", "esac": "a conditional", "for": "a loop",
                "while": "a loop", "until": "a loop", "select": "a loop", "do": "a loop", "done": "a loop",
                "function": "a function", "{": "a command group", "}": "a command group",
                "(": "a subshell", ")": "a subshell"}


def _step_lines(command):
    """A step's text -> its logical lines [(first line number, start offset, end offset, text)], continuations
    joined."""
    out, start, number, buf = [], 0, 1, None
    pos = 0
    for i, ln in enumerate(command.split("\n"), 1):
        end = pos + len(ln)
        if buf is None:
            buf, start, number = "", pos, i
        if ln.endswith("\\") and not ln.endswith("\\\\"):
            buf += ln[:-1] + " "
        else:
            out.append((number, start, end, buf + ln))
            buf = None
        pos = end + 1
    if buf is not None:
        out.append((number, start, pos - 1, buf))
    return out


def _shell_words(text):
    """A line -> its words with comments dropped and operators as words of their own, or None when it does not
    parse."""
    lexer = shlex.shlex(text, posix=True, punctuation_chars=";&|<>()")
    lexer.whitespace_split = True
    try:
        return list(lexer)
    except ValueError:
        return None


def _harmless(words, cwd, top, shell, env):
    """Whether a line cannot change what a later test command runs; applies its cd, assignments and exports to
    `cwd`, `shell` and `env`. -> (True, new cwd) or (False, cwd)."""
    name = words[0]
    assign = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=.*", re.DOTALL)
    if name in ("echo", "printf", ":", "true"):
        return True, cwd
    if all(assign.fullmatch(w) for w in words):  # NAME=value: a shell variable, exported later or never
        for w in words:
            k, _, v = w.partition("=")
            known = "$" not in v and "~" not in v  # a value the shell expands is not known here
            if k in env or k in os.environ:  # an exported name (PATH, one exported above): the test sees it
                if not known:
                    return False, cwd
                env[k] = v
            shell[k] = v if known else None
        return True, cwd
    if name == "export" and words[1:]:
        for w in words[1:]:
            if assign.fullmatch(w):
                k, _, v = w.partition("=")
                if "~" in v:  # the shell expands it to a home folder
                    return False, cwd
                shell[k] = env[k] = v
            elif re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", w) and shell.get(w) is not None:
                env[w] = shell[w]
            else:
                return False, cwd
        return True, cwd
    if name == "set" and words[1:]:  # -e, -u, -x, -v and -o pipefail; never -a, which exports every assignment
        rest = list(words[1:])
        while rest:
            flag = rest.pop(0)
            if not re.fullmatch(r"[+-][euxvo]+", flag):
                return False, cwd
            if "o" in flag and (not rest or rest.pop(0) not in _SHELL_OPTIONS):
                return False, cwd
        return True, cwd
    if name == "cd" and len(words) == 2 and not words[1].startswith(("-", "~")):
        new = os.path.normpath(os.path.join(cwd, words[1]))
        rel = os.path.relpath(os.path.realpath(new), os.path.realpath(top))  # a link out of it leaves it too
        return (False, cwd) if rel == ".." or rel.startswith(".." + os.sep) else (True, new)
    return False, cwd


def _segment_runners(words, cwd, top):
    """The test commands a line runs between its operators, a case pattern or a keyword before them dropped."""
    out, segment = [], []
    for w in words + [";"]:
        if w and set(w) <= set(";&|<>()"):
            if segment and segment[0] in _SHELL_WORDS:
                segment = segment[1:]
            if segment:
                r = recognize(shlex.join(segment), cwd, top)
                if r:
                    out.append(r)
            segment = []
        else:
            segment.append(w)
    return out


def step_runner(command, cwd, top):
    """A CI step's command -> (runner or None, why or None): the runner of the one test command it runs, with the
    folder its `cd` lines lead to and the variables it exports, or why devkit re-runs it whole.

    A multi-line step is recognized when exactly one line is a recognizable test command and every other line cannot
    change what that command runs: blank lines, comments, assignments, export, echo or printf, cd, and set -e, -u, -x
    or -o pipefail. Two test commands, a loop, a conditional, a function, a here-document, a command substitution or
    any other command leave it unrecognized, and `why` says which line; a step with no test command at all says
    nothing. A one-line step is `recognize`'s, without a reason."""
    cmd = (command or "").strip()
    if "\n" not in cmd:
        return recognize(cmd, cwd, top), None
    top, cwd = str(top), str(cwd)
    shell, env, tests, refused = {}, {}, [], None
    for number, _, _, text in _step_lines(command):
        words = _shell_words(text)
        if words == []:
            continue
        shown = " ".join(text.split())[:80]
        reason = None
        if words is None:
            reason = f"line {number} does not parse (`{shown}`)"
        elif "<<" in words or "<<-" in words:
            reason = f"a here-document (line {number})"
        elif words[0] in _SHELL_WORDS or words[1:2] == ["()"] or words[1:3] == ["(", ")"]:
            reason = f"{_SHELL_WORDS.get(words[0], 'a function')} (line {number})"
        elif words[0] in ("[", "[[", "test") and ({"&&", "||"} & set(words)):
            reason = f"a conditional (line {number})"
        if reason:
            refused = refused or reason
            tests += [(number, r) for r in _segment_runners(words or [], cwd, top)]
            continue
        if "`" in text or "$(" in text:
            refused = refused or f"line {number} runs a command of its own (`{shown}`)"
            continue
        operators = any(w and set(w) <= set(";&|<>()") for w in words)
        if not operators and words[0] in ("export", "cd") and "$" in text:
            refused = refused or f"line {number} needs the shell to expand a value (`{shown}`)"
            continue
        if not operators:
            ok, new = _harmless(words, cwd, top, shell, env)
            if ok:
                cwd = new
                continue
        found = _segment_runners(words, cwd, top)
        tests += [(number, dict(r, env=dict(env, **r["env"]))) for r in found]  # the exports its line sees
        if found and operators:
            refused = refused or f"line {number} runs the test command with other commands (`{shown}`)"
        elif not found:
            refused = refused or f"line {number} is neither the test command nor a line that cannot change what it " \
                                 f"runs (`{shown}`)"
    if not tests:
        return None, None
    if len(tests) > 1:
        return None, "a multi-line step devkit re-runs whole: two test commands (lines " + \
            ", ".join(str(n) for n, _ in tests) + ")"
    if refused:
        return None, "a multi-line step devkit re-runs whole: " + refused
    return tests[0][1], None


def _unittest_span(command):
    """The (start, end) offsets of the line that runs `-m unittest` in a multi-line step, as step_runner picks it:
    never a comment or a line step_runner takes as harmless (echo, `:`, an assignment), or None."""
    for _, start, end, text in _step_lines(command):
        words = _shell_words(text) or []
        if not words or (not any(w and set(w) <= set(";&|<>()") for w in words)
                         and _harmless(words, ".", ".", {}, {})[0]):
            continue
        if any(words[i:i + 2] == ["-m", "unittest"] for i in range(len(words))):
            return start, end
    return None


def recognize(command, cwd, top):
    """A CI step that is one plain test-runner call -> a runner rooted at the step's directory, or None.

    None for pipelines, `&&` chains, make targets and selectors devkit cannot reproduce (-k, --filter, -run …): such
    a step is re-run whole. `failfast` is set when a failing run may have skipped tests (-x, --bail, a multi-module
    reactor), so only a whole re-run can follow a failure. A multi-line step is `step_runner`'s."""
    cmd = (command or "").strip()
    if "\n" in cmd:
        return step_runner(cmd, cwd, top)[0]
    if not cmd or re.search(r"&&|\|\||[;|`<>&]|\$\(", cmd):
        return None
    try:
        argv = shlex.split(cmd)
    except ValueError:
        return None
    env = {}
    while argv and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", argv[0]):
        k, _, v = argv.pop(0).partition("=")
        env[k] = v
    if not argv:
        return None
    top, cwd = str(top), str(cwd)
    root = os.path.relpath(cwd, top).replace("\\", "/")
    root = "." if root in ("", ".") else root
    if root.startswith(".."):
        return None

    def mk(name, lang, ex, flags=(), **kw):
        ff = bool(_flags(flags) & _FAILFAST.get(name, set()))
        return {"name": name, "root": root, "lang": lang, "exec": ex, "env": env, "failfast": ff, "scope": [], **kw}

    prefix = []
    if os.path.basename(argv[0]) in ("uv", "poetry", "pipenv", "hatch", "pdm") and argv[1:2] == ["run"]:
        prefix, argv = argv[:2], argv[2:]
        if not argv:
            return None
    exe = os.path.basename(argv[0])
    mod, rest, py = None, [], None
    if re.fullmatch(r"python[\d.]*|py", exe) and argv[1:2] == ["-m"] and len(argv) >= 3:
        mod, rest, py = argv[2], argv[3:], argv[0]
    elif exe in ("pytest", "py.test"):
        mod, rest = "pytest", argv[1:]
    if mod == "unittest":
        args = rest[1:] if rest[:1] == ["discover"] else rest
        valued = {"-s", "--start-directory", "-t", "--top-level-directory"}
        if rest[:1] != ["discover"] and _positionals(rest, valued):
            return None  # named modules: not a suite run
        if _flags(args) & _NARROW["unittest"]:
            return None
        start, top_level, pos = ".", None, _positionals(args, valued)
        for i, x in enumerate(args):
            if x in ("-s", "--start-directory") and i + 1 < len(args):
                start = args[i + 1]
            elif x.startswith("--start-directory="):
                start = x.split("=", 1)[1]
            elif x in ("-t", "--top-level-directory") and i + 1 < len(args):
                top_level = args[i + 1]
            elif x.startswith("--top-level-directory="):
                top_level = x.split("=", 1)[1]
        start = pos[0] if pos and start == "." else start
        if len(pos) > 1 or (top_level is not None and os.path.normpath(top_level) != "."):
            return None  # a pattern, or a top level other than the step's folder: not the whole suite
        start = os.path.normpath(start).replace("\\", "/")
        # -t . runs the start folder as a package (tests.test_x): its __init__.py runs before the tests
        return mk("unittest", "py", prefix + [py or "python", "-m", "unittest"], args, python=py or "python",
                  start=start, package=top_level is not None and start != ".")
    if mod == "pytest":
        if _flags(rest) & _NARROW["pytest"]:
            return None
        pos = _positionals(rest, _PYTEST_VALUE)
        keep, i = [], 0
        while i < len(rest):  # flags stay (minus coverage gates and reports); paths become the selection
            x = rest[i]
            if not x.startswith("-"):
                i += 1
                continue
            val = rest[i + 1:i + 2] if x in _PYTEST_VALUE else []
            if not x.startswith(("--cov", "--junitxml")):
                keep += [x] + val
            i += 1 + len(val)
        ex = prefix + ([py, "-m", "pytest"] if py else [argv[0]]) + keep
        r = mk("pytest", "py", ex, rest, python=py or sys.executable)
        r["scope"] = [os.path.normpath(os.path.join(root, x)).replace("\\", "/") for x in pos]
        return r
    if prefix:
        return None
    # Node: npm/pnpm/yarn test → the package.json script; npx/pnpm exec/yarn/bunx jest|vitest; jest|vitest
    tool, extra = None, []
    if exe in ("npm", "pnpm", "yarn") and argv[1:2] in (["test"], ["run"], ["t"]):
        sub = argv[1:]
        if sub[0] == "run":
            if sub[1:2] != ["test"]:
                return None
            sub = sub[1:]
        extra = [x for x in sub[1:] if x != "--"]
        pkg = core.read_json(os.path.join(cwd, "package.json"), {}) or {}
        script = str((pkg.get("scripts") or {}).get("test") or "")
        if re.search(r"&&|\|\||[;|`<>]|\$\(", script):
            return None
        try:
            words = shlex.split(script)
        except ValueError:
            return None
        if not words or words[0] not in ("jest", "vitest"):
            return None
        tool, extra = words[0], words[1:] + extra
    elif exe in ("npx", "bunx") or (exe in ("pnpm", "yarn") and argv[1:2] in (["exec"], ["jest"], ["vitest"])):
        sub = [x for x in argv[1:] if x not in ("exec", "--no-install", "--")]
        if not sub or sub[0] not in ("jest", "vitest"):
            return None
        tool, extra = sub[0], sub[1:]
    elif exe in ("jest", "vitest"):
        tool, extra = exe, argv[1:]
    if tool:
        if (_flags(extra) | set(extra)) & _NARROW[tool] or (tool == "vitest" and extra[:1] in (["watch"], ["dev"])):
            return None
        return mk(tool, "js", _pm_exec(top, "" if root == "." else root, tool), extra)
    # Maven and Gradle
    if exe in ("mvn", "mvnw"):
        goals = _positionals(argv[1:], _MVN_VALUE)
        if not set(goals) & {"test", "verify", "install", "package"} or any(
                x.startswith(("-Dtest=", "-Dit.test=", "-DskipTests", "-Dmaven.test.skip")) or x in ("-pl", "-rf",
                                                                                                   "--projects")
                for x in argv[1:]):
            return None
        pom = _read(os.path.join(cwd, "pom.xml"))
        r = mk("maven", "jvm", [argv[0]], argv[1:], argv=list(argv))
        r["failfast"] = "<modules>" in pom
        return r
    if exe in ("gradle", "gradlew"):
        tasks = [x for x in argv[1:] if not x.startswith("-")]
        if not tasks or not all(re.fullmatch(r"(:[\w-]+)*:?test", t) for t in tasks) or "--tests" in argv:
            return None
        settings = _read(os.path.join(cwd, "settings.gradle")) + _read(os.path.join(cwd, "settings.gradle.kts"))
        r = mk("gradle", "jvm", [argv[0]] + [x for x in argv[1:] if x.startswith("-")], argv[1:])
        r["failfast"] = bool(re.search(r"\binclude\b", settings)) and "--continue" not in argv
        return r
    if exe == "go" and argv[1:2] == ["test"]:
        args = argv[2:]
        if _flags(args) & _NARROW["go"]:
            return None
        pkgs = _positionals(args, _GO_VALUE)
        d = Path(cwd)
        while not (d / "go.mod").exists() and str(d).startswith(top) and d != d.parent:
            d = d.parent
        m = re.search(r"(?m)^\s*module\s+(\S+)", _read(d / "go.mod"))
        groot = os.path.relpath(str(d), top).replace("\\", "/")
        flags = [x for x in args if x not in pkgs and x not in ("-json", "-v")]
        r = mk("go", "go", ["go", "test"] + flags, args, module=m.group(1) if m else "")
        r["root"] = "." if groot in ("", ".") else groot
        scope = []
        for pk in pkgs or ["."]:
            sub = re.sub(r"/?\.\.\.$", "", re.sub(r"^(?:\./)+", "", pk) if pk.startswith("./") else pk) if pk.startswith(".") \
                else None
            if sub is None:
                return None
            scope.append(os.path.normpath(os.path.join(root, sub or ".")).replace("\\", "/"))
        r["scope"] = [] if scope in (["."], [root]) else scope
        return r
    # PHP
    if exe in ("phpunit", "pest") or (exe == "php" and len(argv) > 1 and os.path.basename(argv[1]) in ("phpunit",
                                                                                                        "pest")):
        binary = argv[:2] if exe == "php" else argv[:1]
        rest = argv[len(binary):]
        name = os.path.basename(binary[-1])
        if _flags(rest) & _NARROW[name] or _positionals(rest, {"-c", "--configuration", "--log-junit"}):
            return None
        return mk(name, "php", binary + rest, rest)
    return None


def step_failures(runner, log, top, since_ts=0):
    """Failed tests named in a CI step's output (or its fresh JUnit reports) -> [{"id", "file"}], or None when the
    failure cannot be pinned on tests (a build error, an unknown format): then the whole step re-runs."""
    top, name, log = str(top), runner["name"], ui.ANSI_RE.sub("", log or "")
    out = []
    if name == "unittest":
        out = [{"id": c["id"], "file": c["file"]} for c in parse_unittest(log, top, runner) if c["status"] == "failed"]
    elif name == "pytest":
        for m in re.finditer(r"(?m)^(?:FAILED|ERROR) (\S+?)(?: - .*)?$", log):
            fpart = m.group(1).split("::")[0]
            out.append({"id": m.group(1), "file": os.path.normpath(os.path.join(runner["root"], fpart)).replace(
                "\\", "/")})
    elif name in ("jest", "vitest"):
        for f in re.findall(r"(?m)^\s*FAIL\s+(\S+\.(?:[cm]?[jt]sx?|vue|svelte))\b", log):
            rel = os.path.normpath(os.path.join(runner["root"], f)).replace("\\", "/")
            out.append({"id": rel, "file": rel})
    elif name == "go":
        if '"Action"' in log:
            out = [{"id": c["id"], "file": c["file"]} for c in parse_go_json(log, top, runner)
                   if c["status"] == "failed"]
        else:
            pending, module = [], runner.get("module") or ""
            for ln in log.splitlines():
                m = re.match(r"^--- FAIL: (\S+)", ln)
                if m:
                    pending.append(m.group(1).split("/")[0])
                    continue
                m = re.match(r"^FAIL\s+(\S+)(?:\s+\[(build|setup) failed\]|\s+[\d.]+s)?\s*$", ln)
                if m and m.group(1) != "FAIL":
                    pkg = m.group(1)
                    sub = pkg[len(module):].lstrip("/") if module and pkg.startswith(module) else pkg
                    d = os.path.normpath(os.path.join(runner["root"], sub or ".")).replace("\\", "/")
                    if pending and not m.group(2):
                        out += [{"id": f"{d}:{t}", "file": d} for t in dict.fromkeys(pending)]
                    else:
                        out.append({"id": d, "file": d})
                    pending = []
    elif name in ("maven", "gradle"):
        out = [{"id": c["id"], "file": c["file"]} for c in _jvm_reports(top, runner, since_ts)
               if c["status"] == "failed"]
    elif name in ("phpunit", "pest"):
        out = [{"id": f"{c}::{m}", "file": ""} for c, m in re.findall(r"(?m)^\d+\) ([\w\\]+)::(\w+)", log)]
    seen, uniq = set(), []
    for f in out:
        if f["id"] not in seen:
            seen.add(f["id"])
            uniq.append(f)
    return uniq or None


def partial(top, runner, failed=(), changed=(), env=None, timeout=None, log=None, stream=False) -> dict:
    """Re-run a CI test step partially: its failed tests plus the tests `changed` can affect.

    -> {"whole": why} (radius "all", or a selection that ran 0 tests) | {"skip": why} (nothing to re-run)
       | {"result": run_tests(...) result}"""
    top = str(top)
    tests = []
    if changed:
        radius = blast_radius(top, changed)
        mine = lambda r: r == "." or _under(runner["root"], r) or _under(r, runner["root"])  # noqa: E731
        if radius["mode"] == "all" and any(mine(r) for r in radius["all_roots"]):
            f, why = radius["reasons"][0]
            return {"whole": f"{f}: {why}"}
        tests = [t for t in radius["tests"] if _lang(t) == runner["lang"] and _under(t, runner["root"])
                 and (not runner.get("scope") or any(_under(t, sc) for sc in runner["scope"]))]
    ids = [f for f in failed or () if f.get("file") not in tests
           and (not f.get("file") or os.path.exists(os.path.join(top, f["file"])))]
    if not tests and not ids:
        return {"skip": "no change since affects its tests"}
    res = run_tests(top, runner, files=tests, ids=ids, env=env, timeout=timeout, log=log, stream=stream)
    if res["zero"]:
        return {"whole": f"the partial selection ran 0 tests ({' '.join(res['argv'])[:120]})"}
    return {"result": res}
