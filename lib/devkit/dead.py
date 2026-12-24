# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""`dev dead`: code nothing uses, code that can never run, and code copied from elsewhere.

A wrong "nobody uses this" makes people delete live code, so a name counts as used wherever it is written outside its
own definition: in code, a string, a template, or a configuration file. A comment or a document that names it, a
library that may export it, a name built at run time (`f"visit_{kind}"`), or a tool of the project that covers the
same ground makes a finding `likely`; only what is left is `sure`, and only a sure finding fails anything.

  unused-function, -class, -method, -constant, -type, -export   nothing names it
  test-only       only tests name it (always likely: it may be the next step's)
  unused-import   the file never uses what it imports
  unreachable     it comes after a return or a raise, or its condition is always false
  unused-file     no file imports or names it (always likely: something outside may start it)
  duplicate       with --duplicates, a block of at least COPY_TOKENS tokens that stands elsewhere too

A finding's id comes from its file, its name and its kind, never from its line, so edits elsewhere keep it. A team
accepts one with a reason in `.devkit/dead-code.json`, committed with the code so that everyone's check and the next
clone read the same decisions; the entry keeps a digest of the code it was given for, and a change of that code ends
it. devkit never deletes anything.

Used by the Stop hook and the crew gates (sure findings a turn or a member added), `dev flow map` and `dev dead`."""
from __future__ import annotations

import gc
import hashlib
import json
import os
import re
import subprocess
import time
from collections import Counter, defaultdict
from pathlib import Path

from . import core, deadconfig, deadread

ACCEPTED = deadconfig.FILE
GATE_BYTES = 500_000  # and read no file larger than this: one file is read in one go, whatever the time
GATE_SECONDS = 4  # the Stop hook and the crew gates give up after this long, and let the work through
COPY_TOKENS = 100  # tokens (names, numbers, strings, signs) two blocks must share to be a copy
COPY_LINES = 8
_NAMES_ONLY = re.compile(r"(^|/)(package-lock\.json|npm-shrinkwrap\.json|pnpm-lock\.yaml|yarn\.lock|composer\.lock|uv\.lock|"
                   r"poetry\.lock|go\.sum|Cargo\.lock)$|\.(min\.(js|css)|map|svg|lock)$", re.I)
_DEFINES = re.compile(r"(?:\b(?:def|class|function\s*\*?|const|let|var|val|type|interface|enum|record|struct|trait|object)\s+|"
                      r"\bfunc\s+(?:\([^)]*\)\s*)?|\bfun\s+(?:<[^(\n]*>\s*)?(?:[\w<>?,. ]+\.)?)([A-Za-z_$][\w$]*)|"
                      r"^([A-Za-z_]\w*)\s*(?::[^=\n]+)?=(?!=)|\bprivate\b[^\n(=;]*?([A-Za-z_]\w*)\s*[(=]|#([A-Za-z_]\w*)\s*\(",
                      re.M)
# a name glued to a value in a string: "visit_%s", `on${kind}`, "cmd_" + name, f"{kind}_handler"
_BUILT = re.compile(r"(?<!\w)([A-Za-z_]\w{1,40}_|(?<=[\"'`])[A-Za-z_]\w{2,40})(?:\$?\{|%s)|(?<=[\"'`])(\w{2,40}_)[\"'`]|"
                    r"(?:\}|%s)(\w{3,40})[\"'`]")
_LOADS = re.compile(r"\b(iter_modules|walk_packages|import_module|__import__|spec_from_file_location|autodiscover\w*)\b|"
                    r"import\.meta\.glob|require\.context|\.glob\(")


_CONFIG = re.compile(r"\.(ya?ml|toml|ini|cfg|json|jsonc|properties|xml|html?|conf)$|(^|/)(Makefile|Dockerfile|Procfile)")
_ROUTERS = re.compile(r'"(next|nuxt|nitropack|gatsby|astro|expo-router|vercel|netlify-cli|wrangler|unplugin-auto-import|'
                      r'unplugin-vue-components|@remix-run/[\w-]+|@react-router/[\w-]+|@sveltejs/kit|@solidjs/start|'
                      r'@builder\.io/qwik-city)"\s*:')  # these find code by the folder it stands in
_FOLDERS = re.compile(r"(^|/)(pages|app|routes|api|server|middleware|layouts|plugins|functions|composables|utils|components|"
                      r"stores|hooks|content)/")
_SHOWN = re.compile(r"(^|/)(examples?|samples?|demos?|docs?|snippets)/")
_JS_FILES = tuple(e for e, lang in deadread.LANG.items() if lang == "js")


class OutOfTime(Exception):
    pass


class GitFailed(Exception):
    pass


def _id(*parts) -> str:
    return hashlib.sha256("\0".join(str(p) for p in parts).encode()).hexdigest()[:8]


def _digest(text: str, rel: str = "") -> str:
    """A digest of a piece of code that white space does not change, but for the indentation of Python, which is code."""
    if rel.endswith(".py"):
        text = "\n".join(re.match(r"\s*", ln).group(0) + " ".join(ln.split()) for ln in text.split("\n") if ln.strip())
    else:
        text = " ".join(text.split())
    return hashlib.sha256(text.encode()).hexdigest()[:12]


# what a developer sets for their own git must not change the answer: ignored files, prefixes, renames, the locale
_PLAIN_GIT = ("-c", "core.excludesFile=/dev/null", "-c", "core.attributesFile=/dev/null", "-c", "core.quotepath=off",
              "-c", "diff.noprefix=false", "-c", "diff.mnemonicPrefix=false", "-c", "grep.patternType=default", "-c", "core.fsmonitor=false")


_IGNORED = "--exclude-per-directory=.gitignore"  # what the repository ignores, never what one clone or user does


def _git(top, *args, seconds=None, ok=(0,)) -> str:
    """The output of a git command, with no setting of the user's in it. A failure is raised, never read as empty."""
    try:
        p = subprocess.run(["git", "-C", str(top), *_PLAIN_GIT, *args], capture_output=True, timeout=seconds,
                           env={**os.environ, "LC_ALL": "C"})
    except subprocess.TimeoutExpired:
        raise OutOfTime from None
    if p.returncode not in ok:
        raise GitFailed(f"git {args[0]} failed: {p.stderr.decode('utf-8', 'replace').strip()[:200]}")
    return p.stdout.decode("utf-8", "replace")


def _files_reader():
    from . import testx

    class Files(testx._Repo):
        """testx's rules for what a test is and what imports what, over the files git shows without the user's settings
        and without the runner's listing, which depends on what is installed."""

        def __init__(self, top, files):
            self.top = str(top)
            self.existing = [f for f in files if not testx.SKIP_SEGMENTS & set(f.split("/")[:-1])]
            self.ex = self.all = set(self.existing)
            self._text, self._graphs, self._runners, self._pytest, self.listed, self.tests = {}, {}, None, {}, {}, []
    return Files


class Tree:
    """The files of a working tree and what they name. `until`: the time.monotonic() after which reading stops."""

    def __init__(self, top, until=None):
        self.top, self.until = str(top), until
        rows = [r.split("\t", 1) for r in self._ls("-s") if "\t" in r]
        kept = {f for f in {f for _, f in rows} | set(self._ls("-o", _IGNORED)) if f and not f.endswith("/")}
        self.unseen = [f"the submodule {f}" for mode, f in rows if mode.startswith("160000")]  # files no reading covers
        self.files = []
        for f in sorted(kept - {f for mode, f in rows if mode.startswith("160000")} - set(self._ls("-d")) - {ACCEPTED}):
            path = os.path.join(self.top, f)
            if not os.path.islink(path):
                self.files.append(f)
            elif deadread.lang_of(f) and not core.is_under(os.path.realpath(path), os.path.realpath(self.top)):
                self.unseen.append(f"{f}, a link to a file outside the repository,")
        self.settings = deadconfig.load(self.top, self.files)
        self.repo = _files_reader()(self.top, self.files)
        self.sources = [f for f in self.files if f in self.repo.ex and deadread.lang_of(f) and not _NAMES_ONLY.search(f)
                        and not deadconfig.left_out(f, self.settings["leave_out"])]
        self.unparsed = []  # source files whose syntax devkit does not know: they use names and define none
        self.uses = defaultdict(list)  # name -> [(file, line, how, near)]
        self._library, self._built, self._tests = {}, {}, {}
        self._stars = self._routers = self._modules = self._wide = None
        self._whole, self._private, self._handed = {}, {}, {}

    def _ls(self, *flags) -> list:
        left = None if self.until is None else max(0.2, self.until - time.monotonic())
        return [f for f in _git(self.top, "ls-files", "-z", *flags, seconds=left).split("\0") if f]

    def tick(self):
        if self.until is not None and time.monotonic() > self.until:
            raise OutOfTime

    def text(self, rel):
        """A file's text; None when it is binary or too large to read."""
        try:
            path = os.path.join(self.top, rel)
            if os.path.getsize(path) > (deadread.MAX_BYTES if self.until is None else GATE_BYTES):
                return None
            with open(path, "rb") as fh:
                data = fh.read()
        except FileNotFoundError:
            return ""
        except OSError as e:
            self.unseen += [x for x in [f"{rel} ({type(e).__name__})"] if x not in self.unseen]
            return ""
        if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
            return data.decode("utf-16", "replace")
        return None if b"\0" in data[:8000] else data.decode("utf-8-sig", "replace")

    def test(self, rel) -> bool:
        if rel not in self._tests:
            self._tests[rel] = self.repo.is_test(rel)
        return self._tests[rel]

    def read(self, rel, wanted, whole=True):
        self.tick()
        text = self.text(rel)
        if text is None or _NAMES_ONLY.search(rel):
            return self._search(rel, wanted)
        r = deadread.read(rel, text, wanted, self.test(rel), whole)
        if r.unread and rel not in self.unparsed:
            self.unparsed.append(rel)
        for name, seen in r.uses.items():
            self.uses[name] += [(rel, *x) for x in sorted(seen)]
        return r

    def _search(self, rel, wanted):
        """A binary, very large, or machine-written file: only whether it holds a name."""
        r = deadread.Reading()
        try:
            data = Path(self.top, rel).read_bytes() if wanted else b""
        except OSError as e:
            data = b""
            self.unseen += [x for x in [f"{rel} ({type(e).__name__})"] if x not in self.unseen]
        for w in sorted(deadread.words(data.decode("latin-1")) if data else ()):
            if w in wanted:
                self.uses[w].append((rel, 0, "string", False))
        return r

    def holding(self, names) -> list:
        """The files whose bytes hold one of these texts, in any letter case, as `git grep` finds them, with the few that
        it cannot search (UTF-16); all files when there are too many texts."""
        if len(names) > 300:
            return self.files
        self.tick()
        left = None if self.until is None else max(0.2, self.until - time.monotonic())
        there = set(_git(self.top, "grep", "-lzaiF", "--untracked", "--no-exclude-standard", *[x for n in sorted(names) for x in ("-e", n)],
                         seconds=left, ok=(0, 1)).split("\0"))
        if self._wide is None:
            self._wide = set()
            for f in self.files:
                try:
                    with open(os.path.join(self.top, f), "rb") as fh:
                        if fh.read(2) in (b"\xff\xfe", b"\xfe\xff"):
                            self._wide.add(f)
                except OSError as e:
                    self.unseen += [x for x in [f"{f} ({type(e).__name__})"] if x not in self.unseen]
        return [f for f in self.files if f in there or f in self._wide]

    def library(self, rel) -> bool:
        """Does another project install this one? The nearest manifest above the file says it."""
        d = rel.rpartition("/")[0]
        if d not in self._library:
            here = os.path.join(self.top, d)
            told = None
            pkg = core.read_json(os.path.join(here, "package.json"), None)
            if isinstance(pkg, dict) and pkg.get("name"):
                told = not pkg.get("private") and bool({"main", "exports", "module", "types", "typings", "bin", "files"}
                                                      & set(pkg))
            comp = core.read_json(os.path.join(here, "composer.json"), None)
            if isinstance(comp, dict):
                told = comp.get("type", "library") != "project"
            if re.search(r"\b(setuptools|distutils)\b", self.text(os.path.join(d, "setup.py")) or "") or \
                    "[metadata]" in (self.text(os.path.join(d, "setup.cfg")) or ""):
                told = True
            elif os.path.isfile(os.path.join(here, "pyproject.toml")):
                told = "[build-system]" in (self.text(os.path.join(d, "pyproject.toml")) or "")
            self._library[d] = told if told is not None else self.library(d) if d and self._up(d) else False
        return self._library[d]

    def _up(self, d) -> bool:
        parent = d.rpartition("/")[0]
        if parent not in self._library:
            self.library(parent + "/x" if parent else "x")
        self._library[d] = self._library[parent]
        return True

    def loaded(self, rel) -> str:
        """The configuration file that names this file, or its module (`lockers.rules`), and may load it and call what is
        in it, or ""."""
        f = next((f for f in self.holding({os.path.basename(rel)}) if _CONFIG.search(f)), "")
        if not f and rel.endswith(".py") and "/" in rel:  # `lockers.rules` alone; `lockers.rules:late` says what it takes
            name = ".".join(rel[:-3].split("/")[-2:])
            f = next((f for f in self.holding({name}) if _CONFIG.search(f)
                      and re.search(rf"\b{re.escape(name)}(?![\w:.])", self.text(f) or "")), "")
        return f"{f} names its file and may load it" if f else ""

    def whole(self, rel) -> str:
        """Another file that takes this module as a value (`import * as fees` passed on or indexed, getattr(fees, name)),
        so that it may reach what no line names, or ""."""
        if rel not in self._whole:
            self._whole[rel] = f = next((f for f in self._importing(rel)), "")
            self._whole[rel] = f"{f} takes the whole module as a value and may reach any of its names" if f else ""
        return self._whole[rel]

    def _importing(self, rel):
        lang, stem = deadread.lang_of(rel), os.path.basename(rel).rsplit(".", 1)[0]
        folders = [x for x in rel.split("/")[:-1] if x]
        folder = folders[-1] if folders else ""
        if lang == "py":
            if stem == "__init__":
                stem, folder = folder, folders[-2] if len(folders) > 1 else ""
            bare = re.compile(rf"\b{re.escape(stem)}\b(?!\s*\.\s*[A-Za-z_])|"
                              r"\b(?:import_module|__import__|iter_modules|walk_packages)\b")
            for f in self.holding({x for x in (stem, folder) if x}) if stem else ():
                self.tick()
                if f == rel or not f.endswith((".py", ".ipynb")):
                    continue
                if f not in self._handed:
                    text = self.text(f)
                    if text is not None and not bare.search(text):
                        continue  # it only ever writes `module.name`
                    self._handed[f] = None if text is None or not f.endswith(".py") else deadread.Handed(text, f)
                if self._handed[f] is None or self._handed[f].holds(rel):
                    yield f
        elif lang == "js":
            stems = {stem} | (set(folders[-2:]) if stem == "index" else set())
            for f in self.holding(stems) if stem != "index" else self.files:
                self.tick()
                if f != rel and f.endswith((*_JS_FILES, ".vue", ".svelte", ".astro", ".html", ".mdx")) and \
                        deadread.script_hands_on(self.text(f) or "", stems):
                    yield f

    def respelled(self, name) -> str:
        """A file that writes a name of several words in another spelling (`early-bird` or `earlyBird` for `early_bird`),
        as a command line, a template or a serializer does, or ""."""
        parts = [x.lower() for x in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z0-9]+", name)]
        if name.startswith("_") or len(parts) < 2:
            return ""
        forms = {"-".join(parts), "_".join(parts), parts[0] + "".join(x.capitalize() for x in parts[1:]),
                 "".join(x.capitalize() for x in parts)} - {name}
        rx = re.compile(r"(?<![\w-])(" + "|".join(map(re.escape, sorted(forms))) + r")(?![\w-])")
        for f in self.holding(forms):
            m = None if f.lower().endswith(deadread.DOCS) else rx.search(self.text(f) or "")
            if m:
                return f"{f} writes `{m.group(1)}`, the same words in another spelling"
        return ""

    def module(self, name) -> bool:
        """Is this the name of a Python module or package of the project?"""
        if self._modules is None:
            own = [f for f in self.files if f.endswith(".py")]
            self._modules = {os.path.basename(f)[:-3] for f in own} | {x for f in own for x in f.split("/")[:-1]}
        return name in self._modules

    def routed(self, rel) -> bool:
        """Does a framework of this project find a JavaScript or TypeScript file, and what it exports, by its folder?"""
        if self._routers is None:
            self._routers = any(_ROUTERS.search(self.text(f) or "") for f in self.files if f.endswith("package.json"))
        return self._routers and deadread.lang_of(rel) == "js" and bool(_FOLDERS.search(rel))

    def passed_on(self, rel) -> str:
        """The file that hands on everything of this one (`export * from "./fees"`), or ""."""
        if deadread.lang_of(rel) != "js":
            return ""
        if self._stars is None:
            self._stars = {}
            for f in self.sources:
                for m in re.finditer(r"\bexport\s*\*\s*(?:as\s+\w+\s*)?from\s*['\"]([^'\"]+)", self.text(f) or "") \
                        if deadread.lang_of(f) == "js" else ():
                    self._stars.setdefault(re.sub(r"\.[cm]?[jt]sx?$", "", m.group(1)).rpartition("/")[2], f)
        f = self._stars.get(os.path.basename(rel).rsplit(".", 1)[0])
        return f"{f} hands on all of its exports" if f else ""

    def _calls_private(self, f) -> bool:
        if f not in self._private:
            text = self.text(f)
            self._private[f] = text is None or ("getattr" in text or "methodcaller" in text or "attrgetter" in text) and (
                not f.endswith(".py") or deadread.python_calls_private(text))
        return self._private[f]

    def built(self, name) -> str:
        """Where a name like this one is put together at run time, or ""."""
        if name.startswith("_"):  # getattr(door, f"_{action}") may call any private name
            for f in self.holding({q + x for q in "\"'`" for x in ("_{", "_${", "_%s", "_" + q)}):
                if f.endswith((".py", ".ipynb")) and self._calls_private(f):
                    return f"{f} calls names it builds from `_`"
        cuts = [(name[:n], name[n:]) for n in range(1, len(name)) if name[n - 1] == "_" or name[n] == "_" or name[n].isupper()]
        heads = {h for h, t in cuts if len(h) > 2 and (h[-1] == "_" or t[0].isupper())}
        tails = {t for _, t in cuts if len(t) > 2 and (t[0] == "_" or t[0].isupper())}
        glued = {h + x for h in heads for x in ("{", "${", "%s", *(("'", '"', "`") if h[-1] == "_" else ()))} | {
            x + t for t in tails for x in ("}", "%s")}
        for f in self.holding(glued) if glued else ():
            if f.lower().endswith(deadread.DOCS):
                continue
            if f not in self._built:
                text = self.text(f) or ""
                self._built[f] = [(m.group(1) or m.group(2) or m.group(3), bool(m.group(3)),
                                   text.count("\n", 0, m.start()) + 1) for m in _BUILT.finditer(text)]
            for part, end, line in self._built[f]:
                if part in (tails if end else heads):
                    return f"names that {'end' if end else 'start'} with `{part}` are put together at {f}:{line}"
        return ""


# --------------------------------------------------------------------------- the project's own tools

def _tools(tree) -> list:
    """[(tool, languages, kinds it covers, the command that asks it)] the project already configures for this."""
    names = {f for f in tree.files if f.count("/") <= 2}

    def configured(rx):
        return next((f for f in sorted(names) if re.search(rx, f)), "")

    def says(rx, text_rx):
        return any(re.search(text_rx, tree.text(f) or "") for f in names if re.search(rx, f))
    out = []
    if says(r"(^|/)pyproject\.toml$", r"(?m)^\[tool\.vulture"):
        out.append(("vulture", ("py",), ("unused-function", "unused-class", "unused-method", "unused-constant"), "vulture"))
    if configured(r"(^|/)\.?knip\.(jsonc?|[tj]s)$") or says(r"(^|/)package\.json$", r'"knip"\s*:'):
        out.append(("knip", ("js",), ("unused-export", "unused-file"), "npx knip"))
    if says(r"(^|/)package\.json$", r'"ts-prune"\s*:'):
        out.append(("ts-prune", ("js",), ("unused-export",), "npx ts-prune"))
    if says(r"(^|/)(\.eslintrc[\w.]*|eslint\.config\.\w+|package\.json)$", r"no-unused-(vars|imports)"):
        out.append(("eslint", ("js",), ("unused-import", "unused-function", "unused-constant", "unused-type"), "npx eslint ."))
    if configured(r"(^|/)\.golangci\.\w+$"):
        out.append(("golangci-lint", ("go",), ("unused-function", "unused-method", "unused-constant", "unused-class"),
                    "golangci-lint run"))
    if configured(r"(^|/)phpstan(\.dist)?\.neon(\.dist)?$"):
        out.append(("PHPStan", ("php",), ("unused-method", "unused-constant", "unreachable"), "vendor/bin/phpstan analyse"))
    if says(r"(^|/)(pom\.xml|build\.gradle(\.kts)?|pmd[\w-]*\.xml)$", r"maven-pmd-plugin|\bpmd\b"):
        out.append(("PMD", ("java",), ("unused-method", "unused-constant", "unused-import"), "the pmd task of the build"))
    return out


def _ruff(tree) -> str:
    """What to say of an unused import when the project configures ruff, or "". devkit never runs ruff: who has it installed
    must not change the answer. An exception for F401 in its configuration is the project's word that some are wanted."""
    said = [tree.text(f) or "" for f in tree.files if re.search(r"(^|/)(\.?ruff|pyproject)\.toml$", f)]
    said = [x for f, x in zip((f for f in tree.files if re.search(r"(^|/)(\.?ruff|pyproject)\.toml$", f)), said)
            if not f.endswith("pyproject.toml") or re.search(r"(?m)^\[tool\.ruff", x)]
    if not said:
        return ""
    return "the project's ruff configuration has an exception for F401" if any("F401" in x for x in said) else \
        "`ruff check --select F401`, which the project configures, checks it too"


# --------------------------------------------------------------------------- what a change adds

def _base(top) -> tuple:
    """(commit, its name): the base `dev test` compares with; without one, the last commit."""
    from . import testx
    sha, label = testx.base_ref(str(top))
    if sha:
        return sha, label
    head = core.gitout(str(top), "rev-parse", "--verify", "-q", "HEAD")
    return (head, "HEAD") if head else (_git(top, "hash-object", "-t", "tree", os.devnull).strip(), "nothing")


def _change(top, base, files=None) -> tuple:
    """({file: the lines the change added, None for a whole new file}, the names on the lines of code it took away)."""
    args = ["diff", "-U0", "--text", "-O/dev/null", "--no-color", "--no-ext-diff", "--no-textconv", "-M50%", "--diff-algorithm=myers",
            "--inter-hunk-context=0", "--indent-heuristic", "--src-prefix=a/", "--dst-prefix=b/", base, "--"]
    added, removed, cur, old = {}, set(), None, ""
    for ln in _git(top, *args, *(files or [])).split("\n"):
        if ln.startswith("--- ") and cur is None:
            old = ln[4:].strip()
        elif ln.startswith("+++ ") and cur is None:
            cur = "" if ln[4:].strip() == "/dev/null" else ln[6:].rstrip("\t")
            if cur:
                added.setdefault(cur, set())
        elif ln.startswith("diff --git "):
            cur = None
        elif ln.startswith("@@") and cur:
            m = re.search(r"\+(\d+)(?:,(\d+))?", ln)
            added[cur].update(range(int(m.group(1)), int(m.group(1)) + int(m.group(2) or 1)))
        elif ln.startswith("-") and not old.lower().endswith(deadread.DOCS):
            removed.update(deadread.WORD.findall(ln[1:]))
    new = _git(top, "ls-files", "-z", "--others", _IGNORED, *(["--", *files] if files else [])).split("\0")
    added.update({f: None for f in new if f})
    return added, removed


# --------------------------------------------------------------------------- the findings

def _finding(kind, rel, line, end, name, sure, why, key, code) -> dict:
    return {"id": _id(kind, rel, *key), "file": rel, "line": line, "end": end, "kind": kind, "name": name,
            "sure": "sure" if sure else "likely", "why": why, "code": _digest(code, rel)}


def _names_of(tree, rel, reading, pick) -> list:
    """[(definition, its place among the same names)] of a file whose definition `pick` wants."""
    seen, out = Counter(), []
    for d in reading.defs:
        nth = seen[d.qual]
        seen[d.qual] += 1
        if d.qual.isascii() and pick(d, nth):
            out.append((d, nth))
    return out


def _seen(tree, rel, lang, d) -> tuple:
    """(does code use it, where a test does, where a comment or a document names it) for one definition."""
    tests, said = "", ""
    for f, line, how, near in tree.uses.get(d.name, ()) if d.scope != "done" else ():
        if f == rel:
            if d.line <= line <= d.end:
                continue
        elif near or d.scope == "file" and (lang == "js" or how != "string"):
            continue
        if how == "mention":
            said = said or f"{f}:{line}" if line else said or f
        elif tree.test(f) and not tree.test(rel):
            tests = tests or f"{f}:{line}"
        else:
            return True, "", ""
    return False, tests, said


def _judge(tree, rel, lang, d, nth, text, wide) -> dict | None:
    """The finding on one definition, or None while something uses it."""
    code, tests, said = _seen(tree, rel, lang, d)
    if code:
        return None
    exported = d.exported and d.scope == "repo"
    if exported and tree.routed(rel):
        return None
    library = exported and tree.library(rel)
    if tests and (library or not wide):
        return None
    kind = "test-only" if tests else "unused-export" if exported and lang == "js" else f"unused-{d.kind}"
    body = "\n".join(text.split("\n")[d.line - 1:d.end])
    sure, why = d.sure and not tests, []
    if tests:
        why.append(f"only tests use it ({tests})")
    elif d.scope == "done":
        why.append("nothing in the function around it names it")
    elif d.scope == "file":
        why.append("nothing else in its file names it, and no other file can")
    else:
        why.append("no other line of the repository names it")
    if d.why:
        why.append(d.why)
    if said and not tests:
        sure = False
        why.append(f"a comment or a document names it ({said})")
    if library:
        sure = False
        why.append("this project is a library, so another one may use it")
    if sure and d.scope == "repo" and tree.unseen:
        sure = False
        why.append(f"{tree.unseen[0]} could not be read, and may use it")
    if sure and exported and (tree.test(rel) or _SHOWN.search(rel)):
        sure = False
        why.append("a type check or a test tool may want it there" if tree.test(rel) else "an example is there to be read")
    if sure and d.scope != "done":
        doubt = tree.built(d.name) or (tree.loaded(rel) or tree.passed_on(rel) if exported else "") or (
            tree.whole(rel) if exported and d.kind != "method" else "") or (
            tree.respelled(d.name) if d.scope == "repo" else "")
        if doubt:
            sure = False
            why.append(doubt)
    return _finding(kind, rel, d.line, d.end, d.qual, sure, "; ".join(why), (d.qual, nth), body)


def _imports(tree, rel, reading, text, ruff, new) -> list:
    """The unused imports of one file; `ruff`: what the project's ruff configuration says of them; `new`: does the change
    bring this one? Only then is it worth looking for a file that takes it from here."""
    out, seen = [], Counter()
    lines = text.split("\n")
    for name, line, what, sure, why in reading.imports:
        nth = seen[(name, what)]
        seen[(name, what)] += 1
        if reading.lang == "py" and new(line, name) and _handed_on(tree, rel, name):
            continue
        if reading.lang == "py" and sure and tree.module(what.rpartition(".")[2].split(" as ")[0]):
            sure, why = False, "it is a module of this project, and importing it may be what registers it"
        also = ruff if reading.lang == "py" else ""
        sure = sure and "exception" not in also
        out.append(_finding("unused-import", rel, line, line, name, sure,
                            "; ".join(x for x in ("nothing in the file uses it", why, also) if x),
                            (name, what, nth), lines[line - 1] if line <= len(lines) else what))
    return out


def _handed_on(tree, rel, name) -> bool:
    """Does another file take this name from this module (`from fees import Decimal`, `fees.Decimal`, a patch by path)?"""
    stem = os.path.basename(rel).rsplit(".", 1)[0]
    for f in tree.holding({name}):
        if f == rel:
            continue
        text = tree.text(f) or ""
        if stem not in text:
            continue
        known = {stem} | set(re.findall(rf"\b{re.escape(stem)}\s+as\s+(\w+)", text))
        if re.search(rf"\b(?:{'|'.join(map(re.escape, sorted(known)))})\.{re.escape(name)}\b", text) or re.search(
                rf"\b{re.escape(stem)}\s+import\s+(?:\([^)]*\b{re.escape(name)}\b|[^\n]*(?:\b{re.escape(name)}\b|\*))", text):
            return True
    return False


def _unreachable(rel, reading, text) -> list:
    out, seen, lines = [], Counter(), text.split("\n")
    for line, end, why, sure, qual in sorted(reading.dead):
        first = lines[line - 1].strip()
        nth = seen[(qual, first)]
        seen[(qual, first)] += 1
        out.append(_finding("unreachable", rel, line, end, first[:80], sure, why, (qual, first, nth),
                            "\n".join(lines[line - 1:end])))
    return out


def _unused_files(tree, files, readings) -> list:
    """Python, JavaScript and TypeScript files nobody imports or names."""
    out = []
    graphs = {k: tree.repo.graph(k) for k in {deadread.lang_of(f) for f in files} & {"py", "js"}}
    asked = []
    for f in files:
        lang, stem = deadread.lang_of(f), os.path.basename(f).rsplit(".", 1)[0]
        if lang not in graphs or tree.test(f) or readings[f].entry or graphs[lang].get(f) or stem == "index" or \
                not readings[f].defs or tree.routed(f) or os.access(os.path.join(tree.top, f), os.X_OK) or tree.library(f) and lang == "js":
            continue
        asked.append((f, stem))
    if not asked:
        return out
    left = dict(asked)
    loaders = []
    for g in tree.files:
        tree.tick()
        text = tree.text(g) or ""
        for f, stem in list(left.items()):
            if g != f and stem in text and re.search(rf"(?<![\w-]){re.escape(stem)}(?![\w-])", text):
                del left[f]
        if deadread.lang_of(g) and _LOADS.search(text):
            loaders.append(text)
    for f, stem in sorted(left.items()):
        folder = os.path.basename(os.path.dirname(f))
        if folder and any(re.search(rf"\b{re.escape(folder)}\b", x) for x in loaders):
            continue  # something loads whatever stands in that folder
        text = tree.text(f) or ""
        out.append(_finding("unused-file", f, 1, 1, os.path.basename(f), False, "no file imports it or names it; something "
                            "outside the repository may start it", (stem,), text))
    return out


def find(top, scope=None, files=None, lines=None, removed=(), until=None, wide=True, keep=()) -> tuple:
    """(the findings, the files read for them, the tree, the project's own tools). `files`: where to look (all sources without it); `lines`: {file: added
    lines or None} limits them to what a change added or left without its last use (`removed` names); `wide` False
    leaves out what is never sure; `keep`: ids to judge wherever they stand (the accepted ones)."""
    tree = Tree(top, until)
    here = [f for f in tree.sources if (files is None or f in files) and (not scope or any(
        f == p or f.startswith(p.rstrip("/") + "/") or p in ("", ".") for p in scope))]
    readings, texts, picked, wanted = {}, {}, {}, set()

    def new(rel, line, end, name):
        if lines is None:
            return True
        got = lines.get(rel, set())
        return got is None or line in got or name in removed

    def pick(rel):
        def one(d, nth):
            return new(rel, d.line, d.end, d.name) or bool(keep) and any(_id(k, rel, d.qual, nth) in keep for k in (
                f"unused-{d.kind}", "unused-export", "test-only"))
        return one
    if lines is None:
        for f in here:
            tree.tick()
            texts[f] = tree.text(f) or ""
            wanted.update(x for m in _DEFINES.findall(texts[f]) for x in m if x)
        collects = gc.isenabled()
        gc.disable()  # syntax trees hold no cycles, and looking for some costs a fifth of the time
        try:
            for f in tree.files:
                r = tree.read(f, wanted, f in texts)
                if f in texts:
                    readings[f] = r
        finally:
            if collects:
                gc.enable()
        for f in here:
            picked[f] = [x for x in _names_of(tree, f, readings[f], pick(f)) if x[0].name in wanted]
    else:
        for f in here:
            tree.tick()
            texts[f] = tree.text(f) or ""
            readings[f] = deadread.read(f, texts[f], (), tree.test(f))
            if readings[f].unread:
                tree.unparsed.append(f)
            picked[f] = _names_of(tree, f, readings[f], pick(f))
        _look_for(tree, here, readings, picked)
    tools = _tools(tree) if any(picked.values()) or any(r.imports for r in readings.values()) else []
    ruff = _ruff(tree)
    out = []
    for f in here:
        r = readings[f]
        for d, nth in picked[f]:
            tree.tick()
            got = _judge(tree, f, r.lang, d, nth, texts[f], wide)
            if got:
                out.append(got)
        rows = _imports(tree, f, r, texts[f], ruff, lambda line, name, f=f: new(f, line, line, name)) + \
            _unreachable(f, r, texts[f])
        out += [x for x in rows if new(f, x["line"], x["end"], x["name"]) or x["id"] in keep]
    if wide:
        fresh = [f for f in here if lines is None or lines.get(f, set()) is None
                 or _id("unused-file", f, os.path.basename(f).rsplit(".", 1)[0]) in keep]
        out += _unused_files(tree, fresh, readings)
    for x in out:
        own = next((t for t in tools if deadread.lang_of(x["file"]) in t[1] and x["kind"] in t[2]
                    ), None)
        if own and x["sure"] == "sure":
            x["sure"] = "likely"
            x["why"] += f"; {own[0]} covers this here, and its answer decides: {own[3]}"
    out.sort(key=lambda x: (x["file"], x["line"], x["kind"], x["id"]))
    return out, here, tree, sorted([t[0] for t in tools] + (["ruff"] if ruff else []))


def _look_for(tree, here, readings, picked):
    """Read what may use the picked definitions, the changed files first, and stop looking for a name once it is used:
    the common names are settled in the first files, so a small change reads little."""
    wanted = defaultdict(list)
    for f in here:
        for d, _ in picked[f]:
            if d.scope != "done":
                wanted[d.name].append((f, readings[f].lang, d))
    if not wanted:
        return
    near = set(here)
    for f in sorted(tree.holding(set(wanted)), key=lambda x: (x not in near, tree.test(x), not deadread.lang_of(x), x)):
        text = tree.text(f)
        names = {n for n in wanted if text is None or n in text or deadread.lang_of(f) == "php" and n.lower() in text.lower()}
        if names:
            tree.read(f, names, False)
        for n in names:
            if all(_seen(tree, *x)[0] for x in wanted[n]):
                del wanted[n]
        if not wanted:
            return


# --------------------------------------------------------------------------- copies

_TOKEN = {"hash": re.compile(r"#[^\n]*|(?:\"\"\"[\s\S]*?\"\"\"|'''[\s\S]*?''')|\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'|"
                             r"[A-Za-z_]\w*|\d[\w.]*|[^\s\w]"),
          "slash": re.compile(r"//[^\n]*|/\*[\s\S]*?\*/|\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`|"
                              r"[A-Za-z_$][\w$]*|\d[\w.]*|[^\s\w]")}
_IMPORTING = re.compile(r"^[ \t]*(?:import\b|from\b[^\n]*\bimport\b|using\b|package\b|use\b|namespace\b|export\b[^\n]*\bfrom\b)"
                        r"[^\n(]*(?:\([^)]*\))?", re.M)


def _tokens(rel, text) -> list:
    """[(token, line)] without comments, white space and imports."""
    python = rel.endswith(".py")
    text = _IMPORTING.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), text)
    out, line, at = [], 1, 0
    for m in _TOKEN["hash" if python else "slash"].finditer(text):
        t = m.group(0)
        if t[0] == "#" and python or t[:2] in ("//", "/*") and not python:
            continue
        line += text.count("\n", at, m.start())
        at = m.start()
        out.append((t, line))
    return out


def copies(top, scope=None, lines=None, until=None) -> list:
    """Blocks of code that stand in two places, the same but for white space and comments. Test files are left out:
    a test that repeats another one's steps reads better than one that shares them."""
    tree = Tree(top, until)
    streams, number = {}, {}
    for f in tree.sources:
        tree.tick()
        text = "" if tree.test(f) else tree.text(f) or ""
        if text and not deadread.generated(text):
            toks = _tokens(f, text)
            streams[f] = ([number.setdefault(t, len(number)) for t, _ in toks], [n for _, n in toks])
    window = COPY_TOKENS // 2
    step = COPY_TOKENS - window + 1  # a shared run of COPY_TOKENS holds a window that starts on a step
    where = defaultdict(list)
    for f, (ids, _) in streams.items():
        for i in range(0, len(ids) - window + 1, step):
            part = tuple(ids[i:i + window])
            if len(set(part)) >= window // 4 and len(where[part]) < 20:
                where[part].append((f, i))
    out, done, twins = [], defaultdict(list), Counter()
    for f in streams:
        tree.tick()
        if scope and not any(f == p or f.startswith(p.rstrip("/") + "/") or p in ("", ".") for p in scope) or \
                lines is not None and f not in lines:
            continue
        ids, at = streams[f]
        i = 0
        while i <= len(ids) - window:
            best = None
            for g, j in where.get(tuple(ids[i:i + window]), ()):
                other = streams[g][0]
                if (g, j) == (f, i) or lines is None and (g, j) > (f, i):
                    continue  # of two places, the later one is the copy
                a, b = i, j
                while a > 0 and b > 0 and ids[a - 1] == other[b - 1]:
                    a, b = a - 1, b - 1
                n = window + i - a
                while a + n < len(ids) and b + n < len(other) and ids[a + n] == other[b + n]:
                    n += 1
                if f == g:
                    n = min(n, abs(a - b))
                if n >= COPY_TOKENS and at[a + n - 1] - at[a] + 1 >= COPY_LINES and len(set(ids[a:a + n])) >= n // 8 \
                        and (best is None or n > best[2]):
                    best = (a, (g, b), n)
            if not best:
                i += 1
                continue
            a, (g, b), n = best
            first, last = at[a], at[a + n - 1]
            if a + n < len(at) and at[a + n] == last and last > first:
                last -= 1  # the last line only starts the same
            fresh = lines is None or lines[f] is None or sum(x in lines[f] for x in range(first, last + 1)) * 2 > last - first
            if fresh and not any(x <= first <= y or first <= x <= last for x, y in done[f]):
                done[f].append((first, last))
                o = streams[g][1]
                code = _digest(" ".join(_said(number, ids[a:a + n])))
                twins[(f, g, code)] += 1
                out.append({"id": _id("duplicate", f, g, code, twins[(f, g, code)]),
                            "file": f, "line": first, "end": last, "kind": "duplicate", "name": f"{last - first + 1} lines",
                            "sure": "sure", "why": f"the same {n} tokens stand at {g}:{o[b]}-{o[b + n - 1]}",
                            "code": code})
            i = a + n
    out.sort(key=lambda x: (x["file"], x["line"]))
    return out


def _said(number, ids) -> list:
    """The tokens behind these numbers: an id made of them is the same whatever else the tree holds."""
    if not hasattr(_said, "back") or _said.back[0] is not number or len(_said.back[1]) != len(number):
        _said.back = (number, list(number))
    return [_said.back[1][i] for i in ids]


# --------------------------------------------------------------------------- what the team accepts

def accepted(top) -> dict:
    return deadconfig.load(top)["accepted"]


def _sort_out(top, found, read, kinds_read) -> tuple:
    """(open findings, accepted ones, [(id, entry, what happened)] for entries that no longer hold)."""
    kept, by = accepted(top), {x["id"]: x for x in found}
    stale = []
    for k, e in sorted(kept.items()):
        there = by.get(k)
        if there and there["code"] == e.get("code"):
            continue
        if there:
            stale.append((k, e, "its code changed"))
        elif not os.path.isfile(os.path.join(str(top), e.get("file") or "")):
            stale.append((k, e, "its file is gone"))
        elif e.get("file") in read and e.get("kind") in kinds_read:
            stale.append((k, e, "it is gone, or something uses it now"))
    ended = {k for k, _, _ in stale}
    ok = [x for x in found if x["id"] in kept and x["id"] not in ended]
    return [x for x in found if x not in ok], [dict(x, accepted=kept[x["id"]]["why"]) for x in ok], stale


# --------------------------------------------------------------------------- the gates

def added_by(top, files, base="", seconds=GATE_SECONDS, notes=None) -> list:
    """The sure findings that the change since `base` adds in these files, without the accepted ones: what the Stop hook
    and the crew gates send back. `notes`: a list that gets what was not checked, and why: the time was up, a file is
    larger than GATE_BYTES, the configuration is broken. An empty answer with a note is no clean one. Without `seconds`
    neither limit holds."""
    notes = [] if notes is None else notes
    until = None if seconds is None else time.monotonic() + seconds
    top = str(top)
    real = os.path.realpath(top)
    rels = {os.path.relpath(os.path.realpath(f), real).replace(os.sep, "/") for f in files}
    rels = sorted(f for f in rels if deadread.lang_of(f) and not f.startswith("../"))
    if not rels:
        return []
    try:
        lines, removed = _change(top, base or _base(top)[0], rels)
        lines = {f: v for f, v in lines.items() if v is None or v or removed}
        large = sorted(f for f in lines if until is not None and os.path.isfile(os.path.join(top, f))
                       and os.path.getsize(os.path.join(top, f)) > GATE_BYTES)
        if large:
            notes.append(f"not checked: {', '.join(large)}, over {GATE_BYTES // 1000} KB; run dev dead")
        lines = {f: v for f, v in lines.items() if f not in large}
        if not lines:
            return []
        found, read, _, _ = find(top, files=set(lines), lines=lines, removed=removed, until=until, wide=False)
        return [x for x in _sort_out(top, found, read, ())[0] if x["sure"] == "sure"]
    except OutOfTime:
        notes.append(f"not checked: ran out of time after {seconds:g} s; run dev dead")
    except (deadconfig.ConfigError, GitFailed) as e:
        notes.append(f"not checked: {e}")
    return []


def said(x) -> str:
    return f"{x['file']}:{x['line']} {x['kind']} `{x['name']}`"


def message(found: list, notes=(), limit: int = 8) -> str:
    rows = "\n".join(f"- {said(x)} ({x['id']}): {x['why']}" for x in found[:limit])
    more = f"\n- … and {len(found) - limit} more (dev dead)" if len(found) > limit else ""
    return (f"Your change adds code that nothing in the repository uses or that can never run:\n{rows}{more}\nUse it, or look "
            f"for what outside the repository may use it and then delete it. If it must stay, say why: dev dead --accept "
            f"\"<id>: <why>\", and commit {ACCEPTED}." + "".join(f"\nDead code {n}." for n in notes))


def stop_gate(top, files, since="", seconds=GATE_SECONDS, notes=None) -> str | None:
    """The Stop hook: the files a development turn edited, against the commit its session started from."""
    base = since if since and core.git(str(top), "merge-base", "--is-ancestor", since, "HEAD")[0] == 0 else \
        core.gitout(str(top), "rev-parse", "--verify", "-q", "HEAD")
    notes = [] if notes is None else notes
    found = added_by(top, files, base, seconds, notes)
    return message(found, notes) if found else None


def per_module(top, module: dict, seconds: float = 20) -> dict | None:
    """{module: how many definitions, imports and blocks look dead in it} for `dev flow map`; None when reading the
    repository takes longer than that."""
    try:
        found = find(top, until=time.monotonic() + seconds)[0]
    except (OutOfTime, GitFailed, deadconfig.ConfigError):
        return None
    return Counter(module[x["file"]] for x in found if x["file"] in module and x["kind"] != "test-only")


# --------------------------------------------------------------------------- the command

def _check(x) -> str:
    """How to make sure of a finding. devkit deletes nothing, and no finding is a reason to delete by itself."""
    name = x["name"].rpartition(".")[2]
    return "Look before you delete it: " + {
        "unused-import": "importing can also register something; delete the line, then run the file's tests",
        "unreachable": "read the lines above it; if it should run, they are the bug",
        "duplicate": "make one of the two call the other, or a function both call",
        "unused-file": f"git log --oneline -- {x['file']} says who added it; ask what starts it, then run the tests",
    }.get(x["kind"], f"git log -S{name} --oneline says who used it; search for {name} in the repositories and services that "
                     f"use this one, then run the tests")


def cmd(a) -> int:
    from . import ui
    try:
        return _cmd(a)
    except deadconfig.ConfigError as e:
        ui.err(str(e))
    except GitFailed as e:
        ui.err(f"nothing was checked: {e}")
    return 2


def _cmd(a) -> int:
    from . import ui
    top = core.gitout(os.getcwd(), "rev-parse", "--show-toplevel")
    if not top:
        ui.err("not inside a repository")
        return 2
    if a.baseline and not (a.why or "").strip():
        ui.err("say why the dead code of today is accepted: dev dead --baseline --why \"…\"")
        return 2
    wants = []
    for one in a.accept or []:
        k, _, why = one.partition(":")
        if not why.strip():
            ui.err(f"say why {k.strip()} stays: dev dead --accept \"<id>: <why>\"")
            return 2
        wants.append((k.strip(), why.strip()[:300]))
    scope = [os.path.relpath(os.path.realpath(p), os.path.realpath(top)).replace(os.sep, "/") for p in a.paths]
    missing = [p for p, rel in zip(a.paths, scope) if rel.startswith("../") or not os.path.exists(p)]
    if missing:
        ui.err(f"{missing[0]} is not in this repository")
        return 2
    base, label = _base(top)
    lines, removed = _change(top, base)
    whole = a.all or a.baseline or bool(wants) or a.prune
    settings = deadconfig.load(top)
    keep = set(settings["accepted"])
    if whole:
        found, read, tree, tools = find(top, scope)
    else:
        found, read, tree, tools = _of_change(top, scope, lines, removed, keep)
    kinds = {x["kind"] for x in found} | {e.get("kind") for e in accepted(top).values()} - {"duplicate"}
    if a.duplicates:
        found += copies(top, scope, None if whole else lines)
        kinds.add("duplicate")
        if not whole:  # an accepted copy the change did not touch is still there
            kinds.discard("duplicate")
    elif any(k not in {x["id"] for x in found} for k, _ in wants):
        found += copies(top, scope)
    if wants or a.baseline or a.prune:
        return _accept(top, found, read, kinds, wants, a, lines)
    left, kept, stale = _sort_out(top, found, read, kinds)
    fails = 0 if whole else sum(x["sure"] == "sure" for x in left)
    if a.json:
        print(json.dumps({"scope": "all" if whole else "change", "base": None if whole else label,
                          "findings": [dict(x, check=_check(x)) for x in left], "accepted": kept,
                          "ended": [{"id": k, "file": e.get("file"), "why": e.get("why"), "what": w} for k, e, w in stale],
                          "tools": tools, "left_out": settings["leave_out"], "unparsed": sorted(tree.unparsed),
                          "unread": tree.unseen}))  # ASCII only: the same bytes in every locale
        return 1 if fails else 0
    print(ui.section("Dead code in " + ("the repository" if whole else f"the change since {label}")))
    file = None
    for x in left:
        if x["file"] != file:
            file = x["file"]
            print(f"  {ui.bold(file)}")
        mark = ui.FAIL if x["sure"] == "sure" else ui.WARN
        print(f"    {mark} {x['id']} {x['file']}:{x['line']} {x['kind']} `{x['name']}` · {x['sure']}\n      {ui.dim(x['why'])}")
        print(ui.dim(f"      {_check(x)}"))
    if not left:
        print(f"  {ui.OK} none: everything " + ("here" if whole else "the change adds") + " is used and can run")
    for k, e, what in stale:
        print(f"  {ui.WARN} {k} {e.get('file')} was accepted (\"{e.get('why')}\") and no longer counts: {what}. "
              f"dev dead --prune takes it out")
    for t in tools:
        print(ui.dim(f"  {t} is configured here and checks some of this too; devkit does not run it"))
    if tree.unparsed:
        print(f"  {ui.WARN} {len(tree.unparsed)} file(s) in syntax devkit cannot read ({', '.join(sorted(tree.unparsed)[:3])}): nothing "
              f"is said of their code, and every name in them counts as used")
    for x in tree.unseen:
        print(f"  {ui.WARN} {x} could not be read, so nothing it could use is sure")
    sure = sum(x["sure"] == "sure" for x in left)
    print(ui.dim(f"\n  {sure} sure · {len(left) - sure} likely · {len(kept)} accepted with a reason"))
    if fails:
        print("Use each one, delete it, or say why it stays: dev dead --accept \"<id>: <why>\"")
    return 1 if fails else 0


def _of_change(top, scope, lines, removed, keep) -> tuple:
    """What the change adds, in the files it touched and in those whose code it left without a last use."""
    files = set(lines) | {e.get("file") for e in accepted(top).values()}
    if removed:
        tree = Tree(top)
        for f in tree.holding(removed) if len(removed) <= 300 else tree.sources:
            if deadread.lang_of(f) and any(x in removed for m in _DEFINES.findall(tree.text(f) or "") for x in m if x):
                files.add(f)
    return find(top, scope, files=files, lines=lines, removed=removed, keep=keep)


def _accept(top, found, read, kinds, wants, a, lines) -> int:
    from . import ui
    by, rows = {x["id"]: x for x in found}, accepted(top)
    unknown = [k for k, _ in wants if k not in by]
    if unknown:
        ui.err(f"{unknown[0]} is no finding here: dev dead --all lists them with their ids")
        return 2
    _, _, stale = _sort_out(top, found, read, kinds)
    for k, _, _ in stale:
        rows.pop(k, None)
    fresh, n, old = 0, 0, set()
    if a.baseline:
        for x in found:
            mine = x["file"] in lines and (lines[x["file"]] is None or x["line"] in lines[x["file"]])
            if mine:
                fresh += x["id"] not in rows
            elif x["id"] not in rows:
                wants.append((x["id"], a.why.strip()[:300]))
                old.add(x["id"])
    for k, why in wants:
        x = by[k]
        rows[k] = {"file": x["file"], "kind": x["kind"], "name": x["name"], "code": x["code"], "why": why,
                   **({"baseline": True} if k in old else {})}
        n += 1
    deadconfig.save(top, {**deadconfig.load(top), "accepted": rows})
    print(f"{ui.OK} {n} accepted" + (f", {len(stale)} taken out" if stale else "") + f" · {len(rows)} in {ACCEPTED}: commit it")
    if fresh:
        print(f"{ui.WARN} {fresh} of your own change left out: use, delete, or accept each one (dev dead)")
    return 0


def register(add):
    p = add("dead", cmd, "Dead code your change adds, or the whole repository's: unused, unreachable, copied")
    p.add_argument("paths", nargs="*", help="limit to these paths")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--changed", action="store_true", help="what this branch's change adds (the default)")
    g.add_argument("--all", action="store_true", help="the whole repository; reports, never fails")
    p.add_argument("--duplicates", action="store_true", help="also blocks of code copied from elsewhere")
    p.add_argument("--accept", action="append", metavar="ID: WHY", help="keep a finding, with its reason")
    p.add_argument("--baseline", action="store_true", help="accept all that exists today, so that only new dead code fails")
    p.add_argument("--why", help="the reason for --baseline")
    p.add_argument("--prune", action="store_true", help="take out accepted findings whose code changed or is gone")
    p.add_argument("--json", action="store_true")
