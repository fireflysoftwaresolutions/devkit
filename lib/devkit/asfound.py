# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""`dev flow map`: the architecture of an existing project as its code shows it, for a project that has no document of it.

A script reads what a script can: the modules and what each uses, the processes that run, the contracts, the stores,
the tests, the files that change most, and the documents there are. Each fact names the file it was read in. What the
code cannot say (its purpose, its load, whom it trusts, what must never break, why it is so) stays a table of
questions, each answered with its source or marked unknown with how to learn it.

The map is one file per project in the handoff repository, `plans/<project>/architecture-as-found.md`. The part devkit
writes stands between two marks and is written again at each run; the questions and answers are never touched."""
from __future__ import annotations

import os
import re
import time
from collections import Counter, defaultdict
from pathlib import Path

from . import core

START, END = "<!-- dev:map:start -->", "<!-- dev:map:end -->"
CONTAINERS = ("packages", "apps", "services", "libs", "modules", "crates", "projects", "components")
SOURCE = {"py": "Python", "ts": "TypeScript", "tsx": "TypeScript", "js": "JavaScript", "jsx": "JavaScript",
          "mjs": "JavaScript", "cjs": "JavaScript", "java": "Java", "kt": "Kotlin", "php": "PHP", "go": "Go",
          "cs": "C#", "rb": "Ruby", "rs": "Rust", "swift": "Swift", "scala": "Scala", "vue": "Vue", "svelte": "Svelte"}
EXISTING = 15  # source files from which a repository counts as an existing project
SHOWN = 25  # modules a map lists; the smaller ones are counted
_CONTRACT = re.compile(r"(^|/)(openapi|swagger|asyncapi)[^/]*\.(ya?ml|json)$|\.(proto|graphqls?|avsc|wsdl|xsd)$", re.I)
_MIGRATION = re.compile(r"(^|/)(migrations?|db/migrate|alembic/versions|flyway|changelog)/", re.I)
_STORE = re.compile(r"(postgres|mysql|mariadb|mongo|redis|valkey|kafka|rabbitmq|elasticsearch|opensearch|minio|"
                    r"cassandra|clickhouse|nats|memcached|mssql|oracle|dynamodb|neo4j)", re.I)
_PACKAGE = {"java": (r"^\s*package\s+([\w.]+)", r"^\s*import\s+(?:static\s+)?([\w.]+)"),
            "kt": (r"^\s*package\s+([\w.]+)", r"^\s*import\s+([\w.]+)"),
            "scala": (r"^\s*package\s+([\w.]+)", r"^\s*import\s+([\w.]+)"),
            "php": (r"^\s*namespace\s+([\w\\]+)", r"^\s*use\s+(?:function\s+|const\s+)?([\w\\]+)"),
            "cs": (r"^\s*namespace\s+([\w.]+)", r"^\s*using\s+(?:static\s+)?([\w.]+)\s*;")}
QUESTIONS = ("What it is for, and who uses it", "How much load it has, at its peak",
             "Who and what it trusts, and what reaches it from outside", "What must never break",
             "Why it is built this way", "What people avoid changing, and why", "Who runs it, and where")


def _ext(f: str) -> str:
    return f.rpartition(".")[2].lower() if "." in f.rpartition("/")[2] else ""


def _read(top, f: str) -> str:
    try:
        return (Path(top) / f).read_text("utf-8", "replace")[:400_000]
    except OSError:
        return ""


def sources(top) -> list:
    """The repository's source files, tests included, that git shows."""
    from . import testx
    return [f for f in testx._ls(str(top), "-co", "--exclude-standard") if _ext(f) in SOURCE
            and not (Path(top) / f).is_symlink()]


def existing(top) -> bool:
    """Is this a project with code of its own already, not a new one?"""
    if not top:
        return False
    from . import testx
    repo = testx._Repo(str(top))
    return sum(1 for f in sources(top) if not repo.is_test(f)) >= EXISTING


def modules_of(files) -> dict:
    """{source file: its module}. From the root down, a folder that holds nearly all the code is a wrapper and is
    entered (src, lib, com/acme/app); a folder of packages (packages/, services/) gives each of its folders; the
    others are the modules. In a flat folder each file is one."""
    out = {}

    def place(prefix: str, group: list):
        kids = defaultdict(list)
        for f in group:
            head, _, rest = f[len(prefix):].partition("/")
            kids[head if rest else ""].append(f)
        flat = kids.pop("", [])
        big = next((k for k, v in kids.items() if len(v) >= 0.8 * len(group)), None)
        if big is not None and len(kids) + bool(flat) >= 1 and prefix.count("/") < 8:
            for k, v in kids.items():
                place(f"{prefix}{k}/", v) if k == big or k in CONTAINERS else out.update({f: f"{prefix}{k}" for f in v})
        else:
            for k, v in kids.items():
                place(f"{prefix}{k}/", v) if k in CONTAINERS else out.update({f: f"{prefix}{k}" for f in v})
        for f in flat:
            out[f] = f if len(flat) == len(group) or 10 <= len(flat) >= 0.5 * len(group) else \
                (prefix.rstrip("/") or "(root)")
    place("", list(files))
    return out


def _uses(top, files, module) -> dict:
    """{module: Counter of the modules it uses}, from the imports devkit's test graphs read (Python, JavaScript and
    TypeScript, Go) and from the packages and namespaces of Java, Kotlin, Scala, PHP, and C#."""
    from . import testx
    out = defaultdict(Counter)

    def add(user, used):
        a, b = module.get(user), module.get(used)
        inside = used.endswith("/__init__.py") and user.startswith(used[:-len("__init__.py")])
        if a and b and a != b and not inside:  # Python runs the packages above a module; that is no use of them
            out[a][b] += 1
    repo = testx._Repo(str(top))
    langs = {testx._lang(f) for f in files}
    for lang in ("py", "js", "go"):
        if lang in langs:
            for used, users in repo.graph(lang).items():
                for user in users:
                    add(user, used)
    for ext, (package, imports) in _PACKAGE.items():
        mine = [f for f in files if _ext(f) == ext]
        text = {f: _read(top, f) for f in mine}
        home = {}  # package or full class name -> a file of it
        for f in mine:
            m = re.search(package, text[f], re.M)
            if m:
                name = m.group(1).replace("\\", ".")
                home.setdefault(name, f)
                home[f"{name}.{Path(f).stem}"] = f
        for f in mine:
            for m in set(re.findall(imports, text[f], re.M)):
                name = m.replace("\\", ".")
                hit = home.get(name) or home.get(name.rpartition(".")[0])
                if hit:
                    add(f, hit)
    return out


def _cycles(uses: dict) -> list:
    """Groups of modules that depend on each other, directly or around (strongly connected), largest first."""
    order, seen, back = [], set(), defaultdict(set)
    for a, bs in uses.items():
        for b in bs:
            back[b].add(a)

    def walk(start, nexts, into, seen_):
        stack = [(start, iter(nexts(start)))]
        seen_.add(start)
        while stack:
            node, it = stack[-1]
            nxt = next((x for x in it if x not in seen_), None)
            if nxt is None:
                stack.pop()
                into.append(node)
            else:
                seen_.add(nxt)
                stack.append((nxt, iter(nexts(nxt))))
    for a in list(uses):
        if a not in seen:
            walk(a, lambda x: uses.get(x, ()), order, seen)
    out, done = [], set()
    for a in reversed(order):
        if a not in done:
            group = []
            walk(a, lambda x: back.get(x, ()), group, done)
            if len(group) > 1:
                out.append(sorted(group))
    return sorted(out, key=len, reverse=True)


def _processes(top, listed) -> list:
    """[(name, what starts it, file:line)] of the processes the repository declares."""
    out = []
    for f in listed:
        name = f.rpartition("/")[2]
        if name.startswith("Dockerfile") or name.endswith(".Dockerfile"):
            hits = [(i, ln.strip()) for i, ln in enumerate(_read(top, f).splitlines(), 1)
                    if re.match(r"\s*(CMD|ENTRYPOINT)\b", ln)]
            if hits:
                out.append((f.rpartition("/")[0] or "image", hits[-1][1][:90], f"{f}:{hits[-1][0]}"))
        elif name == "Procfile":
            out += [(ln.split(":")[0], ln.partition(":")[2].strip()[:90], f"{f}:{i}")
                    for i, ln in enumerate(_read(top, f).splitlines(), 1) if ":" in ln]
        elif name == "package.json":
            m = re.search(r'"start"\s*:\s*"((?:\\.|[^"\\])*)"', _read(top, f))
            if m:
                out.append((f.rpartition("/")[0] or "app", m.group(1)[:90], f))
        elif name == "pyproject.toml":
            block = re.search(r"^\[project\.scripts\]\s*$(.*?)(?=^\[|\Z)", _read(top, f), re.M | re.S)
            out += [(k, v, f) for k, v in re.findall(r'^\s*"?([\w.-]+)"?\s*=\s*"([^"]+)"', block.group(1), re.M)] \
                if block else []
        elif re.fullmatch(r"(docker-)?compose[^/]*\.ya?ml", name):
            text, inside = _read(top, f).splitlines(), False
            for i, ln in enumerate(text, 1):
                if re.match(r"services:\s*$", ln):
                    inside = True
                elif inside and re.match(r"\S", ln):
                    inside = False
                m = re.match(r"  ([\w.-]+):\s*$", ln) if inside else None
                if m:
                    own = []  # the lines of this service: up to the next key at its level or above
                    for x in text[i:]:
                        if re.match(r" {0,2}\S", x):
                            break
                        own.append(x)
                    image = next((re.sub(r"^\s*image:\s*", "", x).strip() for x in own if re.match(r"    image:", x)),
                                 "built here")
                    out.append((m.group(1), image[:90], f"{f}:{i}"))
    return out


def _churn(top, module) -> Counter:
    """How many commits of the last six months touched each file, for the files that still exist."""
    from . import testx
    names = testx._git(str(top), "log", "--since=6.months", "--no-merges", "--format=", "--name-only", timeout=30)
    return Counter(f for f in names.splitlines() if f in module)


def facts(top) -> dict:
    """What the code shows, as data."""
    from . import dead, pipelines, testx
    top = str(top)
    listed = [f for f in testx._ls(top, "-co", "--exclude-standard") if not os.path.islink(os.path.join(top, f))]
    files = [f for f in listed if _ext(f) in SOURCE]
    repo = testx._Repo(top)
    tests = [f for f in files if repo.is_test(f)]
    code = sorted(set(files) - set(tests))
    module = modules_of(code)
    lines = {f: _read(top, f).count("\n") + 1 for f in code}
    uses = _uses(top, code, module)
    churn = _churn(top, module)
    reached, tested = Counter(), set(tests)
    for lang in ("py", "js", "go"):
        if any(testx._lang(f) == lang for f in tests):
            for used, users in repo.graph(lang).items():
                if module.get(used) and _read(top, used).strip() and any(u in tested for u in users):
                    reached[module[used]] += 1
    unused = dead.per_module(top, module)
    mods = []
    for m in sorted(set(module.values())):
        own = [f for f in code if module[f] == m]
        langs = Counter(SOURCE[_ext(f)] for f in own)
        mods.append({"name": m, "files": len(own), "lines": sum(lines[f] for f in own),
                     "language": langs.most_common(1)[0][0], "uses": [k for k, _ in uses.get(m, Counter()).most_common()],
                     "changes": sum(churn[f] for f in own), "tested": reached[m],
                     "dead": None if unused is None else unused[m]})
    mods.sort(key=lambda x: -x["lines"])
    stores = sorted({(m.group(1).lower(), f) for f in listed if re.search(
        r"(^|/)(docker-)?compose[^/]*\.ya?ml$|(^|/)(application[^/]*\.(ya?ml|properties)|\.env\.example|\.env\.sample)$", f)
        for m in _STORE.finditer(_read(top, f))})
    return {"head": core.gitout(top, "rev-parse", "--short=10", "HEAD") or "", "files": len(code), "tests": len(tests),
            "languages": Counter(SOURCE[_ext(f)] for f in code).most_common(6), "modules": mods, "cycles": _cycles(uses),
            "graphed": bool({testx._lang(f) for f in code} & {"py", "js", "go"} or
                            {_ext(f) for f in code} & set(_PACKAGE)),
            "processes": _processes(top, listed), "contracts": [f for f in listed if _CONTRACT.search(f)],
            "migrations": sorted({f.rpartition("/")[0] for f in listed if _MIGRATION.search(f)
                                  and _ext(f) in ("sql", "py", "php", "js", "ts", "xml", "yaml", "yml", "rb", "java")}),
            "stores": stores, "hot": [(f, n, lines[f]) for f, n in
                                      sorted(churn.items(), key=lambda x: -x[1] * lines[x[0]])[:8]],
            "ci": [f for fs in pipelines.discover(top).values() for f in fs],
            "docs": [f for f in listed if re.search(r"(^|/)((README|ARCHITECTURE|CONTRIBUTING)[^/]*|adr/.*)"
                                                    r"\.(md|rst|adoc|txt)$", f, re.I)
                     and f.count("/") < 4 and not f.startswith("templates/")][:12]}


def _list(items, none: str) -> str:
    return "\n".join(f"- {x}" for x in items) if items else f"- {none}"


def render(d: dict) -> str:
    """The part of the map devkit writes."""
    rows = [f"| `{m['name']}` | {m['language']} | {m['files']} | {m['lines']} | "
            + (", ".join(f"`{u}`" for u in m["uses"][:6]) + (f" +{len(m['uses']) - 6}" if len(m["uses"]) > 6 else "") or "–")
            + f" | {m['tested'] or 'none seen'} | {m['changes']} | {'not read' if m['dead'] is None else m['dead']} |" for m in d["modules"][:SHOWN]]
    more = len(d["modules"]) - SHOWN
    return "\n".join([
        START, f"_Read from the code at {d['head'] or 'no commit'} on {time.strftime('%Y-%m-%d')} by `dev flow map`. Do not "
        f"edit this part: it is written again at each run._", "",
        f"{d['files']} source files and {d['tests']} test files. " + ", ".join(f"{k}: {n}" for k, n in d["languages"]) + ".",
        "", "## Modules", "", "| Module | Language | Files | Lines | Uses | Files a test imports | Changes in 6 months | "
        "Looks dead (`dev dead --all`) |", "| --- | --- | --- | --- | --- | --- | --- | --- |"] + rows + ([f"\n{more} smaller modules are not listed."] if more > 0 else [])
        + ([] if d["graphed"] else ["\ndevkit reads no imports of these languages: what each module uses is unknown."])
        + ["", "## Modules that depend on each other", "",
           _list([", ".join(f"`{x}`" for x in c) for c in d["cycles"][:6]], "None found."),
           "", "## Processes", "", _list([f"`{n}`: `{w}` (`{f}`)" for n, w, f in d["processes"][:20]], "None declared."),
           "", "## Contracts and data", "",
           _list([f"Contract: `{f}`" for f in d["contracts"][:15]] + [f"Migrations: `{f}/`" for f in d["migrations"][:8]]
                 + [f"Store: {n} (`{f}`)" for n, f in d["stores"][:12]], "None found."),
           "", "## Where change and size meet", "",
           _list([f"`{f}`: {n} changes, {ln} lines" for f, n, ln in d["hot"]], "No change in six months."),
           "", "## Checks and documents", "", _list([f"CI: `{f}`" for f in d["ci"]] + [f"`{f}`" for f in d["docs"]],
                                                    "No pipeline and no document."), END])


def path(project: str) -> Path:
    from . import work
    return work.PLANS / project / "architecture-as-found.md"


def write(top, project: str) -> tuple:
    """Write the project's map, or its code part again. -> (the file, the facts)"""
    from . import work
    if not project:
        raise ValueError("a map belongs to a project: run this in its checkout")
    d = facts(top)
    if not d["files"]:
        raise ValueError("no source files here: there is nothing to map yet")
    f, part = path(project), render(d)
    old = f.read_text() if f.exists() else ""
    a = old.find(START)
    b = old.find(END, a) if a >= 0 else -1
    if b >= 0:
        text = old[:a] + part + old[b + len(END):]
    elif old:
        raise ValueError(f"{core.tilde(f)} lost one of its marks ({START}, {END}), so devkit cannot tell its part from yours "
                         f"and wrote nothing: put it back, or move the file away to start a new map")
    else:
        text = "\n".join([
            "---", "kind: map", f"title: {project}, architecture as found", "---", f"# {project}: architecture as found", "",
            "What the code shows, and what it cannot say. A design for a change starts here and covers what changes.", "",
            part, "", "## What the code cannot say", "",
            "Answer from a person or a document, and name it. When nobody knows, write `unknown:` and how to learn it.", "",
            "| Question | Answer | Source |", "| --- | --- | --- |"] + [f"| {q} | | |" for q in QUESTIONS] + [""])
    core.write_if_changed(f, text)
    work._commit([f], f"{project}: architecture as found, at {d['head']}")
    return f, d


def unanswered(text: str) -> list:
    """The questions of a map without an answer; an "unknown" that says how to learn it is one, a bare one is not."""
    from . import flowdocs
    out = []
    for r in flowdocs._rows(flowdocs._section(text, "What the code cannot say")):
        answer = r[1] if len(r) > 1 else ""
        bare = re.fullmatch(r"unknown[\s:.,]*", answer, re.I)
        if flowdocs.unsettled(answer) or bare:
            out.append(f"{r[0]}: " + ("unknown, and not how to learn it" if bare else "no answer"))
        elif not re.match(r"unknown\b", answer, re.I) and (len(r) < 3 or not flowdocs._filled(r[2])):
            out.append(f"{r[0]}: no source")
    return out


def age(top, project: str) -> int:
    """How many commits the checkout is past the one the map was read at; -1 when there is no map or no such commit."""
    try:
        m = re.search(r"Read from the code at (\w+)", path(project).read_text())
    except OSError:
        return -1
    n = core.gitout(str(top), "rev-list", "--count", f"{m.group(1)}..HEAD") if m else ""
    return int(n) if n and n.isdigit() else -1
