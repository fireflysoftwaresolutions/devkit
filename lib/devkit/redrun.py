# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0
"""`dev test red`: the new tests fail before the code exists, for the right reason. It runs them as the tree is now and
passes only when each one fails on an assertion, or because the project's own module or name it tests does not exist
yet. A test that passes, and one that stops on a typo, a missing package or its own setup, shows nothing.

The record (STATE/red) keeps the tests, the commit and the time. It proves that each test failed on that tree, not
the minute the code was typed; `dev test prove` proves later that the test fails without the finished change."""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
from pathlib import Path

from . import core, ui

KEEP = 50  # red runs kept per checkout, newest last
_MISSING = (re.compile(r"No module named '([\w.]+)'"), re.compile(r"cannot import name '\w+' from '([\w.]+)'"),
            re.compile(r"(?:Cannot find module|Failed to load url|Failed to resolve import) ['\"]?((?:\.{1,2}|[@~])/[^'\"\s]+)"))


def record_file(top) -> Path:
    return core.STATE / "red" / (hashlib.sha256(core.real(str(top)).encode()).hexdigest()[:16] + ".json")


def records(top) -> list:
    got = core.read_json(record_file(top), []) or []
    return got if isinstance(got, list) else []


# what a call of code that is not there yet says: the name it asked for, or whose signature did not fit
_ABSENT = (re.compile(r"module '([\w.]+)' has no attribute '\w+'"), re.compile(r"'(\w+)' object has no attribute '\w+'"),
           re.compile(r"type object '(\w+)' has no attribute '\w+'"),
           re.compile(r"TypeError: (?:\w+\.)?(\w+)\(\) (?:got an unexpected keyword|takes|missing) "))
# how a compiler says that the test uses something that is not there yet: Java and Kotlin, Go, C#, TypeScript, PHP, Rust
_NOT_COMPILED = re.compile(r"cannot find symbol|unresolved reference|undefined: \w+|\w+ undefined \(type|does not exist in "
                           r"the (?:current context|namespace)|does not contain a definition for|has no exported member|"
                           r"Property '\w+' does not exist on type|Cannot find name '\w+'|Call to undefined (?:method|"
                           r"function)|Class \S+ not found|cannot find (?:function|value|struct|type) `", re.I)
# the name a compiler misses, and the names a test framework gives: a missing one of those is a missing import
_MISSED = re.compile(r"[Nn]ame '(\w+)'|symbol:\s+(?:class|method|variable)\s+(\w+)|undefined: (\w+)|reference:? '?(\w+)")
_FRAMEWORK = re.compile(r"(describe|it|test|expect|jest|vi|Test|Assertions?|Assert\w*|assert\w+|(before|after)(Each|All)|"
                        r"(Before|After)(Each|All)|ParameterizedTest|Fact|Theory|testing|require)")
_NO_FUNCTION = re.compile(r"\bis not a (?:function|constructor)\b")
_CALLED = re.compile(r"([\w$]+)(?:\([^()]*\)|\.[\w$]+)* is not a (?:function|constructor)\b")  # expect(...).toCost is not a …


def _names_framework(text: str) -> bool:
    """Whether the name a message or a compiler misses is one the test framework gives: a missing import, or a matcher
    nobody defined, is the test's own mistake and no code to come."""
    m = _MISSED.search(text) or _CALLED.search(text)
    return bool(m and _FRAMEWORK.fullmatch(next(g for g in m.groups() if g)))


def _own_module(top, name: str) -> bool:
    """Is the missing module the project's own: a relative path, or a package or module Python could import from a
    folder of the tree (one that is no package itself)? At the root, src and lib a folder needs no __init__.py."""
    from . import testx
    if name.startswith((".", "@/", "~/")):
        return True
    first = name.split(".")[0]
    files = set(testx._ls(str(top), "-co", "--exclude-standard"))
    if any(f.startswith(f"{d}{first}/") and f.endswith(".py") for f in files for d in ("", "src/", "lib/")):
        return True
    homes = [f[:-len(tail)] for f in files for tail in (f"{first}/__init__.py", f"{first}.py")
             if f == tail or f.endswith("/" + tail)]
    return any(f"{h}__init__.py" not in files for h in homes)


def _own_name(top, name: str) -> bool:
    """Is `name` a class or a function the project defines, or a module of it?"""
    if "." in name:
        return _own_module(top, name)
    from . import testx
    if _own_module(top, name):
        return True
    repo = testx._Repo(str(top))  # a class or a helper of the test itself is the test's mistake, not code to come
    return any(f and not repo.is_test(f) for f in testx._git(
        str(top), "grep", "-lIwE", "--untracked", f"(class|def|function|func|fun)[[:space:]]+{re.escape(name)}").splitlines())


def judge(top, case: dict) -> tuple:
    """(red, why) for one case of a run."""
    from . import testx
    status, message = case.get("status"), ui.ANSI_RE.sub("", case.get("message") or "")
    if status == "passed":
        return False, "it passes already, so it asks nothing of the code to come"
    if status != "failed":
        return False, f"it did not run ({status or 'no result'})"
    missing = next((m.group(1) for m in (r.search(message) for r in _MISSING) if m), "")
    if testx._stopped_at_import(message) or missing and not case.get("failure") == "assertion":
        if missing and _own_module(top, missing):
            return True, f"{missing} does not have it yet; no assertion ran yet"
        return False, f"it stopped at an import: {_first(message)}"
    if case.get("failure") == "assertion":
        return True, _first(message)
    absent = next((m.group(1) for m in (r.search(message) for r in _ABSENT) if m), "")
    if absent and _own_name(top, absent) or (_NO_FUNCTION.search(message) or _NOT_COMPILED.search(message)) and \
            not _names_framework(message):
        return True, f"{_first(message)}; no assertion ran yet"
    return False, f"it stopped before its assertion: {_first(message)}"


def _not_compiled(res) -> str:
    """The compiler's line when no test ran because the code it uses is not there yet; '' otherwise."""
    try:
        text = Path(res.get("log") or "").read_text(errors="replace") if res.get("rc") else ""
    except OSError:
        return ""
    lines = ui.ANSI_RE.sub("", text).splitlines()
    for i, ln in enumerate(lines):
        # javac names the symbol on one of the next lines
        if _NOT_COMPILED.search(ln) and not _names_framework("\n".join(lines[i:i + 5])):
            return _first(ln)
    return ""


def _first(message: str) -> str:
    return next((" ".join(x.split())[:140] for x in message.splitlines() if x.strip()), "no message")


def command(a, top, runners) -> int:
    from . import testx
    if a.show:
        for r in records(top)[-10:]:
            print(f"  {time.strftime('%Y-%m-%d %H:%M', time.localtime(r['ts']))} · {r['head'][:10]} · "
                  + ", ".join(r["tests"][:4]) + (f" +{len(r['tests']) - 4}" if len(r["tests"]) > 4 else ""))
        return 0
    base, label = testx.base_ref(top, a.since)
    repo = testx._Repo(top)
    files = [Path(t).resolve() for t in a.tests]
    files = [str(f.relative_to(Path(top).resolve())) for f in files if f.is_file() and core.is_under(str(f), str(top))] \
        if files else [f for f in (testx.changed_files(top, a.since) if base else []) if repo.runnable(f)]
    if not files:
        return testx._refuse("no new or changed tests here", "write the test first, or name it: dev test red <file>")
    red, bad = [], []
    for f in files:
        r = testx.owner(runners, f)
        if r is None:
            bad.append((f, "no test runner here runs it"))
            continue
        units = testx._changed_units(top, base, f) if base else None
        if units == []:
            bad.append((f, f"no test of it is new or changed since {label}"))
            continue
        ids = testx._unit_ids(top, r, f, units) if units else None
        with tempfile.TemporaryDirectory() as d:
            res = testx.run_tests(top, r, files=[] if ids else [f], ids=ids or [], log=os.path.join(d, "run.log"))
            said = _not_compiled(res) if not res["cases"] else ""
        if said:
            red.append((f, f"it does not compile yet: {said}; no assertion ran yet"))
        elif not res["cases"]:
            bad.append((f, "no test ran"))
        for c in res["cases"]:
            ok, why = judge(top, c)
            (red if ok else bad).append((c["id"], why))
    for name, why in red:
        print(f"  {ui.OK} red · {name} · {why}")
    for name, why in bad:
        print(f"  {ui.FAIL} {name} · {why}")
    if bad or not red:
        print("not red: fix the tests above, so each one fails because the behavior is missing")
        return 1
    core.write_if_changed(record_file(top), json.dumps(
        (records(top) + [{"ts": round(time.time()), "head": core.gitout(top, "rev-parse", "HEAD") or "",
                          "tests": [n for n, _ in red]}])[-KEEP:], indent=1))
    bare = [n for n, _ in red if not re.search(r"(?i)\bac[-_ ]?\d+|_ac_?\d+", n)]
    if bare:  # said, not refused: a small feature may have no numbered criteria
        print(ui.dim(f"  {len(bare)} name no criterion (AC-1 …): {bare[0]}"))
    print(f"{len(red)} test(s) red for the right reason, recorded. Write the code now")
    return 0
